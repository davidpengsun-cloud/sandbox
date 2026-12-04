"""A certified shape cannot be released before its checked pair is installed."""
import hashlib
import json

import pytest
import yaml

from kge import packstore
from kge.graph import history, load, release
from kge.pipeline import objstore, roles
from kge.pipeline.profile import Profile


MODEL = "c" * 64
STEM = "shapes_receipts_v1"
QUESTIONS = b'{"version":"v1","items":[]}\n'


def _proposal(tmp_path, monkeypatch, fixture, *, stored=False):
    monkeypatch.delenv("STORE_URL", raising=False)
    if stored:
        monkeypatch.setenv("STORE_URL", (tmp_path / "objects").as_uri())
    prof = Profile("acme", "acme", tmp_path / "clients", tmp_path / "artifacts", tmp_path / "store",
                   tmp_path / "landing", tmp_path / "build" / "estate" / "warehouses", identities=None, baseline=None,
                   registry=tmp_path / "profiles.yaml")
    store = packstore.for_profile(prof)
    path = f"{fixture}/{STEM}.json" if fixture else f"{STEM}.json"
    pack = yaml.safe_dump({"manifest": {"inputs": {"estate": {"fixture": fixture} if fixture else {"generator": "sample"},
                                                   "sets": [STEM]}}}).encode()
    proposal = {"candidate_hash": MODEL, "items": [{"kind": "set", "id": f"set:{STEM}", "set": STEM,
                 "accepted_as": "business", "certified_as": "steward",
                 "promote_to": {"root": "fixture" if fixture else "estate", "path": path}}],
                "inputs": {"pack": "proposals/open/acme", "fixture": fixture, "declared_sets": [STEM],
                           "sets": {STEM: hashlib.sha256(QUESTIONS).hexdigest()}}}
    store.write("proposals/open/proposal.yaml", yaml.safe_dump(proposal).encode())
    store.write("proposals/open/acme/pack.yaml", pack)
    return prof, store, path, pack


def _mark_checked_inputs(prof, pack):
    path = prof.store / prof.client / MODEL / release.INPUTS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"model_hash": MODEL, "files": {"pack.yaml": hashlib.sha256(pack).hexdigest()}}))


@pytest.mark.parametrize("fixture", ["source/fixture", None])
def test_first_shape_release_requires_the_checked_canonical_pair(tmp_path, monkeypatch, fixture):
    prof, store, path, pack = _proposal(tmp_path, monkeypatch, fixture)
    installed_set = store if fixture else packstore.Store(prof.estate())
    store.write("pack.yaml", b"before")
    _mark_checked_inputs(prof, pack)
    with pytest.raises(release.Unreleasable, match="checked pack and shape set are not installed"):
        history.review_proposals(prof, MODEL, False)
    store.write("pack.yaml", pack)
    with pytest.raises(release.Unreleasable, match="checked pack and shape set are not installed"):
        history.review_proposals(prof, MODEL, False)
    installed_set.write(path, b'{"version":"v2","items":[]}\n')
    with pytest.raises(release.Unreleasable, match="checked pack and shape set are not installed"):
        history.review_proposals(prof, MODEL, False)
    installed_set.write(path, QUESTIONS)
    history.review_proposals(prof, MODEL, False)
    history.review_proposals(prof, MODEL, False)


def test_direct_release_requires_onboarding_even_with_identical_proposal_files(tmp_path, monkeypatch):
    prof, store, path, pack = _proposal(tmp_path, monkeypatch, "source/fixture")
    store.write("pack.yaml", pack)
    store.write(path, QUESTIONS)
    folder = prof.artifacts / prof.client / MODEL
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text("{}")
    monkeypatch.setattr(load, "read_artifact", lambda *_: {"model_hash": MODEL})
    with pytest.raises(release.Unreleasable, match="run onboarding checks for the certified proposal"):
        release.release(prof, MODEL)
    assert prof.model_hash() is None


def test_sign_off_requires_onboarded_shape_inputs(tmp_path, monkeypatch):
    prof, store, path, pack = _proposal(tmp_path, monkeypatch, "source/fixture")
    graph = prof.at(MODEL).graph_path()
    monkeypatch.setattr(release, "checked", lambda *_: {"run_id": "fresh-check"})
    monkeypatch.setattr(roles, "candidate_roles", lambda *_: {"steward": {"processes": [release.CERTIFICATION]}})
    store.write("pack.yaml", pack)
    store.write(path, QUESTIONS)

    with pytest.raises(release.Unreleasable, match="run onboarding checks for the certified proposal"):
        release.sign_off(prof, MODEL, role="steward")
    assert release.marked(graph, release.SIGNOFF) is None

    _mark_checked_inputs(prof, pack)
    assert release.sign_off(prof, MODEL, role="steward")["run_id"] == "fresh-check"


def test_stored_shape_release_checks_authority_without_changing_local_stage(tmp_path, monkeypatch):
    prof, store, path, pack = _proposal(tmp_path, monkeypatch, "source/fixture", stored=True)
    store.write("pack.yaml", pack)
    store.write(path, QUESTIONS)
    _mark_checked_inputs(prof, pack)
    store.path("pack.yaml").write_bytes(b"local stage")
    store.path(path).write_bytes(b"local set stage")
    history.review_proposals(prof, MODEL, False)
    store.remote.put(store.prefix + path, b"other stored inputs")
    with pytest.raises(release.Unreleasable, match="checked pack and shape set are not installed"):
        history.review_proposals(prof, MODEL, False)
    assert store.path("pack.yaml").read_bytes() == b"local stage"
    assert store.path(path).read_bytes() == b"local set stage"


def test_alias_and_repeated_releases_keep_the_existing_review_gate(tmp_path, monkeypatch):
    prof, store, _, _ = _proposal(tmp_path, monkeypatch, "source/fixture")
    history.review_proposals(prof, MODEL, True)
    alias = {"candidate_hash": MODEL, "items": [{"kind": "alias", "id": "alias:weekly count",
              "accepted_as": "business", "certified_as": "steward"}]}
    store.write("proposals/open/proposal.yaml", yaml.safe_dump(alias).encode())
    history.review_proposals(prof, MODEL, False)


def test_stored_estate_checks_the_set_in_authoritative_work(tmp_path, monkeypatch):
    prof, store, path, pack = _proposal(tmp_path, monkeypatch, None, stored=True)
    monkeypatch.setattr(history, "ROOT", tmp_path)
    store.write("pack.yaml", pack)
    _mark_checked_inputs(prof, pack)
    estate = packstore.Store(prof.estate())
    estate.write(path, QUESTIONS)

    with pytest.raises(release.Unreleasable, match="checked pack and shape set are not installed"):
        history.review_proposals(prof, MODEL, False)

    archived = estate.path(path)
    archived.write_bytes(b"other set contents")
    store.remote.put(objstore.work_key(prof), objstore.tarball(tmp_path, [archived]))
    archived.write_bytes(QUESTIONS)
    with pytest.raises(release.Unreleasable, match="checked pack and shape set are not installed"):
        history.review_proposals(prof, MODEL, False)

    store.remote.put(objstore.work_key(prof), objstore.tarball(tmp_path, [archived]))
    history.review_proposals(prof, MODEL, False)
