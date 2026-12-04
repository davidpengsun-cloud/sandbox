"""The graph the engine reads (Graph): the graph store's queries, the client's domain read from the graph once, retrieval
through the retrieval seam, the access mirror (Rights) and the catalogue (Catalogue) read once per release, and the runtime
overlay's steward decisions. WRITES names the keywords that send a query to the graph's one write connection; ACCESS and
CATALOGUE, the types a write must name to drop the Rights or the Catalogue read."""
from __future__ import annotations

import csv
import copy
import datetime
import json
import re
import threading
import uuid
import logging
from contextlib import contextmanager
from dataclasses import dataclass, field

from kge.adapters.retrieval import open_retrieval, pinned
from kge.adapters.warehouse import open_warehouses
from kge.ports import REFERENCE
from kge.ports import Retrieval, WarehouseSet
from kge.compiler.catalogue import format_bytes
from kge.compiler.checks import CONVERSION
from kge.semantics.readingrules import FAMILY_KIND, declared_families
from kge.adapters.model import make_embedder
from kge.pipeline.overlay import REQUESTED, Journal, OverlayError, record, text_sha256
from kge.pipeline.privacy import assess_privacy, redact
from kge.pipeline.profile import Profile, ProfileError
from kge.adapters.graphstore import batch, connect, open_db, missing_type, remember_read
from kge.adapters.graphstore.members import members
from kge.pipeline.state import rederive
from kge.pipeline import access_table, warehouse_versions
from kge.pipeline.trace import graph_read
from kge.semantics.phrasetable import PhraseTable
from kge.services.ask.engine.question import CANDIDATE


DECISIONS = ("accept", "reject")
CURATE_FAMILIES = ("filter_value", "document_tier", "business_term")
OFF_PASSAGE = ("draft", "name")
"""The generators of proposals on no passage: an onboarding draft's items (kge/graph/load.py drafted) and similar-name
inference's column-to-term links (kge/pipeline/suggestions.py inferred)."""
PIPELINE_ROLE = "pipeline_tagger"
"""Who proposes what the pipeline proposes: its own service role, not a person (cerebro.md §2.2, §6.3)."""
UPSTREAM = re.compile(r"(\w+) upstream\b")
WRITES = re.compile(r"\b(?:CREATE|MERGE|SET|DELETE|REMOVE|DROP|ALTER|COPY|CHECKPOINT|INSTALL|LOAD|ATTACH|DETACH"
                    r"|BEGIN|COMMIT|ROLLBACK)\b", re.I)
ACCESS = re.compile(r"\b(?:Principal|CAN_READ|CAN_WRITE|MAY_PERFORM|Process)\b")
CATALOGUE = re.compile(r"\b(?:Tbl|Col|HAS_COLUMN|JOINS_TABLE|JoinRule|JOIN_FROM|JOIN_TO|Release)\b")
TERMS = re.compile(r"\b(?:Term|DEFINES|MAPS_TO|Measure|MEASURE_OF|COMPUTED_FROM|IS_A|BROADER|CODED_AS)\b")
SHAPES = re.compile(r"\b(?:Shape|Recipe|USES|ClarificationRule)\b")
NON_TERM_MUTABLE = re.compile(
    r"\b(?:Chunk|Tag|HAS_CHUNK|MENTIONS|TAGGED|SUPERSEDES|PROPOSES|Principal|CAN_READ|CAN_WRITE|MAY_PERFORM|Process)\b"
)
TIERS = ("gold", "silver", "bronze")
OPEN_TRIES = 3
CITE_AS = {"gold": "authority", "silver": "attributed"}
GLOSSARY = "the pack's glossary"
VOCABULARY = {
    "terms": "MATCH (t:Term) RETURN t.id AS id, t.name AS name ORDER BY name",
    "acronyms": "MATCH (t:Term)-[:ABBREVIATED_AS]->(a:Acronym) RETURN t.id AS term, t.name AS name, a.id AS acronym "
                "ORDER BY acronym, name",
    "calendars": "MATCH (m:Measure)-[:IN_CALENDAR]->(c:Calendar) RETURN m.id AS measure, c.id AS calendar ORDER BY measure",
    "golden": "MATCH (c:Context)-[r:CERTIFIED_BY]->(g:Golden) RETURN c.id AS context, g.id AS id, g.item AS item, "
              "label(r) AS kind ORDER BY context, id",
    "phrases": "MATCH (p:Phrase) RETURN p.phrase AS phrase, p.operation AS operation, p.filler AS filler, "
               "p.baseline AS baseline ORDER BY phrase",
}
TEMPLATES = {
    "shapes": "MATCH (s:Shape)-[:USES]->(r:Recipe) RETURN s.id AS id, s.stage AS stage, s.slots AS slots, "
              "s.requires AS requires, s.forbids AS forbids, s.constraints AS constraints, s.replaces AS replaces, "
              "s.coupled_group AS coupled_group, r.id AS recipe, r.blocks AS blocks ORDER BY id",
    "clarifications": "MATCH (c:ClarificationRule) RETURN c.id AS id, c.condition AS condition, c.message AS message, "
                      "c.text AS text ORDER BY id",
}


CALENDAR_SNAPSHOT = (
    "MATCH (c:Calendar) OPTIONAL MATCH (t:Term) OPTIONAL MATCH (t)-[:ABBREVIATED_AS]->(a:Acronym) "
    "OPTIONAL MATCH (m:Measure)-[:MEASURE_OF]->(t) OPTIONAL MATCH (m)-[:IN_CALENDAR]->(mc:Calendar) "
    "OPTIONAL MATCH (t)-[:RESOLVES_TO]->(ctx:Context) OPTIONAL MATCH (ctx)-[r:CERTIFIED_BY]->(g:Golden) "
    "RETURN c.id AS id, c.year_start_month AS start, c.quarter_label AS label, c.spine AS spine, "
    "c.current_period AS current_period, t.id AS term_id, t.name AS term, "
    "a.id AS acronym, m.id AS measure, mc.id AS calendar, ctx.id AS context, g.id AS golden, "
    "g.item AS item, label(r) AS kind ORDER BY id"
)


def calendar_declaration(row):
    """A calendar's checked declaration, omitting optional fields absent from older packs."""
    declaration = {"year_start_month": int(row["start"]), "quarter_label": row["label"]}
    if row.get("spine"):
        declaration["spine"] = json.loads(row["spine"])
    if row.get("current_period"):
        declaration["current_period"] = row["current_period"]
    return declaration


def ordered_rows(rows, *fields):
    """Keep a snapshot's primary order, breaking ties by every projected value, with nulls first."""
    return sorted(rows, key=lambda row: (*((row.get(field) is not None, row.get(field)) for field in fields),
                                        json.dumps(row, sort_keys=True, default=str)))


@dataclass(frozen=True)
class Rights:
    """The access mirror of one release, as the graph holds it, by principal id: each principal's role (in id order), the
    units it reads (CAN_READ), the processes it may perform (MAY_PERFORM), and those who write terms (CAN_WRITE); release
    is the identity of the release it was read from (Graph.identity)."""
    release: dict
    roles: dict
    reads: dict
    processes: dict
    writers: frozenset


def golden_set(ident: str) -> tuple[str, str]:
    """A Golden id's set and version: <set>_<version>:<item>, as the compiler names it."""
    head = str(ident or "").rsplit(":", 1)[0]
    named, _, version = head.rpartition("_")
    return (named, version) if named and version.startswith("v") else (head, "")


@dataclass(frozen=True)
class Vocabulary:
    """The context graph's vocabulary of one release, as the graph holds it, for an answer's graph path
    (kge/services/ask/engine/contextpath.py): each term's id by its name, each acronym's term ids (ABBREVIATED_AS), each
    measure's calendar (IN_CALENDAR) and each context's golden items (Context-[:CERTIFIED_BY]->Golden: id, set, version,
    item and the stored edge type, kind); phrases is the question lexer's phrase table (Phrase rows: the preload's
    baseline v1 and any later phrase), or None where the graph holds no Phrase rows, which reads the constant baseline;
    release is the identity of the release it was read from (Graph.identity)."""
    release: dict
    term_ids: dict
    acronyms: dict
    calendars: dict
    golden: dict
    phrases: PhraseTable | None = None


@dataclass(frozen=True)
class Templates:
    """The question shapes of one release, as the graph holds them (meta-model 1.6.0): each shape, by id, as its pack
    entry reads ({id, stage, slots, requires, forbids, constraints, replaces, coupled_group, recipe}) with its recipe's
    blocks ({id, blocks}, through USES); and each clarification rule, by id, as {id, when, message, text}. Both in id
    order. A graph loaded before meta-model 1.6.0, or one whose pack and preload declare none, holds none. release is the
    identity of the release it was read from (Graph.identity)."""
    release: dict
    shapes: dict
    clarifications: dict


@dataclass(frozen=True)
class Catalogue:
    """The catalogue of one release, as the graph holds it: each unit's tables (by name), the declared joins from each
    unit's tables ({ft, fc, tt, tc}), each table's columns (by <unit>.<table>), and the landed release the graph was
    loaded from (Graph.release); figures holds each table's record count and storage from the warehouse version
    this release reads. release is the identity of the release it was read from (Graph.identity). rules holds the
    pack's join rules ({id, kind, ft, tt, through}, tables as <unit>.<table>), declared key or not. descriptions holds
    each column's catalogue description by its id (<unit>.<table>.<column>), where it has one."""
    release: dict
    tables: dict
    joins: dict
    columns: dict
    landed: dict | None
    figures: dict
    documents: tuple = ()
    rules: tuple = ()
    descriptions: dict = field(default_factory=dict)


PRODUCT_LABELS = ("domain", "community", "product_owner", "business_owner", "steward")


@dataclass(frozen=True)
class Products:
    """The released catalogue's products as the graph read draws them (kge/services/graph): each one's id
    (<unit>.<table>), unit and its labels (PRODUCT_LABELS: domain, community and the names of its owners and steward),
    never a figure, an e-mail address or a field. release is the identity it was read for (Graph.identity)."""
    release: dict
    items: tuple = ()


def proposed_by(tag: dict) -> str:
    """Who proposed a queue item, from its tag: the person who drafted it for a draft's item (the tag's model), certification
    for a cross-reference match, and the pipeline's service role for every other machine tag."""
    if tag.get("generator") == "draft":
        return tag.get("model") or ""
    return "certification" if tag.get("generator") == "certification" else PIPELINE_ROLE


class Graph:
    """One graph database, shared by every request: the profile's, graph.ladybug in the folder of its client's graph store
    that the current artifact's model hash names (Profile.graph_path), read once, when the graph is opened: a release
    that swaps current later is served from the next start. On Ladybug (kge/adapters/graphstore/ladybug.py). The API answers requests on
    several threads at once, and a steward's decision writes while others read. Ladybug's way to use one database from
    many threads, kept from Kuzu, which it forks, is to give each its own connection to it. So every read runs on a
    connection of its own, opened and closed in the call, as a warehouse query runs on a cursor of its own: reads run side by side, and none reads another's result. Writes share
    one connection: the store allows one write transaction at a time (Ladybug unless enable_multi_writes, which is
    off) and refuses a second rather than queue it, and a connection runs its queries one at a time. A write commits
    before q returns, so a read after it sees it.

    A steward's decision is the runtime overlay: once its graph writes have committed, it is appended to the journal in
    the client's graph store (kge/pipeline/overlay.py), which every later load and pipeline replay, so it outlives this
    graph."""

    _plan_only = False

    def __init__(self, profile: Profile, *, plan_only: bool = False):
        """The profile's graph, its current read once: the graph opened is the one this process serves until it
        restarts. Its generation and its chunks table (chunks) are pinned together as it opens: a server's from one read
        of its hash's release record (Profile.released), which a release writes whole, so the two are always one
        release's and its identity (Profile.identity_of) names them; a graph no record names has its identity read
        before and after it opens, and is opened again where a load moved it meanwhile (open_unreleased). A path that does not exist is refused here, since opening a graph that is not there makes an empty
        one that fails later, unclearly. writes counts the queries that may write, so the run trace reads the
        fingerprint once per write."""
        profile = profile.pin()
        try:
            path = profile.graph_path()
        except ProfileError as exc:
            raise FileNotFoundError(str(exc)) from None
        if not path.exists():
            raise FileNotFoundError(f"{path} does not exist: build it with make graph and make pipeline")
        self.profile = profile
        self._plan_only = plan_only
        self._roles_only = False
        self.people = access_table.Access.for_profile(profile)
        self._role_templates = None
        record = profile.released()
        if record is not None:
            self.db = open_db(path, profile.run_dir() / "api.pid", record.get("graph"))
            self.chunks = pinned(profile, record)
            self.identity = profile.identity_of(record)
        else:
            self.open_unreleased(path)
        self.conn = connect(self.db)
        self.embedder = make_embedder()
        self.writes = 0
        self._domain: dict | None = None
        self._rights: Rights | None = None
        self._catalogue: Catalogue | None = None
        self._vocabulary: Vocabulary | None = None
        self._member_terms = None
        self._shadow_templates: Templates | None = None
        self._shadow_template_generation = 0
        self._shadow_writes_inflight = 0
        self._shadow_template_needs_read = False
        self._shadow_invalidated = None
        self._scoped_vocabularies = {}
        self._term_reads: dict[tuple[str, str, str], list[dict]] = {}
        self._chunk_counts: dict[tuple[str, str, int, int], list[dict]] = {}
        self._definition_readiness = {}
        self._passage_links: tuple | None = None
        self._snapshot_lock = threading.RLock()
        self._journal: Journal | None = None
        self._model_hash: str | None = None

    def open_unreleased(self, path) -> None:
        """A graph no release record names (a candidate, or a graph that is its own file): its identity read before and
        after it opens, and opened again where a load moved it meanwhile."""
        for _ in range(OPEN_TRIES):
            named = self.profile.identity()
            self.db = open_db(path, self.profile.run_dir() / "api.pid")
            self.chunks = pinned(self.profile)
            self.identity = self.profile.identity()
            if self.identity == named:
                return
            self.db.close()
        raise RuntimeError(f"{path}: it changed on each of {OPEN_TRIES} tries to open it: open it again")

    def close(self) -> None:
        self.conn.close()
        self.db.close()

    def reader(self):
        """A connection of its own for reads. Close it when done (with g.reader() as conn)."""
        return connect(self.db)

    def read_uncached(self, cypher: str, params: dict | None = None) -> list[dict]:
        """Read rows without populating a serving cache; used when preparing independent shadow inputs."""
        if WRITES.search(cypher):
            raise ValueError('an uncached read cannot write to the graph')
        with self.reader() as conn, conn.execute(cypher, params or {}) as result:
            df = result.get_as_df()
        return df.astype(object).where(df.notna(), None).to_dict('records')

    @contextmanager
    def shadow_mutation(self):
        """Invalidate shadow inputs for the full duration of a local graph mutation."""
        with self._snapshot_lock:
            self._shadow_templates = None
            self._shadow_template_generation = getattr(self, '_shadow_template_generation', 0) + 1
            self._shadow_writes_inflight = getattr(self, '_shadow_writes_inflight', 0) + 1
            self._shadow_template_needs_read = True
        try:
            yield
        finally:
            with self._snapshot_lock:
                self._shadow_writes_inflight -= 1
                self._shadow_templates = None
                self._shadow_template_generation += 1
            notify = getattr(self, '_shadow_invalidated', None)
            if notify is not None:
                try:
                    notify()
                except Exception:
                    logging.getLogger(__name__).warning('shadow input retry could not be scheduled')

    def q(self, cypher: str, params: dict | None = None) -> list[dict]:
        """The query's rows, nulls as None rather than pandas' NaN. A query that may write bumps writes once it is done,
        failed or not, so a fingerprint read while it ran keeps the stamp it saw."""
        if not WRITES.search(cypher):
            cache_terms = bool(TERMS.search(cypher) and not NON_TERM_MUTABLE.search(cypher)
                               and hasattr(self, "_snapshot_lock"))
            key = None
            stamp = 0
            if cache_terms:
                term_reads = getattr(self, "_term_reads", None)
                if term_reads is None:
                    term_reads = {}
                    self._term_reads = term_reads
                key = (
                    json.dumps(getattr(self, "identity", None), sort_keys=True, default=str),
                    cypher,
                    json.dumps(params or {}, sort_keys=True, default=str),
                )
                with self._snapshot_lock:
                    stamp = getattr(self, "writes", 0)
                    held = term_reads.get(key)
                if held is not None:
                    return [dict(r) for r in held]
            rows = self.read_uncached(cypher, params)
            if cache_terms and key is not None:
                with self._snapshot_lock:
                    if getattr(self, "writes", 0) == stamp:
                        self._term_reads[key] = [dict(r) for r in rows]
            return rows
        else:
            with self.shadow_mutation():
                try:
                    df = self.conn.execute(cypher, params or {}).get_as_df()
                finally:
                    with self._snapshot_lock:
                        self.writes += 1
                        if hasattr(self, "_scoped_vocabularies"):
                            self._scoped_vocabularies.clear()
                        if ACCESS.search(cypher):
                            self._rights = None
                        if CATALOGUE.search(cypher):
                            self._catalogue = None
                        if TERMS.search(cypher):
                            if hasattr(self, "_term_reads"):
                                self._term_reads.clear()
                            self._vocabulary = None
                            self._member_terms = None
                        if SHAPES.search(cypher):
                            self._templates = None
        df = df.astype(object).where(df.notna(), None)
        return df.to_dict("records")

    def terms(self) -> list[str]:
        excluded = self.member_terms().names
        return [r["t.name"] for r in ordered_rows(self.q("MATCH (t:Term) RETURN t.name"), "t.name")
                if r["t.name"] not in excluded]

    def member_terms(self):
        """The release's coded members, groupings and classes, kept separately from ordinary Ask's terms."""
        return self.kept('_member_terms', lambda: members(self.q, self.identity))

    def calendar_snapshot(self) -> dict:
        """The startup calendar read also carries vocabulary, using the same single graph job, and the question lexer's
        phrase table (read_phrases) beside it."""
        try:
            rows = ordered_rows(self.q(CALENDAR_SNAPSHOT), "term", "term_id")
        except Exception as exc:
            if not missing_type(exc):
                raise
            return {r["id"]: calendar_declaration(r) for r in ordered_rows(self.q(
                "MATCH (c:Calendar) RETURN c.id AS id, c.year_start_month AS start, c.quarter_label AS label, "
                "c.spine AS spine, c.current_period AS current_period ORDER BY c.id"), "id")}
        terms, acronyms, calendars, golden = {}, {}, {}, {}
        for row in rows:
            name, tid = row["term"], row["term_id"] or row["term"]
            if name:
                terms[name] = tid
            if row["acronym"] and tid:
                acronyms.setdefault(row["acronym"], {})[tid] = None
            if row["measure"] and row["calendar"]:
                calendars[row["measure"]] = row["calendar"]
            if row["context"] and row["golden"]:
                named, version = golden_set(row["golden"])
                golden.setdefault(row["context"], {})[row["golden"]] = {
                    "id": row["golden"], "set": named, "version": version, "item": row["item"], "kind": row["kind"]}
        self._vocabulary = Vocabulary(
            self.identity, terms, {k: tuple(sorted(v)) for k, v in sorted(acronyms.items())}, dict(sorted(calendars.items())),
            {k: tuple(v[ident] for ident in sorted(v)) for k, v in sorted(golden.items())}, self.read_phrases())
        calendar_rows = {r["id"]: {k: r.get(k) for k in ("id", "start", "label", "spine", "current_period")} for r in ordered_rows(rows, "id")}
        remember_read(getattr(self, "conn", None),
                      "MATCH (c:Calendar) RETURN c.id AS id, c.year_start_month AS start, c.quarter_label AS label ORDER BY c.id",
                      [{k: r[k] for k in ("id", "start", "label")} for r in calendar_rows.values()])
        return {r["id"]: calendar_declaration(r) for r in calendar_rows.values()}

    def domain(self) -> dict:
        """The client's domain, as its compiled pack loaded it into the graph. Read once, then kept: one process serves one
        client, and nothing the graph is asked or told at run time changes it.

          units       the sources, in the pack's order: pair names, unit words and the agent's contract follow it
          labels      each unit's label; keys, its customer-like key column; key_tables, the table whose primary key
                      that column is
          restricted  (unit, table, column) of each column a restricted-attribute Policy GOVERNS, in the pack's order:
                      refused in every arm
          aliases     each phrase that names a term: the term's name, or __candidate__:<name> for a candidate not in the
                      glossary yet, in the pack's order; unit_words, each phrase that names a unit or a tuple of units
          calendars   each calendar's year_start_month, quarter_label, optional spine and current_period, by id
          periods     each table's period binding, by <unit>.<table>: its column, kind, calendar, and the table and
                      column a month or a quarter rolls up through (None for none)
          modes, named_periods, group_by, entity_words
                      since meta-model 1.1, the phrases a context's query reads: a time mode (as_reported, restated),
                      a named period (latest), a dimension to group by (its column's id) and an entity a question
                      names by id (its id), each in the pack's order
          acronyms    each acronym and the columns it spells, by id
          curated     the curated sources (a certified cross-reference), in the pack's order: no unit's
          vocabulary  since meta-model 1.2, the rest of the parser's vocabulary, {kind, params} in the pack's order
                      (kge/semantics/vocabulary.py): the intents' phrases, the value vocabularies and the predicates; mailboxes,
                      the local parts of the client's functional mailboxes
          term_families
                      since meta-model 1.7, the term families the pack declares, in its order, each its entry's params
                      (id, head_phrases, members, default): kept apart from vocabulary, so nothing
                      that reads the parser's vocabulary sees them
          cites       what the policy that restricts each restricted column cites, by <unit>.<table>.<column>
          restricted_phrases
                      what people call a restricted column besides its name, as its policy gives it, by
                      <unit>.<table>.<column> (e-mail, birthdate): a question that says one asks for the column
          title       the pack's title, on the compiled model the graph was loaded from
          not_joinable
                      each column the pack declares not joinable to a table of another unit (NOT_JOINABLE_TO), in id
                      order: {column, unit, name, table, table_unit, note}
          currencies  the certified measures' currencies; conversions, (from, to, conversion) for each measure converted
                      from another currency (<rate>_from_<currency>, S10), each once; both leave out onboarded units'
                      measures, whose currencies (and those they convert from) are term_currencies, by term name
          onboarded   the units onboarding drafted into the artifact (onboarded_units), in id order
          business    each column's business name, <business table>.<business column>, by <unit>.<table>.<column>: the
                      name the pack's column aliases give a column the warehouse names physically (since pack 1.5.0)

        RuntimeError for a graph the pipeline or a store made that no pack compiled for this meta-model was loaded
        into."""
        if self._domain is None:
            try:
                self._domain = self.read_domain()
            except RuntimeError as exc:
                if "Binder exception" not in str(exc):
                    raise
                raise RuntimeError(f"the graph holds no client domain ({str(exc).splitlines()[0]}): it was not loaded from a "
                                   "pack compiled for this platform's meta-model: make graph compiles the pack and loads it") from None
        return self._domain

    def read_domain(self) -> dict:
        """The client's domain as the graph holds it. An onboarded unit's currencies are held for its own terms only
        (G042): a GBP measure onboarded beside the estate does not make GBP answerable for another unit's term."""
        units = self.q("MATCH (u:Unit) RETURN u.id AS id, u.label AS label, u.key_column AS key ORDER BY u.ordinal, u.id")
        order = [u["id"] for u in units]
        keys = {u["id"]: u["key"] for u in units}
        pk: dict[tuple[str, str], list[str]] = {}
        for r in self.q("MATCH (t:Tbl)-[:HAS_COLUMN]->(c:Col) WHERE c.is_key RETURN t.unit AS unit, t.name AS tbl, c.name AS col "
                        "ORDER BY t.id, c.name"):
            pk.setdefault((r["unit"], r["tbl"]), []).append(r["col"])
        key_tables = {u: t for (u, t), cols in pk.items() if u in keys and cols == [keys[u]]}
        restricted = [(r["unit"], r["tbl"], r["col"]) for r in self.q(
            "MATCH (p:Policy)-[g:GOVERNS]->(c:Col) WHERE p.kind = 'restricted_attribute' "
            "RETURN c.unit AS unit, c.tbl AS tbl, c.name AS col ORDER BY g.ordinal, c.id")]
        named = self.q("MATCH (a:Alias)-[:ALIAS_OF]->(t:Term) RETURN a.phrase AS phrase, a.ordinal AS n, t.name AS name")
        named += [{**r, "name": CANDIDATE + r["name"]} for r in self.q(
            "MATCH (a:Alias) WHERE a.kind = 'candidate' RETURN a.phrase AS phrase, a.ordinal AS n, a.target AS name")]
        words = self.q("MATCH (a:Alias)-[:ALIAS_OF]->(u:Unit) RETURN a.phrase AS phrase, a.ordinal AS n, u.id AS name")
        unit_words = {}
        for r in sorted(words, key=lambda r: (r["n"], r["phrase"], order.index(r["name"]))):
            unit_words.setdefault(r["phrase"], []).append(r["name"])
        unit_words = {phrase: names[0] if len(names) == 1 else tuple(names) for phrase, names in unit_words.items()}
        calendars = self.calendar_snapshot()
        periods = {r["tbl"]: {"column": r["col"], **{k: r[k] for k in ("kind", "calendar", "rollup_table", "rollup_column")}} for r in self.q(
            "MATCH (t:Tbl)-[p:PERIOD_COLUMN]->(c:Col) RETURN t.id AS tbl, c.name AS col, p.kind AS kind, p.calendar AS calendar, "
            "p.rollup_table AS rollup_table, p.rollup_column AS rollup_column ORDER BY t.id")}
        in_order = lambda rows: {r["phrase"]: r["name"] for r in sorted(rows, key=lambda r: (r["n"], r["phrase"], r["name"]))}  # noqa: E731
        semantic = self.q("MATCH (a:Alias) WHERE a.kind IN ['time_mode', 'period', 'group_by', 'entity', 'column_wording'] "
                          "RETURN a.phrase AS phrase, a.kind AS kind, a.target AS name, a.ordinal AS n")
        kinds = {k: in_order([r for r in semantic if r["kind"] == k]) for k in ("time_mode", "period", "group_by", "entity", "column_wording")}
        business = {r["col"]: r["phrase"] for r in ordered_rows(self.q(
            "MATCH (a:Alias)-[:ALIAS_OF]->(c:Col) WHERE a.kind = 'column' RETURN a.phrase AS phrase, c.id AS col ORDER BY col"), "col", "phrase")}
        acronyms: dict[str, list[str]] = {}
        for r in self.q("MATCH (c:Col)-[:SPELLED_WITH]->(a:Acronym) RETURN a.id AS acronym, c.id AS col ORDER BY acronym, col"):
            acronyms.setdefault(r["acronym"], []).append(r["col"])
        curated = [r["id"] for r in self.q("MATCH (c:CuratedSource) RETURN c.id AS id, c.ordinal AS n ORDER BY n, id")]
        vocab = [{"kind": r["kind"], "params": json.loads(r["params"])} for r in ordered_rows(self.q(
            "MATCH (v:Vocabulary) RETURN v.kind AS kind, v.params AS params, v.ordinal AS n ORDER BY kind, n"), "kind", "n")]
        cites, phrases = {}, {}
        for r in ordered_rows(self.q("MATCH (p:Policy)-[:GOVERNS]->(c:Col) WHERE p.kind = 'restricted_attribute' RETURN c.id AS col, "
                        "p.id AS policy, p.params AS params ORDER BY col"), "col", "policy"):
            params = json.loads(r["params"])
            cites[r["col"]] = params.get("cite") or r["policy"]
            if (params.get("phrases") or {}).get(r["col"]):
                phrases[r["col"]] = list(params["phrases"][r["col"]])
        titles = [r["title"] for r in self.q("MATCH (m:GraphModel) RETURN m.title AS title ORDER BY title")]
        not_joinable = [{"column": r["col"], "unit": r["unit"], "name": r["name"], "table": r["tbl"], "table_unit": r["to_unit"],
                         "note": r["note"]} for r in ordered_rows(self.q(
            "MATCH (c:Col)-[n:NOT_JOINABLE_TO]->(t:Tbl) RETURN c.id AS col, c.unit AS unit, c.name AS name, t.id AS tbl, "
            "t.unit AS to_unit, n.note AS note ORDER BY col, tbl"), "col", "tbl")]
        measures = self.q("MATCH (m:Measure) RETURN m.id AS id, m.currency AS currency, m.conversion AS conversion ORDER BY m.id")
        onboarded = self.onboarded_units()
        own = lambda r: r["id"].split(".", 1)[0] in onboarded   # noqa: E731
        term_currencies: dict[str, list[str]] = {}
        if onboarded:
            names = {r["id"]: r["term"] for r in self.q("MATCH (m:Measure)-[:MEASURE_OF]->(t:Term) RETURN m.id AS id, t.name AS term")}
            for r in measures:
                if own(r) and r["id"] in names:
                    held = {r["currency"]} if r["currency"] else set()
                    held |= {m.group(1) for m in [CONVERSION.fullmatch(r["conversion"] or "")] if m}
                    term_currencies[names[r["id"]]] = sorted(set(term_currencies.get(names[r["id"]], [])) | held)
            measures = [r for r in measures if not own(r)]
        converted = sorted({(m.group(1), r["currency"], r["conversion"]) for r in measures
                            if (m := CONVERSION.fullmatch(r["conversion"] or ""))})
        return {"units": order, "labels": {u["id"]: u["label"] for u in units}, "keys": keys, "key_tables": key_tables,
                "restricted": restricted, "aliases": in_order(named), "unit_words": unit_words, "calendars": calendars,
                "periods": periods, "modes": kinds["time_mode"], "named_periods": kinds["period"], "group_by": kinds["group_by"],
                "entity_words": kinds["entity"], "column_wordings": kinds["column_wording"], "acronyms": acronyms, "curated": curated,
                "vocabulary": [v for v in vocab if v["kind"] not in ("mailbox", FAMILY_KIND)],
                "term_families": declared_families(vocab),
                "mailboxes": sorted(v["params"]["mailbox"] for v in vocab if v["kind"] == "mailbox"), "cites": cites,
                "restricted_phrases": phrases,
                "title": titles[0] if len(titles) == 1 else None, "not_joinable": not_joinable,
                "currencies": sorted({r["currency"] for r in measures if r["currency"] and r["currency"] != 'XXX'}), "conversions": converted,
                "term_currencies": term_currencies, "onboarded": sorted(onboarded), "business": business}

    def context_properties(self) -> set[str]:
        """Properties of this release's compiled contexts, including on a graph made before a property existed."""
        folder = self.profile.artifacts / self.profile.client / self.profile.model_hash()
        with (folder / 'data/nodes/Context.csv').open(newline='') as source:
            return set(next(csv.reader(source)))

    def onboarded_units(self) -> set[str]:
        """The units onboarding drafted into the artifact this graph was loaded from: those its drafts.json names
        (kge/compiler/emit.py writes it only when a unit has a draft). An empty set when there is none, so a client with no
        onboarded unit reads its domain exactly as before."""
        try:
            folder = self.profile.artifacts / self.profile.client / self.profile.model_hash()
            items = json.loads((folder / "drafts.json").read_text()).get("items")
        except (OSError, TypeError, ValueError, AttributeError):
            return set()
        return {x["unit"] for x in items if isinstance(x, dict) and isinstance(x.get("unit"), str)} if isinstance(items, list) else set()

    def warehouse_versions(self) -> dict[str, int]:
        """The warehouse version of each onboarded unit the artifact this graph was loaded from names (its drafts.json,
        kge/pipeline/warehouse_versions.py), overlaid with the fixture versions pinned as the graph opened: the release
        record's for a server, estate_live for a candidate. A legacy release uses its established fixture warehouses."""
        h = self.profile.model_hash()
        if h is None:
            return {}
        return {**warehouse_versions.named(self.profile.artifacts / self.profile.client / h),
                **self.identity.get("warehouses", {})}

    def warehouse_inputs(self) -> dict[str, str]:
        """The digest of the inputs each named warehouse version's rows were made from, as the artifact names it."""
        h = self.profile.model_hash()
        if h is None:
            return {}
        return {u: digest for u, digest in warehouse_versions.inputs_named(self.profile.artifacts / self.profile.client / h).items()
                if u not in self.identity.get("warehouses", {})}

    def runtime_subgraph(self) -> dict:
        """The runtime subgraph: declared runtimes, RtTable and RtColumn IMPLEMENTS edges, CERTIFIED_IN measures,
        partitioned column policies, and the pack's default_runtimes."""
        def rows(cypher):
            return ordered_rows(self.q(cypher))

        ref_columns: dict[tuple[str, str], str] = {}
        ref_table_units: dict[str, str] = {}
        if self._catalogue is not None:
            for unit, tbls in sorted(self._catalogue.tables.items()):
                for tbl in sorted(tbls):
                    ref_table_units[tbl.lower()] = unit
        partitioned: dict[str, str] = {}
        runtimes: dict[str, dict] = {}
        rt_tables: dict[tuple[str, str], dict] = {}
        rt_columns: dict[tuple[str, str], dict[str, dict]] = {}
        certified_in: dict[str, str] = {}
        default_runtimes: list[str] = [REFERENCE]
        pack_rt_meta: dict[str, dict] = {}
        has_runtimes = True
        try:
            folder = self.profile.artifacts / self.profile.client / self.profile.model_hash()
            manifest = json.loads((folder / "manifest.json").read_text())
            if isinstance(manifest, dict):
                if isinstance(manifest.get("default_runtimes"), list) and manifest["default_runtimes"]:
                    default_runtimes = [str(x).strip() for x in manifest["default_runtimes"] if str(x).strip()]
                conns = manifest.get("runtime_connections")
                if isinstance(conns, dict):
                    for rid, conn in conns.items():
                        if isinstance(conn, dict):
                            pack_rt_meta[str(rid)] = {
                                "execution_identity": conn.get("execution_identity"),
                                "billing_project": conn.get("billing_project"),
                            }
                counts = manifest.get("counts") if isinstance(manifest.get("counts"), dict) else {}
                nodes_count = counts.get("nodes") if isinstance(counts.get("nodes"), dict) else {}
                edges_count = counts.get("edges") if isinstance(counts.get("edges"), dict) else {}
                if (nodes_count.get("Runtime", 0) <= 1
                        and edges_count.get("CERTIFIED_IN", 0) == 0
                        and not manifest.get("default_runtimes")
                        and not conns):
                    has_runtimes = False
        except (OSError, TypeError, ValueError, AttributeError):
            pass
        if not has_runtimes:
            return {
                "runtimes": runtimes,
                "rt_tables": rt_tables,
                "rt_columns": rt_columns,
                "certified_in": certified_in,
                "partitioned": partitioned,
                "ref_columns": ref_columns,
                "ref_table_units": ref_table_units,
                "default_runtimes": default_runtimes,
                "folder": self.profile.warehouses,
            }
        try:
            for r in rows("MATCH (t:Tbl)-[:HAS_COLUMN]->(c:Col) RETURN t.unit AS unit, t.name AS tbl, c.name AS col, c.data_type AS dtype"):
                ref_table_units[r["tbl"].lower()] = r["unit"]
                ref_columns[(r["tbl"].lower(), r["col"].lower())] = r["dtype"] or ""
            for r in rows("MATCH (p:Policy {kind: 'partitioned'})-[:GOVERNS]->(c:Col) RETURN c.tbl AS tbl, c.name AS col"):
                partitioned[r["tbl"].lower()] = r["col"].lower()
            for r in rows("MATCH (rt:Runtime) RETURN rt.id AS id, rt.label AS label, rt.kind AS kind, rt.dialect AS dialect, "
                            "rt.location AS location"):
                meta = pack_rt_meta.get(r["id"]) or {}
                runtimes[r["id"]] = {
                    "id": r["id"],
                    "label": r["label"] or r["id"],
                    "kind": "reference" if r["id"] == REFERENCE or r["kind"] in ("internal", "reference") else (r["kind"] or "external"),
                    "dialect": None if r["id"] == REFERENCE else r["dialect"] or "duckdb",
                    "location": r["location"] or "",
                    "execution_identity": meta.get("execution_identity"),
                    "billing_project": meta.get("billing_project"),
                    "units": [],
                }
            for r in rows("MATCH (rt:Runtime)-[:HOLDS]->(rtt:RtTable)-[:IMPLEMENTS]->(t:Tbl) "
                            "RETURN rt.id AS rt_id, rtt.id AS id, rtt.name AS tbl, t.unit AS unit, t.name AS ref_tbl"):
                rt_id = r["rt_id"]
                if rt_id in runtimes and r["unit"] and r["unit"] not in runtimes[rt_id]["units"]:
                    runtimes[rt_id]["units"].append(r["unit"])
                if rt_id != REFERENCE:
                    rt_tables[(rt_id, r["ref_tbl"].lower())] = {
                        "id": r["id"],
                        "table": r["tbl"],
                        "location": runtimes.get(rt_id, {}).get("location") or "",
                        "ref_table": r["ref_tbl"].lower(),
                    }
            for r in rows("MATCH (rt:Runtime)-[:HOLDS]->(rtt:RtTable)-[:IMPLEMENTS]->(t:Tbl), "
                            "(rtt)-[:HAS]->(rtc:RtColumn)-[:IMPLEMENTS]->(c:Col) "
                            "RETURN rt.id AS rt_id, t.name AS ref_tbl, c.name AS ref_col, rtc.id AS id, rtc.name AS col, rtc.data_type AS dtype"):
                if r["rt_id"] != REFERENCE:
                    rt_columns.setdefault((r["rt_id"], r["ref_tbl"].lower()), {})[r["ref_col"].lower()] = {
                        "id": r["id"],
                        "column": r["col"],
                        "type": r["dtype"] or "",
                        "ref_column": r["ref_col"].lower(),
                    }
            for r in rows("MATCH (m:Measure)-[:CERTIFIED_IN]->(rt:Runtime) RETURN m.id AS measure, rt.id AS rt_id"):
                certified_in[r["measure"]] = r["rt_id"]
            for r in rows("MATCH (m:Measure)-[:CERTIFIED_IN]->(rt:Runtime), (m)-[:MEASURE_OF]->(t:Term) RETURN t.name AS term, rt.id AS rt_id"):
                certified_in.setdefault(r["term"], r["rt_id"])
        except RuntimeError:
            pass
        return {
            "runtimes": runtimes,
            "rt_tables": rt_tables,
            "rt_columns": rt_columns,
            "certified_in": certified_in,
            "partitioned": partitioned,
            "ref_columns": ref_columns,
            "ref_table_units": ref_table_units,
            "default_runtimes": default_runtimes,
            "folder": self.profile.warehouses,
        }

    def mailboxes(self) -> frozenset[str]:
        """The client's functional mailboxes: an address at one is no person's (kge/pipeline/privacy.py)."""
        return frozenset(self.domain()["mailboxes"])

    def release(self) -> dict | None:
        """The landed release the graph was loaded from (kge/landing/zone.py): {id, client, policy, as_of}; None if it names
        none. From the Catalogue read."""
        landed = self.catalogue().landed
        return dict(landed) if landed is not None else None

    def implementations(self, term: str) -> list[dict]:
        rows = self.q("MATCH (c:Col)-[m:MAPS_TO {certified: true}]->(t:Term {name: $t}) RETURN c.unit AS unit, c.tbl AS tbl, c.name AS col, "
                      "c.data_type AS dtype, c.grain AS grain, c.currency AS currency, c.calendar AS calendar, c.conversion AS conversion, "
                      "m.certified_by AS certified_by, m.certified_on AS certified_on ORDER BY c.unit", {"t": term})
        return ordered_rows(rows, "unit", "tbl", "col")

    def standards(self, term: str) -> list[dict]:
        """A term's mappings to the industry standards the platform preloads (meta-model 1.3.0): each concept with its
        SKOS relation (read with the concept as the object), the steward's note, its standard and that standard's
        version, and its IRI, as plain text. For the map alone: no answer, context package or A/B run reads them. A graph
        compiled before 1.3.0 holds no standard on its concepts, and maps no term to one."""
        if "standard" not in self.properties("OntologyConcept"):
            return []
        return self.q("MATCH (t:Term {name: $t})-[m:MAPPED_TO]->(o:OntologyConcept) RETURN o.id AS concept, o.label AS label, "
                      "o.iri AS iri, m.relation AS relation, m.note AS note, o.standard AS standard, "
                      "o.standard_version AS version, o.sub_graph AS sub_graph ORDER BY o.sub_graph, o.standard, o.id", {"t": term})

    def properties(self, table: str) -> set[str]:
        """The properties a node table of the loaded graph declares."""
        return {r["name"] for r in self.q(f"CALL table_info('{table}') RETURN name")}

    def defining_docs(self, term: str) -> list[dict]:
        return self.q("MATCH (d:Document)-[:DEFINES]->(t:Term {name: $t}) OPTIONAL MATCH (d)-[:SUPERSEDED_BY]->(n:Document) "
                      "RETURN d.id AS id, d.title AS title, d.shelf AS shelf, d.version AS version, d.published_at AS published_at, "
                      "n.id AS superseded_by ORDER BY d.published_at, d.id", {"t": term})

    def uncertified_mentions(self, term: str, limit: int = 4) -> list[dict]:
        return self.q("MATCH (d:Document {shelf: 'uncertified'})-[:HAS_CHUNK]->(c:Chunk)-[:MENTIONS]->(t:Term {name: $t}) "
                      "RETURN d.id AS id, d.title AS title, d.kind AS kind, d.tier AS tier, d.ai_ready AS ai_ready, c.id AS chunk, "
                      "CASE WHEN c.readiness = 'embed-prohibited' THEN '[withheld: this chunk is embed-prohibited]' ELSE left(c.text, 160) END AS excerpt "
                      "ORDER BY d.id, c.id LIMIT $k", {"t": term, "k": limit})

    def certification(self, ids: list[str]) -> dict[str, dict]:
        """What upstream AI certification landed for each document, as the graph holds it."""
        if not ids:
            return {}
        rows = self.q("MATCH (d:Document) WHERE d.id IN $ids RETURN d.id AS doc, d.title AS title, d.shelf AS shelf, d.unit AS unit, d.owner AS owner, "
                      "d.version AS version, d.ai_ready AS ai_ready, d.tier AS tier, d.cert_from AS cert_from, d.cert_to AS cert_to",
                      {"ids": list(ids)})
        return {r["doc"]: r for r in rows}

    def kept(self, name: str, read):
        """The per-release read held as name (_rights, _catalogue, _vocabulary), initialised on first use when absent,
        made by read() at most once for the release identity the graph pinned, under one lock, so requests share one."""
        held = getattr(self, name, None)
        if held is not None and held.release == self.identity:
            return held
        with self._snapshot_lock:
            held = getattr(self, name, None)
            if held is None or held.release != self.identity:
                held = read()
                setattr(self, name, held)
            return held

    def scoped_vocabulary(self, binding, variant, writes, read):
        """Bounded planning reads of one release, principal access binding and purpose.

        Question-specific semantic variants share only identical inputs. A write invalidates all of them;
        a build prepared before a write can still finish its request but cannot refill the cache.
        """
        key = (binding, variant)
        with self._snapshot_lock:
            if writes != self.writes:
                return read()
            cache = getattr(self, "_scoped_vocabularies", None)
            if cache is None:
                cache = self._scoped_vocabularies = {}
            if key not in cache:
                value = read()
                if writes != self.writes:
                    return value
                if len(cache) >= 64:
                    cache.pop(next(iter(cache)))
                cache[key] = value
            return cache[key]

    def catalogue(self) -> Catalogue:
        """The catalogue every governed read's allowlist reads (kge/pipeline/sqlguard.py build_allowlist: a unit's tables,
        their columns and declared joins; the landed release), read once per release and kept as rights() is: a preview
        or a query sends the graph store none of it. Only a load writes these types; a write through q naming one
        (CATALOGUE) drops it all the same. The engine reads it as it opens."""
        return self.kept("_catalogue", self.read_catalogue)

    def read_catalogue(self) -> Catalogue:
        """Read the graph's declarations. Plan-only readers omit warehouse figures."""
        def rows(cypher):
            return ordered_rows(self.q(cypher))

        tables: dict[str, set[str]] = {}
        for r in rows("MATCH (t:Tbl) RETURN t.unit AS unit, t.name AS name"):
            tables.setdefault(r["unit"], set()).add(r["name"])
        joins: dict[str, list[dict]] = {}
        for r in rows("MATCH (a:Tbl)-[j:JOINS_TABLE]->(b:Tbl) RETURN a.unit AS unit, j.from_table AS ft, j.from_column AS fc, "
                        "j.to_table AS tt, j.to_column AS tc"):
            joins.setdefault(r.pop("unit"), []).append(r)
        columns: dict[str, list[str]] = {}
        descriptions: dict[str, str] = {}
        for r in rows("MATCH (t:Tbl)-[:HAS_COLUMN]->(c:Col) RETURN t.id AS tbl, c.name AS col, c.description AS description"):
            columns.setdefault(r["tbl"], []).append(r["col"])
            if r.get("description"):
                descriptions[f"{r['tbl']}.{r['col']}"] = r["description"]
        releases = rows("MATCH (r:Release) RETURN r.id AS id, r.client AS client, r.policy AS policy, r.as_of AS as_of ORDER BY r.id")
        figures = {} if self._plan_only else self.catalogue_figures(tables)
        documents = rows("MATCH (d:Document) RETURN d.id AS id, d.title AS title, d.unit AS unit, d.kind AS kind, "
                           "d.owner AS owner, d.version AS version, d.published_at AS published_at, d.shelf AS shelf ORDER BY d.id")
        try:
            rules = rows("MATCH (j:JoinRule)-[:JOIN_FROM]->(a:Tbl), (j)-[:JOIN_TO]->(b:Tbl) RETURN j.id AS id, j.kind AS kind, "
                         "j.through AS through, a.id AS ft, b.id AS tt")
        except Exception as exc:
            if not missing_type(exc):
                raise
            rules = []
        return Catalogue(release=self.identity, tables={u: frozenset(t) for u, t in tables.items()},
                         joins={u: tuple(j) for u, j in joins.items()}, columns={t: tuple(c) for t, c in columns.items()},
                         landed=releases[0] if len(releases) == 1 else None, figures=figures, documents=tuple(documents),
                         rules=tuple(rules), descriptions=descriptions)

    def column_descriptions(self) -> dict[str, str]:
        """Each column's catalogue description by its id, from the Catalogue read: no graph read per request."""
        return dict(self.catalogue().descriptions)

    def definition_documents(self, purpose: str) -> set[str]:
        """Usable defining documents for a purpose, read once per release and graph-write revision."""
        with self._snapshot_lock:
            stamp = (json.dumps(self.identity, sort_keys=True, default=str), self.writes)
            cache = getattr(self, '_definition_readiness', {})
            held = cache.get(purpose)
            if held is not None and held[0] == stamp:
                return set(held[1])
        rows = self.q("MATCH (d:Document)-[:HAS_CHUNK]->(c:Chunk) "
                      "WHERE c.readiness <> 'embed-prohibited' AND $purpose IN c.purposes RETURN DISTINCT d.id AS doc",
                      {"purpose": purpose})
        documents = frozenset(row['doc'] for row in rows)
        with self._snapshot_lock:
            if stamp == (json.dumps(self.identity, sort_keys=True, default=str), self.writes):
                self._definition_readiness = {**getattr(self, '_definition_readiness', {}), purpose: (stamp, documents)}
        return set(documents)

    def catalogue_products(self) -> Products:
        """The released catalogue's products (catalogue.yaml in the artifact the profile is pinned to), read once per
        release as catalogue() is: a page of the graph read sends no read for them. None when there is no catalogue."""
        return self.kept("_products", self.read_products)

    def read_products(self) -> Products:
        import yaml

        profile = self.profile
        artifact = profile.current() if profile.pinned is None else profile.artifacts / profile.client / profile.pinned
        try:
            held = yaml.safe_load((artifact / "catalogue.yaml").read_text()) if artifact is not None else None
        except FileNotFoundError:
            held = None
        items = tuple({"id": str(product["id"]), "unit": str(product["unit"]),
                       **{label: str(product.get(label) or "").strip() for label in PRODUCT_LABELS}}
                      for product in (held or {}).get("products", []) if product.get("id") and product.get("unit"))
        return Products(release=self.identity, items=items)

    def passage_links(self) -> tuple[tuple, tuple]:
        """The graph read's passage-to-term links, by document, read once per release and graph-write revision, as
        definition_documents is: the mentions ((doc, term, generator), distinct) and the suggestions still waiting for a
        steward ((doc, term)): a suggested_mention tag no decision superseded, on a passage that may be cited, whose
        evidence is the passage it was made on, naming a term the graph holds, on a passage not yet linked to that term,
        as chunk_queue lists them. No passage text, confidence or similarity is kept."""
        with self._snapshot_lock:
            stamp = (json.dumps(self.identity, sort_keys=True, default=str), self.writes)
            held = getattr(self, "_passage_links", None)
            if held is not None and held[0] == stamp:
                return held[1]
        mentions = self.q("MATCH (d:Document)-[:HAS_CHUNK]->(c:Chunk)-[m:MENTIONS]->(t:Term) "
                          "RETURN DISTINCT d.id AS doc, c.id AS chunk, t.name AS term, m.generator AS generator")
        waiting = self.q("MATCH (d:Document)-[:HAS_CHUNK]->(c:Chunk)-[:TAGGED]->(t:Tag) WHERE t.generator <> 'human' "
                         "AND t.family = 'suggested_mention' AND NOT EXISTS { MATCH (:Tag)-[:SUPERSEDES]->(t) } "
                         "RETURN d.id AS doc, c.id AS chunk, t.value AS term, t.evidence AS evidence, c.text AS passage, "
                         "c.readiness AS readiness")
        terms = {r["name"] for r in self.q("MATCH (t:Term) RETURN t.name AS name")} if waiting else set()
        linked = {(r["chunk"], r["term"]) for r in mentions}
        found = (tuple(sorted({(r["doc"], r["term"], r["generator"]) for r in mentions}, key=str)),
                 tuple(sorted({(r["doc"], r["term"]) for r in waiting
                               if r["readiness"] in ("citable", "retrieval-internal") and r["term"] in terms
                               and (r["chunk"], r["term"]) not in linked
                               and r["evidence"] == text_sha256(r["passage"] or "")})))
        with self._snapshot_lock:
            if stamp == (json.dumps(self.identity, sort_keys=True, default=str), self.writes):
                self._passage_links = (stamp, found)
        return found

    def document_metadata(self) -> list[dict]:
        """Document front matter from the per-release catalogue, without per-request graph reads."""
        return [dict(document) for document in self.catalogue().documents]

    def warm_release_periods(self, semantics, warehouses: WarehouseSet, versions=None) -> None:
        """Pin each mapped runtime's release calendar as the engine opens, outside any answering request.

        Both the snapshot and a plan's release check use the same governed calendar statement.
        Only checked, readable release needs can select rows from this snapshot for an offer.
        """
        from kge.semantics.compile import ReleaseNeed, release_calendar_statement
        from kge.services.ask.engine.planner import execute_on_runtime
        needs = tuple(ReleaseNeed(table, policy, table.split('.')[0], None, True)
                      for table, policy in sorted(semantics.releases.items()))
        units = tuple(sorted({need.unit for need in needs}))
        statement = release_calendar_statement(semantics.tables, needs, units)
        self._release_periods = {}
        self._versioned_calendar_tables = {
            need.policy['table'] for need in needs if (versions or {}).get(need.policy['table'].split('.', 1)[0], 0) > 0
        }
        if statement is None:
            return
        statements = [{'unit': units[0], 'units': list(units), 'sql': statement.sql, 'allow': statement.allow}]
        for runtime in warehouses.list_runtimes():
            selected = warehouses.select_runtime(statements, runtimes=[runtime['id']])
            if selected.get('ok'):
                rows = execute_on_runtime(warehouses, statement, selected['runtime_id'], ())[1]
                if rows is not None:
                    self._release_periods[selected['runtime_id']] = tuple(sorted(rows, key=lambda row: tuple(
                        (value is not None, value) for value in row)))

    def release_calendar_current(self, runtime_id: str, warehouses) -> bool:
        """Whether the runtime's release calendar was pinned as the engine opened and still holds: one warm_release_periods
        read, on a runtime holding the release's own data, not an external runtime's live data, which may have moved since."""
        if runtime_id not in getattr(self, '_release_periods', {}):
            return False
        return any(runtime["id"] == runtime_id and runtime["kind"] == "reference" for runtime in warehouses.list_runtimes())

    def release_periods(self, needs, runtime_id: str) -> tuple:
        """Offer the selected runtime's cached rows for checked release policies, or none, without a warehouse read."""
        return tuple((need.tag, period, ready, on) for need in needs
                     for table, period, ready, on in getattr(self, '_release_periods', {}).get(runtime_id, ())
                     if table == need.policy['table'])

    def answer_release_periods(self, needs, runtime_id: str) -> tuple | None:
        """Supply checked snapshot rows only for calendar tables pinned to this release."""
        versioned = getattr(self, '_versioned_calendar_tables', ())
        if (runtime_id != REFERENCE or runtime_id not in getattr(self, '_release_periods', {})
                or any(need.policy['table'] not in versioned for need in needs)):
            return None
        rows = self.release_periods(needs, runtime_id)
        held = {}
        for tag, period, ready, released_on in rows:
            try:
                day = datetime.date.fromisoformat(str(period)[:10])
            except ValueError:
                return None
            if held.setdefault((tag, day), (ready, released_on)) != (ready, released_on):
                return None
        return rows

    def catalogue_figures(self, tables: dict[str, set[str]]) -> dict:
        """Read warehouse metadata once into the per-release catalogue, using the same versions as the engine.

        The temporary set is closed before publishing the snapshot. Requests only read the snapshot's plain values.
        """
        try:
            domain = self.domain()
            warehouses: WarehouseSet = open_warehouses(self.profile, domain["units"], domain["curated"],
                                                        self.warehouse_versions(), self.warehouse_inputs())
            try:
                figures = {}
                for unit, names in sorted(tables.items()):
                    for table in sorted(names):
                        facts = warehouses.table_facts(unit, table)
                        figures[f"{unit}.{table}"] = {"records": facts["records"],
                                                     "storage": format_bytes(facts["storage"]) if facts["storage"] is not None else ""}
                return figures
            finally:
                warehouses.close()
        except Exception:
            logging.getLogger(__name__).warning("Catalogue figures unavailable; serving with blank counts and sizes")
            return {f"{unit}.{table}": {"records": None, "storage": ""} for unit, names in tables.items() for table in names}

    def unit_tables(self, unit: str) -> set[str]:
        """The unit's tables, by name."""
        return set(self.catalogue().tables.get(unit, ()))

    def vocabulary(self) -> Vocabulary:
        """The context graph's vocabulary an answer's graph path names, read once per release and kept as rights() is;
        a write through q naming a term type (TERMS) drops it. A graph loaded before a type existed reads none of it."""
        return self.kept("_vocabulary", self.read_vocabulary)

    def read_vocabulary(self) -> Vocabulary:
        """The vocabulary as the graph holds it now, in one query per kind. No read names a write's keyword (WRITES): a
        Golden's set and version are read from its id (<set>_<version>:<item>), not its properties, since a query naming
        one would go to the write connection and count as a write, and every write makes the run trace read the
        graph's fingerprint again. A term a steward accepted (MERGE on its name)
        has no id: its name is its id. Only a type the graph does not hold reads as none; any other failure (a
        cancelled or timed-out read, a store's refusal) is raised, so kept() keeps nothing and the next call reads
        again."""
        def rows(cypher: str, *fields) -> list[dict]:
            try:
                return ordered_rows(self.q(cypher), *fields)
            except Exception as exc:
                if missing_type(exc):
                    return []
                raise
        acronyms: dict[str, list[str]] = {}
        for r in rows(VOCABULARY["acronyms"], "acronym", "name", "term"):
            acronyms.setdefault(r["acronym"], []).append(r["term"] or r["name"])
        golden: dict[str, list[dict]] = {}
        for r in rows(VOCABULARY["golden"], "context", "id"):
            named, version = golden_set(r["id"])
            golden.setdefault(r["context"], []).append({"id": r["id"], "set": named, "version": version, "item": r["item"],
                                                        "kind": r["kind"]})
        return Vocabulary(
            release=self.identity,
            term_ids={r["name"]: r["id"] or r["name"] for r in rows(VOCABULARY["terms"], "name", "id") if r["name"]},
            acronyms={k: tuple(sorted(v)) for k, v in sorted(acronyms.items())},
            calendars={r["measure"]: r["calendar"] for r in rows(VOCABULARY["calendars"], "measure", "calendar")},
            golden={k: tuple(v) for k, v in golden.items()},
            phrases=self.read_phrases())

    def templates(self) -> Templates:
        """The question shapes and clarification rules the graph rules planner (graphplanner.py) matches, read once per
        release and kept as rights() is: a request sends the graph store no query for them. A write through q naming a
        shape type (SHAPES) drops them."""
        return self.kept("_templates", self.read_templates)

    def prepare_shadow_templates(self) -> None:
        """Pin an independent release-bound copy for CPU-only shadow comparisons."""
        with self._snapshot_lock:
            current = getattr(self, '_shadow_templates', None)
            if (not getattr(self, '_shadow_writes_inflight', 0) and not getattr(self, '_shadow_template_needs_read', False)
                    and current is not None and current.release == self.identity):
                return
            self._shadow_templates = None
            self._shadow_template_generation = getattr(self, '_shadow_template_generation', 0) + 1
            if getattr(self, '_shadow_writes_inflight', 0):
                raise RuntimeError('cannot prepare shadow templates during a graph write')
            serving = getattr(self, '_templates', None)
            reusable = (not getattr(self, '_shadow_template_needs_read', False)
                        and serving is not None and serving.release == self.identity)
            source = serving if reusable else self.read_templates()
            self._shadow_templates = copy.deepcopy(source)
            self._shadow_template_needs_read = False

    def read_templates(self) -> Templates:
        """The shapes with their recipes, and the clarification rules, as the graph holds them now, one query each; a
        graph loaded before a type existed reads none of it. Each JSON property is read back as the pack wrote it."""
        def rows(cypher: str, field: str) -> list[dict]:
            try:
                return ordered_rows(self.q(cypher), field)
            except Exception as exc:
                if missing_type(exc):
                    return []
                raise

        def loaded(value, empty):
            return json.loads(value) if isinstance(value, str) and value else empty
        shapes = {r["id"]: {"id": r["id"], "stage": r["stage"], "slots": loaded(r["slots"], []),
                            "requires": loaded(r["requires"], []), "forbids": loaded(r["forbids"], []),
                            "constraints": loaded(r["constraints"], []), "replaces": r.get("replaces"),
                            "coupled_group": r.get("coupled_group"),
                            "recipe": {"id": r["recipe"], "blocks": loaded(r["blocks"], [])}}
                  for r in rows(TEMPLATES["shapes"], "id")}
        clarifications = {r["id"]: {"id": r["id"], "when": loaded(r["condition"], {}), "message": r["message"],
                                    "text": r["text"]} for r in rows(TEMPLATES["clarifications"], "id")}
        return Templates(self.identity, shapes, clarifications)

    def read_phrases(self) -> PhraseTable | None:
        """The question lexer's phrase table as the graph holds it (Phrase rows), in one query; None where the graph holds
        no Phrase rows (one loaded before meta-model 1.6.0), or none of baseline v1 (a pack's phrases without the
        preload's), which reads the constant baseline, marked so for the ledger mirror. Only a missing type reads as
        none; any other failure is raised, as read_vocabulary's are."""
        try:
            rows = ordered_rows(self.q(VOCABULARY["phrases"]), "phrase")
        except Exception as exc:
            if missing_type(exc):
                return None
            raise
        table = PhraseTable.from_rows(rows, source="graph") if rows else None
        return table if table is not None and table.baseline else None

    def unit_joins(self, unit: str) -> list[dict]:
        """The declared joins from the unit's tables: {ft, fc, tt, tc} each."""
        return [dict(j) for j in self.catalogue().joins.get(unit, ())]

    def rights(self) -> Rights:
        """The access mirror every request's access check reads (who reads which unit, performs which process, writes
        terms), read from the graph store once per release and answered from memory after that: an access check sends
        the graph store no query. It is kept for the release identity the graph pinned as it opened (identity); a new
        release, the same hash at a new generation too, is served by a new graph with its own (kge/app.py switch, or a
        restart). A write through q that names a type of the mirror (ACCESS: a steward's accept gives the term writers
        CAN_WRITE on the new term) drops it, and the next check reads it again. The engine reads it as it opens."""
        return self.kept("_rights", self.read_rights)

    def read_rights(self) -> Rights:
        """The access mirror as the graph holds it now, in one query per kind."""
        def edges(cypher: str) -> dict:
            held: dict[str, set[str]] = {}
            for r in self.q(cypher):
                held.setdefault(r["p"], set()).add(r["x"])
            return {k: frozenset(v) for k, v in held.items()}
        held = Rights(release=self.identity,
                      roles={r["id"]: r["role"] for r in self.q("MATCH (p:Principal) RETURN p.id AS id, p.role AS role ORDER BY id")},
                      reads=edges("MATCH (p:Principal)-[:CAN_READ]->(u:Unit) RETURN p.id AS p, u.id AS x"),
                      processes=edges("MATCH (p:Principal)-[:MAY_PERFORM]->(x:Process) RETURN p.id AS p, x.id AS x"),
                      writers=frozenset(r["p"] for r in self.q("MATCH (p:Principal)-[:CAN_WRITE]->(:Term) RETURN DISTINCT p.id AS p")))

        for key, role in self.role_templates().items():
            if key not in held.roles:
                held.roles[key] = role["label"]
                held.reads[key] = frozenset(role.get("reads", []))
                held.processes[key] = frozenset(role.get("processes", []))
        writers = held.writers | frozenset(key for key, role in self.role_templates().items()
                                          if "terms" in role.get("writes", []))
        return Rights(held.release, held.roles, held.reads, held.processes, writers)

    def role_templates(self) -> dict[str, dict]:
        """The pinned release's roles, read only when an access check needs them."""
        if self._role_templates is None:
            self._role_templates = access_table.artifact_roles(self.profile, self.profile.model_hash())
        return self._role_templates

    def role_ids(self) -> set[str]:
        """The release's role ids, including those absent from an old per-person graph."""
        return set(self.role_templates())

    @contextmanager
    def as_roles(self):
        """An evaluation's role-only scope: no person lookup, even for a legacy username equal to a role id."""
        previous = self._roles_only
        self._roles_only = True
        try:
            yield self
        finally:
            self._roles_only = previous

    def acting_roles(self, who: str) -> set[str]:
        """People take their live union; an unbound role id is itself for command-line callers."""
        if self._roles_only:
            return {who} & self.role_ids()
        granted = self.people.roles_of(who)
        if granted:
            return (granted - {"access_admin"}) & self.role_ids()
        return {who} & self.role_ids()

    def readable_units(self, principal: str) -> set[str]:
        rights = self.rights()
        role_reads = {role: rights.reads.get(role, ()) for role in sorted(self.acting_roles(principal))}
        readable = {unit for units in role_reads.values() for unit in units}
        graph_read("principal_read", (principal, readable, role_reads))
        return readable

    def processes(self, principal: str) -> set[str]:
        rights = self.rights()
        return {process for role in self.acting_roles(principal) for process in rights.processes.get(role, ())}

    def may(self, principal: str, process: str) -> bool:
        """The process granted to a role, or to a person's union of roles."""
        return process in self.processes(principal)

    def can_write_terms(self, principal: str) -> bool:
        return bool(self.acting_roles(principal) & self.rights().writers)

    def principal_ids(self) -> list[str]:
        """Role ids for the gate and live usernames for identity callers."""
        return sorted(self.role_ids() if self._roles_only else self.role_ids() | self.people.people())

    def principal_ids_people(self) -> list[str]:
        """Only live people may sign in; role ids alone are never accounts."""
        return sorted(self.people.people())

    def principals(self) -> list[dict]:
        return [self.principal(who) for who in self.principal_ids_people()]

    def principal(self, who: str) -> dict:
        """Display names come from the table; permissions and role labels from the release."""
        roles = self.acting_roles(who)
        if not roles and (self._roles_only or who not in self.people.people()):
            return {"id": who}
        labels = [{"id": role, "label": self.rights().roles[role]} for role in sorted(roles)]
        name = self.rights().roles.get(who, who) if self._roles_only else self.people.name_of(who)
        return self._principal({"id": who, "name": name, "roles": labels,
                                "role": ", ".join(role["label"] for role in labels)})

    def _principal(self, row: dict) -> dict:
        return {**row, "reads": sorted(self.readable_units(row["id"]), key=self.domain()["units"].index),
                "processes": sorted(self.processes(row["id"])), "writes_terms": self.can_write_terms(row["id"])}

    def join_access(self, principal: str, units: list[str]) -> dict:
        """The join-time access rule, read off the same CAN_READ mirror as everything else.

        A combination across warehouses proceeds only if the principal can read
        every warehouse in it. All or nothing: no partial answer from the units
        it can read, because a partial combination is a different figure.
        """
        readable = self.readable_units(principal)
        involved = sorted(set(units), key=self.domain()["units"].index)
        denied = [u for u in involved if u not in readable]
        graph_read("access", (principal, involved, denied))
        return {"principal": principal, "warehouses_involved": involved, "allowed_warehouses": [u for u in involved if u in readable],
                "denied_warehouses": denied, "allowed": not denied}

    def no_join(self, a: str, b: str) -> dict | None:
        rows = self.q("MATCH (x:Unit {id: $a})-[n:NO_JOIN]-(y:Unit {id: $b}) RETURN n.asserted_by AS asserted_by, n.asserted_on AS asserted_on, n.note AS note", {"a": a, "b": b})
        return rows[0] if rows else None

    def data_dictionaries(self, units: list[str]) -> list[str]:
        """The data dictionaries of these units, by id: the documents a no-join fact between them rests on."""
        return [r["id"] for r in self.q("MATCH (d:Document {kind: 'data_dictionary'}) WHERE d.unit IN $u RETURN d.id AS id ORDER BY d.id",
                                        {"u": sorted(set(units))})]

    def certified_join(self, a: str, b: str) -> dict | None:
        """The certified join fact between two units, either way round: who asserted it, when, its note and the declared
        join it runs through. None for a pair with none (every pair but those a certified cross-reference links)."""
        rows = self.q("MATCH (x:Unit)-[c:CERTIFIED_JOIN]-(y:Unit) WHERE x.id = $a AND y.id = $b RETURN c.asserted_by AS asserted_by, "
                      "c.asserted_on AS asserted_on, c.note AS note, c.declared_join AS declared_join", {"a": a, "b": b})
        return rows[0] if rows else None

    def join_path(self, unit: str, from_table: str, to_table: str) -> list[dict] | None:
        joins = sorted(self.unit_joins(unit), key=lambda j: (j["ft"], j["fc"], j["tt"], j["tc"]))
        paths = [(from_table, [], frozenset({from_table}))]
        while paths:
            table, path, seen = paths.pop(0)
            if table == to_table and path:
                return path
            if len(path) == 5:
                continue
            for join in joins:
                if table not in (join["ft"], join["tt"]):
                    continue
                target = join["tt"] if table == join["ft"] else join["ft"]
                if target not in seen:
                    edge = {"from_table": join["ft"], "from_column": join["fc"],
                            "to_table": join["tt"], "to_column": join["tc"]}
                    paths.append((target, [*path, edge], seen | {target}))
        return None

    def column_owners(self, unit: str, column: str) -> list[str]:
        return sorted(r["c.tbl"] for r in self.q("MATCH (c:Col {unit: $u, name: $n}) RETURN c.tbl", {"u": unit, "n": column}))

    def column_type(self, unit: str, table: str, column: str) -> str:
        rows = self.q("MATCH (c:Col {id: $id}) RETURN c.data_type", {"id": f"{unit}.{table}.{column}"})
        return rows[0]["c.data_type"] if rows else ""

    def table_columns(self, unit: str, table: str) -> list[str]:
        """The table's columns, by name, from the Catalogue read."""
        return list(self.catalogue().columns.get(f"{unit}.{table}", ()))

    def candidate_sources(self, phrase: str) -> list[dict]:
        return self.q("MATCH (d:Document)-[:HAS_CHUNK]->(c:Chunk)-[:TAGGED]->(t:Tag {family: 'candidate_term'}) WHERE lower(t.value) = lower($p) "
                      "RETURN d.id AS id, d.shelf AS shelf, t.id AS tag, t.confidence AS confidence, t.evidence AS evidence", {"p": phrase})

    @property
    def retrieval(self) -> Retrieval:
        """The retrieval backend (kge/adapters/retrieval/), chosen from RETRIEVAL_BACKEND, else WAREHOUSE_BACKEND, each
        time it is asked for, as the search always was."""
        return open_retrieval(self)

    def retrieve(self, query: str, principal: str, purpose: str, k: int = 5, shelf: str | None = None,
                 tiers: tuple[str, ...] | list[str] | None = None) -> dict:
        """Vector search over the chunks this principal may read for this purpose. shelf: one shelf only.
        tiers: only documents upstream certification landed as AI-ready, at one of these tiers (the
        tier rule); None for no tier filter. Every row says the tier and readiness its document landed with.
        The exact search filters first and scores the survivors, a tie going to the chunk id so a run is repeatable;
        the scan scores everything embedded and filters after, as an index does, to show what that loses."""
        if tiers is not None:
            tiers = list(tiers)
            if not tiers or any(t not in TIERS for t in tiers):
                raise ValueError(f"tiers must name one or more of {', '.join(TIERS)}, not {tiers!r}")
        qv = self.embedder.embed(query)
        units = sorted(self.readable_units(principal))
        return self.retrieval.search(qv, units, purpose, k, shelf, tiers)

    def overlay(self) -> Journal:
        """The runtime overlay's journal of the client this graph was loaded for, as its Release names it, in the profile's
        graph store (kge/pipeline/overlay.py). OverlayError if the graph names no client to journal for, or another client than
        the profile's."""
        if self._journal is None:
            rel = self.release()
            if rel is None:
                raise OverlayError(f"the graph {self.profile.graph_path()} names no landed release, so no client whose overlay "
                                   "journal a decision goes in: load it with make graph")
            if rel["client"] != self.profile.client:
                raise OverlayError(f"the graph {self.profile.graph_path()} was loaded for {rel['client']}, and profile "
                                   f"{self.profile.id} is {self.profile.client}'s: no decision goes in another client's journal")
            self._journal = Journal(self.profile.overlay_dir(), rel["client"])
            try:
                rows = self.q("MATCH (m:GraphModel) RETURN m.id AS id")
            except RuntimeError:
                rows = []
            self._model_hash = rows[0]["id"] if len(rows) == 1 else None
        return self._journal

    def tag_props(self, tag_id: str) -> dict:
        """A tag's properties as the journal keeps them, read by WHERE (see steward_decide)."""
        return self.q("MATCH (t:Tag) WHERE t.id = $id RETURN t.id AS id, t.family AS family, t.value AS value, t.generator AS generator, "
                      "t.confidence AS confidence, t.model AS model, t.prompt_version AS prompt_version, t.created_at AS created_at, "
                      "t.evidence AS evidence", {"id": tag_id})[0]

    def journal(self, principal: str, at: str, decision: str, tag_id: str, machine: dict, chunk: str | None = None,
                doc: str | None = None, term: dict | None = None) -> None:
        """Write-through: the decision whose graph writes have just committed, appended to the overlay journal with the tag
        it wrote (tag_id), the machine tag it decided as it was (machine), and the chunk and the sha256 of its text. An
        append that fails is an OverlayError that says the graph holds the decision and the next make graph will not."""
        journal = self.overlay()
        on = None
        if chunk is not None:
            text = self.q("MATCH (c:Chunk) WHERE c.id = $c RETURN c.text AS text", {"c": chunk})[0]["text"] or ""
            on = {"id": chunk, "doc": doc, "text_sha256": text_sha256(text)}
        try:
            journal.append(record(journal.client, self._model_hash, principal, at, decision, self.tag_props(tag_id), machine, on, term))
        except OverlayError as exc:
            raise OverlayError(f"{machine['id']} was decided in the graph, but the decision was not journaled: {exc}. The graph "
                               "holds it until the next make graph, which will not replay it") from exc

    def matches(self) -> list[dict]:
        """The cross-reference matches certification landed for a steward (kge/graph/load.py), not decided yet, each with the
        units the declared join through its curated table links and what upstream made of it (upstream: proposed or
        rejected, as its evidence opens): a match is a Tag of family xref_match, its value the curated table and the
        match's id, on no chunk."""
        rows = self.q("MATCH (t:Tag) WHERE t.family = 'xref_match' AND t.generator <> 'human' AND NOT EXISTS { MATCH (:Tag)-[:SUPERSEDES]->(t) } "
                      "RETURN t.id AS tag, t.family AS family, t.value AS value, t.confidence AS confidence, t.evidence AS evidence, "
                      "t.model AS method ORDER BY t.confidence DESC, t.id")
        ends = {}
        for r in self.q("MATCH (j:JoinRule)-[:JOIN_FROM]->(a:Tbl), (j)-[:JOIN_TO]->(b:Tbl) WHERE j.through IS NOT NULL AND j.through <> '' "
                        "RETURN j.through AS through, a.unit AS a, b.unit AS b ORDER BY through"):
            ends[r["through"]] = sorted({r["a"], r["b"]}, key=self.domain()["units"].index)
        for r in rows:
            r["through"] = r["value"].rsplit(":", 1)[0]
            r["units"] = ends.get(r["through"], [])
            said = UPSTREAM.match(r["evidence"] or "")
            r["upstream"] = said.group(1) if said else None
        return rows

    def steward_queue(self, principal: str | None = None) -> list[dict]:
        """The queue as a steward sees it. Privacy evidence is redacted: the queue
        says what kind of personal data matched and whether it looks personal or
        functional, never the data itself. It lands redacted (kge/pipeline/privacy.py);
        the queue redacts it again, as a second line. With the principal asking:
        the cross-reference matches certification did not certify, too, for one
        who may certify and reads every unit a match links (Graph.matches)."""
        if principal is not None and self.may(principal, "certification"):
            readable = self.readable_units(principal)
            matched = [{**{k: m[k] for k in ("tag", "family", "value", "confidence", "evidence", "upstream")}, "doc": m["through"], "shelf": "curated",
                        "chunk": None, "units": m["units"]} for m in self.matches() if m["units"] and set(m["units"]) <= readable]
        else:
            matched = []
        items = self.chunk_queue(principal) + self.off_passage_queue(principal) + matched
        held = {r["id"]: r for r in self.q("MATCH (t:Tag) WHERE t.id IN $ids RETURN t.id AS id, t.generator AS generator, t.model AS model",
                                            {"ids": [i["tag"] for i in items]})} if items else {}
        return [{**i, "proposed_by": proposed_by(held.get(i["tag"], {}))} for i in items]

    def off_passage(self, tag_id: str | None = None) -> list[dict]:
        """The proposals on no passage (OFF_PASSAGE) a decision has not superseded, or the one tag_id names, decided or
        not, each with its unit: a draft item's, the first part of its id; an inferred link's, its column's."""
        where = "t.id = $id" if tag_id is not None else "NOT EXISTS { MATCH (:Tag)-[:SUPERSEDES]->(t) }"
        rows = self.q(f"MATCH (t:Tag) WHERE t.generator IN $gens AND {where} OPTIONAL MATCH (t)-[:PROPOSES]->(c:Col) "
                      "OPTIONAL MATCH (s:Tag)-[:SUPERSEDES]->(t) RETURN t.id AS tag, t.family AS family, t.value AS value, "
                      "t.confidence AS confidence, t.evidence AS evidence, t.generator AS generator, c.id AS col, c.unit AS col_unit, "
                      "count(s) AS decided ORDER BY tag", {"gens": list(OFF_PASSAGE), **({"id": tag_id} if tag_id is not None else {})})
        for r in rows:
            r["unit"] = r.pop("col_unit") if r["generator"] == "name" else r["tag"].split("/", 1)[0]
        return rows

    def off_passage_queue(self, principal: str | None) -> list[dict]:
        """The proposals on no passage, for one who reads each's unit: a draft's business terms and filter values, marked
        proposed, and similar-name inference's term tags, marked inferred (cerebro.md §5.1, §6.2). Its doc is where it comes
        from: the column, or the unit's draft."""
        if principal is None:
            return []
        readable = self.readable_units(principal)
        return [{"tag": r["tag"], "family": r["family"], "value": r["value"], "confidence": r["confidence"], "evidence": r["evidence"],
                 "doc": r["col"] or f"{r['unit']} draft", "shelf": None, "chunk": None, "unit": r["unit"], "column": r["col"],
                 "status": "inferred" if r["generator"] == "name" else "proposed"}
                for r in self.off_passage() if r["unit"] in readable]

    def steward_decided(self, principal: str) -> list[dict]:
        """Journaled accept/reject decisions on suggested links, with current passage access checked in one
        graph-store read. The journal's model hash identifies the release; missing provenance stays unknown.
        Removed passages and documents with unknown units are withheld. No passage text is returned."""
        records = [r for r in Journal(self.profile.overlay_dir(), self.profile.client).decisions()
                   if r["machine"].get("family") == "suggested_mention" and r["decision"] in DECISIONS and r.get("chunk")]
        if not records:
            return []
        readable = self.readable_units(principal)
        passages = {(r["doc"], r["chunk"]): r["unit"] for r in self.q(
            "MATCH (d:Document)-[:HAS_CHUNK]->(c:Chunk) WHERE c.id IN $ids "
            "RETURN d.id AS doc, c.id AS chunk, d.unit AS unit",
            {"ids": sorted({r["chunk"]["id"] for r in records})})}
        rows = []
        for r in reversed(records):
            chunk = r["chunk"]
            unit = passages.get((chunk["doc"], chunk["id"]))
            if unit is None or unit not in readable:
                continue
            rows.append({"release": r.get("model_hash"), "tag": r["machine"]["id"], "doc": chunk["doc"],
                         "chunk": chunk["id"], "unit": unit, "term": r["machine"].get("value"),
                         "decision": r["decision"], "who": r.get("who"), "at": r.get("at")})
        return rows

    def chunk_queue(self, principal: str | None = None) -> list[dict]:
        """The machine tags on passages waiting for a decision. CURATE_FAMILIES, the families Cerebro's Curate added
        (cerebro.md §6.2), are decided as candidate_term and privacy are and listed only to one who reads the unit."""
        rows = self.q("MATCH (d:Document)-[:HAS_CHUNK]->(c:Chunk)-[:TAGGED]->(t:Tag) WHERE t.generator <> 'human' "
                      "AND (t.family IN $families OR (t.family = 'privacy' AND d.shelf = 'certified')) "
                      "AND NOT EXISTS { MATCH (:Tag)-[:SUPERSEDES]->(t) } "
                      "RETURN t.id AS tag, t.family AS family, t.value AS value, t.confidence AS confidence, t.evidence AS evidence, "
                      "d.id AS doc, d.shelf AS shelf, d.unit AS unit, c.id AS chunk, c.text AS passage, c.readiness AS readiness "
                      "ORDER BY t.confidence DESC, t.id", {"families": ["candidate_term", "suggested_mention", *CURATE_FAMILIES]})
        readable = self.readable_units(principal) if principal is not None else set()
        rows = [r for r in rows if r["family"] not in CURATE_FAMILIES or (principal is not None and (r["unit"] == "" or r["unit"] in readable))]
        terms = {r["name"]: r["definition"] for r in self.q("MATCH (t:Term) RETURN t.name AS name, t.definition AS definition")} if any(
            r["family"] == "suggested_mention" for r in rows) else {}
        linked = {(r["chunk"], r["term"]) for r in self.q("MATCH (c:Chunk)-[:MENTIONS]->(t:Term) RETURN c.id AS chunk, t.name AS term")} if terms else set()
        rows = [r for r in rows if r["family"] != "suggested_mention" or (principal is not None
                and (r["unit"] == "" or r["unit"] in readable) and (r["chunk"], r["value"]) not in linked and r["readiness"] in ("citable", "retrieval-internal")
                and r["evidence"] == text_sha256(r["passage"] or "") and r["value"] in terms)]
        for r in rows:
            r.pop("readiness", None)
            r.pop("unit", None)
            if r["family"] == "suggested_mention":
                r["similarity"] = r["confidence"]
                r["definition"] = terms[r["value"]]
                r["evidence"] = "Embedding similarity; a steward must decide whether this passage mentions the term."
            else:
                r.pop("passage", None)
            if r["family"] == "privacy":
                r["assessment"] = assess_privacy(r["value"], r["evidence"], self.mailboxes())
                r["evidence"] = redact(r["value"], r["evidence"], self.mailboxes())
                r["second_check_required_to_reject"] = r["assessment"] == "likely_personal"
                pending = self.pending_reject(r["tag"])
                r["reject_requested_by"] = pending
        return rows

    def decide_off_passage(self, old: dict, principal: str, decision: str, value: str | None) -> dict:
        """A steward's decision on a proposal on no passage (off_passage): a human tag that supersedes it, journaled with no
        chunk, so kge/pipeline/run.py replays it once its producer has made the proposal again. One who does not read its
        unit is told there is no such tag. It records the decision only: an accepted business term creates no term, and an
        accepted inferred link no mapping; each reaches the pack through the draft's review."""
        tag_id = old["tag"]
        if old["unit"] not in self.readable_units(principal):
            raise LookupError(f"no tag {tag_id}")
        if old["decided"]:
            raise LookupError(f"{tag_id} is not waiting for a decision (already decided, or itself a decision)")
        if value is not None and decision != "accept":
            raise ValueError("a value may only be given with accept")
        self.overlay()
        machine = self.tag_props(tag_id)
        now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        new_id = f"{tag_id}/h{uuid.uuid4().hex[:12]}"
        new_value = value or (old["value"] if decision == "accept" else f"rejected:{old['value']}")
        self.q("CREATE (:Tag {id: $id, family: $f, value: $v, generator: 'human', confidence: 1.0, model: $who, prompt_version: '', created_at: $at, evidence: $ev})",
               {"id": new_id, "f": old["family"], "v": new_value, "who": principal, "at": now, "ev": f"{decision} by {principal}"})
        self.q("MATCH (n:Tag), (o:Tag) WHERE n.id = $n AND o.id = $o CREATE (n)-[:SUPERSEDES]->(o)", {"n": new_id, "o": tag_id})
        self.journal(principal, now, decision, new_id, machine)
        return {"superseded": tag_id, "by": new_id, "decision": decision, "generator": "human", "confidence": 1.0}

    def decide_match(self, tag_id: str, principal: str, decision: str, value: str | None) -> dict:
        """A steward's decision on a cross-reference match: a human tag that supersedes the match's, as on any tag, by a
        certification identity who reads every unit the match links. It is the graph's record of the decision and is
        never written back: the match counts in a figure only once the cross-reference certifies it upstream."""
        held = [m for m in self.matches() if m["tag"] == tag_id]
        if not held:
            raise LookupError(f"{tag_id} is not waiting for a decision (already decided, or itself a decision)")
        m = held[0]
        if not m["units"] or not set(m["units"]) <= self.readable_units(principal):
            raise PermissionError(f"{principal} may not read {', '.join(u for u in m['units'] if u not in self.readable_units(principal))}: "
                                  "a match is decided only by one who reads every unit it links")
        if value is not None:
            raise ValueError("a cross-reference match is accepted or rejected as it landed: no value")
        self.overlay()
        machine = self.tag_props(tag_id)
        now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        new_id = f"{tag_id}/h{uuid.uuid4().hex[:12]}"
        self.q("CREATE (:Tag {id: $id, family: 'xref_match', value: $v, generator: 'human', confidence: 1.0, model: $who, prompt_version: '', "
               "created_at: $at, evidence: $ev})",
               {"id": new_id, "v": m["value"] if decision == "accept" else f"rejected:{m['value']}", "who": principal, "at": now,
                "ev": f"{decision} by {principal}; not written back: the match counts once the cross-reference certifies it upstream"})
        self.q("MATCH (n:Tag), (o:Tag) WHERE n.id = $n AND o.id = $o CREATE (n)-[:SUPERSEDES]->(o)", {"n": new_id, "o": tag_id})
        self.journal(principal, now, decision, new_id, machine)
        clash = (" The match is rejected upstream: it counts in no figure unless the cross-reference certifies it there."
                 if decision == "accept" and m["upstream"] == "rejected" else "")
        return {"superseded": tag_id, "by": new_id, "decision": decision, "generator": "human", "confidence": 1.0, "written_back": False,
                "note": "Recorded in the graph only: figures change when the cross-reference is certified again upstream." + clash}

    def decide_mention(self, tag_id: str, principal: str, decision: str, value: str | None, definition: str | None) -> dict:
        """Record a steward's decision on an unchanged, cleared passage and an existing term."""
        if value is not None or definition is not None:
            raise ValueError("a suggested mention is accepted or rejected as proposed: no value or definition")
        documents = self.q("MATCH (d:Document)-[:HAS_CHUNK]->(c:Chunk)-[:TAGGED]->(t:Tag) WHERE t.id = $id RETURN d.unit AS unit",
                           {"id": tag_id})
        if documents and documents[0]["unit"] != "" and documents[0]["unit"] not in self.readable_units(principal):
            raise PermissionError(f"{principal} may not read this passage's unit: only a steward who can read it may decide its suggested links")
        suggestion = next((r for r in self.chunk_queue(principal) if r["tag"] == tag_id and r["family"] == "suggested_mention"), None)
        if suggestion is None:
            raise LookupError(f"{tag_id} is not waiting for a decision (changed, held back, or already decided)")
        cid, term = suggestion["chunk"], suggestion["value"]
        if self.q("MATCH (c:Chunk)-[:MENTIONS]->(t:Term) WHERE c.id = $c AND t.name = $t RETURN t.name AS name",
                  {"c": cid, "t": term}):
            raise LookupError(f"{tag_id} is not waiting for a decision (the passage is already linked to the term)")
        self.overlay()
        machine = self.tag_props(tag_id)
        now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        new_id = f"{tag_id}/h{uuid.uuid4().hex[:12]}"
        with self.shadow_mutation(), batch(self.conn) as w:
            w.upsert("Tag", new_id, {"family": "suggested_mention", "value": term if decision == "accept" else f"rejected:{term}",
                                    "generator": "human", "confidence": 1.0, "model": principal, "prompt_version": "",
                                    "created_at": now, "evidence": f"{decision} of embedding suggestion by {principal}"})
            w.create_edge("TAGGED", "Chunk", cid, "Tag", new_id)
            w.create_edge("SUPERSEDES", "Tag", new_id, "Tag", tag_id)
            if decision == "accept":
                w.create_edge("MENTIONS", "Chunk", cid, "Term", term,
                              {"confidence": machine["confidence"], "generator": "embedding_steward_accepted"})
        self.writes += 1
        self.journal(principal, now, decision, new_id, machine, cid, suggestion["doc"])
        if decision == "accept":
            self.retrieval.mentions_changed(cid)
        return {"superseded": tag_id, "by": new_id, "decision": decision, "generator": "human", "confidence": 1.0,
                "mention_created": decision == "accept", "term": term, "similarity": machine["confidence"]}

    def pending_reject(self, tag_id: str) -> str | None:
        rows = self.q("MATCH (r:Tag {id: $id}) RETURN r.model AS by", {"id": f"{tag_id}/reject-request"})
        return rows[0]["by"] if rows else None

    def steward_decide(self, tag_id: str, principal: str, decision: str, value: str | None = None, definition: str | None = None) -> dict:
        """A certification decision. Raises PermissionError for the wrong identity,
        ValueError for a malformed decision, LookupError for a tag not in the queue,
        and OverlayError for a decision the graph holds but the overlay journal
        does not (journal). The tag is matched by WHERE, not inline by its key: on
        Ladybug 0.21 a node matched inline loses its properties when the OPTIONAL
        MATCH after it finds nothing. Rejecting a privacy tag that looks like real
        personal data would embed it, so one steward asks and a second, different
        certification identity confirms. Readiness is re-derived from every live
        tag on the chunk, so a Restricted classification that does not rest on the
        retired tag still holds the gate shut."""
        if decision not in DECISIONS:
            raise ValueError(f"decision must be one of {', '.join(DECISIONS)}, not {decision!r}")
        if not self.may(principal, "certification"):
            raise PermissionError(f"{principal} is not a certification identity; only stewards decide queue items")
        match = next((m for m in self.q("MATCH (t:Tag) WHERE t.id = $id AND t.family = 'xref_match' RETURN t.id AS id", {"id": tag_id})), None)
        if match is not None:
            return self.decide_match(tag_id, principal, decision, value)
        proposal = self.off_passage(tag_id)
        if proposal:
            return self.decide_off_passage(proposal[0], principal, decision, value)
        rows = self.q("MATCH (d:Document)-[:HAS_CHUNK]->(c:Chunk)-[:TAGGED]->(t:Tag) WHERE t.id = $id "
                      "OPTIONAL MATCH (s:Tag)-[:SUPERSEDES]->(t) RETURN t.family AS family, t.value AS value, t.generator AS generator, t.evidence AS evidence, "
                      "c.id AS chunk, d.id AS doc, d.shelf AS shelf, d.unit AS unit, count(s) AS decided", {"id": tag_id})
        if not rows:
            raise LookupError(f"no tag {tag_id}")
        old = rows[0]
        if old["family"] in CURATE_FAMILIES and (old["unit"] or "") not in {"", *self.readable_units(principal)}:
            raise LookupError(f"no tag {tag_id}")
        if old["generator"] == "human" or old["decided"]:
            raise LookupError(f"{tag_id} is not waiting for a decision (already decided, or itself a decision)")
        if old["family"] == "suggested_mention":
            return self.decide_mention(tag_id, principal, decision, value, definition)
        if old["family"] not in ("candidate_term", "privacy", *CURATE_FAMILIES):
            raise ValueError(f"{old['family']} tags are not decided in the steward queue")
        if old["family"] == "candidate_term" and not self.can_write_terms(principal):
            raise PermissionError(f"{principal} has no CAN_WRITE on terms")
        if value is not None and decision != "accept":
            raise ValueError("a value may only be given with accept")
        self.overlay()
        machine = self.tag_props(tag_id)
        now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        if decision == "reject" and old["family"] == "privacy" and assess_privacy(old["value"], old["evidence"], self.mailboxes()) == "likely_personal":
            requested_by = self.pending_reject(tag_id)
            if requested_by is None:
                self.q("CREATE (:Tag {id: $id, family: 'privacy_review', value: 'reject_requested', generator: 'human', confidence: 1.0, "
                       "model: $who, prompt_version: '', created_at: $at, evidence: $ev})",
                       {"id": f"{tag_id}/reject-request", "who": principal, "at": now,
                        "ev": f"reject of {old['value']} requested by {principal}; a second steward must confirm"})
                self.q("MATCH (c:Chunk {id: $c}), (r:Tag {id: $r}) CREATE (c)-[:TAGGED]->(r)", {"c": old["chunk"], "r": f"{tag_id}/reject-request"})
                self.journal(principal, now, REQUESTED, f"{tag_id}/reject-request", machine, old["chunk"], old["doc"])
                return {"status": "pending_second_check", "tag": tag_id, "requested_by": principal,
                        "reason": "This looks like real personal data; rejecting it would embed it. A second, different steward must confirm the reject."}
            if requested_by == principal:
                raise PermissionError(f"{principal} requested this reject; a second, different certification identity must confirm it")
        new_id = f"{tag_id}/h{uuid.uuid4().hex[:12]}"
        new_value = value or (old["value"] if decision == "accept" else f"rejected:{old['value']}")
        self.q("CREATE (:Tag {id: $id, family: $f, value: $v, generator: 'human', confidence: 1.0, model: $who, prompt_version: '', created_at: $at, evidence: $ev})",
               {"id": new_id, "f": old["family"], "v": new_value, "who": principal, "at": now, "ev": f"{decision} by {principal}"})
        self.q("MATCH (c:Chunk {id: $c}), (n:Tag {id: $n}), (o:Tag {id: $o}) CREATE (c)-[:TAGGED]->(n), (n)-[:SUPERSEDES]->(o)",
               {"c": old["chunk"], "n": new_id, "o": tag_id})
        result = {"superseded": tag_id, "by": new_id, "decision": decision, "generator": "human", "confidence": 1.0}
        if decision == "reject" and old["family"] == "privacy" and self.pending_reject(tag_id):
            result["confirmed_request_of"] = self.pending_reject(tag_id)
        term = None
        if decision == "accept" and old["family"] == "candidate_term":
            term = {"name": new_value, "domain": "", "steward": principal, "definition": definition or "", "defined_by": old["doc"]}
            self.q("MERGE (t:Term {name: $n}) SET t.domain = $d, t.steward = $who, t.definition = $def",
                   {"n": new_value, "d": term["domain"], "who": principal, "def": term["definition"]})
            self.q("MATCH (d:Document {id: $d}), (t:Term {name: $n}) CREATE (d)-[:DEFINES]->(t)", {"d": old["doc"], "n": new_value})
            self.q("MATCH (p:Principal)-[:CAN_WRITE]->(:Term) WITH DISTINCT p MATCH (t:Term {name: $n}) "
                   "WHERE NOT EXISTS { MATCH (p)-[:CAN_WRITE]->(t) } CREATE (p)-[:CAN_WRITE]->(t)", {"n": new_value})
            result["term_created"] = new_value
        r = None
        if old["family"] in ("privacy", "classification"):
            try:
                with self.shadow_mutation(), batch(self.conn) as w:
                    r = rederive(self.q, w, old["chunk"], self.embedder, reason=f"re-derived after {decision} of {tag_id} by {principal}")
            finally:
                self.writes += 1
            result["readiness"] = r["readiness"]
            if r["embedded_now"]:
                result["embedded_now"] = True
        self.journal(principal, now, decision, new_id, machine, old["chunk"], old["doc"], term)
        if r is not None:
            self.retrieval.chunk_decided(old["chunk"], r["readiness"], r.get("embedded_now"))
        return result
