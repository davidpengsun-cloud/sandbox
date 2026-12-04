"""An improvement proposal end to end (#537, #452 acceptance bullet 2): held while its drafts are unapproved, then
accepted, approved and certified, and the onboarding job's checks install both files; or rejected with neither
remaining; and a run that keeps no candidate leaves nothing.

    .venv/bin/python -m pytest tests/unit/test_proposal_end_to_end.py -q

Each case runs the real improvement flow: gather on a planted before run, diagnosis, the template branch, the drafted
candidate tests, the candidate pack written and compiled, its snapshot, the candidate check's cleanup, keep, the
held-out judge and the hand-over. The review is real too: accept, approve, certify and reject. So are the onboarding
job's steps for a certified shape proposal: the reviewed pair staged, compiled, its approval evidence checked as margin
checks it, and published (in the local store the staged pair is the installed one; with STORE_URL the job publishes it
under its lease). Stubs stand in only for the model's template draft, the worked examples drafted on the served graph,
the graph load and pipeline, and the margin run's answers. The pack is a scratch copy of the committed thornbury pack
at meta-model 1.6.0 with a business role added; its own golden items are the planted misses. No question set is added
to the repository and nothing is tied to a sample client's data. Every case runs with the pack store as a local folder
and as objects under STORE_URL.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace

import pytest
import yaml

from kge import packstore
from kge.adapters import appstate
from kge.compiler import compile as compiler, inputs
from kge.estate import onboard
from kge.estate.onboard import review
from kge.eval import approvals, margin, sets as setfiles
from kge.graph import history, release
from kge.improve import abtest, edits, flow, shapetests
from kge.pipeline import lease, objstore
from kge.pipeline.objstore import PENDING_PROPOSAL, REJECTED, candidate_rejection
from kge.pipeline.profile import Profile
from tests.access_fixture import person, seed_access
from tests.unit.test_improve_bounds import PLAN, RECIPE, SHAPE, Stub, template_reply

DEMO = Path(__file__).resolve().parents[2]
CLIENT = "thornbury"
PID = flow.DEFAULT_PROPOSAL_ID
BEFORE_RUN = "20261201T120000Z-aaaaaa"
AFTER_RUN = "20261201T130000Z-bbbbbb"
MISSES = ("T01", "T02", "T03", "T05")
KEPT = "T04"
HELDOUT_QUESTION = "a held-out wording that never reaches a candidate"
SQL = "SELECT SUM(written_premium_usd) FROM ${SCHEMA}.premium"
STEM = edits.set_stem(SHAPE["id"])
TESTS = tuple(f"{SHAPE['id']}-{k:02d}" for k in range(1, 5))
EXAMPLES = tuple(f"{SHAPE['id']}-example-{k:02d}" for k in range(1, 5))
UNIT = "underwriting"
BUSINESS = "business_team"
STEWARD = "claims_steward"
ON = "2026-12-01"
BUSINESS_ROLE = "    - {id: business_team, label: Business, reads: all, processes: [accepting, querying]}\n"


def scratch_pack(root: Path) -> Path:
    """A scratch copy of the committed thornbury pack, its fixture's rows left out, raised to meta-model
    1.6.0 by text with the business role added, and its golden items carrying an approved reference SQL."""
    client = root / "clients" / CLIENT
    shutil.copytree(DEMO / "clients" / CLIENT, client, ignore=shutil.ignore_patterns("data"))
    path = client / "pack.yaml"
    text = path.read_text()
    for old, new in (("meta_model_version: 1.2.0", "meta_model_version: 1.6.0"),
                     ('platform: {meta_model: "^1.2"', 'platform: {meta_model: "^1.6"'),
                     ('schema: {meta_model: "1.2"', 'schema: {meta_model: "1.6"'),
                     ("processes: [drafting, building, improving, querying]}\n",
                      "processes: [drafting, building, improving, querying]}\n" + BUSINESS_ROLE)):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path.write_text(text)
    golden = client / "fixture" / "golden.json"
    items = json.loads(golden.read_text())
    for item in items:
        item.update(reference_sql=SQL, reference_sql_approved_by="Synthetic reviewer", reference_sql_approved_on="2026-01-01")
    golden.write_text(json.dumps(items, indent=1) + "\n")
    return client


def ledger_trace(question: str) -> dict:
    """A run trace whose ledger read a difference over two contexts and applied only the contexts, so the miss is a
    missing_template of signature [difference; context x2]."""
    pieces = [{"kind": "operator", "operation": "difference", "slot": None, "start": 0, "end": 5},
              {"kind": "name", "operation": None, "slot": "context", "start": 6, "end": 13},
              {"kind": "name", "operation": None, "slot": "context", "start": 14, "end": 21}]
    assert len(question) >= 21
    return {"ledger": {"pieces": pieces, "outcome": "result", "applied": [[6, 13], [14, 21]]}}


def plant_before_run(prof) -> None:
    """The served release's rules A/B run: four golden misses sharing one ledger signature, one golden pass, and a
    held-out miss of the same signature."""
    items = json.loads((prof.estate() / "golden.json").read_text())
    run = prof.run_dir() / "runs" / BEFORE_RUN
    run.mkdir(parents=True)
    (run / "manifest.json").write_text(json.dumps({
        "run_id": BEFORE_RUN, "graph": {"artifact": prof.model_hash()}, "arms": [{"arm": "treatment", "mode": "rules"}],
        "sets": {"golden": {"item_sha256": setfiles.item_hashes(items)}, "heldout": {}}}))
    records = [{"set": "golden", "id": i["id"], "arm": "treatment", "ok": i["id"] not in MISSES, "question": i["question"],
                "answer": {"behaviour": "result", "unit": UNIT}, "run_trace": ledger_trace(i["question"])}
               for i in items]
    records.append({"set": "heldout", "id": "H01", "arm": "treatment", "ok": False, "question": HELDOUT_QUESTION,
                    "answer": {"behaviour": "result", "unit": UNIT}, "run_trace": ledger_trace(HELDOUT_QUESTION)})
    (run / "records.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))


def compile_folder(prof, folder: Path) -> str:
    """The compiler's own entry point, in process, on a client folder into the profile's artifacts: the model hash."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        assert compiler.main(["--clients", str(folder.parent), "--client", folder.name, "--out", str(prof.artifacts)]) == 0
    return Path(out.getvalue().split()[-1].rstrip("/")).name


def margin_run(prof, model_hash: str, golden_ok) -> str:
    """The candidate check's stand-in: its run's records, manifest and shape report, the gate marker, and the
    completion lines margin prints."""
    run = prof.run_dir() / "runs" / AFTER_RUN
    run.mkdir(parents=True, exist_ok=True)
    items = json.loads((prof.estate() / "golden.json").read_text())
    (run / "records.jsonl").write_text("".join(
        json.dumps({"set": "golden", "id": i["id"], "arm": "treatment", "ok": golden_ok(i["id"])}) + "\n" for i in items))
    (run / "manifest.json").write_text(json.dumps({"run_id": AFTER_RUN, "graph": {"artifact": model_hash}}))
    (run / "shapes.json").write_text(json.dumps({"format": 1, "run_id": AFTER_RUN, "model_hash": model_hash, "shapes": []}))
    graph = prof.at(model_hash).graph_path()
    graph.parent.mkdir(parents=True, exist_ok=True)
    release.mark_gate(graph, {"passed": False, "run_id": AFTER_RUN, "model_hash": model_hash, "sets": {}})
    return (f"V05 proposal {PID}: drafted items not certified: failed\n"
            f"GATE: {graph.parent / release.GATE}: failed, run {AFTER_RUN}\nreport: {run / 'report.md'}\n")


def approval_checks(prof, model_hash: str, pack: Path, set_root: Path) -> tuple[str | None, list, list, list]:
    """What margin checks of a candidate's approval evidence, on its pack and set root: the snapshot's problem, V05's
    proposal and draft checks, and V07's hold."""
    pin = prof.at(model_hash)
    data = yaml.safe_load((pack / "pack.yaml").read_text())
    reviews = margin._proposal_reviews(pin)
    problem = margin._snapshot_problem(pin, setfiles.Candidate(pack, set_root), reviews)
    pending = approvals.pending(data, set_root, inputs.read_declared(pack).sets, isolated=True)
    return (problem, margin.v05_proposal(pin, reviews=reviews), margin.v05_drafts(pending),
            margin.v07_held(data, bool(problem or pending), reviews))


def checks_job(ns) -> str:
    """The onboarding job's run of a certified shape proposal, as `kge checks` starts it (kge/cli/__init__.py, onboard):
    the reviewed pair staged in its working inputs, compiled (the hash must be the reviewed candidate's), its approval
    evidence checked as margin checks it, then published. In the local store the staged pair is the installed one; with
    STORE_URL the job publishes it under its lease. Its record of the checked inputs follows, as a passing run writes
    it. The graph load and the answers' margin are what the stand-in leaves out."""
    prof = ns.prof
    plan = review.pending_shape_promotion(prof)
    evidence = review.promotion_evidence(plan)
    staged = review.stage_shape_promotion(plan)
    try:
        model_hash = compile_folder(prof, ns.client)
        assert model_hash == plan.model_hash
        problem, proposal, drafts, held = approval_checks(prof, model_hash, plan.pack, plan.sets)
        assert problem is None and [c.ok for c in [*proposal, *drafts]] == [True, True] and held == []
    except BaseException:
        review.restore_staged_promotion(staged)
        raise
    if os.environ.get("STORE_URL"):
        store = objstore.the_store()
        held_lease = lease.take(store, prof.client, "onboard")
        (prof.run_dir() / lease.LEASE_FILE).write_text(json.dumps(asdict(held_lease)))
        review.prepare_shape_promotion(store, prof, evidence, {"hash": model_hash, "gate": {"passed": True}})(b"work")
        lease.release(store, held_lease)
    graph = prof.at(model_hash).graph_path()
    graph.parent.mkdir(parents=True, exist_ok=True)
    pack = (ns.client / "pack.yaml").read_bytes()
    (graph.parent / release.INPUTS).write_text(json.dumps({"model_hash": model_hash,
                                                           "files": {"pack.yaml": hashlib.sha256(pack).hexdigest()}}))
    return model_hash


def tree(root: Path, skip=()) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and not p.relative_to(root).as_posix().startswith(skip)}


@pytest.fixture(params=["folder", "object"])
def lifecycle(tmp_path, monkeypatch, request):
    monkeypatch.setenv("MODEL_PROVIDER", "none")
    monkeypatch.setenv("APP_STATE_BACKEND", "files")
    objects = tmp_path / "objects"
    if request.param == "object":
        monkeypatch.setenv("STORE_URL", str(objects))
    else:
        monkeypatch.delenv("STORE_URL", raising=False)
    client = scratch_pack(tmp_path)
    prof = Profile(CLIENT, CLIENT, tmp_path / "clients", tmp_path / "artifacts", tmp_path / "stores",
                   tmp_path / "landing", tmp_path / "estate" / "warehouses", DEMO / "deploy" / CLIENT / "identities.yaml",
                   None, tmp_path / "profiles.yaml")
    store = packstore.for_profile(prof)
    if request.param == "object":
        for name, data in tree(client).items():
            store.write(name, data)
    seed_access(prof)
    prof.estate().mkdir(parents=True, exist_ok=True)
    shutil.copy(client / "fixture" / "golden.json", prof.estate() / "golden.json")
    plant_before_run(prof)

    ns = SimpleNamespace(prof=prof, client=client, objects=objects / "clients" / CLIENT, golden_ok=lambda i: True,
                         stub=Stub({k: v for k, v in template_reply().items() if k != "plans"}), compiled=[])

    def run_cmd(args, prof_, force_rules=False, ok_codes=(0,)):
        if args[0] == "kge.compiler.compile":
            model_hash = compile_folder(prof_, Path(args[args.index("--clients") + 1]) / args[args.index("--client") + 1])
            ns.compiled.append(model_hash)
            return CompletedProcess(args, 0, f"{prof_.artifacts / prof_.client / model_hash}/\n", "")
        if args[0] == "kge.eval.margin":
            model_hash = args[args.index("--hash") + 1]
            assert Path(args[args.index("--pack") + 1]).name == CLIENT
            return CompletedProcess(args, 1, margin_run(prof_, model_hash, ns.golden_ok), "")
        return CompletedProcess(args, 0, "", "")

    def draft(prof_, edit, questions):
        assert HELDOUT_QUESTION not in questions
        return {question: {"plan": deepcopy(PLAN)} for question in questions}

    monkeypatch.setattr(abtest, "_run_cmd", run_cmd)
    monkeypatch.setattr(shapetests, "_draft", draft)
    ns.before = state_of_pack(ns)
    return ns


def state_of_pack(ns) -> dict[str, bytes]:
    """Every byte of the real pack folder, the estate and the pack store's objects, outside the proposals (the rejected
    candidates' markers under proposals/_rejected/ among them, asserted on their own), the units' review history, and
    the object store's locks."""
    skip = ("proposals/", "units/", ".")
    held = {f"local:{k}": v for k, v in tree(ns.client, skip).items()}
    held.update({f"estate:{k}": v for k, v in tree(ns.prof.estate()).items()})
    if ns.objects.is_dir():
        held.update({f"object:{k}": v for k, v in tree(ns.objects, skip).items()})
    return held


def proposal_files(ns) -> list[str]:
    """Every local file and stored object of any proposal, leaving out the rejected candidates' markers."""
    skip = (REJECTED.removeprefix("proposals/") + "/",)
    found = [f"local:{k}" for k in tree(ns.client / "proposals", skip)] if (ns.client / "proposals").is_dir() else []
    if (ns.objects / "proposals").is_dir():
        found += [f"object:{k}" for k in tree(ns.objects / "proposals", skip)]
    return found


def rejection(ns, model_hash: str) -> dict | None:
    return candidate_rejection(packstore.for_profile(ns.prof), model_hash)


def drafts_shown(ns) -> list[str]:
    return [draft["id"] for draft in onboard.show(ns.prof)["proposal"]["drafts"]]


def run(ns) -> dict:
    return flow.run_improve(ns.prof, llm=ns.stub)["proposal"]


def candidate_of(ns, proposal: dict) -> tuple[Path, Path, dict]:
    pack = ns.client / proposal["inputs"]["pack"]
    return pack, ns.client / proposal["inputs"]["set_root"], yaml.safe_load((pack / "pack.yaml").read_text())


def stored_record(ns) -> dict:
    return yaml.safe_load(packstore.for_profile(ns.prof).read(f"proposals/{PID}/proposal.yaml"))


def refused(status: int, call, *args, **kwargs) -> str:
    with pytest.raises(onboard.OnboardError) as caught:
        call(*args, **kwargs)
    assert caught.value.status == status, caught.value.message
    return caught.value.message


def test_an_unapproved_proposal_is_held_and_its_snapshot_survives_temporary_cleanup(lifecycle):
    ns = lifecycle
    proposal = run(ns)
    assert proposal["id"] == PID and proposal["state"] == "drafted" and proposal["kept"] is True
    model_hash = proposal["candidate_hash"]
    assert ns.compiled == [model_hash]
    assert len(ns.stub.prompts) == 1 and HELDOUT_QUESTION not in ns.stub.prompts[0]
    pack, set_root, data = candidate_of(ns, proposal)
    assert STEM in data["manifest"]["inputs"]["sets"]
    assert {"name": STEM.removesuffix("_v1"), "version": "v1", "items": list(TESTS)} in data["tests"]["sets"]
    assert [s["id"] for s in data["shapes"]] == [SHAPE["id"]] and data["shapes"][0]["stage"] == "specify"
    assert data["recipes"] == [RECIPE]
    assert [t["shape"] for t in data["shape_tests"]] == [SHAPE["id"]]
    assert [e["id"] for e in data["examples"]] == list(EXAMPLES)
    assert all("approved_by" not in e and "approved_on" not in e for e in data["examples"])

    assert sorted(p.name for p in set_root.iterdir()) == ["golden.json", f"{STEM}.json"]
    assert (set_root / "golden.json").read_bytes() == (ns.client / "fixture" / "golden.json").read_bytes()
    document = json.loads((set_root / f"{STEM}.json").read_text())
    golden = {i["id"]: i["question"] for i in json.loads((ns.client / "fixture" / "golden.json").read_text())}
    questions = [golden[i] for i in MISSES]
    assert [i["question"] for i in document["items"]] == questions
    for item in document["items"]:
        assert sorted(item["also_asked_as"]) == sorted(q for q in questions if q != item["question"])
        assert item["reference_sql"] == SQL and "reference_sql_approved_by" not in item
    for path in [*pack.rglob("*"), *set_root.rglob("*"), pack.parent.parent / "proposal.yaml"]:
        if path.is_file():
            assert HELDOUT_QUESTION not in path.read_text(errors="replace")

    store = packstore.for_profile(ns.prof)
    record = stored_record(ns)
    assert [i["id"] for i in record["items"]] == [f"shape:{SHAPE['id']}", f"set:{STEM}"]
    assert store.read(f"proposals/{PID}/sets/{STEM}.json") == (set_root / f"{STEM}.json").read_bytes()
    if ns.objects.is_dir():
        assert (ns.objects / "proposals" / PID / "sets" / f"{STEM}.json").read_bytes() == (set_root / f"{STEM}.json").read_bytes()
        assert (ns.objects / "proposals" / PID / CLIENT / "pack.yaml").read_bytes() == (pack / "pack.yaml").read_bytes()

    problem, proposal_checks, drafts, held = approval_checks(ns.prof, model_hash, pack, set_root)
    assert problem is None
    assert [c.ok for c in proposal_checks] == [False] and f"set:{STEM} (drafted)" in proposal_checks[0].line
    assert [c.ok for c in drafts] == [False] and "8 not approved" in drafts[0].line
    assert all(name in drafts[0].line for name in (*TESTS, *EXAMPLES))
    assert [c.ok for c in held] == [None] and "held at specify" in held[0].line
    with pytest.raises(release.Unreleasable, match="uncertified item"):
        history.review_proposals(ns.prof, model_hash, released_before=False)
    assert drafts_shown(ns) == [*TESTS, *EXAMPLES]
    shown = onboard.show(ns.prof)["proposal"]["drafts"]
    assert shown[0] == {"id": TESTS[0], "kind": "test", "question": questions[0], "reference_sql": SQL}
    assert shown[4] == {"id": EXAMPLES[0], "kind": "worked example", "question": questions[0], "plan": PLAN}

    assert state_of_pack(ns) == ns.before
    assert not (ns.client / "fixture" / f"{STEM}.json").exists() and not (ns.prof.estate() / f"{STEM}.json").exists()
    assert PENDING_PROPOSAL in refused(409, run, ns)


def test_an_accepted_approved_and_certified_proposal_is_installed_by_the_checks_job(lifecycle):
    ns = lifecycle
    proposal = run(ns)
    drafted_hash = proposal["candidate_hash"]
    pack, set_root, _ = candidate_of(ns, proposal)

    onboard.accept(ns.prof, proposal=PID, item="all", as_=person(BUSINESS, CLIENT), on=ON)
    refused(403, onboard.certify, ns.prof, proposal=PID, item="all", as_=person(BUSINESS, CLIENT), on=ON)
    said = refused(409, onboard.certify, ns.prof, proposal=PID, item="all", as_=person(STEWARD, CLIENT), on=ON)
    assert "approve them before certifying" in said and all(name in said for name in (*TESTS, *EXAMPLES))
    refused(400, onboard.approve, ns.prof, proposal=PID, item="no-such-draft", as_=person(BUSINESS, CLIENT), on=ON)
    refused(403, onboard.approve, ns.prof, proposal=PID, as_=person("knowledge_engineer", CLIENT), on=ON)

    first = onboard.approve(ns.prof, proposal=PID, item=f"{TESTS[0]},{EXAMPLES[0]}", as_=person(BUSINESS, CLIENT), on=ON)
    assert first["approved"] == [TESTS[0], EXAMPLES[0]] and len(first["waiting"]) == 6
    assert "approve them before certifying" in refused(409, onboard.certify, ns.prof, proposal=PID, item="all",
                                                       as_=person(STEWARD, CLIENT), on=ON)
    second = onboard.approve(ns.prof, proposal=PID, as_=person(STEWARD, CLIENT), on=ON)
    assert second["waiting"] == [] and len(second["approved"]) == 6
    assert onboard.approve(ns.prof, proposal=PID, as_=person(STEWARD, CLIENT), on=ON)["said"] == "nothing changed"
    assert drafts_shown(ns) == []

    record = stored_record(ns)
    approved_hash = record["candidate_hash"]
    assert approved_hash == second["candidate_hash"] != first["candidate_hash"] != drafted_hash
    approved_set = (set_root / f"{STEM}.json").read_bytes()
    assert record["inputs"]["sets"][STEM] == hashlib.sha256(approved_set).hexdigest()
    items = json.loads(approved_set)["items"]
    assert [(i["reference_sql_approved_by"], i["reference_sql_approved_on"]) for i in items] == [
        (person(BUSINESS, CLIENT), ON), *[(person(STEWARD, CLIENT), ON)] * 3]
    examples = yaml.safe_load((pack / "pack.yaml").read_text())["examples"]
    assert [(e["approved_by"], e["approved_on"]) for e in examples] == [
        (person(BUSINESS, CLIENT), ON), *[(person(STEWARD, CLIENT), ON)] * 3]
    store = packstore.for_profile(ns.prof)
    history_ = appstate.for_profile(ns.prof, store).history(UNIT)
    assert [(e["by"], e["detail"]["items"]) for e in history_ if e["step"] == "approve"] == [
        (person(BUSINESS, CLIENT), [TESTS[0], EXAMPLES[0]]), (person(STEWARD, CLIENT), second["approved"])]
    problem, _, drafts, _ = approval_checks(ns.prof, approved_hash, pack, set_root)
    assert problem is None and [c.ok for c in drafts] == [True]
    assert state_of_pack(ns) == ns.before

    result = onboard.certify(ns.prof, proposal=PID, item="all", as_=person(STEWARD, CLIENT), on=ON)
    assert result["said"] == "certified" and stored_record(ns)["state"] == "certified"
    assert [c.ok for c in margin.v05_proposal(ns.prof.at(approved_hash))] == [True]
    refused(409, onboard.reject, ns.prof, proposal=PID, as_=person(STEWARD, CLIENT), on=ON)
    refused(409, onboard.approve, ns.prof, proposal=PID, as_=person(STEWARD, CLIENT), on=ON)
    assert state_of_pack(ns) == ns.before, "certification records the review; the onboarding job installs the pair"
    with pytest.raises(release.Unreleasable, match="not installed"):
        history.review_proposals(ns.prof, approved_hash, released_before=False)

    candidate_pack, candidate_set = (pack / "pack.yaml").read_bytes(), approved_set
    assert checks_job(ns) == approved_hash
    after = state_of_pack(ns)
    promoted = {"local:pack.yaml": candidate_pack, f"local:fixture/{STEM}.json": candidate_set}
    if ns.objects.is_dir():
        promoted.update({"object:pack.yaml": candidate_pack, f"object:fixture/{STEM}.json": candidate_set})
    assert {k: after.get(k) for k in promoted} == promoted
    assert {k: v for k, v in after.items() if k not in promoted} == {k: v for k, v in ns.before.items() if k not in promoted}
    assert not (ns.prof.estate() / f"{STEM}.json").exists()
    history.review_proposals(ns.prof, approved_hash, released_before=False)


@pytest.mark.parametrize("accepted,reviewer", [(False, BUSINESS), (True, STEWARD)],
                         ids=["business-before-acceptance", "steward-after-acceptance"])
def test_a_rejected_proposal_leaves_neither_file(lifecycle, accepted, reviewer):
    ns = lifecycle
    proposal = run(ns)
    model_hash = proposal["candidate_hash"]
    if accepted:
        onboard.accept(ns.prof, proposal=PID, item="all", as_=person(BUSINESS, CLIENT), on=ON)
    result = onboard.reject(ns.prof, proposal=PID, as_=person(reviewer, CLIENT), on=ON, why="not this shape")
    assert result["said"] == f"rejected proposal {PID}" and f"proposals/{PID}/sets/{STEM}.json" in result["removed"]

    assert proposal_files(ns) == []
    assert {p.name for p in (ns.client / "proposals").iterdir()} == {"_rejected"}
    assert state_of_pack(ns) == ns.before
    assert not (ns.client / "fixture" / f"{STEM}.json").exists() and not (ns.prof.estate() / f"{STEM}.json").exists()
    assert rejection(ns, model_hash) == {"proposal": PID, "as": reviewer, "on": ON, "why": "not this shape"}
    store = packstore.for_profile(ns.prof)
    entry = [e for e in appstate.for_profile(ns.prof, store).history(UNIT) if e["step"] == "reject"]
    assert [(e["by"], e["detail"]["scope"]) for e in entry] == [(person(reviewer, CLIENT), f"proposal:{PID}")]
    assert onboard.show(ns.prof)["proposal"] is None
    gate, = margin.v05_proposal(ns.prof.at(model_hash))
    assert gate.ok is False and "was rejected" in gate.line
    with pytest.raises(release.Unreleasable, match="rejected"):
        history.review_proposals(ns.prof, model_hash, released_before=False)
    refused(409, onboard.approve, ns.prof, proposal=PID, as_=person(reviewer, CLIENT), on=ON)
    onboard.require_no_pending_proposal(ns.prof)


def test_a_run_that_keeps_no_candidate_leaves_nothing(lifecycle):
    ns = lifecycle
    ns.golden_ok = lambda item: item != KEPT
    state = flow.run_improve(ns.prof, llm=ns.stub)
    assert state["proposal"] is None and state["kept"] is False and state["fell"] == [f"golden:{KEPT}"]
    model_hash, = ns.compiled
    assert proposal_files(ns) == []
    assert state_of_pack(ns) == ns.before
    assert rejection(ns, model_hash)["as"] == "improve job"
    onboard.require_no_pending_proposal(ns.prof)


def test_an_approval_whose_write_fails_leaves_the_snapshot_and_history_as_they_were(lifecycle, monkeypatch):
    ns = lifecycle
    run(ns)
    onboard.accept(ns.prof, proposal=PID, item="all", as_=person(BUSINESS, CLIENT), on=ON)
    store = packstore.for_profile(ns.prof)
    names = [n for n in store.list(f"proposals/{PID}") if n.endswith((".yaml", ".json"))]
    before = {name: store.read(name) for name in names}
    history_before = appstate.for_profile(ns.prof, store).history(UNIT)
    original = packstore.Store.write

    def failing(self, name, data, *, receipt=None):
        if name == f"proposals/{PID}/proposal.yaml":
            raise OSError("the store is unavailable")
        return original(self, name, data, receipt=receipt)

    monkeypatch.setattr(packstore.Store, "write", failing)
    with pytest.raises(OSError, match="unavailable"):
        onboard.approve(ns.prof, proposal=PID, as_=person(BUSINESS, CLIENT), on=ON)
    monkeypatch.setattr(packstore.Store, "write", original)
    store = packstore.for_profile(ns.prof)
    assert {name: store.read(name) for name in names} == before
    assert appstate.for_profile(ns.prof, store).history(UNIT) == history_before
    assert drafts_shown(ns) == [*TESTS, *EXAMPLES]
    refused(400, onboard.approve, ns.prof, proposal=PID, as_=person(BUSINESS, CLIENT), on="1 December")


def rewrite(ns, name: str, change) -> None:
    """Someone else's write to a stored snapshot file, local and stored alike."""
    store = packstore.for_profile(ns.prof)
    store.write(name, change(store.read(name)))


def edited_sql(data: bytes) -> bytes:
    document = json.loads(data)
    document["items"][0]["reference_sql"] = "SELECT 42"
    return review._set_text(document)


def approved_by_mallory(data: bytes) -> bytes:
    document = json.loads(data)
    for item in document["items"]:
        item.update(reference_sql_approved_by="Mallory", reference_sql_approved_on=ON)
    return review._set_text(document)


def relabelled(data: bytes) -> bytes:
    text = data.decode()
    assert text.count("label: Business,") == 1
    return text.replace("label: Business,", "label: Business owners,").encode()


@pytest.mark.parametrize("name,change,said", [
    (f"proposals/{PID}/sets/{STEM}.json", edited_sql, f"test {TESTS[0]} differs from the one the proposal recorded"),
    (f"proposals/{PID}/sets/{STEM}.json", approved_by_mallory, f"test {TESTS[0]} carries an approval the proposal did not record"),
    (f"proposals/{PID}/{CLIENT}/pack.yaml", relabelled, "its candidate pack does not compile to the candidate it recorded"),
], ids=["edited-reference-sql", "approvals-written-in", "relabelled-role"])
def test_approval_refuses_a_snapshot_changed_since_the_proposal_recorded_it(lifecycle, name, change, said):
    ns = lifecycle
    run(ns)
    onboard.accept(ns.prof, proposal=PID, item="all", as_=person(BUSINESS, CLIENT), on=ON)
    rewrite(ns, name, change)
    store = packstore.for_profile(ns.prof)
    before = {key: store.read(key) for key in store.list(f"proposals/{PID}")}
    assert said in refused(409, onboard.approve, ns.prof, proposal=PID, as_=person(STEWARD, CLIENT), on=ON)
    assert {key: store.read(key) for key in store.list(f"proposals/{PID}")} == before
    assert [e for e in appstate.for_profile(ns.prof, store).history(UNIT) if e["step"] == "approve"] == []
    assert state_of_pack(ns) == ns.before


def test_an_approval_cut_short_after_its_files_finishes_when_run_again(lifecycle, monkeypatch):
    ns = lifecycle
    run(ns)
    onboard.accept(ns.prof, proposal=PID, item="all", as_=person(BUSINESS, CLIENT), on=ON)
    original = packstore.Store.write

    def cut_short(self, name, data, *, receipt=None):
        if name == f"proposals/{PID}/proposal.yaml":
            raise KeyboardInterrupt
        return original(self, name, data, receipt=receipt)

    monkeypatch.setattr(packstore.Store, "write", cut_short)
    with pytest.raises(KeyboardInterrupt):
        onboard.approve(ns.prof, proposal=PID, as_=person(BUSINESS, CLIENT), on=ON)
    monkeypatch.setattr(packstore.Store, "write", original)
    assert stored_record(ns)["inputs"]["sets"][STEM] != hashlib.sha256(
        packstore.for_profile(ns.prof).read(f"proposals/{PID}/sets/{STEM}.json")).hexdigest()

    finished = onboard.approve(ns.prof, proposal=PID, as_=person(STEWARD, CLIENT), on="2026-12-02")
    assert finished["approved"] == [] and "finished an earlier approval of 8" in finished["said"]
    items = json.loads(packstore.for_profile(ns.prof).read(f"proposals/{PID}/sets/{STEM}.json"))["items"]
    assert {(i["reference_sql_approved_by"], i["reference_sql_approved_on"]) for i in items} == {(person(BUSINESS, CLIENT), ON)}
    assert drafts_shown(ns) == []
    onboard.certify(ns.prof, proposal=PID, item="all", as_=person(STEWARD, CLIENT), on=ON)
    assert checks_job(ns) == stored_record(ns)["candidate_hash"]


def test_approval_names_a_missing_person_and_refuses_a_proposal_with_no_shape(tmp_path, monkeypatch):
    from tests.unit.test_proposal_promotion import plant_proposal
    case = plant_proposal(tmp_path, monkeypatch, alias_only=True)
    assert "PRINCIPAL=<business team or steward>" in refused(400, onboard.approve, case.profile, as_="")
    case.accept()
    case.certify()
    said = refused(409, onboard.approve, case.profile, as_=person("business", case.profile.client))
    assert "proposes no question shape" in said and "drafts were approved" not in said


def cut_short(monkeypatch):
    """Stop the next approval after its history and files, before its record, as a killed process would."""
    original = packstore.Store.write

    def write(self, name, data, *, receipt=None):
        if name == f"proposals/{PID}/proposal.yaml":
            raise KeyboardInterrupt
        return original(self, name, data, receipt=receipt)

    monkeypatch.setattr(packstore.Store, "write", write)
    return lambda: monkeypatch.setattr(packstore.Store, "write", original)


@pytest.mark.parametrize("earlier_run", ["20260101T000000Z-cccccc", None], ids=["another-run", "no-run-named"])
def test_an_earlier_proposal_s_approval_under_the_same_id_never_vouches_for_new_stamps(lifecycle, earlier_run):
    """#537 N1: every run's proposal is `open`, with the same item ids for the same shape. An approval recorded for an
    earlier run's proposal does not make the same person's stamp on this run's snapshot an approval cut short."""
    ns = lifecycle
    run(ns)
    onboard.accept(ns.prof, proposal=PID, item="all", as_=person(BUSINESS, CLIENT), on=ON)
    earlier = {"items": [TESTS[0]], "as": BUSINESS, "on": "2026-01-01", "scope": f"proposal:{PID}"}
    review.unit_history.record(ns.prof, "approve", person(BUSINESS, CLIENT),
                               {**earlier, **({"run": earlier_run} if earlier_run else {})}, [UNIT])

    def stamped(data: bytes) -> bytes:
        document = json.loads(data)
        document["items"][0].update(reference_sql_approved_by=person(BUSINESS, CLIENT), reference_sql_approved_on="2026-01-01")
        return review._set_text(document)

    rewrite(ns, f"proposals/{PID}/sets/{STEM}.json", stamped)
    said = refused(409, onboard.approve, ns.prof, proposal=PID, as_=person(STEWARD, CLIENT), on=ON)
    assert f"test {TESTS[0]} carries an approval the proposal did not record" in said
    assert state_of_pack(ns) == ns.before


def test_a_retry_naming_the_same_drafts_finishes_an_approval_cut_short(lifecycle, monkeypatch):
    """#537 N2: the drafts an approval cut short had stamped may be named again; the retry finishes them as that
    approval made them, and approves nothing twice."""
    ns = lifecycle
    run(ns)
    onboard.accept(ns.prof, proposal=PID, item="all", as_=person(BUSINESS, CLIENT), on=ON)
    named = f"{TESTS[0]},{EXAMPLES[0]}"
    restore = cut_short(monkeypatch)
    with pytest.raises(KeyboardInterrupt):
        onboard.approve(ns.prof, proposal=PID, item=named, as_=person(BUSINESS, CLIENT), on=ON)
    restore()
    finished = onboard.approve(ns.prof, proposal=PID, item=named, as_=person(BUSINESS, CLIENT), on=ON)
    assert finished["approved"] == [] and "finished an earlier approval of 2" in finished["said"]
    assert len(finished["waiting"]) == 6 and drafts_shown(ns) == [*TESTS[1:], *EXAMPLES[1:]]
    store = packstore.for_profile(ns.prof)
    approvals_ = [e for e in appstate.for_profile(ns.prof, store).history(UNIT) if e["step"] == "approve"]
    assert [(e["detail"]["items"], e["detail"]["run"]) for e in approvals_] == [([TESTS[0], EXAMPLES[0]], AFTER_RUN)]
    refused(400, onboard.approve, ns.prof, proposal=PID, item=TESTS[0], as_=person(BUSINESS, CLIENT), on=ON)
