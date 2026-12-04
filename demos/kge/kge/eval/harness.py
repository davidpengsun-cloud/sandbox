"""The A/B harness: each arm on each set, N times, one record per question.

    python3 -m kge.eval.harness [--profile <id>] [--arms all|<arm>,...] [--sets golden,heldout] [--repeats 3] [--as <principal>]
    make ab REPEATS=3 ARMS=control,treatment

The default arms are the three run-config presets, the control of kge/eval/run_golden.py
(schema, catalog and graph, rule-based), and the reference agent's two
(kge/services/ask/engine/agent.py: control, graph off; treatment, graph on). All five run offline.
The agent runs on rules unless a model is configured (MODEL_PROVIDER), and then
both its arms use it, with the same prompts and seed. MODEL_PROVIDER=mock runs
its model path on the offline mock, and every record and report says mock.
The opt-in grounded arm runs Ask with deterministic plan grounding and the
rules floor, using the same planner switch as kge/eval/grounding.py.

It runs on the profile's graph (kge/pipeline/profile.py): --profile, else PROFILE,
else the registry's default. The sets are the gated golden set and the held-out
paraphrases, reported apart, each named and versioned (SETS below), in the
profile's estate (Profile.estate, build/ in the demo); a further set drops in
by name, <name>_v<n>.json, and all runs every further set whose file the
estate holds, after the named ones. A client's own set is its estate's to hold:
the platform names none. A set file the code does not run, such as a golden.json
written before golden v2, stops the run, naming make golden. Each answer is
judged by the one rule every eval follows (kge/eval/run_golden.py judge: the
item's approved reference SQL, run now on the runtime the answer ran on, else
its stored expectation on the reference runtime) and measured beside it
(kge/eval/metrics.py). An item that names its own runtimes is asked on them.
An item that names its principal (a refusal by the join-time access rule,
say) is asked as that principal, and its record says so; every other item is
asked as the run's. A run writes runs/<run_id>/ in the profile's run state
(Profile.run_dir, build/stores/<client>/run/ in the demo):

  manifest.json  what ran: each arm and what ran it (rules, mock or model); each
                 set's version and the content of each item (item_sha256);
                 the estate's seed; the profile;
                 the repeats and principal; the graph's hashes and its store
                 (engine, version, storage version); the landed release the
                 graph was loaded from, whose tiers the citations are measured
                 by; the model's identity and seed; the prices
  records.jsonl  one record per repeat, arm, set and question: pass or fail and
                 why, who it was asked as, its category where the item names
                 one, the measures, the answer's structured result and its run
                 trace (ids, never chunk text or prompts); only the items judged
                 passed or failed
  apart.jsonl    where any, the records judge reported apart: a draft, or an
                 expectation not available on the answer's runtime, each with
                 its status (apart), why and runtime; neither a pass nor a
                 failure, so no score, margin or baseline counts them
  baseline.json  with --baseline, the baseline the run is put beside (a copy of
                 the client's, as make ab passes the Makefile's BASELINE), so
                 its report needs nothing else
  summary.json, report.md, report.html
                 kge/eval/report.py, from the run's own files alone

Two runs are put item by item beside each other only on the same set, or on a
set that declares what it changed since the other's: golden v2 (issue #39)
changes two of v1's items, as the owner stated, and declares it, so its other
items are still put beside a baseline on v1.

Each repeat is asked as one batch through kge/eval/asking.py each: EVAL_CONCURRENCY questions at a time (8 unset),
each with a run trace of its own. The records are written in arm, set and item order after the repeat, so the records,
scores and report follow the serial order (EVAL_CONCURRENCY=1 asks one at a time, as before). A question
that meets a rate limit or a 5xx from BigQuery or Vertex AI is asked again after a back-off, never scored on it; one
that meets it on every try stops the run (Unanswered).

Opens the graph: stop the API first (the graph store lets one process hold it).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import sys
import time
import uuid
from contextlib import nullcontext
from pathlib import Path

from kge.services.ask.engine import runtrace
from kge.services.ask.engine.agent import Agent
from kge.services.ask.engine.combined import Combined
from kge.services.ask.engine.core import AGENT_ARMS, PRESETS, Engine
from kge.eval import metrics, report, sets as setfiles
from kge.eval.asking import Unanswered, again, each
from kge.eval.run_golden import APART, TruthCache, asked_as, asking_runtimes, judge, uncertified_ids, unknown_principal
from kge.landing.zone import LandingError
from kge.pipeline.envfile import load_env
from kge.adapters.model import ModelSettingError
from kge.pipeline.settings import eval_concurrency
from kge.pipeline.profile import ProfileError, resolve
from kge.adapters.graphstore import GraphLocked

DEFAULT_ARMS = list(PRESETS) + list(AGENT_ARMS)
ARM_NAMES = DEFAULT_ARMS + ["grounded"]
SIDES = {**{p: "preset" for p in PRESETS}, "control": "agent, graph off", "treatment": "agent, graph on",
         "grounded": "ask, grounded plan"}
SETS = {"golden": "v2", "heldout": "v1"}
FURTHER = re.compile(r"^[a-z][a-z0-9_]*_(v\d+)$")
FURTHER_BASE = re.compile(r"_v\d+$")
KEEP = ("behaviour", "figure", "unit", "column", "join_path", "sql", "queries", "parts", "commensurable", "missing_parts",
        "joins_refused", "cite", "citations_rejected", "denied_warehouses", "reason", "phrased_by", "answer_text")


def choose_arms(choice: str) -> list[str]:
    """all, or a comma list of arms; an unknown name stops the run."""
    names = DEFAULT_ARMS if choice.strip() == "all" else [a.strip() for a in choice.split(",") if a.strip()]
    for a in names:
        if a not in ARM_NAMES:
            raise SystemExit(f"harness: no arm {a!r}; the arms are {', '.join(ARM_NAMES)}")
    return list(dict.fromkeys(names))


def set_version(name: str, declared: dict | None = None) -> str | None:
    """The version a run expects of a set: the one the profile's pack names for it (declared: kge/eval/sets.py declared), else
    the harness's own (SETS), else a further set's, from its name."""
    if declared and name in declared:
        return declared[name]
    if declared and FURTHER_BASE.sub('', name) in declared:
        return declared[FURTHER_BASE.sub('', name)]
    if name in SETS:
        return SETS[name]
    m = FURTHER.match(name)
    return m.group(1) if m else None


def base_sets(declared: dict | None = None) -> list[str]:
    """The sets SETS names that a run on all takes: those the profile's pack names, where it names any."""
    return [s for s in SETS if not declared or s in declared]


def further(build: Path) -> list[str]:
    """The further sets whose file the build holds, build/<name>_v<n>.json, by name."""
    return sorted(p.stem for p in Path(build).glob("*.json") if p.is_file() and p.stem not in SETS and FURTHER.match(p.stem))


def choose_sets(choice: str, build: Path, declared: dict | None = None, pack: Path | None = None,
                *, candidate: setfiles.Candidate | None = None) -> list[str]:
    """all takes the pack's declared inputs and existing live units' implicit sets.

    A pack without input declarations keeps the earlier base-set and file-discovery
    rules. An explicit list is checked against the same declarations and versions.
    """
    try:
        if candidate is not None:
            build, pack = candidate.sets, candidate.pack
            declared = setfiles.declared(candidate.pack_file, candidate=candidate)
        allowed = setfiles.declared_files(pack) if pack is not None else None
    except ValueError as exc:
        raise SystemExit(f"harness: {exc}") from None
    names = (allowed if allowed is not None else base_sets(declared) + further(build)) if choice.strip() == "all" else [
        s.strip() for s in choice.split(",") if s.strip()]
    if choice.strip() == "all" and allowed is not None:
        from kge.compiler.inputs import read_declared

        folder = Path(pack) if Path(pack).is_dir() else Path(pack).parent
        required = read_declared(folder).sets
        names = [s for s in names if s in required or (Path(build) / f"{s}.json").is_file()]
    for s in names:
        if allowed is not None:
            if s not in allowed:
                raise SystemExit(f"harness: no set {s!r} in this profile's pack (manifest.inputs.sets)")
            if not (Path(build) / f"{s}.json").is_file():
                raise SystemExit(f"harness: declared set {s}: {Path(build) / f'{s}.json'} is missing")
        elif s not in SETS and not (FURTHER.match(s) and (Path(build) / f"{s}.json").is_file()):
            raise SystemExit(f"harness: no set {s!r}; the sets are {', '.join(base_sets(declared))}, or a further one named "
                             f"<name>_v<n> with its file in {build}")
        if allowed is None and s in SETS and s not in base_sets(declared):
            raise SystemExit(f"harness: no set {s!r} in this profile's pack (tests.sets): its sets are "
                             f"{', '.join(base_sets(declared))}, or a further one named <name>_v<n> with its file in {build}")
        why = stale(build, s, declared)
        if why:
            raise SystemExit(f"harness: {why}")
    return list(dict.fromkeys(names))


def stale(build: Path, name: str, declared: dict | None = None,
          *, candidate: setfiles.Candidate | None = None) -> str | None:
    """Why the set's file in the build is not the version the run expects (set_version), or cannot be read; None if it
    is, or if there is no file yet (what the run needs and the build lacks is said elsewhere)."""
    if candidate is not None:
        build, declared = candidate.sets, setfiles.declared(candidate.pack_file, candidate=candidate)
    path = Path(build) / f"{name}.json"
    if not path.is_file():
        return None
    try:
        got = setfiles.read(path)["version"]
    except ValueError as exc:
        return str(exc)
    want = set_version(name, declared)
    if want is not None and got != want:
        base = name if name in SETS else FURTHER_BASE.sub("", name)
        return (f"{path} holds {base} {got}, and this code runs {base} {want}: make golden writes the sets again from the "
                "warehouses on disk")
    return None


def describe_sets(build: Path, questions: dict[str, list[dict]], declared: dict | None = None,
                  *, candidate: setfiles.Candidate | None = None) -> dict:
    """Each set run: how many of its items ran, how many it holds, its version, its file and each item's content, by
    id."""
    build = candidate.sets if candidate is not None else build
    out = {}
    for s, qs in questions.items():
        path = Path(build) / f"{s}.json"
        data = setfiles.read(path)
        out[s] = {"items": len(qs), "size": len(data["items"]), "version": data["version"], "file": path.name,
                  "item_sha256": setfiles.item_hashes(data["items"])}
    return out


def estate(build: Path) -> dict:
    """The builder and its provenance, as recorded in the estate's summary."""
    path = Path(build) / "summary.json"
    summary = json.loads(path.read_text()) if path.exists() else {}
    return {"seed": summary.get("seed"), "generator": summary.get("generator", "kge/estate/generate.py"),
            **({"fixture_sha256": summary["fixture_sha256"]} if summary.get("fixture_sha256") else {})}


class Arms:
    """Each arm as one call, (question, principal) -> the answer with its run trace."""

    def __init__(self, engine: Engine, llm="auto"):
        self.e = engine
        self.agent = Agent(engine, llm=llm)
        self.grounded = Combined(engine, llm=self.agent.llm)
        self.grounded.plan_grounding = True
        self.grounded_config = self.grounded.default_config('graph')
        if self.agent.llm is not None:
            self.grounded_config = self.grounded_config.with_stages(sql_source='planner+model', renderer='template')

    def describe(self, arm: str) -> dict:
        """The arm, which side of the A/B it is on, the endpoint it stands for, and what runs it."""
        if arm in PRESETS:
            cfg, mode, path = PRESETS[arm], "rules", "answer"
        elif arm == "grounded":
            cfg, mode, path = self.grounded_config, self.agent.mode, "ask"
        else:
            cfg, mode, path = self.agent.config(arm), self.agent.mode, "agent"
        return {"arm": arm, "side": SIDES[arm], "path": path, "mode": mode, "config": cfg.label, "stages": cfg.stages()}

    def about(self) -> dict:
        return {"llm": runtrace.identity(self.agent.llm), "graph": runtrace.fingerprint(self.e.g), "release": self.e.g.release()}

    def as_roles(self):
        """Keep the evaluation's graph role-scoped until every concurrent question finishes."""
        return self.e.g.as_roles()

    def ask(self, arm: str, question: str, principal: str, runtimes: list[str] | None = None) -> dict:
        """The arm's answer, asked on runtimes where the item names its own list, else on the deployment's default."""
        on = {"runtimes": runtimes} if runtimes else {}
        if arm in PRESETS:
            return runtrace.run("answer", lambda: self.e.answer(question, principal, config=PRESETS[arm], **on), graph=self.e.g)
        if arm == "grounded":
            return runtrace.run("ask", lambda: self.grounded.ask(question, principal, config=self.grounded_config, **on),
                                graph=self.e.g)
        return runtrace.run("agent", lambda: self.agent.ask(question, principal, arm=arm, **on), graph=self.e.g)


def compact(ans: dict) -> dict:
    out = {k: ans[k] for k in KEEP if k in ans}
    if not isinstance(out.get("parts"), dict):
        out.pop("parts", None)
    if isinstance(ans.get("citations"), list):
        out["citations"] = [{k: c.get(k) for k in ("n", "doc", "tier", "cited_as", "version", "attribution")} for c in ans["citations"]]
    if ans.get("references"):
        out["references"] = [r["doc"] if isinstance(r, dict) else r for r in ans["references"]]
    return out


def missing_recording(answer: dict) -> bool:
    reasons = [answer.get('reason', '')]
    reasons.extend(step.get('reason', '') for step in answer.get('trace', [])
                   if step.get('step') == 'model_plan_refused')
    return any('missing plan recording' in str(reason).casefold() for reason in reasons)


def load(build: Path, sets: list[str], items: list[str] | None,
         *, candidate: setfiles.Candidate | None = None) -> dict[str, list[dict]]:
    """Each set's questions, or only the ones items names; an id in no set stops the run."""
    build = candidate.sets if candidate is not None else build
    out = {s: setfiles.items(build / f"{s}.json") for s in sets}
    if items:
        unknown = set(items) - {i["id"] for qs in out.values() for i in qs}
        if unknown:
            raise SystemExit(f"harness: no question {', '.join(sorted(unknown))} in {', '.join(sets)}")
        out = {s: [i for i in qs if i["id"] in items] for s, qs in out.items()}
    return {s: qs for s, qs in out.items() if qs}


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def matching_release_records(rows, expected: dict, run_id: str) -> dict:
    """Exactly one rules record for each expected arm and question of the named run."""
    if not isinstance(rows, list) or len(rows) != len(expected):
        return {}
    matched = {}
    for row in rows:
        if not isinstance(row, dict):
            return {}
        key = (row.get("arm"), row.get("set"), row.get("id"))
        if not all(isinstance(part, str) for part in key) or key in matched or key not in expected:
            return {}
        item, principal = expected[key]
        if (row.get("run_id") != run_id or type(row.get("repeat")) is not int or row["repeat"] != 1
                or row.get("mode") != "rules" or row.get("side") != SIDES[key[0]] or row.get("error")
                or row.get("principal") != principal or row.get("question") != item["question"]
                or row.get("kind") != item["kind"] or row.get("category") != item.get("category")
                or not isinstance(row.get("answer"), dict) or not row.get("measures")
                or "ok" not in row or (row["ok"] is not None and not isinstance(row["ok"], bool))):
            return {}
        matched[key] = row
    return matched


def reusable_release_records(reuse: tuple[dict, dict], manifest: dict, questions: dict, identity: dict | None,
                             uncertified: set[str]) -> dict:
    """Read the verified post-release rows only when they describe this exact rules baseline run."""
    pre, post = reuse
    if not isinstance(pre, dict) or not isinstance(post, dict):
        return {}
    before = pre.get("manifest")
    if (pre.get("passed") is not True or post.get("passed") is not True or post.get("compared") is not True
            or post.get("differences") != [] or not isinstance(before, dict) or not before.get("finished_at")):
        return {}
    fields = ("hash", "graph", "chunks", "warehouses", "release")
    pre_identity = before.get("identity")
    if (not isinstance(identity, dict) or not all(k in identity for k in fields) or not identity["release"]
            or post.get("identity") != identity or pre.get("hash") != identity["hash"]
            or not isinstance(pre_identity, dict)
            or any(k not in pre_identity or pre_identity[k] != identity[k] for k in fields[:-1])):
        return {}
    described = {a["arm"]: a for a in manifest["arms"]}
    arm_names = report.MARGIN_ARMS
    run_id = before.get("run_id")
    scope = ("profile", "principal", "repeats", "items", "sets", "estate", "release", "llm", "prices")
    if (not isinstance(run_id, str) or not run_id or post.get("pre_run_id") != run_id
            or manifest["repeats"] != 1 or manifest["llm"] is not None or set(described) != set(DEFAULT_ARMS)
            or any(k not in before or before[k] != manifest[k] for k in scope)
            or before.get("arms") != [described[a] for a in arm_names]
            or any(described[a]["mode"] != "rules" for a in arm_names)
            or pre.get("questions") != questions or pre.get("uncertified") != sorted(uncertified)):
        return {}
    expected = {(arm, name, item["id"]): (item, asked_as(item, manifest["principal"]))
                for arm in arm_names for name, items in questions.items() for item in items}
    if post.get("questions") != len(expected) or not matching_release_records(pre.get("records"), expected, run_id):
        return {}
    checked = matching_release_records(post.get("records"), expected, "eval-post")
    for row in checked.values():
        trace = row.get("run_trace")
        if (not isinstance(trace, dict) or not trace.get("run_id") or trace.get("path") != "agent"
                or trace.get("profile") != manifest["profile"] or trace.get("graph") != manifest["graph"]
                or not manifest["graph"] or trace.get("llm_calls") != [] or "llm" not in trace or trace["llm"] is not None
                or "apart_on" in row):
            return {}
    try:
        report.one_repeat(list(checked.values()))
        report.vocabulary_totals(list(checked.values()))
    except (KeyError, TypeError, ValueError):
        return {}
    return checked


def run(profile, arms, names: list[str], sets: list[str], repeats: int, principal: str | None = None,
        items: list[str] | None = None, out: Path | None = None, run_id: str | None = None, echo=print,
        baseline: Path | None = None, candidate: setfiles.Candidate | None = None,
        reuse: tuple[dict, dict] | None = None, cache: TruthCache | None = None) -> Path:
    """Every arm on every set of the profile's estate, repeats times, asked as principal, else as the querying role
    the profile's deployment names (Profile.asking); the records, then the report, beside the baseline if one is given, in
    out (default: the profile's runs). Returns the run's folder. The run pins the prices of the one model its arms use,
    so its records cannot mix tiers, and each repeat runs every arm, so drift over the run falls on all of them. The
    automatic baseline can supply verified pre/post evidence for the rules agent's two arms. A caller scoring the
    same graph and warehouses with another evaluator can share this run's reference truth cache. Dispatch alternates
    arms for each question while the records and reports stay in arm order."""
    build = profile.estate()
    principal = profile.asking(principal)
    eval_concurrency()
    if repeats < 1:
        raise ValueError("repeats must be 1 or more")
    if baseline is not None and not Path(baseline).is_file():
        raise SystemExit(f"harness: no baseline {baseline}; record one with make baseline RUN=<run_id>")
    selection = {"candidate": candidate} if candidate is not None else {}
    set_root = candidate.sets if candidate is not None else build
    pack_file = candidate.pack_file if candidate is not None else profile.paths()["pack"]
    questions = load(set_root, sets, items, **selection)
    about = arms.about()
    pinned_llm = getattr(getattr(arms, "agent", None), "llm", None)
    landing, price, unc = metrics.load_landing(profile.landing, about.get("release")), metrics.prices(pinned_llm), uncertified_ids(build)
    run_id = run_id or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    run_dir = Path(out or profile.run_dir() / "runs") / run_id
    run_dir.mkdir(parents=True)
    if baseline is not None:
        shutil.copyfile(baseline, run_dir / "baseline.json")
    described = {a: arms.describe(a) for a in names}
    manifest = {"run_id": run_id, "started_at": now(), "finished_at": None, "principal": principal, "repeats": repeats,
                "sets": describe_sets(set_root, questions, setfiles.declared(pack_file, **selection), **selection),
                "estate": estate(build), "items": items or None, "arms": list(described.values()),
                **({"candidate": {"pack": str(candidate.pack), "sets": str(candidate.sets)}} if candidate else {}),
                **about, "prices": price, "profile": profile.id,
                "scorer": "kge/eval/run_golden.py judge", "measures": "kge/eval/metrics.py",
                "baseline": str(baseline) if baseline is not None else None}
    reused = (reusable_release_records(reuse, manifest, questions, getattr(getattr(arms, "e", None), "identity", None), unc)
              if reuse is not None and candidate is None else {})
    if reused:
        manifest["reused"] = {"arms": list(report.MARGIN_ARMS), "pre_run_id": reuse[1]["pre_run_id"],
                              "release": reuse[1]["identity"]["release"]}
        echo(f"baseline: reused {len(reused)} control and treatment records from the verified post-release evaluation")
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    records, set_apart = run_dir / "records.jsonl", run_dir / "apart.jsonl"
    truth = cache if cache is not None else TruthCache()
    tasks = [(arm, name, item) for arm in names for name, qs in questions.items() for item in qs]
    fresh = [(arm, name, item) for name, qs in questions.items() for item in qs for arm in names
             if (arm, name, item["id"]) not in reused]
    with getattr(arms, "as_roles", nullcontext)():
        for n in range(1, repeats + 1):
            def ask(task):
                arm, name, item = task
                started = time.perf_counter()
                row = one(arms, arm, item, name, n, run_id, principal, described[arm], landing, price, unc, cache=truth)
                return row, started, time.perf_counter()

            evaluated = each(ask, fresh, lambda task: f"{task[2]['id']} in {task[1]} on {task[0]}, repeat {n}")
            answers = {(arm, name, item["id"]): result for (arm, name, item), result in zip(fresh, evaluated)}
            rows = {(arm, name): [] for arm in names for name in questions}
            times = {key: [] for key in rows}
            for arm, name, item in tasks:
                if saved := reused.get((arm, name, item["id"])):
                    row = {k: v for k, v in saved.items() if k != "deterministic"}
                    row["run_id"] = run_id
                else:
                    row, started, finished = answers[arm, name, item["id"]]
                    times[arm, name].append((started, finished))
                rows[arm, name].append(row)
            batches = [(arm, name, asked, wall_time(times[arm, name])) for (arm, name), asked in rows.items()]
            aside_items = apart_on_any(batches)
            for arm, s, asked, took in batches:
                passed, held = 0, 0
                for rec in asked:
                    if rec.get("apart") or (s, rec["id"]) in aside_items:
                        held += 1
                        runtrace.append_jsonl(set_apart, rec if rec.get("apart") else with_arms_apart(rec, batches))
                        continue
                    passed += rec["ok"]
                    runtrace.append_jsonl(records, rec)
                aside = f"  {held} reported apart" if held else ""
                echo(f"repeat {n} of {repeats}  {arm:<9} {s:<8} {passed:>3} of {len(asked) - held:<3} {took:6.1f}s{aside}")
    manifest["finished_at"] = now()
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    report.write(run_dir)
    return run_dir


def wall_time(times: list[tuple[float, float]]) -> float:
    """The time from the first question starting to the last finishing in this arm and set."""
    return max(end for _, end in times) - min(start for start, _ in times) if times else 0.0


def verdict(arms, item: dict, ans: dict, principal: str, unc: set[str], cache: TruthCache | dict | None) -> dict:
    """The item's verdict on the answer by the one rule (run_golden.judge): its approved reference SQL's result now, on
    the runtime the answer ran on, through the engine's warehouses, as the principal it was asked as may read them. An
    arm without an engine (a stand-in) has no warehouses, and judge says what that leaves."""
    engine = getattr(arms, "e", None)
    w = getattr(engine, "w", None)
    order = getattr(engine, "UNIT_ORDER", None) or []
    readable = None
    if w is not None and setfiles.reference_sql(item) and setfiles.approved(item):
        readable = engine.g.readable_units(principal)
    return judge(item, ans, unc, w=w, runtimes=asking_runtimes(item), default_unit=order[0] if order else None,
                 readable_units=readable, principal=principal, cache=cache)


def apart_on_any(batches: list[tuple]) -> set[tuple[str, str]]:
    """The (set, id) of each item one arm of a repeat set apart: left out of every arm's scores for that repeat, so the
    arms are put beside each other on the same items."""
    return {(s, rec["id"]) for _, s, asked, _ in batches for rec in asked if rec.get("apart")}


def with_arms_apart(rec: dict, batches: list[tuple]) -> dict:
    """A scored record of an item another arm set apart, its own verdict (ok, why) kept exactly as one gave it, so eval
    post, which asks each record again alone, finds it unchanged; apart_on names the arms that set the item apart."""
    arms = sorted({arm for arm, s, asked, _ in batches for r in asked if r.get("apart") and (s, r["id"]) == (rec["set"], rec["id"])})
    return {**rec, "apart_on": arms}


def one(arms, arm: str, item: dict, set_name: str, repeat: int, run_id: str, principal: str, described: dict,
        landing: dict, price: dict, unc: set[str], cache: TruthCache | dict | None = None) -> dict:
    """One question on one arm, asked as the item's principal if it names one, else the run's, on the item's runtimes
    where it names them: judged, measured and recorded. An arm that fails on it is a fail, with the error, and the run
    goes on; a failure that may pass if asked again is raised, for kge/eval/asking.py to ask again, and is never a fail.
    An item judge cannot score here (a draft, or an expectation not available on the answer's runtime) is recorded
    with apart, its status, and ok None: neither a pass nor a failure. cache holds the evaluation's reference truth."""

    error, principal, judged = None, asked_as(item, principal), None
    try:
        rts = asking_runtimes(item)
        ans = arms.ask(arm, item["question"], principal, runtimes=rts) if rts else arms.ask(arm, item["question"], principal)
        judged = verdict(arms, item, ans, principal, unc, cache)
        ok, why = judged["ok"], judged["why"]
    except Exception as exc:  # noqa: BLE001
        if again(exc):
            raise
        error = f"{type(exc).__name__}: {(str(exc).splitlines() or [''])[0][:200]}"
        ans, ok, why, judged = {"question": item["question"]}, False, error, None
    rt = ans.get("run_trace") or {}
    missing = missing_recording(ans)
    if missing:
        error = why = 'missing recording'
        ok, judged = False, None
    held = judged["status"] if judged and judged["status"] in APART else None
    return {"run_id": run_id, "repeat": repeat, "arm": arm, "side": described["side"],
            "mode": (ans.get("agent") or {}).get("mode") or described["mode"], "config": (rt.get("config") or {}).get("label") or described["config"],
            "set": set_name, "id": item["id"], "kind": item["kind"], **({"category": item["category"]} if item.get("category") else {}),
            "question": item["question"], "principal": principal,
            "ok": ok, "why": why, **({"apart": held} if held else {}), **({"error": error} if error else {}),
            **({"runtime": judged["runtime"]} if judged else {}),
            "measures": {**metrics.measure((judged or {}).get("expected") or item, ans, landing, price), 'missing_recording': missing},
            "answer": compact(ans), "run_trace": rt or None,
            **({"deterministic": arms.evidence(ans, principal)} if hasattr(arms, "evidence") else {})}


def main(argv: list[str] | None = None, *, run_id: str | None = None, reuse: tuple[dict, dict] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", help="the profile whose graph and sets to run (default: PROFILE, else the registry's default)")
    ap.add_argument("--arms", default="all", help=f"all, or a comma list of {', '.join(ARM_NAMES)}")
    ap.add_argument("--sets", default="all", help="all (golden and heldout, those the profile's pack names, then each further set "
                                                  "the estate holds), or a comma list of them and of further sets named <name>_v<n>")
    ap.add_argument("--repeats", type=int, default=3, help="how many times each arm runs each set")
    ap.add_argument("--as", dest="principal", help="the querying role to ask as (default: the one the profile's deployment "
                                                   "names, asker in its registry)")
    ap.add_argument("--items", help="only these question ids, comma separated")
    ap.add_argument("--out", help="the folder runs land in (default: runs/ in the profile's run state)")
    ap.add_argument("--baseline", help="a baseline the report puts this run beside (the client's, as make ab passes the "
                                       "Makefile's BASELINE)")
    args = ap.parse_args(argv)
    if args.repeats < 1:
        ap.error("--repeats must be 1 or more")
    load_env()
    try:
        prof = resolve(args.profile)
        principal = prof.asking(args.principal)
    except ProfileError as exc:
        print(f"harness: {exc}", file=sys.stderr)
        return 2
    why = unknown_principal(prof, principal)
    if why:
        print(f"harness: {why}", file=sys.stderr)
        return 2
    build = prof.estate()
    names, sets = choose_arms(args.arms), choose_sets(args.sets, build, setfiles.declared(prof.paths()["pack"]), prof.paths()["pack"])
    lacking = [f"{s}.json" for s in sets if not (build / f"{s}.json").is_file()]
    if lacking:
        print(f"harness: no {', '.join(lacking)} in {build}: make golden writes the question sets from the warehouses on disk "
              "(make estate, if it has none)", file=sys.stderr)
        return 2
    items = [i.strip() for i in args.items.split(",") if i.strip()] if args.items else None
    try:
        eval_concurrency()
    except ValueError as exc:
        print(f"harness: {exc}", file=sys.stderr)
        return 2
    try:
        eng = Engine.serving(prof)
    except GraphLocked as exc:
        print(f"harness: {exc}", file=sys.stderr)
        return 2
    try:
        selection = {k: v for k, v in {"run_id": run_id, "reuse": reuse}.items() if v is not None}
        run_dir = run(prof, Arms(eng), names, sets, args.repeats, principal, items, Path(args.out) if args.out else None,
                      baseline=Path(args.baseline) if args.baseline else None, **selection)
    except (LandingError, ModelSettingError, Unanswered) as exc:
        print(f"harness: {exc}", file=sys.stderr)
        return 2
    finally:
        eng.close()
    summary = json.loads((run_dir / "summary.json").read_text())["sets"]
    for s, by_arm in summary.items():
        print(f"\n{report.SETS.get(s, s)}, passed (mean of {args.repeats})\narm                    within   cross    shelf    abstain  all")
        for arm, a in by_arm.items():
            cells = [a["kinds"].get(k, {}).get("passed") for k in ("within", "cross", "shelf", "abstain")] + [a["all"]["passed"]]
            print(f"{report.label(arm, a['modes']):<22} " + " ".join(f"{(c['mean'] if c else 0):>7.1f} " for c in cells))
    manifest, records, _ = report.load(run_dir)
    print("\n" + "\n".join(report.category_lines(manifest, records)))
    if args.baseline:
        print(f"\nbaseline: {args.baseline}, beside this run in the report")
    print(f"\nreport: {run_dir / 'report.md'}\n        {run_dir / 'report.html'}\nrecords: {run_dir / 'records.jsonl'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
