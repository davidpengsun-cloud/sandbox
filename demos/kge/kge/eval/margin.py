"""The post-load check: does the loaded graph meet its pack's gates, and does it still add what it did at the baseline?

    python3 -m kge.eval.margin [--profile <id>] [--baseline <the client's baseline>] [--repeats 3] [--sets all] [--hash <model_hash>]
    make margin                      # after make graph and make pipeline, beside the Makefile's BASELINE
    make margin HASH=<model_hash>    # a candidate make load loaded, before make release serves it

It is the onboarding's step 7 (issue #40): one verdict on the graph, from one
run of the reference agent's control (graph off) and treatment (graph on).
Against the thresholds the artifact the graph was loaded from holds, gates.json,
the pack's manifest.gates as compiled (so a candidate is held to its own pack's,
never the working pack's and never code's):

  V01  graph on's pass rate on the golden set, per kind, is at least
       golden_min_pass[kind]
  V02  graph on's pass rate less graph off's on the golden set, per kind, is at
       least control_margin[kind]
  V03  the held-out set's passes per kind, graph on and off: reported, never a
       failure
  V04  no graph-on answer, on any set, held-out included, cites a document the
       tier rule may not cite (kge/eval/metrics.py citations: not landed AI-ready,
       gold or silver; an uncertified document never is), each named with its
       question
  V05  drafted units and proposal items have passed business and steward review;
       each reference SQL and worked example cited by a shape is approved in
       the checked pack and set root (F12 and S35)
  V06  each approved worked example replays its checked graph plan and,
       for a mirrored shape, its checked coded plan
  V07  each coupled group declares one stage, and a group that advances
       meets the requested stage for every member. A proposed shape stays at
       specify while its proposal or approvals are held

and, where the profile names a baseline, the no-fall check, below, as #38 built
it. With no baseline (or --baseline '', none given) the gates are checked alone,
and it says the no-fall check was skipped. Without gates, approval checks or a
baseline there is nothing to check against (2). It asks as the profile's asker role and
refuses a baseline recorded as another role. Its verdict, passed or not, with its run and the hash,
is the GATE marker in the graph's folder, beside LOADED, for the store it ran on
(kge/graph/release.py); a load that starts again on the hash takes it out. A check
that cannot check (2) writes none.

The margin is the A/B's own measure of what the graph adds: the reference
agent's treatment (graph on) less its control (graph off) on each score
(kge/eval/report.py, MARGIN): the golden scorer's pass rate, figure correct,
behaviour class, gate first try, tier-correct citations and unsupported numbers,
per set and kind and overall. After a graph load, this runs the two arms through
the harness (kge/eval/harness.py) offline on rules, as the baseline was recorded,
whatever model is configured, and asked as the profile's asker role, on the
profile's graph and sets (kge/pipeline/profile.py: --profile, else PROFILE, else the
registry's default): the graph the client's current pointer names, or with
--hash the graph of that artifact, a candidate make load has loaded and make
release has not served yet, which is checked beside the same baseline while the
API serves the other. The run and its report, with the margin beside the
baseline's, land in the profile's runs (Profile.run_dir) like any other. The
baseline is the client's, a file of the client's own: platform code names none,
so the check takes the one it is given (make margin gives it the Makefile's
BASELINE), else the one the profile points at; given none, and no gates, it says
so and cannot check. A baseline recorded on another profile is another client's
graph and data, and the check will not put this one beside it.

The no-fall check fails, exit 1, naming each set, kind and score whose margin
fell by more than its spread across repeats: the margin's highest less its
lowest across the repeats, in this run or the baseline's, whichever is wider. A
margin the baseline measured that is n/a now (no longer measured: no citation
left to judge, say) fails too. No threshold is set by hand: the tolerance is the
runs' own variance, and on rules the repeats agree, so any fall fails. The pass
rate's margin catches a question that now fails for a reason no other score
sees, such as a certified definition no longer AI-ready. A set is compared only
if it is the one the baseline ran (its name, version and items run); a set that
has changed since is reported by its counts alone. Git history is the record of
how a set changed, and a question set changed without the baseline re-recorded
in the same change fails a commit-time test (tests/unit/test_baselines.py).
A set the baseline did not run is run and reported, new, with nothing
to check it against. It cannot check, exit 2, given neither a baseline nor
gates, or a baseline that it cannot read, or that records no margin on rules, or
that is another profile's or was recorded on another graph store (the baseline's graph.store.engine; record one on
this setup), with gates and a run that leaves out the golden set
they are on, on a profile with no estate or no graph (it says which make target
to run, and never opens a graph that is not there), with a set file that is not
the version the code runs (a golden.json written before golden v2: make golden),
on a graph the pipeline has not filled, while the API holds the graph, or when
no set is the baseline's. Any other error is a 2 as well, named in one line with
where it arose, never a traceback: a check that broke has not found a margin
that fell.

Opens the graph: stop the API first (the graph store lets one process hold it).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import traceback
from pathlib import Path
from typing import NamedTuple

import yaml

from kge.pipeline.settings import ROOT
from kge.services.ask.engine.core import Engine
from kge.compiler import inputs, pack as packs
from kge.eval import approvals, harness, report, sets as setfiles, shapegate, shapescore
from kge.eval.run_golden import TruthCache
from kge.eval.stages import EvidenceArms
from kge.graph.release import mark_gate
from kge.pipeline.envfile import load_env
from kge.pipeline.roles import candidate_roles
from kge.pipeline.profile import ProfileError, resolve
from kge.adapters.graphstore import GraphLocked, store_info
from kge.adapters.warehouse import estate_of

DEMO = ROOT
RECORD = "a new baseline is recorded on rules with make ab, then make baseline RUN=<run_id>"
BASELINE_FIX = ("fix: release records a new baseline on the released graph (or run baseline); "
                "or clear it with setup-client BASELINE=")
GATES = "gates.json"
GOLDEN, HELDOUT = "golden", "heldout"
CONTROL, TREATMENT = report.MARGIN_ARMS


NEEDS = ("baseline", "run_id", "principal", "repeats", "sets", "passed", "items")
SHAPE = {"baseline": str, "run_id": str, "principal": str, "repeats": int, "arms": list,
         **dict.fromkeys(("sets", "passed", "items", "margin", "measures", "graph", "estate"), dict)}
WORDS = {str: "a string", int: "a whole number", list: "a list", dict: "an object"}


def unusable(b) -> str | None:
    """Why this baseline cannot be checked against; None if it can. Its top level is checked here, before any run;
    anything deeper the check cannot read is a 2 all the same (main)."""
    if not isinstance(b, dict):
        return f"it is not a baseline, which is a JSON object; {RECORD}"
    lacks = [k for k in NEEDS if b.get(k) in (None, "")]
    if lacks:
        return f"it is not a baseline: it has no {', '.join(lacks)}; {RECORD}"
    wrong = [f"{k} is not {WORDS[t]}" for k, t in SHAPE.items() if b.get(k) is not None and not isinstance(b[k], t)]
    if not wrong and not all(isinstance(a, dict) and isinstance(a.get("arm"), str) for a in b.get("arms") or []):
        wrong = ["arms holds an entry that is not an object naming its arm"]
    if wrong:
        return f"it is not a baseline: {', '.join(wrong)}; {RECORD}"
    if not b.get("margin"):
        return f"B02 the baseline has nothing comparable: the baseline records no margin; {BASELINE_FIX}"
    modes = {a["arm"]: a.get("mode") for a in b.get("arms") or []}
    off = [f"{arm} on {modes.get(arm) or 'nothing'}" for arm in report.MARGIN_ARMS if modes.get(arm) != "rules"]
    if off:
        return (f"the baseline's agent arms did not both run on rules ({', '.join(off)}); the check runs on rules and "
                f"compares like with like; {RECORD}")
    return None


def missing(profile, sets: list[str], *, candidate: setfiles.Candidate | None = None) -> str | None:
    """What the check needs of the profile and it lacks, and what makes it; None if nothing. Checked before the graph is
    opened: opening a graph that is not there makes an empty one, which make margin would then take for a loaded graph.
    Which warehouses the estate must hold is the graph's to say (its units, the client's); the engine names any it lacks
    when it opens them. An estate with its warehouses and not a set file, one made before the set was, needs only make
    golden."""
    estate = profile.estate()
    set_root = candidate.sets if candidate is not None else estate
    held = [] if estate_of(profile).present() else [f"{profile.warehouses.name}/"]
    files = [f"{s}.json" for s in sets if not (set_root / f"{s}.json").is_file()]
    if held:
        return f"no estate in {estate} ({', '.join(held + files)}): make estate, then make graph and make pipeline"
    if files:
        if candidate is not None:
            return (f"no {', '.join(files)} in the candidate's set root {set_root}: "
                    "a candidate holds a snapshot of every set its pack declares")
        return f"no {', '.join(files)} in {set_root}: make golden writes the question sets from the warehouses on disk"
    try:
        graph = profile.graph_path()
    except ProfileError as exc:
        return str(exc)
    if not graph.exists():
        if profile.pinned is not None:
            return f"no graph {graph}: make load HASH={profile.pinned} loads it"
        return f"no graph {graph}: make graph, then make pipeline"
    return None


class CannotCheck(Exception):
    """Something the check needs that it cannot read, and why: a 2, never the 1 of a check that failed."""


class Check(NamedTuple):
    """One post-load check (V01 to V07): its rule, the kind of question it is on (None where it is not per kind),
    whether it passed (None: reported, or not measured, never gated), its line and the set it checks (None: all sets)."""
    rule: str
    kind: str | None
    ok: bool | None
    line: str
    set: str | None = None


def thresholds(prof) -> dict | None:
    """The post-load gates of the artifact whose graph prof names: its gates.json, the pack's manifest.gates as compiled.
    None if it holds none (a pack that declares none, an artifact compiled before there were any, or nothing released).
    CannotCheck if its manifest lists them and the file is not the one it hashed."""
    h = prof.model_hash()
    if h is None:
        return None
    folder = prof.artifacts / prof.client / h
    try:
        listed = json.loads((folder / "manifest.json").read_text()).get("files") or {}
    except (OSError, ValueError, AttributeError):
        return None
    if GATES not in listed:
        return None
    try:
        data = (folder / GATES).read_bytes()
    except OSError:
        raise CannotCheck(f"the artifact {folder} lists {GATES} and does not hold it: make compile writes it again") from None
    if hashlib.sha256(data).hexdigest() != listed[GATES]:
        raise CannotCheck(f"{folder / GATES} is not the file its manifest hashed: make compile writes it again")
    return json.loads(data)


def drafted(prof) -> list[dict] | None:
    """The artifact's review metadata, or None for artifacts made before onboarding drafts existed."""
    h = prof.model_hash()
    if h is None:
        return None
    path = prof.artifacts / prof.client / h / "drafts.json"
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise CannotCheck(f"cannot read {path}: {exc}") from None
    if not isinstance(value, dict) or value.get("format") != 1 or not isinstance(value.get("items"), list):
        raise CannotCheck(f"{path} is not drafts format 1")
    return value["items"]


def percent(x: float) -> str:
    return f"{report.num(round(x * 100, 1))}%"


def v05(draft_items: list[dict], records: list[dict], manifest: dict, gates: dict | None = None) -> tuple[list[dict], list[Check]]:
    """V05(a) unfinished review items; then (b) question coverage and (c) graph-on floor for each drafted unit."""
    waiting = [x for x in draft_items if x.get("state") != "certified"]
    if waiting:
        return waiting, []
    found = []
    units = sorted({x["unit"] for x in draft_items if x.get("kind") == "term"})
    for unit in units:
        terms = {x["id"] for x in draft_items if x.get("unit") == unit and x.get("kind") == "term"}
        questions = [x for x in draft_items if x.get("unit") == unit and x.get("kind") == "question"]
        set_name = f"golden_{unit}_v1"
        covered = {term for q in questions if q.get("set") == f"golden_{unit}" for term in q.get("terms", [])}
        ok = set_name in manifest.get("sets", {}) and terms <= covered
        found.append(Check("V05", None, ok, f"V05 {unit}: {set_name} has at least one question per drafted term: "
                           + ("passed" if ok else "failed"), set_name))
        by_kind = sorted({r["kind"] for r in records if r["set"] == set_name and r["arm"] == TREATMENT})
        floor_ok, details = bool(by_kind), []
        for kind in by_kind:
            rows = [r for r in records if r["set"] == set_name and r["arm"] == TREATMENT and r["kind"] == kind]
            rate = sum(bool(r["ok"]) for r in rows) / len(rows)
            least = max(0.8, (gates or {}).get("golden_min_pass", {}).get(kind, 0))
            floor_ok &= rate >= least - report.EPS
            details.append(f"{kind} {percent(rate)} (at least {percent(least)})")
        found.append(Check("V05", None, floor_ok, f"V05 {set_name}: graph on {'; '.join(details) or 'ran no questions'}: "
                           + ("passed" if floor_ok else "failed"), set_name))
    return [], found


def _proposal_reviews(prof) -> list[tuple[str, dict, list[str]]]:
    """Each proposal for this exact candidate and its items still waiting for authorized review."""
    h = prof.model_hash()
    if h is None:
        return []
    from kge.pipeline.access import accepts_drafts
    from kge import packstore

    store = packstore.for_profile(prof)
    prop_names = [n for n in store.list("proposals") if n.endswith("/proposal.yaml")]
    local_root = prof.clients / prof.client / "proposals"
    if not prop_names and local_root.is_dir():
        prop_names = [f"proposals/{p.parent.name}/proposal.yaml" for p in sorted(local_root.glob("*/proposal.yaml"))]
    if not prop_names:
        return []

    roles = candidate_roles(prof, h)

    out = []
    for name in sorted(prop_names):
        try:
            raw = store.read(name) if store.exists(name) else (prof.clients / prof.client / name).read_bytes()
            prop = yaml.safe_load(raw)
        except Exception:
            continue
        if not isinstance(prop, dict) or prop.get("candidate_hash") != h:
            continue
        pid = prop.get("id") or name.split("/")[1]
        items = prop.get("items") or []
        waiting: list[str] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            accepted, certified = item.get("accepted_as"), item.get("certified_as")
            if accepted and not accepts_drafts(roles.get(accepted, {})):
                accepted = None
            if certified and "certification" not in roles.get(certified, {}).get("processes", []):
                certified = None
            if certified and not accepted:
                certified = None
            state = "certified" if certified else "accepted" if accepted else "drafted"
            if state != "certified":
                waiting.append(f"{item.get('id')} ({state})")
        out.append((pid, prop, waiting))
    return out


def v05_proposal(prof, *, reviews=None) -> list[Check]:
    """V05(v) fails while any item of a proposal for this candidate lacks valid acceptance or certification, and, with
    no proposal open for it, while a rejection names it (v05_rejected)."""
    out = []
    reviews = _proposal_reviews(prof) if reviews is None else reviews
    for pid, prop, waiting in reviews:
        items = prop.get("items") or []
        if prop.get("state") == "rejected":
            out.append(Check("V05", None, False, f"V05 proposal {pid}: this candidate was rejected: failed"))
        elif waiting:
            out.append(Check("V05", None, False, f"V05 proposal {pid}: {', '.join(waiting)} not certified: failed"))
        elif items:
            out.append(Check("V05", None, True, f"V05 proposal {pid}: {len(items)} item(s) accepted and certified: passed"))
    return out or v05_rejected(prof, reviews=reviews)


def v05_rejected(prof, *, reviews=None) -> list[Check]:
    """V05 fails for a candidate proposals/_rejected/ names while no proposal is open for it, so a rejected candidate
    never passes its gate."""
    h = prof.model_hash()
    if h is None or (_proposal_reviews(prof) if reviews is None else reviews):
        return []
    from kge import packstore
    from kge.pipeline.objstore import candidate_rejection
    try:
        rejection = candidate_rejection(packstore.for_profile(prof), h)
    except ValueError as exc:
        return [Check("V05", None, False, f"V05 rejected candidate: {exc}: failed")]
    if rejection is None:
        return []
    return [Check("V05", None, False, f"V05 proposal {rejection.get('proposal')}: this candidate was rejected: failed")]


def v05_drafts(pending: list[approvals.PendingApproval]) -> list[Check]:
    """V05(d) holds valid drafts for approval and also refuses invalid or missing evidence."""
    drafts = [item for item in pending if item.draft]
    invalid = [item for item in pending if not item.draft]

    def details(items):
        return '; '.join(f"{d.rule} {d.where} ({d.id}, for {', '.join(d.shapes)})" for d in items)

    if not pending:
        return [Check('V05', None, True, "V05 drafts: every reference SQL and worked example the pack's shapes cite is approved: passed")]
    out = []
    if drafts:
        out.append(Check('V05', None, False,
                         f'V05 drafts: {len(drafts)} not approved, so the gate holds until a person approves each: {details(drafts)}: failed'))
    if invalid:
        out.append(Check('V05', None, False, f'V05 approval evidence: invalid or unavailable: {details(invalid)}: failed'))
    return out


def _declared_shapes(data: dict) -> dict[str, dict]:
    shapes = data.get('shapes')
    if not isinstance(shapes, list):
        return {}
    return {shape['id']: shape for shape in shapes if isinstance(shape, dict) and isinstance(shape.get('id'), str)}


def v07_held(data: dict, approvals_held: bool, reviews) -> list[Check]:
    """A shape in a held proposal stays at specify and introduces no coded replacement."""
    shapes = _declared_shapes(data)
    out = []
    until = 'until the proposal is accepted, its reference SQL and worked examples approved, and certified'
    for pid, prop, waiting in reviews:
        if not waiting and not approvals_held:
            continue
        for item in prop.get('items') or []:
            if not isinstance(item, dict) or item.get('section') != 'shapes':
                continue
            named = item.get('shape')
            sid = named.get('id') if isinstance(named, dict) else str(item.get('id') or '').removeprefix('shape:')
            row = shapes.get(sid) if isinstance(sid, str) else None
            label = sid or item.get('id')
            if row is None:
                line = f'{label} is not a shape the candidate declares'
            elif row.get('replaces'):
                line = f"{sid} replaces {row['replaces']}; a proposed shape is born in the graph and names no coded builder"
            elif row.get('stage') != 'specify':
                line = f"{sid} declares {row.get('stage')}; a proposed shape stays at specify {until}"
            else:
                out.append(Check('V07', None, None, f'V07 proposal {pid}: {sid} held at specify {until}: reported'))
                continue
            out.append(Check('V07', None, False, f'V07 proposal {pid}: {line}: failed'))
    return out


def _artifact_pack_hash(prof, model_hash: str) -> str:
    """Read the pack digest from the graph model covered by the loaded artifact's identity."""
    folder = prof.artifacts / prof.client / model_hash
    manifest = json.loads((folder / 'manifest.json').read_text())
    files = manifest['files']
    listing = ''.join(f'{files[name]}  {name}\n' for name in sorted(files)).encode()
    path = 'graph-model.yaml'
    data = (folder / path).read_bytes()
    if (manifest.get('model_hash') != model_hash or hashlib.sha256(listing).hexdigest() != model_hash
            or hashlib.sha256(data).hexdigest() != files[path]):
        raise ValueError('artifact identity does not match the loaded graph')
    return yaml.safe_load(data)['pack']['hash']


def _snapshot_problem(prof, candidate: setfiles.Candidate | None, reviews) -> str | None:
    """Check the paths, input declarations and learnable set digests recorded when the proposal was built."""
    root = (prof.clients / prof.client).resolve()
    if candidate is not None and candidate.pack.is_relative_to(root):
        parts = candidate.pack.relative_to(root).parts
        if len(parts) == 3 and parts[0] == 'proposals' and not any(pid == parts[1] for pid, _, _ in reviews):
            return f'proposal {parts[1]} has no review tied to the loaded artifact'
    for pid, proposal, _ in reviews:
        shapes = [item for item in proposal.get('items') or [] if isinstance(item, dict) and item.get('section') == 'shapes']
        if not shapes and (candidate is None or 'inputs' not in proposal):
            continue
        try:
            snapshot = proposal['inputs']
            if (candidate is None or snapshot['pack'] != candidate.pack.relative_to(root).as_posix()
                    or snapshot['set_root'] != candidate.sets.relative_to(root).as_posix()):
                return f'proposal {pid} requires its recorded candidate pack and set root'
            if shapes or 'declared_sets' in snapshot:
                if 'declared_sets' not in snapshot:
                    return f'proposal {pid} has no recorded input declarations. Rebuild and recheck it before granting approval credit'
                declared = inputs.read_declared(candidate.pack)
                if declared is None or list(declared.sets) != snapshot['declared_sets']:
                    return f'proposal {pid} declared candidate sets differ from its recorded snapshot'
                if declared.fixture != snapshot['fixture']:
                    return f'proposal {pid} declared candidate fixture differs from its recorded snapshot'
            digests = snapshot['sets']
            if not isinstance(digests, dict) or any(item['set']['stem'] not in digests for item in shapes):
                return f'proposal {pid} does not record its candidate set digests'
            unrecorded = [path.stem for path in candidate.sets.glob('*.json')
                          if not setfiles.is_heldout(path.stem) and path.stem not in digests]
            if unrecorded:
                return f"proposal {pid} has unrecorded candidate sets {', '.join(sorted(unrecorded))}"
            for stem, digest in sorted(digests.items()):
                if not isinstance(stem, str) or not inputs.STEM.fullmatch(stem):
                    return f'proposal {pid} has an invalid candidate set name'
                if not setfiles.is_heldout(stem):
                    path = setfiles.shape_path(candidate.sets, stem, isolated=True)
                    if path is None or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                        return f'proposal {pid} candidate set {stem} differs from its recorded snapshot'
        except (OSError, KeyError, TypeError, ValueError):
            return f'proposal {pid} has an unavailable or invalid candidate snapshot'
    return None


def _scored_approval_content(row: dict) -> bool:
    """A platform shape can carry client-supplied tests and examples too."""
    if row.get('defined_in') == 'pack':
        return True
    return row.get('defined_in') == 'platform' and bool(row['tests'].get('phrasings') or row['tests']['apart']
                                                        or row['examples']['of'] or row['examples']['drafts'])


def post_load(gates: dict | None, records: list[dict], manifest: dict) -> list[Check]:
    """V01 and V02 on the golden set, per kind the gates name (none without gates), then V03 and V04: each a Check."""
    gates, out = gates or {}, []
    summary, margins = report.summarise(records), report.margins(records)
    described = manifest.get("sets") or {}

    def named(s: str) -> str:
        v = (described.get(s) or {}).get("version")
        return f"{s} {v}" if v else s

    def ids(arm: str, kind: str, ok: bool) -> list[str]:
        return list(dict.fromkeys(r["id"] for r in records if (r["set"], r["arm"], r["kind"]) == (GOLDEN, arm, kind) and bool(r["ok"]) == ok))

    on = (summary.get(GOLDEN) or {}).get(TREATMENT) or {"kinds": {}}
    for kind in [k for k in report.KINDS if k in (gates.get("golden_min_pass") or {})]:
        least, g = gates["golden_min_pass"][kind], on["kinds"].get(kind)
        head = f"V01 {named(GOLDEN)}, {report.KINDS[kind]}"
        if g is None:
            out.append(Check("V01", kind, None, f"{head}: no item of this kind, not measured", GOLDEN))
            continue
        rate = g["passed"]["mean"] / g["of"]
        ok = rate >= least - report.EPS
        line = f"{head}: graph on passed {report.num(g['passed']['mean'])} of {g['of']} ({percent(rate)}), at least {percent(least)}: "
        out.append(Check("V01", kind, ok, line + ("passed" if ok else f"failed, graph on failed {', '.join(ids(TREATMENT, kind, False))}"), GOLDEN))
    for kind in [k for k in report.KINDS if k in (gates.get("control_margin") or {})]:
        least, m = gates["control_margin"][kind], ((margins.get(GOLDEN) or {}).get(kind) or {}).get("pass_rate")
        head = f"V02 {named(GOLDEN)}, {report.KINDS[kind]}"
        if m is None:
            out.append(Check("V02", kind, None, f"{head}: no item of this kind, not measured", GOLDEN))
            continue
        ok = m["mean"] >= least - report.EPS
        line = f"{head}: graph on less graph off, {report.gap(m['mean'], 'rate')}, at least {report.gap(least, 'rate')}: "
        why = [f"graph on failed {', '.join(x)}" for x in [ids(TREATMENT, kind, False)] if x] + \
              [f"graph off passed {', '.join(x)}" for x in [ids(CONTROL, kind, True)] if x]
        out.append(Check("V02", kind, ok, line + ("passed" if ok else ", ".join(["failed", *(["; ".join(why)] if why else [])])), GOLDEN))
    held_sets = [s for s in summary if setfiles.is_heldout(s)]
    if held_sets:
        def cells(a: dict) -> str:
            return ", ".join(f"{report.KINDS.get(k, k)} {report.num(g['passed']['mean'])} of {g['of']}" for k, g in a["kinds"].items()
                             if k != "all")
        for hs in held_sets:
            held = summary[hs]
            arms = [f"{label} {cells(held[arm])}" for arm, label in ((TREATMENT, "graph on passed"), (CONTROL, "graph off")) if arm in held]
            out.append(Check("V03", None, None, f"V03 {named(hs)}, held-out: {'; '.join(arms)}: reported, never gated", hs))
    else:
        out.append(Check("V03", None, None, "V03 no held-out set ran: nothing to report"))
    cited: dict[tuple[str, str], tuple[str, list[str]]] = {}
    for r in records:
        off = ((r.get("measures") or {}).get("citations") or {}).get("off_tier") or []
        if r["arm"] == TREATMENT and off:
            docs = cited.setdefault((r["set"], r["id"]), (r.get("question") or "", []))[1]
            docs.extend(d for d in off if d not in docs)
    if not cited:
        out.append(Check("V04", None, True, "V04 every set, held-out included: no graph-on answer cites an uncertified or off-tier "
                                            "document: passed"))
    for (s, qid), (question, docs) in cited.items():
        out.append(Check("V04", None, False, f"V04 {s} {qid}, {question}: graph on cites {report.words(docs)}, which certification "
                                             "did not land AI-ready gold or silver: failed", s))
    return out


def chunks(eng: Engine) -> int:
    return int(eng.g.q("MATCH (c:Chunk) RETURN count(c) AS n")[0]["n"])


def counts(summary: dict, b: dict, s: str) -> list[str]:
    """A changed set's counts: each agent arm's passes per kind, at the baseline and now."""
    out = []
    for arm in report.MARGIN_ARMS:
        now, then = (summary.get(s) or {}).get(arm), (b.get("passed") or {}).get(s, {}).get(arm) or {}
        if now:
            cells = [f"{k} {report.num(then[k]) if k in then else '-'} → {report.num(g['passed']['mean'])}" for k, g in now["kinds"].items()]
            out.append(f"  {arm:<10} " + ", ".join(cells))
    return out


def set_outcomes(manifest: dict, gaps: dict, checks: list[Check]) -> dict[str, str]:
    outcomes = {name: "passed" for name in manifest.get("sets", {})}
    for row in gaps.get("fell", []):
        if row.get("set") in outcomes:
            outcomes[row["set"]] = "fell"
    for check in checks:
        if check.ok is not False:
            continue
        if check.set in outcomes:
            outcomes[check.set] = "fell"
        elif check.rule in ("V01", "V02") and GOLDEN in outcomes:
            outcomes[GOLDEN] = "fell"
        elif check.rule in ("V04", "V05"):
            for name in outcomes:
                outcomes[name] = "fell"
    return outcomes


def main(argv: list[str] | None = None) -> int:
    """The check, with any error it did not foresee a 2, named with where it arose and no traceback: a check that broke
    has not found a margin that fell, and a CI step must not read it as one. argparse's own exits stand (--help, 0)."""
    try:
        return check(argv)
    except Exception as exc:
        tb, at = traceback.extract_tb(exc.__traceback__), ""
        if tb:
            f = Path(tb[-1].filename)
            at = f" (at {f.relative_to(DEMO) if f.is_relative_to(DEMO) else f}:{tb[-1].lineno})"
        print(f"margin: cannot check: {type(exc).__name__}: {exc}{at}; if the baseline is at fault, {RECORD}", file=sys.stderr)
        return 2


def shape_report(eng, prof, build, principal, cache: TruthCache | None = None, *, candidate: setfiles.Candidate | None = None,
                 declared_sets: list[str] | None = None):
    """Additive candidate test evidence, with live counts from the currently served release."""
    scoring = {"cache": cache} if cache is not None else {}
    with eng.g.as_roles():
        rows = shapescore.score(eng, shapescore.declared(eng), candidate.sets if candidate is not None else build, principal,
                                declared_sets=declared_sets, isolated=candidate is not None, **scoring)
    live = shapescore.live(prof, rows)
    return [{**row, 'live': live[row['id']]} for row in rows]


def v06(rows: list[dict]) -> list[Check]:
    """Judge the single worked-example replay already recorded by shape scoring."""
    examples = sum(row['examples']['of'] for row in rows)
    drafts = sum(row['examples']['drafts'] for row in rows)
    failed = [Check('V06', None, False, f"V06 {row['id']}, worked example {item['id']}: {item['why']}: failed")
              for row in rows for item in row['examples']['failed']]
    draft_note = f'{drafts} draft worked example(s) not replayed' if drafts else ''
    if failed:
        return failed + ([Check('V06', None, None, f'V06 {draft_note}: reported')] if drafts else [])
    if examples:
        note = f', {draft_note}' if drafts else ''
        return [Check('V06', None, True, f'V06 {examples} approved worked example(s) replayed{note}: passed')]
    return [Check('V06', None, None, f'V06 {draft_note}: reported' if drafts else 'V06 no worked example: nothing to replay')]


def check(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", help="the profile whose graph to check (default: PROFILE, else the registry's default)")
    ap.add_argument("--baseline", help="the client's baseline to check against (default: the profile's; '' for none; make margin "
                                       "passes the Makefile's BASELINE)")
    ap.add_argument("--repeats", type=int, default=3, help="how many times each arm runs each set")
    ap.add_argument("--sets", default="all", help="all sets declared by the pack (file discovery for older packs), or a comma list of them")
    ap.add_argument("--out", help="the folder the run lands in (default: runs/ in the profile's run state)")
    ap.add_argument("--hash", help="the graph of this artifact's model hash, a candidate make load loaded (default: the one the "
                                   "client's current pointer names)")
    ap.add_argument("--pack", type=Path, help="candidate pack folder; requires --sets-root")
    ap.add_argument("--sets-root", type=Path, help="candidate question-set folder; requires --pack")
    args = ap.parse_args(argv)
    if (args.pack is None) != (args.sets_root is None):
        ap.error("--pack and --sets-root go together: a candidate's pack and its set root")
    if args.pack is not None and not args.hash:
        ap.error("--pack and --sets-root check a candidate: give its --hash")
    if args.repeats < 1:
        ap.error("--repeats must be 1 or more")
    load_env()
    try:
        prof = resolve(args.profile)
        if args.hash:
            prof = prof.at(args.hash)
    except ProfileError as exc:
        print(f"margin: {exc}", file=sys.stderr)
        return 2
    candidate = setfiles.Candidate(args.pack.resolve(), args.sets_root.resolve()) if args.pack is not None else None
    if candidate is not None:
        if not candidate.pack_file.is_file():
            print(f"margin: no candidate pack {candidate.pack_file}", file=sys.stderr)
            return 2
        if candidate.pack.name != prof.client:
            print(f"margin: the candidate pack {candidate.pack} is not client {prof.client}'s", file=sys.stderr)
            return 2
        if not candidate.sets.is_dir():
            print(f"margin: no candidate set root {candidate.sets}", file=sys.stderr)
            return 2
        for file in sorted(candidate.sets.glob('*.json')):
            if setfiles.set_path(candidate.sets, file.stem, isolated=True) is None:
                print(f'margin: candidate set {file.name} does not resolve within its snapshot root', file=sys.stderr)
                return 2
    selection = {"candidate": candidate} if candidate is not None else {}
    pack_file = candidate.pack_file if candidate is not None else prof.paths()["pack"]
    pack = (packs.read(pack_file.parent.parent, pack_file.parent.name, lock=False, upgrade_reviews=False)
            if pack_file.is_file() else None)
    data = pack.data if pack is not None else {}
    shape_sections = approvals.declares_shapes(data)
    try:
        gates = thresholds(prof.pin())
        draft_items = drafted(prof.pin())
    except CannotCheck as exc:
        print(f"margin: cannot check: {exc}", file=sys.stderr)
        return 2
    if draft_items is not None:
        waiting, _ = v05(draft_items, [], {}, gates)
        if waiting:
            words = ", ".join(f"{x.get('id')} ({x.get('state')})" for x in waiting)
            line = f"V05 drafted items: {len(waiting)} not certified: {words}: failed"
            print(f"  {line}")
            graph, model_hash = prof.graph_path(), prof.model_hash()
            mark_gate(graph, {"passed": False, "run_id": None, "model_hash": model_hash, "lines": [line]})
            return 1
    given = args.baseline if args.baseline is not None else prof.baseline
    if not given and gates is None and draft_items is None and not shape_sections:
        print(f"margin: no baseline given: --baseline <file>, the client's A/B baseline, as make margin passes the Makefile's "
              f"BASELINE; profile {prof.id} points at none, and the artifact it checks holds no gates (the pack's manifest.gates): "
              "nothing to check against", file=sys.stderr)
        return 2
    build, b, path = candidate.sets if candidate is not None else prof.estate(), None, None
    if given:
        path = Path(given)
        if not path.is_file():
            print(f"margin: no baseline {path}; {RECORD}", file=sys.stderr)
            return 2
        try:
            b = json.loads(path.read_text())
        except (OSError, ValueError) as exc:
            print(f"margin: cannot read the baseline {path}: {exc}; {RECORD}", file=sys.stderr)
            return 2
        why = unusable(b)
        if why:
            print(f"margin: cannot check against {path}: {why}", file=sys.stderr)
            return 2
        if b.get("profile") != prof.id:
            whose = f"it is profile {b['profile']}'s baseline" if b.get("profile") else "it records no profile"
            print(f"margin: B02 the baseline has nothing comparable: {whose}, and this process serves profile {prof.id}; "
                  f"each profile is put beside its own; {BASELINE_FIX}", file=sys.stderr)
            return 2
        apart = report.store_apart(b, store_info().get("engine"))
        if apart:
            print(f"margin: B02 the baseline has nothing comparable: {apart}; {BASELINE_FIX}", file=sys.stderr)
            return 2
    try:
        principal = prof.asking()
    except ProfileError as exc:
        print(f"margin: {exc}", file=sys.stderr)
        return 2
    try:
        sets = harness.choose_sets(args.sets, build, setfiles.declared(pack_file, **selection), pack_file, **selection)
    except (SystemExit, ValueError) as exc:
        print(f"margin: {str(exc).removeprefix('harness: ')}", file=sys.stderr)
        if not estate_of(prof).present():
            print("margin: make estate, then make graph and make pipeline, then make margin", file=sys.stderr)
        return 2
    if gates and (gates.get("golden_min_pass") or gates.get("control_margin")) and GOLDEN not in sets:
        print(f"margin: cannot check the pack's gates: they are on the golden set, which --sets {args.sets} leaves out; run it "
              "with all the sets, or with golden among them", file=sys.stderr)
        return 2
    why = missing(prof, sets, **selection)
    if why:
        print(f"margin: {why}, then make margin", file=sys.stderr)
        return 2
    try:
        eng = Engine.candidate(prof)
    except (GraphLocked, FileNotFoundError) as exc:
        print(f"margin: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        if "does not exist" in str(exc):
            print(f"margin: the graph {prof.graph_path()} was never loaded: make graph, then make pipeline, then make margin",
                  file=sys.stderr)
        elif "no client domain" in str(exc):
            print(f"margin: {exc}, then make pipeline, then make margin", file=sys.stderr)
        else:
            raise
        return 2
    declared_sets, approval_problem = None, None
    try:
        if b is not None and b["principal"] not in candidate_roles(prof, prof.model_hash()):
            print(f"margin: B01 the role it asked as no longer exists: {b['principal']}; {BASELINE_FIX}", file=sys.stderr)
            return 2
        if b is not None and b["principal"] != principal:
            print(f"margin: B01 the baseline's role {b['principal']} differs from the profile's asker role {principal}; "
                  f"{BASELINE_FIX}", file=sys.stderr)
            return 2
        if not chunks(eng):
            print("margin: the graph holds no chunks, so the treatment has nothing to cite: make pipeline fills it after "
                  "make graph, then make margin", file=sys.stderr)
            return 2
        cur, graph, model_hash = prof.current(), eng.profile.graph_path(), eng.profile.model_hash()
        which = ("the candidate" if cur is None or cur.name != model_hash else "current") + f", the graph of {model_hash}"
        none = "none given (BASELINE=)" if prof.baseline is not None else f"profile {prof.id} names none"
        beside = f"beside {path} ({b['baseline']}, run {b['run_id']})" if b is not None else f"with no baseline: {none}"
        if candidate is not None:
            beside += f", its pack {candidate.pack} and set root {candidate.sets}"
        print(f"margin: the agent's control (graph off) and treatment (graph on), on rules, {args.repeats} repeat"
              f"{'s' if args.repeats != 1 else ''} of {', '.join(sets)}, asked as {principal}, on {which}, {beside}")
        truth = TruthCache()
        run_dir = harness.run(prof, EvidenceArms(eng, llm=None), list(report.MARGIN_ARMS), sets, args.repeats, principal,
                              out=Path(args.out) if args.out else None, baseline=path, cache=truth, **selection)
        if shape_sections:
            try:
                declared_sets = setfiles.declared_files(pack_file, **selection)
            except (OSError, ValueError):
                approval_problem = 'the set declarations could not be read'
        scoring = {'declared_sets': declared_sets} if declared_sets is not None else {}
        shape_rows = shape_report(eng, prof, build, principal, truth, **selection, **scoring)
    except shapescore.CannotScore as exc:
        print(f'margin: cannot check: {exc}', file=sys.stderr)
        return 2
    finally:
        eng.close()
    manifest, records, _ = report.load(run_dir)
    pin = prof.at(model_hash)
    loaded_shapes = {row['id'] for row in shape_rows if row.get('defined_in') == 'pack'}
    missing_shapes = loaded_shapes - _declared_shapes(data).keys()
    proposal_checks = []
    if shape_sections or any(_scored_approval_content(row) for row in shape_rows):
        reviews = _proposal_reviews(pin)
        proposal_checks.extend(v05_proposal(pin, reviews=reviews))
        if missing_shapes:
            approval_problem = f"no pack declaration for loaded shapes {', '.join(sorted(missing_shapes))}"
        elif not shape_sections or pack.findings:
            approval_problem = 'the loaded shapes have no readable pack approval declarations'
        if approval_problem is None:
            try:
                if manifest['graph']['artifact'] != model_hash or pack.hash != _artifact_pack_hash(pin, model_hash):
                    approval_problem = 'the pack differs from the loaded artifact. Compile and load the selected pack again'
            except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
                approval_problem = 'the pack identity of the loaded artifact is unavailable or invalid'
        if approval_problem is None:
            approval_problem = _snapshot_problem(pin, candidate, reviews)
        pending = []
        if approval_problem is None:
            pending = approvals.pending(data, build, declared_sets, isolated=candidate is not None)
            proposal_checks.extend(v05_drafts(pending))
            counts_by_shape = approvals.counts(pending)
            shape_rows = [{**row, 'drafts': counts_by_shape.get(row['id'], {'items': 0, 'examples': 0})} for row in shape_rows]
        else:
            proposal_checks.append(Check('V05', None, False, f'V05 approval evidence: {approval_problem}: failed'))
        proposal_checks.extend(v07_held(data, bool(approval_problem or pending), reviews))
    else:
        proposal_checks.extend(v05_proposal(pin))
    (run_dir / 'shapes.json').write_text(json.dumps({'format': 1, 'run_id': manifest['run_id'], 'model_hash': model_hash,
                                                   'shapes': shape_rows}, sort_keys=True, indent=2) + '\n')
    found = post_load(gates, records, manifest)
    if draft_items is not None:
        _, draft_checks = v05(draft_items, records, manifest, gates)
        found.extend(draft_checks)
    found.extend(proposal_checks)
    found.extend(v06(shape_rows))
    found.extend(Check('V07', None, ok, line) for ok, line in shapegate.v07(prof, shape_rows))
    print()
    if gates:
        print(f"The post-load checks, against the thresholds the artifact holds ({GATES}, the pack's manifest.gates):")
    else:
        print(f"The post-load checks: the artifact holds no gates ({GATES}, the pack's manifest.gates), so V01 and V02 have no "
              "thresholds to check:")
    for c in found:
        print(f"  {c.line}")
    print('Question shapes, scored on both rules planners against approved reference SQL (reported):')
    print('\n'.join(shapescore.lines(shape_rows)))
    print()
    if b is None:
        why = "no baseline given (BASELINE=)" if prof.baseline is not None else f"profile {prof.id} names no baseline"
        print(f"no-fall check: skipped, {why} to put the margin beside ({RECORD}); the pack's gates are checked alone")
        got = {"compared": {}, "changed": {}, "new": [], "gone": [], "fell": []}
    else:
        got = report.margin_beside(manifest, report.margins(records), b)
    summary = report.summarise(records)
    for s in got["compared"]:
        print(f"{s} {manifest['sets'][s]['version']}: the baseline's set; its margin, {len(report.MARGIN)} scores per kind and "
              "overall, is put beside the baseline's")
    for s, reason in got["changed"].items():
        print(f"{s}: not compared, {reason.replace('`', '')}. Its counts, passed at the baseline → now:")
        print("\n".join(counts(summary, b, s)))
    for s in got["new"]:
        print(f"{s}: new since the baseline, with nothing to put beside it")
    for s in got["gone"]:
        print(f"{s}: in the baseline and not run here, so not checked")
    report_md = run_dir / "report.md"
    failed = [c for c in found if c.ok is False]
    if b is not None and not got["compared"]:
        print(f"\nmargin: B02 the baseline has nothing comparable: no set that ran is the one the baseline ran; {BASELINE_FIX}"
              f"\nreport: {report_md}", file=sys.stderr)
        return 2
    passed = not got["fell"] and not failed
    mark_gate(graph, {"passed": passed, "run_id": manifest["run_id"], "model_hash": model_hash,
                      "sets": set_outcomes(manifest, got, found), "shapes": shapescore.gate_rows(shape_rows)})
    from kge.eval.stages import keep_pre
    keep_pre(prof.at(model_hash), run_dir, passed, **selection)
    said = f"GATE: {graph.parent / 'GATE'}: {'passed' if passed else 'failed'}, run {manifest['run_id']}\nreport: {report_md}"
    if got["fell"]:
        print(f"\nFAILED: {report.fell_head(got['fell'])}:")
        for row in got["fell"]:
            print("  " + report.fell_line(row))
        lost = ", or an arm no longer has the score at all" if any(r["now"] is None for r in got["fell"]) else ""
        print("\nOn each score and kind above, the treatment (graph on) adds less over the control (graph off) than it did at "
              f"the baseline{lost}. Look at what this load, or the code that reads it, changed: a certified mapping, a join, a "
              "no-join fact, a definition, or a document's tier or AI-ready flag. Look too for a steward decision the runtime "
              "overlay keeps: the sets expect a graph with none, so once the walkthrough accepts the Digital Engagement Score, "
              "G041 and H014 no longer route it to the steward, through every make graph and make pipeline, until make "
              "reset-overlay sets the decisions aside (then make graph and make pipeline). The report shows which questions "
              f"moved. If the change was meant, {RECORD}.")
    if failed:
        print("\nFAILED: these post-load checks against the pack's gates:")
        for c in failed:
            print(f"  {c.line}")
        print("\nThe graph just loaded does not meet the thresholds its own pack sets: look at what this load changed (a "
              "certified mapping, a join, a no-join fact, a definition, or a document's tier or AI-ready flag); the report shows "
              "each question.")
    if not passed:
        print(said)
        return 1
    if b is not None:
        print(f"\npassed: no margin fell by more than its spread across repeats ({', '.join(got['compared'])})")
    else:
        print()
    checked = [r for r in ("V01", "V02", "V04", "V05", "V06", "V07") if any(c.rule == r and c.ok for c in found)]
    if gates:
        print(f"passed: every post-load check against the pack's gates ({report.words(checked)}; V03 reported)\n{said}")
    else:
        print(f"passed: {report.words(checked)}, and V03 reported; the artifact holds no gates for V01 and V02\n{said}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
