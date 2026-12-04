"""The quality service's golden sets, evaluation runs, and shape maturity view."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import tarfile
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from kge.adapters.deadline import request_remaining
from kge.adapters.feedbacklog.record import release_segment
from kge.adapters.graphstore import missing_type
from kge.adapters.objstore import ObjectStore, StoreError, check
from kge.adapters.shadowlog import shadow_log
from kge.adapters.shadowlog.record import ID, latest_reviews, observation_ok
from kge.eval import maturity, shadowreview
from kge.eval.shapescore import SHAPES
from kge.graph.history import versions_path
from kge.ports import REFERENCE, ShadowLog, ShadowReview
from kge.pipeline.objstore import REGISTRY, in_place, the_store, work_key
from kge.pipeline.profile import Profile, read as read_profile_registry
from kge.pipeline.settings import past_questions_retention_days, settings
from kge.pipeline.trace import read_jsonl
from kge.semantics.planvocabulary import entity_key_columns, value_entries
from kge.services import onboard
from kge.services.ask import AGENT_ARMS, PRESETS, Agent, Engine, parse, showcase
from kge.services.onboard import JobRefused
from kge.services.quality.models import (
    Disagreement, Disagreements, ReviewDecision, ShapeBlocker, ShapeDeclines, ShapeDisagreements,
    ShapeGroup, ShapeLive, ShapeReview, ShapeReviewCounts, ShapeRow, ShapesView, ShapeTests,
)

RUN_ID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_-]*$")
SHAPE_STATUS = ("MATCH (s:ShapeStatus) RETURN s.id AS id, s.shape AS shape, "
                "s.release_event AS release_event, s.counters AS counters ORDER BY id")


@dataclass(frozen=True)
class _FoldedShape:
    index: int
    evidence: maturity.ShapeEvent
    examples_passed: int | None
    examples_total: int | None
    new_phrase: int
    via_terms: int
    reviews: tuple[maturity.Review, ...]


def _shape_rows(graph, query):
    """Treat an older graph with a missing shape type as empty."""
    try:
        return graph.q(query)
    except Exception as exc:
        if missing_type(exc):
            return []
        raise


def _shape_history(graph, declarations: maturity.Declarations) -> dict[str, list[_FoldedShape]]:
    """Read the folded status once and map its per-event counts to maturity evidence."""
    history = defaultdict(list)
    for row in _shape_rows(graph, SHAPE_STATUS):
        shape = declarations.shapes.get(row["shape"])
        if shape is None:
            continue
        counters = json.loads(row["counters"])
        stage = counters["stage"]
        if stage is None:
            continue
        event = counters["event"]
        buckets = {key: maturity.Live.of(counters[key]) for key in maturity.BUCKETS}
        total = maturity.total(buckets)
        scores = counters.get("tests")
        tests = None
        if scores is not None:
            tests = maturity.Tests(
                passed=scores["passed"], total=scores["total"], wrong=scores["wrong"], agreed=scores["agreed"],
                compared=scores["compared"], examples_replayed=scores["examples_replayed"],
                drafts=scores.get("drafts", 0), items=frozenset(scores.get("items", ())),
            )
        release_event = row["release_event"]
        evidence = maturity.ShapeEvent(
            maturity.Event(release_event, event["release"] or event["model_hash"] or release_event, event["rollback"]),
            stage, tests, total if shape.born else buckets["live"], total, counters.get("reviews"),
        )
        history[shape.id].append(_FoldedShape(
            event["index"], evidence, (scores or {}).get("examples_passed"), (scores or {}).get("examples_total"),
            buckets["new_phrase"].compared, buckets["via_terms"].compared,
            shadowreview.maturity_reviews(shape.id, release_event, counters),
        ))
    return {shape: sorted(records, key=lambda r: r.index) for shape, records in history.items()}


def _unscored_event(name: str, stage: str) -> maturity.ShapeEvent:
    return maturity.ShapeEvent(maturity.Event(name, "", False), stage, None, maturity.Live.ZERO, maturity.Live.ZERO)


def _shape_maturity(shape: maturity.ShapeDeclaration, history: list[_FoldedShape]) -> maturity.ShapeMaturity:
    """A gap breaks the qualifying run. Earlier events remain available to the maturity rules."""
    events = []
    for position, record in enumerate(history):
        if position and record.index > history[position - 1].index + 1:
            events.append(_unscored_event(f"missing:{record.index - 1}", "specify"))
        events.append(record.evidence)
    if not events:
        events.append(_unscored_event("", shape.stage))
    return maturity.assess(shape, events, (review for record in history for review in record.reviews))


def _shape_row(row: dict, shape: maturity.ShapeDeclaration, current: _FoldedShape | None, held: int) -> ShapeRow:
    release_event = tests = wrong = examples_replayed = live = disagreements = declines = None
    if current is not None:
        evidence = current.evidence
        release_event = evidence.event.id
        if (scores := evidence.tests) is not None:
            tests = ShapeTests(
                passed=scores.passed, total=scores.total, agreed=None if shape.born else scores.agreed,
                compared=None if shape.born else scores.compared, examples_replayed=current.examples_passed,
                examples_total=current.examples_total,
            )
            wrong = scores.wrong
            examples_replayed = scores.examples_replayed if current.examples_total != 0 else None
        if shape.stage != "specify" and evidence.stage != "specify":
            counts, total = evidence.live, evidence.total_live
            enough = counts.compared >= maturity.M5_VOLUME
            live = ShapeLive(
                questions=counts.compared, agreed=counts.agreed, enough=enough,
                agreement=counts.agreed / counts.compared if enough else None,
                fallbacks=total.fallbacks, takeovers=total.takeovers,
                new_phrase=current.new_phrase, via_terms=current.via_terms,
            )
            reviewed = evidence.reviews["reviewed"]
            open_count = max(total.disagreements, evidence.reviews["queued"]) - reviewed
            disagreements = ShapeDisagreements(
                open=open_count, reviewed=reviewed, plans_differ=total.plans_differ,
                propose_decline=total.propose_decline, declines_differ=total.declines_differ,
            )
            declines = ShapeDeclines(graph=counts.graph_declines, coded=counts.coded_declines)
    return ShapeRow(
        id=shape.id, label=row.get("label"), replaces=row.get("replaces"), born=shape.born, stage=shape.stage,
        release_event=release_event, tests=tests, wrong_figures=wrong, examples_replayed=examples_replayed,
        live=live, disagreements=disagreements, declines=declines, releases_held=held,
    )


def shapes(engine: Engine) -> ShapesView:
    """Read shape metadata and aggregate status from the graph mounted for the current request."""
    graph = engine.g
    rows = _shape_rows(graph, SHAPES)
    declarations = maturity.Declarations.of(rows)
    history = _shape_history(graph, declarations) if rows else {}
    latest = max((records[-1] for records in history.values()), key=lambda record: record.index, default=None)
    assessments = {}
    members = defaultdict(list)
    for row in sorted(rows, key=lambda row: (row.get("defined_in") != "platform", row["id"])):
        shape = declarations.shapes[row["id"]]
        records = history.get(shape.id, [])
        assessment = _shape_maturity(shape, records)
        assessments[shape.id] = assessment
        members[shape.group].append(_shape_row(row, shape, records[-1] if records else None, assessment.held))
    groups = []
    for group, items in sorted(members.items()):
        verdict = maturity.readiness(declarations, group, assessments)
        blocker = verdict.blockers[0] if verdict.blockers else None
        groups.append(ShapeGroup(
            group=group, stage=verdict.declared, mixed_stages=len({item.stage for item in items}) > 1,
            shapes=items, ready_for=verdict.next if verdict.ready else None,
            blocked_by=ShapeBlocker(shape=blocker.shape, metric=blocker.metric) if blocker else None,
        ))
    return ShapesView(
        release_event=latest.evidence.event.id if latest else None, evidence_floor=maturity.M5_VOLUME, groups=groups,
    )


def _plan_names(node):
    """A normalized declaration reference is a Name's remaining id; a cycle marker is not a declaration."""
    if isinstance(node, list):
        for child in node:
            yield from _plan_names(child)
    elif isinstance(node, dict):
        if set(node) == {"id"} and node["id"] != "#cycle":
            yield node["id"] if isinstance(node["id"], str) else None
        else:
            for child in node.values():
                yield from _plan_names(child)


def _untyped_entity_value(node, columns: set[str], keys: set[str]) -> bool:
    """Check a stored comparison against current column metadata before any steward can see it."""
    if isinstance(node, list):
        return any(_untyped_entity_value(child, columns, keys) for child in node)
    if not isinstance(node, dict):
        return False
    left = node.get("left")
    if node.get("kind") in ("compare", "in") and isinstance(left, dict) and left.get("kind") == "column":
        name = left.get("name")
        column = name.get("id") if isinstance(name, dict) else None
        if not isinstance(column, str) or column not in columns or column in keys:
            values = node.get("values")
            values = values if isinstance(values, list) else [node.get("value")]
            if any(value is not None and (not isinstance(value, dict) or "value" in value) for value in values):
                return True
    return any(_untyped_entity_value(child, columns, keys) for child in node.values())


def _plan_scope(engine: Engine) -> dict[str, set[str]]:
    """Map mounted declaration names to every source they name, including a join's other end and bridge."""
    semantics = engine.semantics
    units = {unit: {unit} for unit in engine.UNIT_ORDER}
    units.update({calendar: set() for calendar in engine.CALENDARS})

    def bind(name, sources):
        units.setdefault(name, set()).update(sources)

    def table_unit(table):
        return table.split(".", 1)[0]

    def join_units(join):
        return {table_unit(table) for table in (join.source, join.target, join.through) if table}

    for table, columns in semantics.tables.items():
        bind(table, {table_unit(table)})
        for column in columns:
            bind(f"{table}.{column}", {table_unit(table)})
    for context in semantics.contexts.values():
        sources = {context.unit}
        for join in context.joins:
            linked = join_units(join)
            bind(join.id, linked)
            if join.required:
                sources.update(linked)
        for identifier in (context.id, context.measure, context.term, f"cohort:{context.id}"):
            bind(identifier, sources)
    for identifier, join in semantics.declared.items():
        bind(identifier, join_units(join))
    for identifier, entity in semantics.entities.items():
        for name in (identifier, f"count:{identifier}", f"context:count:{identifier}"):
            bind(name, {table_unit(entity["table"])})
    for group in engine.SOURCE_SETS.values():
        members = sorted(set(group))
        if members and set(members) <= set(engine.UNIT_ORDER):
            bind("sources:" + ",".join(members), set(members))
    for entry in value_entries(engine.VOCABULARY):
        if entry.column in units:
            bind(entry.id, units[entry.column])
    for declaration in engine.VOCABULARY:
        params = declaration["params"]
        if declaration["kind"] == "band_options" and params["column"] in units:
            bind(params["id"], units[params["column"]])
        elif declaration["kind"] == "count_metric" and params["entity"] in units:
            context = params.get("context")
            if context is None or context in units:
                bind(params["id"], units[params["entity"]] | units.get(context, set()))
    for declaration in engine.VOCABULARY:
        if declaration["kind"] == "derived_measure":
            params = declaration["params"]
            formula = params["formula"]
            names = {formula["numerator"], formula["denominator"], *params.get("contexts", {}).values()}
            if names <= units.keys():
                bind(params["id"], set().union(*(units[name] for name in names)))
    return units


_SCALAR_KINDS = frozenset({"text", "date", "boolean", "integer", "decimal", "null"})
_MODEL_HASH = re.compile(r"[0-9a-f]{64}")


def _release_models(profile: Profile) -> dict[str, set[str | None]]:
    """Index all historical artifact identities for each release, including repeat entries after rollback."""
    try:
        history = read_jsonl(versions_path(profile))
    except (OSError, ValueError):
        return {}
    if any(not isinstance(row, dict) for row in history):
        return {}
    models = defaultdict(set)
    for row in history:
        release, model = row.get("release"), row.get("model_hash")
        model = model if isinstance(model, str) and _MODEL_HASH.fullmatch(model) else None
        if release is None or release == "":
            release = model
        if isinstance(release, str):
            models[release].add(model)
    return dict(models)


@dataclass(frozen=True)
class _OriginalEstate:
    units: set[str]
    columns: set[str]
    keys: set[str]


def _original_estate(profile: Profile, model: str) -> _OriginalEstate | None:
    """Prove the source and column declarations using a retained artifact's content hash."""
    folder = profile.artifacts / profile.client / model
    try:
        manifest = json.loads((folder / "manifest.json").read_bytes())
        if not isinstance(manifest, dict) or manifest.get("model_hash") != model or manifest.get("client") != profile.client:
            return None
        files = manifest.get("files")
        if not isinstance(files, dict) or any(not isinstance(digest, str) or not _MODEL_HASH.fullmatch(digest)
                                               for digest in files.values()):
            return None
        listing = "".join(f"{files[name]}  {name}\n" for name in sorted(files))
        if hashlib.sha256(listing.encode()).hexdigest() != model:
            return None

        def rows(name, required):
            contents = (folder / name).read_bytes()
            if hashlib.sha256(contents).hexdigest() != files.get(name):
                raise ValueError("modified original declarations")
            table = csv.DictReader(io.StringIO(contents.decode("utf-8")))
            if not required <= set(table.fieldnames or ()):
                raise ValueError("missing original declaration fields")
            return list(table)

        sources = rows("data/nodes/Unit.csv", {"id", "key_column"})
        units = {row["id"] for row in sources}
        if not units or len(units) != len(sources) or any(not unit for unit in units):
            return None
        column_file = "data/nodes/Col.csv"
        entity_file = "data/edges/IDENTIFIED_BY__Entity__Col.csv"
        if not {column_file, entity_file} <= files.keys():
            return _OriginalEstate(units, set(), set())
        source_keys = {row["id"]: row["key_column"] for row in sources}
        columns = rows(column_file, {"id", "unit", "name", "is_key"})
        if any(row["unit"] not in units or not row["id"] or not row["name"] for row in columns):
            return None
        keys = {row["to"] for row in rows(entity_file, {"to"})}
        keys.update(row["id"] for row in columns
                    if row["is_key"] == "true" or row["name"] == source_keys[row["unit"]])
        return _OriginalEstate(units, {row["id"] for row in columns}, keys)
    except (OSError, ValueError, csv.Error):
        return None


@dataclass(frozen=True)
class _EvidenceScope:
    readable: set[str]
    names: dict[str, set[str]]
    all_units: bool
    columns: set[str]
    entity_keys: set[str]

    def _candidate_name(self, candidate: str) -> str | None:
        """Validate typed candidates and withhold scalar values that name identified or unproved columns."""
        prefix, _, reference = candidate.partition(":")
        if prefix not in ("value", "typed-value"):
            return candidate
        column, separator, value = reference.partition(":")
        if not separator or column not in self.columns:
            return None
        if prefix == "typed-value":
            return column if value in _SCALAR_KINDS else None
        return candidate if column not in self.entity_keys else None

    def evidence_safe(self, record: dict) -> bool:
        evidence = record["evidence"]
        return evidence is None or all(
            not _untyped_entity_value(evidence[side]["plan"], self.columns, self.entity_keys)
            and all(self._candidate_name(name) is not None for name in evidence[side]["candidates"])
            for side in ("graph", "coded")
        )

    def visible(self, record: dict) -> bool:
        if record["evidence"] is None:
            return False
        if self.all_units:
            return True
        sides = [record["evidence"][side] for side in ("graph", "coded")]
        if any(side.get("truncated") for side in sides):
            return False
        names = {name for side in sides for name in _plan_names(side["plan"])}
        names.update(self._candidate_name(candidate) for side in sides for candidate in side["candidates"])
        if names - self.names.keys():
            return False
        units = set().union(*(self.names[name] for name in names))
        return bool(units) and units <= self.readable


@dataclass(frozen=True)
class _ReviewAccess:
    profile: Profile
    mounted_release: str | None
    mounted_model: str | None
    mounted_scope: _EvidenceScope
    models: dict[str, set[str | None]]
    original_estates: dict[str, _OriginalEstate | None] = field(default_factory=dict)

    @classmethod
    def of(cls, profile: Profile, engine: Engine, who: str) -> _ReviewAccess:
        readable = set(engine.g.readable_units(who))
        all_units = bool(engine.UNIT_ORDER) and readable.issuperset(engine.UNIT_ORDER)
        columns = {f"{table}.{column}" for table, fields in engine.semantics.tables.items() for column in fields}
        identity = engine.identity
        scope = _EvidenceScope(readable, {} if all_units else _plan_scope(engine), all_units, columns,
                               entity_key_columns(engine.semantics.entities, engine))
        model = identity.get("hash")
        model = model if isinstance(model, str) and _MODEL_HASH.fullmatch(model) else None
        return cls(profile, identity.get("release") or model, model, scope, _release_models(profile))

    def scope(self, release: str) -> _EvidenceScope | None:
        models = self.models.get(release)
        if not models or None in models:
            return None
        if release == self.mounted_release and models == {self.mounted_model}:
            return self.mounted_scope
        readable = self.mounted_scope.readable
        columns: set[str] | None = None
        keys = set(self.mounted_scope.entity_keys)
        for model in models:
            if model not in self.original_estates:
                self.original_estates[model] = _original_estate(self.profile, model)
            estate = self.original_estates[model]
            if estate is None or not estate.units <= readable:
                return None
            columns = estate.columns if columns is None else columns & estate.columns
            keys.update(estate.keys)
        return _EvidenceScope(readable, {}, True, columns or set(), keys)


def _disagreement(record: dict, latest: dict | None, count: int) -> Disagreement:
    fields = {key: record[key] for key in (Disagreement.model_fields.keys() & record.keys()) - {"review", "reviews"}}
    decision = None if latest is None else ShapeReview.model_validate(
        {key: latest[key] for key in ShapeReview.model_fields.keys() & latest.keys()}
    )
    return Disagreement(**fields, review=decision, reviews=count)


def disagreements(profile: Profile, engine: Engine, who: str, *, status="open", release=None, shape=None,
                  comparison=None, limit=50, log: ShadowLog | None = None) -> Disagreements:
    """List visible queue records. Totals and per-shape counts precede status and limit filtering."""
    releases = [release_segment(release)] if release is not None else None
    log = log if log is not None else shadow_log(profile.run_dir(), profile.client)
    access = _ReviewAccess.of(profile, engine, who)
    reached, items = [], []
    opened, reviewed, skipped = Counter(), Counter(), 0
    total_open, total_reviewed = 0, 0
    for release_id in releases if releases is not None else log.releases():
        scope = access.scope(release_id)
        if scope is None:
            continue
        visible = []
        try:
            observations = log.read(release_id)
        except ValueError:
            raise StoreError("The shadow log could not read observations.") from None
        for record in observations:
            if not observation_ok(record) or record["release"] != release_id or not scope.evidence_safe(record):
                skipped += scope.all_units
            elif scope.visible(record):
                visible.append(record)
        if not visible:
            continue
        reached.append(release_id)
        records = log.reviews(release_id)
        latest = latest_reviews(records)
        counts = Counter(record["observation"] for record in records)
        for record in visible:
            if (shape is not None and shape not in record["shapes"]
                    or comparison is not None and comparison != record["comparison"]):
                continue
            decision = latest.get(record["id"])
            if decision is None:
                opened.update(record["shapes"])
                total_open += 1
            else:
                reviewed.update(record["shapes"])
                total_reviewed += 1
            if status == "all" or status == ("open" if decision is None else "reviewed"):
                items.append((record, decision, counts[record["id"]]))
    items.sort(key=lambda item: (item[0]["time"], item[0]["id"]), reverse=True)
    return Disagreements(
        status=status, releases=reached, total=total_open + total_reviewed, open=total_open,
        reviewed=total_reviewed, skipped=skipped,
        shapes=[ShapeReviewCounts(shape=name, open=opened[name], reviewed=reviewed[name])
                for name in sorted(opened.keys() | reviewed.keys())],
        items=[_disagreement(*entry) for entry in items[:limit]],
    )


def record_review(profile: Profile, engine: Engine, who: str, observation: str, decision: ReviewDecision, *,
                  log: ShadowLog | None = None) -> Disagreement:
    """Append a decision on a visible queue record; a hidden id is indistinguishable from an absent one."""
    if not ID.fullmatch(observation):
        raise LookupError()
    log = log if log is not None else shadow_log(profile.run_dir(), profile.client)
    try:
        record = log.find(observation)
    except ValueError:
        raise StoreError("The shadow log could not read observations.") from None
    if not observation_ok(record):
        raise LookupError()
    scope = _ReviewAccess.of(profile, engine, who).scope(record["release"])
    if scope is None or not scope.evidence_safe(record) or not scope.visible(record):
        raise LookupError()
    time = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    release = record["release"]
    reproduction = decision.reproduction.strip() if decision.reproduction is not None else None
    count = sum(previous["observation"] == observation for previous in log.reviews(release))
    appended = ShadowReview(observation, release, time, decision.outcome, who, reproduction, decision.item)
    log.review(appended, observation=record)
    return _disagreement(record, asdict(appended), count + 1)


def _stored_baseline(profile: Profile, follow_stored: bool) -> tuple[ObjectStore, Path | None, bytes | None] | None:
    """Read the committed pointer and its exact object for this request, keeping the serving profile fixed."""
    if not follow_stored or not (settings().STORE_URL or "").strip():
        return None
    store = the_store()
    registry = store.get(REGISTRY)
    if registry is None:
        raise StoreError("The stored profiles registry is missing.")
    try:
        _, profiles = read_profile_registry(profile.registry, contents=registry)
        current = profiles[profile.id]
        if current.client != profile.client:
            raise ValueError("The stored profile names a different client.")
        path = current.baseline
        if path is None:
            return store, None, None
        relative = path.relative_to(profile.clients / profile.client).as_posix()
        key = check(f"clients/{profile.client}/{relative}")
    except (KeyError, ValueError, TypeError, RecursionError):
        raise StoreError("The stored profile has an invalid baseline configuration.") from None
    return store, path, store.get(key)


def _baseline_data(contents: bytes | None) -> dict | None:
    try:
        data = json.loads(contents) if contents is not None else None
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def golden(profile: Profile, engine: Engine, default_arm: str, *, follow_stored: bool = False) -> list[dict]:
    """The profile's golden sets, the page's sample questions, beside its A/B baseline where it has one
    (kge/eval/sets.py golden); each set's golden20 names the questions of the showcase the client's pack declares
    (tests.showcase, kge.services.ask showcase) where it is that set at the version tests.sets names, in the pack's order,
    and is empty for every other set and where the pack declares none."""
    from kge.eval.sets import golden as golden_sets
    stored = _stored_baseline(profile, follow_stored)
    path = profile.baseline
    contents = stored[2] if stored else path.read_bytes() if path and path.is_file() else None
    baseline = _baseline_data(contents)
    shown = golden_sets(profile.estate(), baseline, default_arm, profile.id, units=engine.UNIT_ORDER,
                        showcased=showcase(profile))
    return [{**{k: v for k, v in s.items() if k != "showcase"}, "golden20": s["showcase"]} for s in shown]


def suggestions_meta(
    profile: Profile,
    engine: Engine,
    readable_units: list[str] | set[str] | None = None,
) -> dict:
    """Unit tags for golden questions and certified glossary terms, plus per-person history retention days."""
    from kge.eval.sets import FURTHER, is_heldout, read

    readable = set(readable_units) if readable_units is not None else None
    known_units = set(getattr(engine, "UNIT_ORDER", None) or [])
    term_impl_units: dict[str, list[str]] = {}
    try:
        impl_rows = engine.g.q(
            "MATCH (c:Col)-[:MAPS_TO {certified:true}]->(t:Term) RETURN t.name AS name, c.unit AS unit"
        )
    except Exception:
        impl_rows = []
    for row in impl_rows:
        t_name = str(row.get("name") or "").strip()
        u_name = row.get("unit")
        if t_name and u_name in known_units:
            bucket = term_impl_units.setdefault(t_name, [])
            if u_name not in bucket:
                bucket.append(u_name)

    question_units: dict[str, list[str]] = {}
    unreadable_questions: set[str] = set()
    estate_dir = profile.estate()
    if estate_dir.is_dir():
        paths = [estate_dir / "golden.json"] if (estate_dir / "golden.json").is_file() else []
        paths += [p for p in sorted(estate_dir.glob("*_v*.json")) if FURTHER.match(p.stem) and not is_heldout(p.stem)]
        for p in paths:
            try:
                data = read(p)
            except Exception:
                continue
            stem_m = FURTHER.match(p.stem)
            set_name = stem_m.group(1) if stem_m else p.stem
            for item in data.get("items") or []:
                q = item.get("question")
                if not isinstance(q, str) or not q.strip():
                    continue
                units: list[str] = []
                exp = item.get("expect") if isinstance(item.get("expect"), dict) else {}
                if isinstance(exp.get("unit"), str) and exp["unit"] in known_units:
                    units.append(exp["unit"])
                if isinstance(exp.get("units"), list):
                    units.extend(u for u in exp["units"] if isinstance(u, str) and u in known_units)
                req = parse(q, engine.term_names, engine)
                for u in req.units:
                    if u in known_units and u not in units:
                        units.append(u)
                terms_for_q = req.terms_found or ([req.term] if req.term else [])
                if not units:
                    for t in terms_for_q:
                        for c in engine.semantics.contexts_of(t):
                            if getattr(c, "unit", None) in known_units and c.unit not in units:
                                units.append(c.unit)
                        for u_name in term_impl_units.get(t, []):
                            if u_name not in units:
                                units.append(u_name)
                elif item.get("kind") == "cross":
                    for t in terms_for_q:
                        t_u: list[str] = []
                        for c in engine.semantics.contexts_of(t):
                            if getattr(c, "unit", None) in known_units and c.unit not in t_u:
                                t_u.append(c.unit)
                        for u_name in term_impl_units.get(t, []):
                            if u_name not in t_u:
                                t_u.append(u_name)
                        if len(t_u) == 1 and t_u[0] not in units:
                            units.append(t_u[0])
                set_unit = set_name.removeprefix("golden_")
                if not units and set_unit in known_units:
                    units.append(set_unit)
                prev = question_units.get(q) or []
                merged = list(dict.fromkeys([*prev, *units]))
                numeric = any(key in exp for key in ("figure", "figures", "rows", "parts")) or any(
                    isinstance(value, (int, float)) and not isinstance(value, bool) for value in exp.values()
                ) or re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", str(exp.get("answer", "")).strip())
                definition = item.get("kind") in ("definition", "shelf") and not numeric and exp.get("behaviour") != "figure"
                accessible = bool(set(merged) & readable) if readable is not None and definition else (
                    readable is None or set(merged).issubset(readable)
                )
                if readable is not None and merged and not accessible:
                    unreadable_questions.add(q)
                    question_units.pop(q, None)
                    continue
                if q in unreadable_questions:
                    continue
                question_units[q] = merged

    glossary: list[dict] = []
    try:
        rows = engine.g.q("MATCH (t:Term) RETURN t.name AS name ORDER BY t.name")
    except Exception:
        rows = []
    members = engine.g.member_terms().names if hasattr(engine.g, "member_terms") else frozenset()
    for row in rows:
        name = str(row.get("name") or "").strip()
        if not name or name in members:
            continue
        t_units: list[str] = []
        for c in engine.semantics.contexts_of(name):
            if getattr(c, "unit", None) in known_units and c.unit not in t_units:
                t_units.append(c.unit)
        for u_name in term_impl_units.get(name, []):
            if u_name not in t_units:
                t_units.append(u_name)
        if readable is not None and t_units and not set(t_units) & readable:
            continue
        glossary.append({"term": name, "units": t_units})

    return {
        "question_units": question_units,
        "unreadable_questions": unreadable_questions,
        "glossary": glossary,
        "retention_days": past_questions_retention_days(),
    }


def ab_runs(profile: Profile) -> list[Path]:
    """The A/B harness's runs that have a report, newest first (a run id starts with its UTC time): the profile's."""
    root = profile.run_dir() / "runs"
    if not root.is_dir():
        return []
    return sorted((d for d in root.iterdir() if RUN_ID.match(d.name) and (d / "manifest.json").is_file() and (d / "report.html").is_file()),
                  key=lambda d: d.name, reverse=True)


def _baseline_run_id(profile: Profile, contents: bytes | None) -> str | None:
    baseline = _baseline_data(contents)
    if baseline is None or baseline.get("profile") != profile.id:
        return None
    run_id = baseline.get("run_id")
    return run_id if isinstance(run_id, str) and RUN_ID.fullmatch(run_id) else None


def _restore_baseline_run(profile: Profile, store: ObjectStore, run_id: str) -> None:
    """Fill in the published run's two report files when this instance has not seen it yet."""
    app = profile.registry.parent.parent
    folder = profile.run_dir() / "runs" / run_id
    report_path = folder / "report.html"
    manifest_path = folder / "manifest.json"
    if report_path.is_file() and manifest_path.is_file():
        return
    if not folder.is_relative_to(app / "build") or folder.resolve() != app.resolve() / folder.relative_to(app):
        raise StoreError("The published run has an invalid destination.")
    data = store.get(work_key(profile))
    if data is None:
        return
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            members = [archive.getmember(path.relative_to(app).as_posix()) for path in (report_path, manifest_path)]
            if any(not member.isfile() for member in members):
                return
            report_data, manifest_data = [archive.extractfile(member).read() for member in members]
        manifest = _baseline_data(manifest_data)
        if manifest is None or manifest.get("run_id") != run_id or manifest.get("profile") not in (None, profile.id):
            return
        in_place(report_path, lambda tmp: tmp.write_bytes(report_data))
        in_place(manifest_path, lambda tmp: tmp.write_bytes(manifest_data))
    except KeyError:
        return
    except (tarfile.TarError, OSError, EOFError):
        raise StoreError("The published run report cannot be read.") from None


def ab(profile: Profile, *, follow_stored: bool = False) -> dict:
    """The A/B harness's runs, newest first: what ran each arm, and where its report is; and the profile's A/B baseline,
    by its file's name, or None for a profile with none."""
    stored = _stored_baseline(profile, follow_stored)
    name = None
    if stored is not None:
        store, path, contents = stored
        if path is not None and contents is not None:
            name = path.name
            run_id = _baseline_run_id(profile, contents)
            if run_id is not None:
                _restore_baseline_run(profile, store, run_id)
    elif profile.baseline is not None and profile.baseline.is_file():
        name = profile.baseline.name
    out = []
    for d in ab_runs(profile):
        m = json.loads((d / "manifest.json").read_text())
        out.append({"run_id": d.name, "started_at": m.get("started_at"), "finished_at": m.get("finished_at"), "principal": m.get("principal"),
                    "repeats": m.get("repeats"), "sets": m.get("sets"), "arms": [{"arm": a["arm"], "mode": a["mode"]} for a in m.get("arms") or []],
                    "report": f"/ab/{d.name}/report.html"})
    return {"runs": out, "baseline": name}


def report(profile: Profile, run_id: str) -> Path | None:
    """One run's report, as kge/eval/report.py wrote it from the run's records; None for a run id that names none."""
    runs = profile.run_dir() / "runs"
    if not RUN_ID.match(run_id) or not (runs / run_id / "report.html").is_file():
        return None
    return runs / run_id / "report.html"


def evaluate(
    profile: Profile,
    engine: Engine,
    who: str,
    *,
    arm: str | None = None,
    runtimes: list[str] | None = None,
    check_deadline: bool = True,
) -> dict:
    """The golden set answered on each requested arm as who, each answer judged against its truth on the runtime it
    ran on (kge/eval/run_golden.py judge), with the runtime list it was asked on its truth's; with divergence report
    across runtimes where more than the reference one is named. A kind counts the items scored; an item set apart,
    a draft or an expectation not available on its runtime, is listed apart and counts in neither passed nor of.
    The approved items of the estate's further golden sets (the golden 20 among them) are reported beside it, under
    approved, on the default arm alone (graph where it runs), so the golden set's own counts do not move and the
    request stays within its time; a set naming a unit who may not read is left out, as the page leaves it out."""
    from kge.eval import sets
    from kge.eval.run_golden import (
        APART,
        approved_items,
        asking_runtimes,
        choose_arms,
        compare_runtimes,
        judge,
        parse_runtimes,
        uncertified_ids,
    )

    items = [dict(it, expect=dict(it.get("expect") or {})) for it in sets.items(profile.estate() / "golden.json")]
    eff_runtimes = parse_runtimes(runtimes, "runtimes") if runtimes is not None else None
    arms = choose_arms(arm or "all", PRESETS, AGENT_ARMS)
    readable_units = engine.g.readable_units(who)
    approved = approved_items(profile.estate(), [u for u in engine.UNIT_ORDER or [] if u in readable_units])
    agent = Agent(engine) if any(a in AGENT_ARMS for a in arms) else None

    def ask(item: dict, chosen_arm: str, item_runtimes: list[str] | None) -> dict:
        if chosen_arm in AGENT_ARMS:
            return agent.ask(item["question"], who, arm=chosen_arm, runtimes=item_runtimes)
        return engine.answer(item["question"], principal=who, arm_name=chosen_arm, runtimes=item_runtimes)

    default_unit = engine.UNIT_ORDER[0] if engine.UNIT_ORDER else None
    unc = uncertified_ids(profile.estate())
    truth_cache: dict[str, dict] = {}
    refused: list[dict] = []

    def judged(it: dict, chosen_arm: str) -> dict:
        if check_deadline:
            request_remaining()
        item_rt = asking_runtimes(it, eff_runtimes)
        ans = ask(it, chosen_arm, item_rt)
        verdict = judge(it, ans, unc, w=engine.w, runtimes=item_rt, default_unit=default_unit,
                        readable_units=readable_units, cache=truth_cache, refused=refused)
        row = {"id": it["id"], "kind": it["kind"], "question": it["question"], "ok": verdict["ok"],
               "status": verdict["status"], "why": verdict["why"]}
        if ans.get("runtime"):
            row["runtime"] = ans["runtime"]
        return {"row": row, "verdict": verdict}

    def arm_report(chosen: list[dict], chosen_arm: str) -> dict:
        rows, apart = [], []
        for it in chosen:
            got = judged(it, chosen_arm)
            rows.append(got["row"])
            if got["verdict"]["status"] in APART:
                apart.append({"id": it["id"], "kind": it["kind"], "status": got["verdict"]["status"],
                              "why": got["verdict"]["why"], "runtime": got["verdict"]["runtime"]})
        scored = [r for r in rows if r["status"] not in APART]
        base_kinds = ("within", "cross", "shelf", "abstain")
        extra_kinds = tuple(dict.fromkeys(r["kind"] for r in scored if r["kind"] not in base_kinds))
        return {
            "rows": rows,
            "by_kind": {
                k: {
                    "passed": sum(1 for r in scored if r["kind"] == k and r["ok"]),
                    "of": sum(1 for r in scored if r["kind"] == k),
                }
                for k in (*base_kinds, *extra_kinds)
            },
            "apart": apart,
        }

    out: dict = {a: arm_report(items, a) for a in arms}
    if eff_runtimes and (len(eff_runtimes) > 1 or eff_runtimes[0] != REFERENCE):
        cmp_arm = "graph" if "graph" in arms else arms[0]
        cmp = compare_runtimes(
            items,
            lambda it, rts: (
                request_remaining() if check_deadline else None,
                ask(it, cmp_arm, rts),
            )[1],
            eff_runtimes,
            uncertified=unc,
            w=engine.w,
            default_unit=default_unit,
            readable_units=readable_units,
            cache=truth_cache,
            refused=refused,
        )
        out["runtimes"] = cmp["runtimes"]
        out["by_runtime"] = cmp["by_runtime"]
        out["divergences"] = cmp["divergences"]
    if approved:
        chosen = [it for a in approved for it in a["items"]]
        out["approved"] = {"sets": [{"name": a["name"], "version": a["version"], "items": len(a["items"])} for a in approved],
                           **{a: arm_report(chosen, a) for a in [default_arm(arms)]}}
    out["refused"] = refused
    run_dir = profile.run_dir()
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "eval.json").write_text(json.dumps(out, indent=2))
    return out


def default_arm(arms: list[str]) -> str:
    """The arm the approved items are asked on: graph, the page's default, where the run takes it, else its first."""
    return "graph" if "graph" in arms else arms[0]


def start_eval(
    served_app,
    who: str,
    *,
    arm: str | None = None,
    runtimes: list[str] | None = None,
) -> dict:
    """Validate evaluation parameters and start the evaluation job."""
    from kge.eval.run_golden import choose_arms, parse_runtimes

    try:
        choose_arms(arm or "all", PRESETS, AGENT_ARMS)
    except SystemExit as exc:
        raise ValueError(str(exc)) from None
    eff_runtimes = parse_runtimes(runtimes, "runtimes") if runtimes is not None else None
    return onboard.start_eval(
        served_app,
        who,
        lambda: evaluate(
            served_app.PROFILE,
            served_app.engine(),
            who,
            arm=arm,
            runtimes=eff_runtimes,
            check_deadline=False,
        ),
        arm=arm,
        runtimes=eff_runtimes,
    )


def eval_results(served_app) -> dict | None:
    """Read the running evaluation job state or the latest stored evaluation run results, or None."""
    job = onboard.load_job(served_app)
    if job and job.get("step") == "eval" and job.get("state") == "running":
        return {"state": "running", "id": job["id"], "job": job}
    profile = served_app.PROFILE
    if (settings().STORE_URL or "").strip():
        try:
            raw = the_store().get(f"clients/{profile.client}/onboard/eval.json")
        except StoreError as exc:
            raise JobRefused(503, "the onboarding store could not read the evaluation results") from exc
        if raw:
            return json.loads(raw)
    path = profile.run_dir() / "eval.json"
    if path.is_file():
        return json.loads(path.read_text())
    return None
