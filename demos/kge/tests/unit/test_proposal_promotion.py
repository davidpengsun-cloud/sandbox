"""Onboarding publishes the checked pack and set after people certify the proposal."""
from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass, replace
from pathlib import Path

import pytest
import yaml

from kge import packstore
from kge.adapters.objstore import StoreConflict, StoreError
from kge.adapters.objstore.folder import LocalStore
from kge.compiler import pack as packs
from kge.estate import onboard
from kge.estate.onboard import review
from kge.improve import abtest, snapshot
from kge.pipeline.profile import Profile
from kge.ports import StoreRejected
from tests.access_fixture import person, seed_access


PROPOSAL = "open"
PROPOSAL_RECORD = f"proposals/{PROPOSAL}/proposal.yaml"
SHAPE = "weekly_count"
STEM = f"shapes_{SHAPE}_v1"
SHAPE_ITEM = f"shape:{SHAPE}"
SET_ITEM = f"set:{STEM}"
ALIAS_ITEM = "alias:weekly tally"
HISTORY = "units/work/history.jsonl"
UNIT = "units/work/unit.yaml"
BASE_NAME = "golden.json"
BASE_SET = b'{"version":"v1","items":[]}\n'
REVIEW_ON = "2026-11-29"
CERTIFICATION_RECOVERY = (r"Certification requires recovery\. Check the installed pack, shape set, and "
                          r"proposal review before retrying\.")
INSTALLATION_RECOVERY = (r"Shape installation requires recovery\. Check the installed pack and shape set "
                         r"before retrying\.")
ROLES = [
    {"id": "business", "processes": ["accepting"], "reads": ["work"]},
    {"id": "steward", "processes": ["certification"], "reads": ["work"]},
]


@dataclass(frozen=True)
class Proposal:
    profile: Profile
    pack_root: Path
    authoritative_root: Path
    set_root: Path
    set_name: str
    source: str | None
    candidate_pack: bytes
    candidate_set: bytes | None

    def bytes_and_absences(self):
        paths = {self.set_root / self.set_name}
        for root in {self.pack_root, self.authoritative_root}:
            paths.update(root / name for name in ["pack.yaml", PROPOSAL_RECORD, HISTORY, UNIT])
            if self.source is not None:
                paths.add(root / self.source)
        if self.set_root == self.authoritative_root:
            paths.add(self.pack_root / self.set_name)
        return {path: path.read_bytes() if path.is_file() else None for path in paths}

    def accept(self):
        return onboard.accept(self.profile, proposal=PROPOSAL, as_=person("business", self.profile.client), on=REVIEW_ON)

    def certify(self, item="all"):
        return onboard.certify(self.profile, proposal=PROPOSAL, item=item,
                               as_=person("steward", self.profile.client), on=REVIEW_ON)

    def prepare(self):
        plan = review.pending_shape_promotion(self.profile)
        assert plan is not None
        return plan

    def publish(self):
        review.publish_shape_promotion(self.prepare())


def plant_proposal(tmp_path, monkeypatch, *, client="oak", fixture="inputs/rows", backend="local", alias_only=False):
    monkeypatch.setenv("APP_STATE_BACKEND", "files")
    monkeypatch.delenv("STORE_URL", raising=False)
    remote = tmp_path / "remote"
    if backend == "folder":
        monkeypatch.setenv("STORE_URL", remote.as_uri())
    prof = Profile(client, client, tmp_path / "clients", tmp_path / "artifacts", tmp_path / "stores",
                   tmp_path / "landing", tmp_path / "estate" / "warehouses", identities=None, baseline=None,
                   registry=tmp_path / "profiles.yaml")
    store = packstore.for_profile(prof)
    authoritative = remote / "clients" / client if backend == "folder" else store.root
    installed = {"manifest": {"client": client, "version": "1.0.0", "inputs": {
        "estate": {"fixture": fixture} if fixture else {"generator": "sample"}, "sets": ["golden"],
    }}, "access": {"roles": ROLES}}
    store.write("pack.yaml", yaml.safe_dump(installed).encode())
    store.write("pack.lock", yaml.safe_dump({"format": 1, "warehouses": {}}).encode())
    store.write(UNIT, b"version: 1\n")
    seed_access(prof, ROLES)
    root = authoritative if fixture else prof.estate()
    base_root = packstore.Store(prof.estate()) if not fixture else store
    base_root.write(f"{fixture}/{BASE_NAME}" if fixture else BASE_NAME, BASE_SET)

    proposal_dir = abtest.proposal_dir(prof, PROPOSAL)
    proposal_pack = proposal_dir / client
    proposal_pack.mkdir(parents=True)
    candidate = copy.deepcopy(installed)
    candidate["manifest"]["version"] = "1.1.0"
    record = {"id": PROPOSAL, "format": 1, "base_hash": packs.read(prof.clients, client).hash,
              "served_hash": prof.model_hash(), "candidate_hash": "b" * 64,
              "base_version": "1.0.0", "next_version": "1.1.0", "state": "drafted",
              "kept": True, "after_run_id": "checked"}
    if alias_only:
        candidate["terminology"] = {"aliases": [{"phrase": "weekly tally", "term": "count"}]}
        record["items"] = [{"id": ALIAS_ITEM, "kind": "alias", "unit": "work", "state": "drafted"}]
    else:
        candidate["manifest"]["inputs"]["sets"].append(STEM)
        candidate["shapes"] = [{"id": SHAPE, "stage": "specify"}]
        candidate["tests"] = {"sets": [{"name": f"shapes_{SHAPE}", "version": "v1"}]}
    candidate_pack = yaml.safe_dump(candidate).encode()
    (proposal_pack / "pack.yaml").write_bytes(candidate_pack)
    source = candidate_set = None
    if not alias_only:
        if fixture:
            (proposal_pack / fixture).mkdir(parents=True)
            (proposal_pack / fixture / BASE_NAME).write_bytes(BASE_SET)
        tests = {"version": "v1", "items": [{"id": "weekly-01", "question": "Show the weekly count",
                 "reference_sql": "SELECT 1", "reference_sql_approved_by": "Synthetic reviewer",
                 "reference_sql_approved_on": REVIEW_ON}]}
        shape = {"id": SHAPE_ITEM, "kind": "shape", "section": "shapes", "shape": candidate["shapes"][0],
                 "unit": "work", "proposer": "test", "state": "drafted",
                 "set": {"stem": STEM, "name": f"shapes_{SHAPE}", "version": "v1", "items": ["weekly-01"]}}
        inputs = snapshot.take(prof, proposal_dir, (STEM, tests))
        set_item = snapshot.review_item(shape, inputs)
        record.update(inputs=inputs, items=[shape, set_item])
        source = set_item["file"]
        candidate_set = (store.root / source).read_bytes()
    abtest.sync_proposal_pack_to_store(prof, PROPOSAL)
    abtest.write_proposal_record(prof, PROPOSAL, record)
    set_name = f"{fixture}/{STEM}.json" if fixture else f"{STEM}.json"
    return Proposal(prof, store.root, authoritative, root, set_name, source, candidate_pack, candidate_set)


@pytest.mark.parametrize("client,fixture,backend", [
    ("oak", "inputs/rows", "local"), ("oak", None, "local"), ("oak", "inputs/rows", "folder"),
    ("oak", None, "folder"), ("sets", "inputs/rows", "folder"),
])
def test_onboard_stages_and_publishes_the_certified_pack_and_set(tmp_path, monkeypatch, client, fixture, backend):
    case = plant_proposal(tmp_path, monkeypatch, client=client, fixture=fixture, backend=backend)
    before_pack = (case.authoritative_root / "pack.yaml").read_bytes()
    case.accept()
    assert review.pending_shape_promotion(case.profile) is None
    assert (case.authoritative_root / "pack.yaml").read_bytes() == before_pack
    assert not (case.set_root / case.set_name).exists()

    writes = []
    original = packstore.Store.write

    def record_write(store, name, data, *, receipt=None):
        if name in {case.set_name, "pack.yaml", PROPOSAL_RECORD}:
            writes.append(name)
        original(store, name, data, receipt=receipt)

    monkeypatch.setattr(packstore.Store, "write", record_write)
    result = case.certify()
    assert writes == [PROPOSAL_RECORD] and "promoted" not in result
    assert result["changed"] == [SHAPE_ITEM, SET_ITEM]
    assert [(row["accepted_by"], row["certified_by"]) for row in result["items"]] == [
        (person("business", client), person("steward", client)),
        (person("business", client), person("steward", client)),
    ]
    assert (case.authoritative_root / "pack.yaml").read_bytes() == before_pack
    assert not (case.set_root / case.set_name).exists()
    approved = case.bytes_and_absences()

    plan = case.prepare()
    assert (plan.proposal_id, plan.model_hash) == (PROPOSAL, "b" * 64)
    staged = review.stage_shape_promotion(plan)
    local_set_root = case.pack_root if fixture else case.set_root
    assert (case.pack_root / "pack.yaml").read_bytes() == case.candidate_pack
    assert (local_set_root / case.set_name).read_bytes() == case.candidate_set
    if backend == "folder":
        assert (case.authoritative_root / "pack.yaml").read_bytes() == before_pack
        if fixture:
            assert not (case.authoritative_root / case.set_name).exists()

    review.restore_staged_promotion(staged)
    assert case.bytes_and_absences() == approved
    writes.clear()
    case.publish()
    assert writes == [case.set_name, "pack.yaml"]
    assert (case.authoritative_root / "pack.yaml").read_bytes() == case.candidate_pack
    assert (case.set_root / case.set_name).read_bytes() == case.candidate_set
    assert (case.authoritative_root / case.source).read_bytes() == case.candidate_set
    assert (case.authoritative_root / PROPOSAL_RECORD).read_bytes() == approved[case.authoritative_root / PROPOSAL_RECORD]
    assert (case.authoritative_root / HISTORY).read_bytes() == approved[case.authoritative_root / HISTORY]


@pytest.mark.parametrize("fixture", ["inputs/rows", None], ids=["fixture", "estate"])
@pytest.mark.parametrize("backend", ["local", "folder"])
@pytest.mark.parametrize("write", ["set", "pack"])
@pytest.mark.parametrize("landed", [False, True], ids=["before-write", "after-write"])
def test_failed_publication_restores_installed_pair_and_keeps_certification(tmp_path, monkeypatch, fixture, backend, write, landed):
    case = plant_proposal(tmp_path, monkeypatch, fixture=fixture, backend=backend)
    case.accept()
    case.certify()
    before = case.bytes_and_absences()
    target = case.set_name if write == "set" else "pack.yaml"
    destination = (case.set_root if write == "set" else case.authoritative_root) / target
    original = packstore.Store.write
    failure = OSError(f"{write} write failed")
    attempts = []

    def fail_once(store, name, data, *, receipt=None):
        if name == target and not attempts:
            attempts.append(name)
            if landed:
                original(store, name, data, receipt=receipt)
                assert destination.read_bytes() == data
            raise failure
        original(store, name, data, receipt=receipt)

    with monkeypatch.context() as patch:
        patch.setattr(packstore.Store, "write", fail_once)
        with pytest.raises(OSError, match=f"{write} write failed") as caught:
            case.publish()
    assert caught.value is failure and attempts == [target]
    assert case.bytes_and_absences() == before

    case.publish()
    assert (case.authoritative_root / "pack.yaml").read_bytes() == case.candidate_pack
    assert (case.set_root / case.set_name).read_bytes() == case.candidate_set


@pytest.mark.parametrize("backend", ["local", "folder"])
@pytest.mark.parametrize("landed", [False, True], ids=["before-write", "after-write"])
def test_failed_certification_record_write_restores_prior_review_and_can_retry(tmp_path, monkeypatch, backend, landed):
    case = plant_proposal(tmp_path, monkeypatch, backend=backend)
    case.accept()
    before = case.bytes_and_absences()
    original = packstore.Store.write
    failure = OSError("certification record write failed")
    attempted = []

    def fail_once(store, name, data, *, receipt=None):
        if name == PROPOSAL_RECORD and not attempted:
            attempted.append(name)
            if landed:
                original(store, name, data, receipt=receipt)
                assert (case.authoritative_root / name).read_bytes() == data
            raise failure
        original(store, name, data, receipt=receipt)

    with monkeypatch.context() as patch:
        patch.setattr(packstore.Store, "write", fail_once)
        with pytest.raises(OSError, match="certification record write failed") as caught:
            case.certify()
    assert caught.value is failure
    assert attempted == [PROPOSAL_RECORD]
    assert case.bytes_and_absences() == before
    assert review.pending_shape_promotion(case.profile) is None

    assert case.certify()["changed"] == [SHAPE_ITEM, SET_ITEM]
    assert (case.authoritative_root / "pack.yaml").read_bytes() == before[case.authoritative_root / "pack.yaml"]
    assert not (case.set_root / case.set_name).exists()
    assert case.prepare().proposal_id == PROPOSAL


def test_last_item_certification_marks_ready_and_repeat_keeps_history(tmp_path, monkeypatch):
    case = plant_proposal(tmp_path, monkeypatch)
    case.accept()
    original_pack = (case.pack_root / "pack.yaml").read_bytes()

    partial = case.certify(SHAPE_ITEM)
    assert "promoted" not in partial
    assert [row["state"] for row in partial["items"]] == ["certified", "accepted"]
    assert (case.pack_root / "pack.yaml").read_bytes() == original_pack
    assert not (case.set_root / case.set_name).exists()
    assert review.pending_shape_promotion(case.profile) is None

    assert case.certify(SET_ITEM)["changed"] == [SET_ITEM]
    before = case.bytes_and_absences()
    assert (case.pack_root / "pack.yaml").read_bytes() == original_pack
    assert not (case.set_root / case.set_name).exists()
    assert case.prepare().proposal_id == PROPOSAL
    assert case.certify()["unchanged"] == [SHAPE_ITEM, SET_ITEM]
    assert case.bytes_and_absences() == before


@pytest.mark.parametrize("backend", ["local", "folder"])
def test_identical_preexisting_set_is_neither_rewritten_nor_removed(tmp_path, monkeypatch, backend):
    case = plant_proposal(tmp_path, monkeypatch, backend=backend)
    store = packstore.for_profile(case.profile)
    store.write(case.set_name, case.candidate_set)
    case.accept()
    case.certify()
    before = case.bytes_and_absences()
    original = packstore.Store.write
    failure = OSError("pack write failed after landing")

    def fail_once(store, name, data, *, receipt=None):
        assert name != case.set_name
        original(store, name, data, receipt=receipt)
        if name == "pack.yaml" and data == case.candidate_pack:
            raise failure

    with monkeypatch.context() as patch:
        patch.setattr(packstore.Store, "write", fail_once)
        with pytest.raises(OSError, match="pack write failed after landing"):
            case.publish()
    assert case.bytes_and_absences() == before

    def no_set_rewrite(store, name, data, *, receipt=None):
        assert name != case.set_name
        original(store, name, data, receipt=receipt)

    monkeypatch.setattr(packstore.Store, "write", no_set_rewrite)
    case.publish()
    assert (case.set_root / case.set_name).read_bytes() == case.candidate_set


def test_rollback_preserves_a_concurrent_set_change_and_original_failure(tmp_path, monkeypatch):
    case = plant_proposal(tmp_path, monkeypatch, backend="folder")
    case.accept()
    case.certify()
    independent_store = packstore.for_profile(case.profile)
    other_set = b'{"version":"v1","items":[]}\n'
    before = case.bytes_and_absences()
    before.update({root / case.set_name: other_set for root in {case.pack_root, case.authoritative_root}})
    original = packstore.Store.write
    failure = OSError("pack write interrupted")

    def interrupt_pack_write(store, name, data, *, receipt=None):
        if name == "pack.yaml" and data == case.candidate_pack:
            assert (case.set_root / case.set_name).read_bytes() == case.candidate_set
            original(independent_store, case.set_name, other_set)
            raise failure
        original(store, name, data, receipt=receipt)

    monkeypatch.setattr(packstore.Store, "write", interrupt_pack_write)
    with pytest.raises(onboard.OnboardError, match=INSTALLATION_RECOVERY) as caught:
        case.publish()
    assert caught.value.status == 503 and caught.value.__cause__ is failure
    assert str(failure) not in str(caught.value)
    assert any(case.set_name in note for note in failure.__notes__)
    assert case.bytes_and_absences() == before



def test_rollback_preserves_an_equal_byte_replacement_in_another_generation(tmp_path, monkeypatch):
    case = plant_proposal(tmp_path, monkeypatch, backend="folder")
    case.accept()
    case.certify()
    before = case.bytes_and_absences()
    store = packstore.for_profile(case.profile)
    key = store.prefix + case.set_name
    original = packstore.Store.write
    failure = OSError("pack write interrupted")
    generations = []

    def replace_set_then_interrupt_pack(writer, name, data, *, receipt=None):
        if name == "pack.yaml" and data == case.candidate_pack:
            assert receipt is not None and not receipt.attempted
            installed, version = store.remote.get_version(key)
            assert installed == case.candidate_set and version != "0"
            replacement = store.remote.put_version(key, installed, version)
            assert replacement != version
            generations.append(replacement)
            raise failure
        original(writer, name, data, receipt=receipt)

    monkeypatch.setattr(packstore.Store, "write", replace_set_then_interrupt_pack)
    with pytest.raises(onboard.OnboardError, match=INSTALLATION_RECOVERY) as caught:
        case.publish()
    assert caught.value.status == 503 and caught.value.__cause__ is failure
    assert str(failure) not in str(caught.value) and len(generations) == 1
    assert store.remote.get_version(key) == (case.candidate_set, generations[0])
    assert any(case.set_name in note for note in failure.__notes__)
    before.update({root / case.set_name: case.candidate_set for root in {case.pack_root, case.authoritative_root}})
    assert case.bytes_and_absences() == before


@pytest.mark.parametrize("target", ["set", "pack"])
def test_confirmed_folder_publication_rolls_back_when_its_mirror_fails(tmp_path, monkeypatch, target):
    case = plant_proposal(tmp_path, monkeypatch, backend="folder")
    case.accept()
    case.certify()
    before = case.bytes_and_absences()
    name = case.set_name if target == "set" else "pack.yaml"
    mirror = case.pack_root / name
    authoritative = case.authoritative_root / name
    original = packstore._write
    failure = OSError(f"{target} mirror write failed")
    attempted = []

    def fail_mirror_once(path, data):
        if path == mirror and data != before[mirror] and not attempted:
            assert authoritative.read_bytes() == data
            assert (mirror.read_bytes() if mirror.is_file() else None) == before[mirror]
            attempted.append(name)
            raise failure
        original(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(packstore, "_write", fail_mirror_once)
        with pytest.raises(OSError, match=f"{target} mirror write failed") as caught:
            case.publish()
    assert caught.value is failure and attempted == [name]
    assert case.bytes_and_absences() == before
    case.publish()
    assert (case.authoritative_root / "pack.yaml").read_bytes() == case.candidate_pack
    assert (case.set_root / case.set_name).read_bytes() == case.candidate_set


@pytest.mark.parametrize("write", ["set", "pack"])
def test_definite_folder_publication_refusal_restores_pair_and_keeps_certification(tmp_path, monkeypatch, write):
    case = plant_proposal(tmp_path, monkeypatch, backend="folder")
    case.accept()
    case.certify()
    before = case.bytes_and_absences()
    target = case.set_name if write == "set" else "pack.yaml"
    key = packstore.for_profile(case.profile).prefix + target
    authoritative = case.authoritative_root / target
    original = LocalStore.put_version
    failure = StoreRejected("the store explicitly refused the promotion write")
    attempted = []

    def refuse_once(store, name, data, version, **options):
        if name == key and not attempted:
            assert options.get("require_receipt") is True
            assert (authoritative.read_bytes() if authoritative.is_file() else None) == before[authoritative]
            if write == "pack":
                assert (case.set_root / case.set_name).read_bytes() == case.candidate_set
            attempted.append(name)
            raise failure
        return original(store, name, data, version, **options)

    with monkeypatch.context() as patch:
        patch.setattr(LocalStore, "put_version", refuse_once)
        with pytest.raises(StoreRejected, match="explicitly refused") as caught:
            case.publish()
    assert caught.value is failure and attempted == [key]
    assert not getattr(failure, "__notes__", [])
    assert case.bytes_and_absences() == before
    case.publish()
    assert (case.authoritative_root / "pack.yaml").read_bytes() == case.candidate_pack
    assert (case.set_root / case.set_name).read_bytes() == case.candidate_set


@pytest.mark.parametrize("landed", [False, True], ids=["not-landed", "landed"])
def test_unknown_certification_receipt_preserves_review_history_without_installing(tmp_path, monkeypatch, caplog, landed):
    case = plant_proposal(tmp_path, monkeypatch, backend="folder")
    case.accept()
    before = case.bytes_and_absences()
    key = packstore.for_profile(case.profile).prefix + PROPOSAL_RECORD
    original = LocalStore.put_version
    failure = StoreError("the proposal write lost its acknowledgement")
    attempted = []

    def lose_proposal_receipt(store, name, data, version, **options):
        if name != key:
            return original(store, name, data, version, **options)
        assert options.get("require_receipt") is True and not attempted
        assert yaml.safe_load(data)["state"] == "certified"
        attempted.append(data)
        if landed:
            original(store, name, data, version, **options)
        raise failure

    monkeypatch.setattr(LocalStore, "put_version", lose_proposal_receipt)
    with pytest.raises(onboard.OnboardError, match=CERTIFICATION_RECOVERY) as caught:
        case.certify()
    assert caught.value.status == 503 and caught.value.__cause__ is failure
    assert str(failure) not in str(caught.value) and len(attempted) == 1
    assert any(record.exc_info and record.exc_info[1] is failure for record in caplog.records)
    assert any("outcome" in note and "unknown" in note for note in failure.__notes__)
    assert any("kept the review history" in note for note in failure.__notes__)
    assert (case.pack_root / PROPOSAL_RECORD).read_bytes() == before[case.pack_root / PROPOSAL_RECORD]
    expected = attempted[0] if landed else before[case.authoritative_root / PROPOSAL_RECORD]
    assert (case.authoritative_root / PROPOSAL_RECORD).read_bytes() == expected
    for root in {case.pack_root, case.authoritative_root}:
        assert (root / "pack.yaml").read_bytes() == before[root / "pack.yaml"]
        assert not (root / case.set_name).exists()
        history = (root / HISTORY).read_bytes()
        assert history.startswith(before[root / HISTORY]) and b"certify" in history[len(before[root / HISTORY]):]


@pytest.mark.parametrize("write", ["set", "pack"])
@pytest.mark.parametrize("landed", [False, True], ids=["not-landed", "landed"])
def test_unknown_publication_receipt_preserves_unresolved_files_and_certification(tmp_path, monkeypatch, caplog, write, landed):
    case = plant_proposal(tmp_path, monkeypatch, backend="folder")
    case.accept()
    case.certify()
    before = case.bytes_and_absences()
    target = case.set_name if write == "set" else "pack.yaml"
    key = packstore.for_profile(case.profile).prefix + target
    original = LocalStore.put_version
    failure = StoreError(f"the {write} upload lost its acknowledgement")
    attempted = []

    def lose_receipt(store, name, data, version, **options):
        if name != key:
            return original(store, name, data, version, **options)
        assert options.get("require_receipt") is True and not attempted
        attempted.append(data)
        if landed:
            original(store, name, data, version, **options)
        raise failure

    monkeypatch.setattr(LocalStore, "put_version", lose_receipt)
    with pytest.raises(onboard.OnboardError, match=INSTALLATION_RECOVERY) as caught:
        case.publish()
    assert caught.value.status == 503 and caught.value.__cause__ is failure
    assert str(failure) not in str(caught.value) and len(attempted) == 1
    assert any(record.exc_info and record.exc_info[1] is failure for record in caplog.records)
    assert any(target in note and "outcome" in note and "unknown" in note for note in failure.__notes__)
    if write == "pack":
        assert any(f"kept {case.set_name}" in note for note in failure.__notes__)
        for root in {case.pack_root, case.authoritative_root}:
            before[root / case.set_name] = case.candidate_set
    if landed:
        before[case.authoritative_root / target] = attempted[0]
    assert case.bytes_and_absences() == before


def test_pack_publication_conflict_preserves_independent_edit_and_prior_review(tmp_path, monkeypatch):
    case = plant_proposal(tmp_path, monkeypatch, backend="folder")
    case.accept()
    case.certify()
    before = case.bytes_and_absences()
    installed = yaml.safe_load(before[case.authoritative_root / "pack.yaml"])
    installed["manifest"]["version"] = "1.0.1"
    independent_pack = yaml.safe_dump(installed).encode()
    independent_store = packstore.for_profile(replace(case.profile, clients=tmp_path / "independent-clients"))
    original = packstore.Store.write

    def write_after_independent_edit(store, name, data, *, receipt=None):
        if name == "pack.yaml" and data == case.candidate_pack:
            original(independent_store, name, independent_pack)
        original(store, name, data, receipt=receipt)

    monkeypatch.setattr(packstore.Store, "write", write_after_independent_edit)
    with pytest.raises(onboard.OnboardError, match=INSTALLATION_RECOVERY) as caught:
        case.publish()
    failure = caught.value.__cause__
    assert caught.value.status == 409 and isinstance(failure, StoreConflict)
    assert "pack.yaml changed by someone else" in str(failure) and str(failure) not in str(caught.value)
    assert (case.authoritative_root / "pack.yaml").read_bytes() == independent_pack
    assert packstore.for_profile(case.profile).read("pack.yaml") == independent_pack
    assert any(case.set_name in note for note in failure.__notes__)
    for root in {case.pack_root, case.authoritative_root}:
        before[root / "pack.yaml"] = independent_pack
        before[root / case.set_name] = case.candidate_set
    assert case.bytes_and_absences() == before


def test_pack_restore_failure_keeps_the_set_declared_by_the_installed_pack(tmp_path, monkeypatch):
    case = plant_proposal(tmp_path, monkeypatch, backend="folder")
    case.accept()
    case.certify()
    before = case.bytes_and_absences()
    installed_pack = before[case.authoritative_root / "pack.yaml"]
    original = packstore.Store.write
    put = LocalStore.put_version
    pack_key = packstore.for_profile(case.profile).prefix + "pack.yaml"
    failure = OSError("pack publication lost its mirror")

    def fail_pack_mirror(store, name, data, *, receipt=None):
        original(store, name, data, receipt=receipt)
        if name == "pack.yaml" and data == case.candidate_pack:
            raise failure

    def refuse_pack_restore(store, key, data, version, **options):
        if key == pack_key and data == installed_pack:
            raise OSError("pack restore was refused")
        return put(store, key, data, version, **options)

    monkeypatch.setattr(packstore.Store, "write", fail_pack_mirror)
    monkeypatch.setattr(LocalStore, "put_version", refuse_pack_restore)
    with pytest.raises(onboard.OnboardError, match=INSTALLATION_RECOVERY) as caught:
        case.publish()
    assert caught.value.status == 503 and caught.value.__cause__ is failure
    assert str(failure) not in str(caught.value)
    assert any("pack restore was refused" in note for note in failure.__notes__)
    assert any(case.set_name in note for note in failure.__notes__)
    for root in {case.pack_root, case.authoritative_root}:
        before[root / "pack.yaml"] = case.candidate_pack
        before[root / case.set_name] = case.candidate_set
    assert case.bytes_and_absences() == before


def test_different_installed_set_refuses_promotion_without_writes(tmp_path, monkeypatch):
    case = plant_proposal(tmp_path, monkeypatch)
    store = packstore.for_profile(case.profile)
    store.write(case.set_name, b'{"version":"v1","items":[]}\n')
    case.accept()
    before = case.bytes_and_absences()

    with pytest.raises(onboard.OnboardError) as caught:
        case.certify()
    assert caught.value.status == 409
    assert case.bytes_and_absences() == before


@pytest.mark.parametrize("mismatch", ["set digest", "declared sets", "destination"])
def test_mismatched_review_record_leaves_the_installed_files_unchanged(tmp_path, monkeypatch, mismatch):
    case = plant_proposal(tmp_path, monkeypatch)
    case.accept()
    store = packstore.for_profile(case.profile)
    if mismatch == "set digest":
        store.write(case.source, b'{"version":"v1","items":[]}\n')
    else:
        record = yaml.safe_load(store.read(PROPOSAL_RECORD))
        if mismatch == "declared sets":
            record["inputs"]["declared_sets"] = ["golden"]
        else:
            record["items"][-1]["promote_to"]["path"] = f"inputs/other/{STEM}.json"
        store.write(PROPOSAL_RECORD, yaml.safe_dump(record).encode())
    before = case.bytes_and_absences()

    with pytest.raises(onboard.OnboardError) as caught:
        case.certify()
    assert caught.value.status == 409
    assert case.bytes_and_absences() == before


@pytest.mark.parametrize("malformed", [
    b'{"items":', b'[]', b'{"version":"v1"}', b'{"items":{}}',
], ids=["invalid-json", "non-object", "items-missing", "items-not-a-list"])
def test_malformed_set_with_recorded_digest_cannot_be_promoted(tmp_path, monkeypatch, malformed):
    case = plant_proposal(tmp_path, monkeypatch)
    case.accept()
    store = packstore.for_profile(case.profile)
    store.write(case.source, malformed)
    record = yaml.safe_load(store.read(PROPOSAL_RECORD))
    record["inputs"]["sets"][STEM] = hashlib.sha256(malformed).hexdigest()
    store.write(PROPOSAL_RECORD, yaml.safe_dump(record).encode())
    before = case.bytes_and_absences()

    with pytest.raises(onboard.OnboardError, match="JSON object with an items list") as caught:
        case.certify()
    assert caught.value.status == 409
    assert case.bytes_and_absences() == before


def test_shape_snapshot_without_recorded_set_declarations_needs_rebuild(tmp_path, monkeypatch):
    case = plant_proposal(tmp_path, monkeypatch)
    case.accept()
    store = packstore.for_profile(case.profile)
    record = yaml.safe_load(store.read(PROPOSAL_RECORD))
    record["inputs"].pop("declared_sets")
    store.write(PROPOSAL_RECORD, yaml.safe_dump(record).encode())
    before = case.bytes_and_absences()

    with pytest.raises(onboard.OnboardError, match="Rebuild and recheck") as caught:
        case.certify()
    assert caught.value.status == 409
    assert case.bytes_and_absences() == before


def test_alias_only_certification_installs_pack_without_touching_sets(tmp_path, monkeypatch):
    case = plant_proposal(tmp_path, monkeypatch, alias_only=True)
    case.accept()

    result = case.certify()
    assert result["changed"] == [ALIAS_ITEM] and "promoted" not in result
    assert review.pending_shape_promotion(case.profile) is None
    assert (case.pack_root / "pack.yaml").read_bytes() == case.candidate_pack
    assert not (case.set_root / case.set_name).exists()
    assert (case.pack_root / "inputs/rows" / BASE_NAME).read_bytes() == BASE_SET
