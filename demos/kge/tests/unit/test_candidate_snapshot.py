"""The improvement candidate keeps its own question sets and publishes their review metadata together."""
from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path
from subprocess import CompletedProcess

import pytest
import yaml

from kge import packstore
from kge.estate.onboard import OnboardError
from kge.improve import CannotImprove, abtest, snapshot
from kge.improve.edits import set_text
from kge.pipeline.objstore import read_proposal_record
from kge.pipeline.profile import Profile
from tests.unit.test_proposal_promotion import plant_proposal

BASE_SETS = {"golden": b'{"items": []}\n', "checks_v2": b'{"version": "v2", "items": []}\n',
             "heldout": b"synthetic opaque evidence\x00\n"}
UNIT_SET = b'{"version": "v1", "items": []}\n'
STEM = "shapes_selected_v1"
NEW_SET = {"version": "v1", "items": [{"id": "selected-01", "question": "Show the synthetic result"}]}
SHAPE = {"id": "shape:selected", "section": "shapes", "kind": "shape", "shape": {"id": "selected"},
         "unit": "work", "proposer": "mock", "set": {"document": NEW_SET, "stem": STEM,
                                                       "name": "shapes_selected", "version": "v1", "items": ["selected-01"]}}


@pytest.fixture
def profile(tmp_path, monkeypatch):
    monkeypatch.delenv("STORE_URL", raising=False)
    return Profile("acme", "acme", tmp_path / "clients", tmp_path / "artifacts", tmp_path / "stores",
                   tmp_path / "landing", tmp_path / "estate" / "warehouses", identities=None, baseline=None, registry=None)


def plant(prof, proposal_dir: Path, fixture: str | None, *, proposed: bool = False):
    pack = proposal_dir / prof.client
    (pack / "units/work").mkdir(parents=True)
    inputs = {"fixture": fixture} if fixture else {"generator": "sample"}
    stems = [*BASE_SETS, *([STEM] if proposed else [])]
    (pack / "pack.yaml").write_text(yaml.safe_dump({"manifest": {"inputs": {"estate": inputs, "sets": stems}}}))
    for folder in {prof.estate(), pack / fixture if fixture else prof.estate()}:
        folder.mkdir(parents=True, exist_ok=True)
        for stem, data in BASE_SETS.items():
            (folder / f"{stem}.json").write_bytes(data)
    (prof.estate() / "team_work_v1.json").write_bytes(UNIT_SET)
    (prof.estate() / "team_other_v1.json").write_bytes(UNIT_SET)
    return pack


@pytest.mark.parametrize("client,fixture,remote", [
    ("acme", "data/inputs", False), ("acme", None, False),
    ("acme", "data/inputs", True), ("acme", None, True),
    ("sets", "data/inputs", True),
])
def test_build_publishes_complete_candidate_snapshot(profile, tmp_path, monkeypatch, client, fixture, remote):
    prof = replace(profile, id=client, client=client)
    if remote:
        monkeypatch.setenv("STORE_URL", (tmp_path / "remote").as_uri())
    pdir = abtest.proposal_dir(prof, "open")
    pack = plant(prof, pdir, fixture, proposed=True)
    client_root = prof.clients / prof.client
    client_root.joinpath("pack.yaml").write_bytes(b"served pack\n")
    store = packstore.for_profile(prof)
    store.write("pack.yaml", b"served pack\n")
    before = {name: store.read(name) for name in store.list() if not name.startswith("proposals/")}
    estate_before = {fp.name: fp.read_bytes() for fp in prof.estate().iterdir()}

    def step(args, selected, **kwargs):
        if args[0] == "kge.compiler.compile":
            (pack / "pack.lock").write_bytes(b"compiled lock\n")
        return CompletedProcess(args, 0, f"{selected.artifacts / selected.client / ('b' * 64)}/\n", "")

    monkeypatch.setattr(abtest, "write_candidate_pack", lambda *_: ("1.1.0", [SHAPE], []))
    monkeypatch.setattr(abtest, "_run_cmd", step)
    built = abtest.build_candidate(prof, "open", [SHAPE],
                                  {"base_pack_hash": "a" * 64, "served_hash": "c" * 64, "base_version": "1.0.0"})

    sets = {**BASE_SETS, "team_work_v1": UNIT_SET, STEM: set_text(NEW_SET).encode()}
    expected_root = "proposals/open/_sets" if client == "sets" else "proposals/open/sets"
    assert built["inputs"] == {"pack": f"proposals/open/{client}", "set_root": expected_root, "fixture": fixture,
                               "declared_sets": [*BASE_SETS, STEM],
                               "sets": {stem: hashlib.sha256(data).hexdigest() for stem, data in sets.items()}}
    assert {fp.stem: fp.read_bytes() for fp in (client_root / expected_root).iterdir()} == sets
    assert {stem: store.read(f"{expected_root}/{stem}.json") for stem in sets} == sets
    assert store.read(f"proposals/open/{client}/pack.yaml") == (pack / "pack.yaml").read_bytes()
    assert store.read(f"proposals/open/{client}/pack.lock") == b"compiled lock\n"
    record = read_proposal_record(store, "proposals/open/proposal.yaml")
    assert record["inputs"] == built["inputs"] and record["items"] == built["proposal_items"]
    item = record["items"][-1]
    assert item["kind"] == "set" and item["file"] == f"{expected_root}/{STEM}.json"
    target = {"root": "fixture", "path": f"{fixture}/{STEM}.json"} if fixture else {"root": "estate", "path": f"{STEM}.json"}
    assert item["promote_to"] == target
    assert {name: store.read(name) for name in store.list() if not name.startswith("proposals/")} == before
    assert {fp.name: fp.read_bytes() for fp in prof.estate().iterdir()} == estate_before


@pytest.mark.parametrize("problem", ["missing", "different", "undeclared"])
def test_invalid_source_cannot_publish_a_partial_snapshot(profile, problem):
    pdir = abtest.proposal_dir(profile, "open")
    pack = plant(profile, pdir, "data/inputs")
    source = pack / "data/inputs/checks_v2.json"
    new = None
    if problem == "missing":
        source.unlink()
    elif problem == "different":
        source.write_bytes(b"different bytes\n")
    else:
        new = STEM, NEW_SET
    with pytest.raises(CannotImprove):
        snapshot.take(profile, pdir, new)
    assert not (pdir / "sets").exists() and not list(pdir.glob(".sets-*"))
    assert (profile.estate() / "checks_v2.json").read_bytes() == BASE_SETS["checks_v2"]


def test_malformed_input_declaration_reports_candidate_error(profile):
    pdir = abtest.proposal_dir(profile, "open")
    pack = plant(profile, pdir, "fixture")
    (pack / "pack.yaml").write_text("manifest: {inputs: {estate: {fixture: 0000-01-01}, sets: [golden]}}\n")

    with pytest.raises(CannotImprove, match="invalid candidate inputs: year 0 is out of range"):
        snapshot.take(profile, pdir, None)
    assert not (pdir / "sets").exists()


def test_existing_sets_are_preserved_across_snapshot_retry(profile):
    pdir = abtest.proposal_dir(profile, "open")
    pack = plant(profile, pdir, "fixture")
    existing = snapshot.take(profile, pdir, None)
    assert snapshot.take(profile, pdir, None) == existing
    different = b"a different set\n"
    (pack / "fixture/checks_v2.json").write_bytes(different)
    (profile.estate() / "checks_v2.json").write_bytes(different)
    with pytest.raises(CannotImprove, match="already exists with different inputs"):
        snapshot.take(profile, pdir, None)
    assert (pdir / "sets/checks_v2.json").read_bytes() == BASE_SETS["checks_v2"]


def test_legacy_pack_includes_discovered_estate_sets(profile):
    pdir = abtest.proposal_dir(profile, "open")
    pack = plant(profile, pdir, "fixture")
    (pack / "fixture/schema.yaml").write_text("warehouses: {}\n")
    (pack / "pack.yaml").write_text("tests: {sets: [{name: golden, version: v2}]}\n")
    copied = snapshot.take(profile, pdir, None)
    assert copied["fixture"] == "fixture"
    assert "declared_sets" not in copied
    assert set(copied["sets"]) == {"golden", "checks_v2", "team_work_v1", "team_other_v1"}


def test_legacy_snapshot_uses_base_sets_declared_in_candidate_includes(profile):
    pdir = abtest.proposal_dir(profile, "open")
    pack = pdir / profile.client
    (pack / "declarations").mkdir(parents=True)
    (pack / "pack.yaml").write_text("manifest: {includes: [declarations/tests.yaml]}\n")
    (pack / "declarations/tests.yaml").write_text("tests: {sets: [{name: heldout, version: v1}]}\n")
    profile.estate().mkdir(parents=True)
    heldout = BASE_SETS["heldout"]
    (profile.estate() / "heldout.json").write_bytes(heldout)

    copied = snapshot.take(profile, pdir, None)

    assert copied["sets"] == {"heldout": hashlib.sha256(heldout).hexdigest()}
    assert (pdir / "sets/heldout.json").read_bytes() == heldout
    assert not (pdir / "sets/golden.json").exists()


def test_certification_cannot_install_a_pack_without_its_proposed_set(tmp_path, monkeypatch):
    case = plant_proposal(tmp_path, monkeypatch)
    case.accept()
    packstore.for_profile(case.profile).delete(case.source)
    before = case.bytes_and_absences()

    with pytest.raises(OnboardError, match="missing") as caught:
        case.certify()
    assert caught.value.status == 409
    assert case.bytes_and_absences() == before
    assert not (case.set_root / case.set_name).exists()
