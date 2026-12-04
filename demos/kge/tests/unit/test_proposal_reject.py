"""A reviewer's reject of an improvement proposal, and a run that keeps no candidate, leave nothing of the proposal in
the estate or the pack store, locally and with STORE_URL (#536, #452 requirement 8). Every proposal here is synthetic:
unit u1, items shape:s1 and set:shapes_s1_v1, a tiny candidate pack and one-item sets."""
import json

import pytest
import yaml

from kge import packstore
from kge.adapters import appstate
from kge.estate import onboard
from kge.estate.onboard import cli as onboard_cli
from kge.improve import abtest, flow, gather as gather_mod
from kge.eval import margin
from kge.graph import history as graph_history, release
from kge.pipeline import unit_history
from tests.access_fixture import person, seed_access
from tests.unit.test_improve_flow import prof
from tests.unit.test_knowledge_engineer import boundary, call
from tests.unit.test_faithful_rollback import client

__all__ = ["prof", "boundary", "client"]
PID = "p1"
ITEMS = [{"id": "shape:s1", "kind": "shape", "unit": "u1", "state": "drafted"},
         {"id": "set:shapes_s1_v1", "kind": "set", "unit": "u1", "set": "shapes_s1_v1", "state": "drafted"}]


@pytest.fixture(params=["local", "stored"])
def mode(request, prof, monkeypatch, tmp_path):
    """The pack store as a local folder, or as objects under STORE_URL with the local folder as its mirror."""
    if request.param == "stored":
        monkeypatch.setenv("STORE_URL", str(tmp_path / "objects"))
        seed_access(prof)
    else:
        monkeypatch.delenv("STORE_URL", raising=False)
    return request.param


def plant(prof, pid=PID, state="drafted", kept=True, record=True):
    """A synthetic proposal: its candidate pack with a nested fixture set, its set root with the new shape set and a
    declared set beside it, and its record, written locally and through the pack store."""
    pdir = abtest.proposal_dir(prof, pid)
    pack = pdir / prof.client
    (pack / "tests/fixtures/nested/sets").mkdir(parents=True, exist_ok=True)
    (pack / "pack.yaml").write_text("manifest: {id: synthetic, version: 1.0.1}\n")
    (pack / "tests/fixtures/nested/sets/golden_x_v1.json").write_text(json.dumps({"items": [{"id": "x1"}]}))
    sets = pdir / "sets"
    sets.mkdir(parents=True, exist_ok=True)
    (sets / "shapes_s1_v1.json").write_text(json.dumps({"items": [{"id": "s1", "question": "How many widgets?"}]}))
    (sets / "golden_x_v1.json").write_text(json.dumps({"items": [{"id": "x1"}]}))
    abtest.sync_proposal_pack_to_store(prof, pid)
    if record:
        abtest.write_proposal_record(prof, pid, {
            "format": 1, "id": pid, "client": prof.client, **({} if kept is None else {"kept": kept}), "state": state,
            "after_run_id": "checked", "candidate_hash": "c" * 64, "base_hash": "0" * 64,
            "items": [dict(item) for item in ITEMS]})


def outside_proposals(prof, tmp_path):
    """Every byte of the estate and the pack store outside proposals/ (where proposals/_rejected/ names rejected
    candidates, asserted on its own), units' review state and the object store's own locks."""
    client = prof.clients / prof.client
    held = {f"local:{p.relative_to(client).as_posix()}": p.read_bytes() for p in sorted(client.rglob("*"))
            if p.is_file() and not p.relative_to(client).as_posix().startswith(("proposals/", "units/"))}
    objects = tmp_path / "objects"
    if objects.is_dir():
        held.update({f"object:{p.relative_to(objects).as_posix()}": p.read_bytes() for p in sorted(objects.rglob("*"))
                     if p.is_file() and not p.relative_to(objects).as_posix().startswith(".locks/")
                     and "/proposals/" not in p.as_posix() and "/units/" not in p.as_posix()})
    return held


def proposal_bytes(prof, tmp_path, pid=PID):
    """Every local file and every stored object of the proposal."""
    pdir = abtest.proposal_dir(prof, pid)
    held = {f"local:{p.relative_to(pdir).as_posix()}": p.read_bytes() for p in sorted(pdir.rglob("*")) if p.is_file()}
    objects = tmp_path / "objects" / "clients" / prof.client / "proposals" / pid
    if objects.is_dir():
        held.update({f"object:{p.relative_to(objects).as_posix()}": p.read_bytes() for p in sorted(objects.rglob("*"))
                     if p.is_file()})
    return held


def assert_nothing_left(prof, tmp_path, before, pid=PID):
    store = packstore.for_profile(prof)
    assert not [name for name in store.list("proposals") if name.startswith(f"proposals/{pid}/")]
    stored = tmp_path / "objects" / "clients" / prof.client / "proposals" / pid
    assert not [path for path in stored.rglob("*") if path.is_file()]
    assert not (prof.clients / prof.client / "proposals" / pid).exists()
    assert {name.split("/")[1] for name in store.list("proposals")} <= {"_rejected"}
    assert outside_proposals(prof, tmp_path) == before
    onboard.require_no_pending_proposal(prof)


def rejected(prof):
    """Each candidate proposals/_rejected/ names, with its rejection."""
    store = packstore.for_profile(prof)
    return {name.rsplit("/", 1)[1].removesuffix(".yaml"): yaml.safe_load(store.read(name))
            for name in store.list("proposals/_rejected")}


def history(prof, unit="u1"):
    return appstate.for_profile(prof, packstore.for_profile(prof)).history(unit)


@pytest.mark.parametrize("reviewer", ["business_team", "steward_glossary"])
def test_reject_leaves_nothing_in_the_estate_or_packstore(prof, mode, tmp_path, reviewer):
    plant(prof)
    if mode == "stored":
        assert (tmp_path / "objects" / "clients" / prof.client / "proposals" / PID / "sets/shapes_s1_v1.json").is_file()
    before = outside_proposals(prof, tmp_path)
    result = onboard.reject(prof, proposal=PID, as_=person(reviewer), on="2026-12-01", why="wrong shape")
    assert result["said"] == "rejected proposal p1" and result["proposal"] == PID
    assert {"proposals/p1/proposal.yaml", "proposals/p1/sets/shapes_s1_v1.json",
            "proposals/p1/meridian/tests/fixtures/nested/sets/golden_x_v1.json"} <= set(result["removed"])
    assert_nothing_left(prof, tmp_path, before)
    assert rejected(prof) == {"c" * 64: {"proposal": PID, "as": reviewer, "on": "2026-12-01", "why": "wrong shape"}}


def test_reject_records_the_reviewer_in_unit_history_and_clears_the_scope_s_reviews(prof, mode):
    plant(prof)
    onboard.accept(prof, proposal=PID, item="all", as_=person("business_team"), on="2026-12-01")
    assert set(unit_history.review_audit(prof, "u1", scope="proposal:p1")) == {"shape:s1", "set:shapes_s1_v1"}
    onboard.reject(prof, as_=person("steward_glossary"), on="2026-12-01", why="wrong shape")
    entry = history(prof)[-1]
    assert entry["step"] == "reject" and entry["by"] == person("steward_glossary")
    assert entry["detail"] == {"items": ["shape:s1", "set:shapes_s1_v1"], "as": "steward_glossary", "on": "2026-12-01",
                               "scope": "proposal:p1", "why": "wrong shape"}
    assert unit_history.review_audit(prof, "u1", scope="proposal:p1") == {}


@pytest.mark.parametrize("role", ["knowledge_engineer", "analyst_retail"])
def test_reject_refuses_non_reviewers_and_changes_nothing(prof, mode, tmp_path, role):
    plant(prof)
    before = proposal_bytes(prof, tmp_path)
    with pytest.raises(onboard.OnboardError, match="is not a business-team principal or a steward") as refused:
        onboard.reject(prof, proposal=PID, as_=person(role))
    assert refused.value.status == 403
    assert proposal_bytes(prof, tmp_path) == before
    assert history(prof) == []


@pytest.mark.parametrize("state,kept,record,message", [
    ("certified", True, True, "is certified"),
    ("drafted", False, True, "is not awaiting review"),
    ("drafted", None, True, "is not awaiting review"),
    ("drafted", True, False, "does not exist"),
])
def test_reject_refuses_a_certified_an_unkept_or_an_absent_proposal(prof, mode, tmp_path, state, kept, record, message):
    plant(prof, state=state, kept=kept, record=record)
    before = proposal_bytes(prof, tmp_path)
    with pytest.raises(onboard.OnboardError, match=message) as refused:
        onboard.reject(prof, proposal=PID, as_=person("business_team"))
    assert refused.value.status == 409
    assert proposal_bytes(prof, tmp_path) == before
    assert history(prof) == []


def test_reject_with_no_open_proposal_or_a_bad_id_is_refused(prof):
    with pytest.raises(onboard.OnboardError, match="no open proposal") as refused:
        onboard.reject(prof, as_=person("business_team"))
    assert refused.value.status == 409
    with pytest.raises(onboard.OnboardError, match="must match") as refused:
        onboard.reject(prof, proposal="../x", as_=person("business_team"))
    assert refused.value.status == 400


def test_an_interrupted_rejection_is_not_pending_and_completes_on_retry(prof, mode, tmp_path, monkeypatch):
    plant(prof)
    before = outside_proposals(prof, tmp_path)
    delete = packstore.Store.delete
    failures = []

    def fails_once(self, name):
        if not failures:
            failures.append(name)
            raise OSError("the store went away")
        return delete(self, name)

    monkeypatch.setattr(packstore.Store, "delete", fails_once)
    with pytest.raises(onboard.OnboardError, match="run reject again") as interrupted:
        onboard.reject(prof, proposal=PID, as_=person("business_team"), why="no")
    assert interrupted.value.status == 503
    record = yaml.safe_load(packstore.for_profile(prof).read(f"proposals/{PID}/proposal.yaml"))
    assert (record["state"], record["kept"], record["rejected_as"], record["rejected_why"]) == (
        "rejected", False, "business_team", "no")
    onboard.require_no_pending_proposal(prof)
    for review in (onboard.accept, onboard.certify):
        with pytest.raises(onboard.OnboardError, match="was rejected") as refused:
            review(prof, proposal=PID, item="all", as_=person("steward_glossary"))
        assert refused.value.status == 409
    onboard.reject(prof, proposal=PID, as_=person("steward_glossary"))
    assert [entry["step"] for entry in history(prof)] == ["reject"]
    assert_nothing_left(prof, tmp_path, before)


def test_the_onboard_command_rejects_and_refuses_in_one_line(prof, monkeypatch, capsys):
    monkeypatch.setattr(onboard_cli, "resolve", lambda profile_id: prof)
    plant(prof)
    assert onboard.main(["reject", "--proposal", PID, "--as", person("business_team"), "--why", "no"]) == 0
    assert capsys.readouterr().out.strip() == "rejected proposal p1"
    assert not (prof.clients / prof.client / "proposals" / PID).exists()
    assert onboard.main(["reject", "--proposal", "missing", "--as", person("business_team"), "--json"]) == 2
    assert json.loads(capsys.readouterr().out) == {
        "ok": False, "status": 409, "error": "proposal missing does not exist: run improve first"}
    assert onboard.main(["reject", "--as", person("knowledge_engineer")]) == 2
    assert capsys.readouterr().err.strip() == f"onboard: {person('knowledge_engineer')} is not a business-team principal or a steward"


EDIT = {"id": "shape:s1", "unit": "u1", "section": "shapes", "proposer": "rules"}


def stub_improvement(prof, monkeypatch, outcome):
    """An improvement run on stubs: one synthetic edit whose candidate is planted, then a check that gains nothing, a
    held-out set that falls, or a check that fails."""
    evidence = {"before_run_id": "before", "before_run_dir": str(prof.run_dir() / "runs/before"),
                "served_hash": prof.model_hash(), "base_pack_hash": "0" * 64, "base_version": "1.0.0",
                "learnable_passes": {"s:q1": False}}
    monkeypatch.setattr(gather_mod, "gather", lambda profile, **kwargs: {"ab_misses": [], "page_misses": [], "evidence": evidence})
    monkeypatch.setattr(flow.edits_mod, "propose", lambda *args, **kwargs: {
        "proposer": "rules", "edits": [EDIT], "notes": [], "requests": [], "refused": []})
    monkeypatch.setattr(flow.shapetests, "materialise", lambda profile, edits, **kwargs: (edits, []))

    def build(profile, pid, edits, ev):
        plant(profile, pid=pid, state="drafted", kept=None)
        return {"next_version": "1.0.1", "kept_edits": edits, "compiler_refused": [], "candidate_hash": "c" * 64,
                "inputs": {"pack": f"proposals/{pid}/{profile.client}", "set_root": f"proposals/{pid}/sets"},
                "proposal_items": [dict(item) for item in ITEMS]}

    def check(profile, candidate_hash, candidate=None):
        if outcome == "test_failed":
            raise RuntimeError("the candidate check failed")
        return {"after_run_id": "after", "after_run_dir": str(profile.run_dir() / "runs/after"), "gate_passed": True,
                "gate_lines": [], "after_learnable_records": []}

    monkeypatch.setattr(abtest, "build_candidate", build)
    monkeypatch.setattr(abtest, "test_candidate", check)
    monkeypatch.setattr(abtest, "shapes_of", lambda *args, **kwargs: None)
    monkeypatch.setattr(abtest, "keep_decision", lambda *args, **kwargs: {
        "kept": outcome == "heldout_fell", "gained": ["s:q1"] if outcome == "heldout_fell" else [], "fell": [],
        "learnable_table": [], "dropped_notes": [], "shapes_compared": False, "shapes_fell": []})
    monkeypatch.setattr(abtest, "judge_heldout", lambda before, after: {"heldout_table": [], "heldout_fell": True})


@pytest.mark.parametrize("outcome", ["no_gain", "heldout_fell", "test_failed"])
def test_a_run_that_keeps_no_candidate_leaves_nothing(prof, mode, tmp_path, monkeypatch, outcome):
    stub_improvement(prof, monkeypatch, outcome)
    before = outside_proposals(prof, tmp_path)
    written = []
    write = packstore.Store.write

    def spy(self, name, data, **kwargs):
        if name == "proposals/open/proposal.yaml":
            written.append(yaml.safe_load(data))
        return write(self, name, data, **kwargs)

    monkeypatch.setattr(packstore.Store, "write", spy)
    if outcome == "test_failed":
        with pytest.raises(RuntimeError, match="candidate check failed"):
            flow.run_improve(prof, llm=None)
    else:
        assert flow.run_improve(prof, llm=None)["proposal"] is None
        why = "held-out fell" if outcome == "heldout_fell" else "no candidate kept"
        assert written[-1]["state"] == "rejected" and written[-1]["kept"] is False and written[-1]["rejected_why"] == why
    assert_nothing_left(prof, tmp_path, before, pid="open")
    assert history(prof) == []


def test_reject_is_offered_only_while_onboard_reject_is_on(monkeypatch):
    from kge.pipeline.settings import check_service_auth_settings, onboard_reject
    monkeypatch.delenv("ONBOARD_REJECT", raising=False)
    assert onboard_reject() is False
    for value, offered in (("", False), ("off", False), ("on", True), (" ON ", True)):
        monkeypatch.setenv("ONBOARD_REJECT", value)
        assert onboard_reject() is offered
    monkeypatch.setenv("ONBOARD_REJECT", "yes")
    with pytest.raises(ValueError, match="^ONBOARD_REJECT must be one of on, off, not 'yes'$"):
        check_service_auth_settings()


def test_the_page_route_is_absent_while_off_and_rejects_while_on(boundary, monkeypatch, tmp_path):
    _, profile, _ = boundary
    plant(profile)
    before = proposal_bytes(profile, tmp_path)
    monkeypatch.delenv("ONBOARD_REJECT", raising=False)
    for who in ("business_team", "knowledge_engineer"):
        assert call(boundary, "http", who, "reject", {"proposal": PID}) == (404, {"detail": "Not Found"})
    monkeypatch.setenv("ONBOARD_REJECT", "off")
    assert call(boundary, "http", "business_team", "reject", {"proposal": PID})[0] == 404
    assert proposal_bytes(profile, tmp_path) == before
    monkeypatch.setenv("ONBOARD_REJECT", "on")
    code, body = call(boundary, "http", "knowledge_engineer", "reject", {"proposal": PID})
    assert code == 403, body
    assert proposal_bytes(profile, tmp_path) == before
    code, body = call(boundary, "http", "business_team", "reject", {"proposal": PID, "why": "wrong shape"})
    assert code == 200, body
    assert body["said"] == "rejected proposal p1" and "proposals/p1/proposal.yaml" in body["removed"]
    assert not (profile.clients / profile.client / "proposals" / PID).exists()
    assert history(profile)[-1]["detail"]["why"] == "wrong shape"


def test_a_removal_cut_short_after_real_deletions_keeps_the_record_and_completes_on_retry(prof, mode, tmp_path,
                                                                                        monkeypatch):
    """F2 on #761: the record is deleted last, so a store failure part way through, after other objects really went,
    still leaves the record the retry reads, and the retry removes the rest locally and in the store."""
    plant(prof)
    before = outside_proposals(prof, tmp_path)
    store = packstore.for_profile(prof)
    target = type(store.remote) if store.remote is not None else packstore.Store
    delete = target.delete
    seen = []

    def fails_at_the_second_set(self, key, *args, **kwargs):
        if "/sets/" in key:
            seen.append(key)
            if len(seen) == 2:
                raise OSError("the store went away")
        return delete(self, key, *args, **kwargs)

    monkeypatch.setattr(target, "delete", fails_at_the_second_set)
    with pytest.raises(onboard.OnboardError, match="run reject again") as interrupted:
        onboard.reject(prof, proposal=PID, as_=person("business_team"), why="no")
    assert interrupted.value.status == 503
    gone = seen[0][seen[0].index("proposals/"):]
    left = packstore.for_profile(prof).list(f"proposals/{PID}")
    assert f"proposals/{PID}/proposal.yaml" in left and gone not in left and seen[1][seen[1].index("proposals/"):] in left
    assert not (prof.clients / prof.client / gone).exists()
    assert (prof.clients / prof.client / "proposals" / PID / "proposal.yaml").is_file()
    onboard.require_no_pending_proposal(prof)
    onboard.reject(prof, proposal=PID, as_=person("business_team"))
    assert [entry["step"] for entry in history(prof)] == ["reject"]
    assert_nothing_left(prof, tmp_path, before)


def test_a_rejected_record_written_but_not_mirrored_is_undone_with_its_history(prof, tmp_path, monkeypatch):
    """C2 on #761: with STORE_URL, the record can be committed in the store and then fail to reach the local mirror. The
    write is compensated: the stored record goes back to what it was and the unit history with it, so a retry records
    the rejection again rather than removing a proposal whose rejection went unrecorded."""
    monkeypatch.setenv("STORE_URL", str(tmp_path / "objects"))
    seed_access(prof)
    plant(prof)
    original = packstore.for_profile(prof).read(f"proposals/{PID}/proposal.yaml")
    mirror = packstore.Store._mirror
    failed = []

    def fails_once(self, path, data):
        if path.name == "proposal.yaml" and b"rejected" in data and not failed:
            failed.append(path)
            raise OSError("disk full")
        return mirror(self, path, data)

    monkeypatch.setattr(packstore.Store, "_mirror", fails_once)
    with pytest.raises(OSError, match="disk full"):
        onboard.reject(prof, proposal=PID, as_=person("business_team"), why="no")
    assert packstore.for_profile(prof).remote.get(f"clients/{prof.client}/proposals/{PID}/proposal.yaml") == original
    assert history(prof) == [] and rejected(prof) == {}
    onboard.reject(prof, proposal=PID, as_=person("business_team"), why="no")
    assert [entry["step"] for entry in history(prof)] == ["reject"]
    assert list(rejected(prof)) == ["c" * 64]


def test_a_rejected_record_that_cannot_be_undone_keeps_its_history(prof, tmp_path, monkeypatch):
    """C2 on #761: when the compensating write fails too, the record stays rejected, so its history stays, and a retry
    removes the proposal without recording the rejection twice."""
    monkeypatch.setenv("STORE_URL", str(tmp_path / "objects"))
    seed_access(prof)
    plant(prof)
    mirror = packstore.Store._mirror

    def fails_after_commit(self, path, data):
        if path.name == "proposal.yaml" and b"rejected" in data:
            raise OSError("disk full")
        return mirror(self, path, data)

    def cannot_restore(self, name, before, after, receipt):
        raise OSError("the store went away")

    monkeypatch.setattr(packstore.Store, "_mirror", fails_after_commit)
    monkeypatch.setattr(packstore.Store, "restore", cannot_restore)
    with pytest.raises(onboard.OnboardError, match="may be marked rejected: run reject again") as refused:
        onboard.reject(prof, proposal=PID, as_=person("business_team"), why="no")
    assert refused.value.status == 503
    assert [entry["step"] for entry in history(prof)] == ["reject"]
    monkeypatch.setattr(packstore.Store, "_mirror", mirror)
    onboard.reject(prof, proposal=PID, as_=person("business_team"))
    assert [entry["step"] for entry in history(prof)] == ["reject"]
    assert not (prof.clients / prof.client / "proposals" / PID).exists() and list(rejected(prof)) == ["c" * 64]


def test_a_rejected_candidate_fails_v05_and_its_release_check_until_a_proposal_is_open_for_it_again(prof, mode):
    """F1 on #761: the rejected candidate's hash stays named in proposals/_rejected/, so margin's V05 fails it and sign-off and
    release refuse it; a later proposal for the same hash is reviewed on its own record."""
    plant(prof)
    candidate = candidate_roles(prof)
    assert margin.v05_rejected(candidate) == []
    onboard.reject(prof, proposal=PID, as_=person("business_team"), why="wrong shape")
    [check] = margin.v05_rejected(candidate)
    assert check.ok is False and check.line == "V05 proposal p1: this candidate was rejected: failed"
    with pytest.raises(release.Unreleasable, match="proposal p1's candidate, which was rejected"):
        graph_history.review_proposals(prof, "c" * 64, released_before=False)
    graph_history.review_proposals(prof, "c" * 64, released_before=True)
    graph_history.review_proposals(prof, "d" * 64, released_before=False)
    plant(prof, pid="p2")
    assert margin.v05_rejected(candidate) == []
    with pytest.raises(release.Unreleasable, match="uncertified item"):
        graph_history.review_proposals(prof, "c" * 64, released_before=False)


def test_a_rejected_candidate_is_never_signed_off_or_released(client, monkeypatch):
    """F1 on #761, the UAT path: a candidate whose gate passed, rejected, is refused at sign-off and at release."""
    from kge.estate.onboard import review
    c = client
    c.stage(1)
    model_hash = c.graph.parent.name
    access = c.prof.artifacts / c.prof.client / model_hash / "access"
    access.mkdir(exist_ok=True)
    (access / "roles.json").write_text(json.dumps({"roles": [{"id": "steward", "processes": ["certification"]}]}))
    abtest.write_proposal_record(c.prof, "open", {"id": "open", "kept": True, "state": "drafted", "after_run_id": "r1",
                                                 "candidate_hash": model_hash, "items": [{"id": "alias:x"}]})
    monkeypatch.setattr(review, "permissions", lambda prof, who: {"accept": True})
    monkeypatch.setattr(review, "_acting_role", lambda prof, who, action: "business_team")
    assert release.sign_off(c.prof, model_hash, role="steward")["principal"] == "role:steward"
    onboard.reject(c.prof, proposal="open", as_="reviewer@example.com")
    assert not (c.pack / "proposals" / "open").exists()
    with pytest.raises(release.Unreleasable, match="which was rejected"):
        release.sign_off(c.prof, model_hash, role="steward")
    with pytest.raises(release.Unreleasable, match="which was rejected"):
        release.release(c.prof, model_hash)
    assert c.prof.model_hash() != model_hash


@pytest.mark.parametrize("outcome", ["no_gain", "heldout_fell"])
def test_a_run_that_keeps_no_candidate_names_its_candidate_rejected(prof, mode, monkeypatch, outcome):
    stub_improvement(prof, monkeypatch, outcome)
    flow.run_improve(prof, llm=None)
    why = "held-out fell" if outcome == "heldout_fell" else "no candidate kept"
    entry = rejected(prof)["c" * 64]
    assert (entry["proposal"], entry["as"], entry["why"]) == ("open", "improve job", why)
    with pytest.raises(release.Unreleasable, match="which was rejected"):
        graph_history.review_proposals(prof, "c" * 64, released_before=False)


def candidate_roles(prof, model_hash="c" * 64):
    roles = prof.artifacts / prof.client / model_hash / "access"
    roles.mkdir(parents=True, exist_ok=True)
    (roles / "roles.json").write_bytes((prof.artifacts / prof.client / ("a" * 64) / "access/roles.json").read_bytes())
    return prof.at(model_hash)


def fail_first_rejection_write(monkeypatch):
    """Store.write refuses the first write under proposals/_rejected/, as a store that went away would."""
    write = packstore.Store.write
    failed = []

    def refuses_once(self, name, data, **kwargs):
        if name.startswith("proposals/_rejected/") and not failed:
            failed.append(name)
            raise OSError("the store went away")
        return write(self, name, data, **kwargs)

    monkeypatch.setattr(packstore.Store, "write", refuses_once)
    return failed


def test_a_rejection_cut_short_before_its_name_is_saved_is_refused_and_named_on_retry(prof, mode, tmp_path, monkeypatch):
    """H1 and H2 on #761: the record is saved rejected but the candidate's name is not. The rejected record itself makes
    V05 fail and sign-off and release refuse, the alias-only shape check included; the retry names the candidate
    from the record's own rejection before removing anything."""
    plant(prof)
    candidate = candidate_roles(prof)
    failed = fail_first_rejection_write(monkeypatch)
    with pytest.raises(onboard.OnboardError, match="run reject again") as interrupted:
        onboard.reject(prof, proposal=PID, as_=person("business_team"), on="2026-12-01", why="wrong shape")
    assert interrupted.value.status == 503 and failed and rejected(prof) == {}
    assert packstore.for_profile(prof).exists(f"proposals/{PID}/proposal.yaml")
    [check] = margin.v05_proposal(candidate)
    assert check.ok is False and check.line == "V05 proposal p1: this candidate was rejected: failed"
    for shapes_only in (True, False):
        with pytest.raises(release.Unreleasable, match="proposal p1's candidate, which was rejected"):
            graph_history.review_proposals(prof, "c" * 64, released_before=False, shapes_only=shapes_only)
    onboard.reject(prof, proposal=PID, as_=person("steward_glossary"))
    assert rejected(prof) == {"c" * 64: {"proposal": PID, "as": "business_team", "on": "2026-12-01", "why": "wrong shape"}}
    assert [entry["step"] for entry in history(prof)] == ["reject"]
    with pytest.raises(release.Unreleasable, match="which was rejected"):
        graph_history.review_proposals(prof, "c" * 64, released_before=False, shapes_only=True)


def test_a_run_whose_rejection_name_fails_names_it_in_its_own_cleanup(prof, mode, monkeypatch):
    """H1 on #761: a run that kept no candidate saves its record rejected, the name fails, and run_improve's cleanup,
    which passes no reason, still names the candidate from the saved record before removing the proposal."""
    stub_improvement(prof, monkeypatch, "no_gain")
    failed = fail_first_rejection_write(monkeypatch)
    with pytest.raises(OSError, match="the store went away"):
        flow.run_improve(prof, llm=None)
    assert failed
    entry = rejected(prof)["c" * 64]
    assert (entry["proposal"], entry["as"], entry["why"]) == ("open", "improve job", "no candidate kept")
    assert not packstore.for_profile(prof).exists("proposals/open/proposal.yaml")


def test_a_run_that_builds_nothing_never_names_the_released_proposal_s_candidate(prof, mode, monkeypatch):
    """M4 on #761: a certified proposal for the released hash is replaceable; a run that proposes no edit removes it as
    ordinary cleanup, never naming the released hash rejected, so the served release keeps passing V05."""
    served = prof.model_hash()
    abtest.write_proposal_record(prof, "open", {"id": "open", "kept": True, "state": "certified", "after_run_id": "r",
                                                "candidate_hash": served, "items": [{"id": "alias:x", "unit": "u1"}]})
    stub_improvement(prof, monkeypatch, "no_gain")
    monkeypatch.setattr(flow.edits_mod, "propose", lambda *args, **kwargs: {
        "proposer": "rules", "edits": [], "notes": [], "requests": [], "refused": []})
    assert flow.run_improve(prof, llm=None)["proposal"] is None
    assert not packstore.for_profile(prof).exists("proposals/open/proposal.yaml")
    assert rejected(prof) == {} and margin.v05_rejected(prof) == []
    abtest.write_proposal_record(prof, "open", {"id": "open", "kept": True, "state": "certified", "after_run_id": "r",
                                                "candidate_hash": served, "items": []})
    assert onboard.remove_proposal(prof, "open", why="no candidate kept") is True
    assert rejected(prof) == {}
