"""Store-backed local services refresh profiles and discover their first release."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from kge.adapters import released
from kge.pipeline import objstore
from kge.services.onboard import jobs, routes as onboard
from kge.services.quality import routes as quality


@pytest.mark.parametrize("store_url", ["", "   ", "file:///unused-store"])
def test_current_profile_pulls_with_store_url_without_cloud(monkeypatch, store_url):
    monkeypatch.setenv("STORE_URL", store_url)
    monkeypatch.setattr(jobs, "_cloud", lambda: False)
    app = SimpleNamespace(PROFILE=object())
    refreshed, store = object(), object()
    calls = Mock()
    calls.pull_config.return_value = refreshed
    calls.store.return_value = store
    monkeypatch.setattr(jobs, "the_store", calls.store)
    monkeypatch.setattr(jobs, "pull_config", calls.pull_config)
    monkeypatch.setattr(jobs, "pull_work", calls.pull_work)
    result = jobs.current_profile(app)
    if store_url.strip():
        assert result is refreshed
        assert calls.mock_calls == [call.store(), call.pull_config(store, jobs.ROOT),
                                    call.store(), call.pull_work(store, jobs.ROOT, refreshed)]
    else:
        assert result is app.PROFILE
        assert calls.mock_calls == []


@pytest.mark.parametrize("store_url", ["", "   ", "file:///unused-store"])
def test_first_release_follows_with_store_url_without_cloud(monkeypatch, store_url):
    monkeypatch.setenv("STORE_URL", store_url)
    monkeypatch.setattr(jobs, "_cloud", lambda: False)
    released = []
    prof = SimpleNamespace(model_hash=lambda: released[-1] if released else None)
    calls = Mock()
    store = object()
    calls.store.return_value = store
    calls.fetch.side_effect = lambda *args: released.append("ab" * 32)
    app = SimpleNamespace(PROFILE=prof, switch=calls.switch)
    monkeypatch.setattr(jobs, "the_store", calls.store)
    monkeypatch.setattr(jobs, "fetch", calls.fetch)
    jobs.follow_first_release(app)
    if store_url.strip():
        assert calls.mock_calls == [call.store(), call.fetch(store, jobs.ROOT, prof), call.switch()]
    else:
        assert calls.mock_calls == []


def test_first_release_already_present_locally_switches_without_store(monkeypatch):
    monkeypatch.delenv("STORE_URL", raising=False)
    monkeypatch.setattr(jobs, "_cloud", lambda: False)
    fetch = Mock()
    monkeypatch.setattr(jobs, "fetch", fetch)
    app = SimpleNamespace(PROFILE=SimpleNamespace(model_hash=lambda: "ab" * 32), switch=Mock())
    jobs.follow_first_release(app)
    fetch.assert_not_called()
    app.switch.assert_called_once_with()


CLIENT = "acme"
FIRST_HASH = "a" * 64
SECOND_HASH = "b" * 64
FIRST_RUN = "20261130T010000Z-first"
SECOND_RUN = "20261130T020000Z-second"
QUESTIONS = ["What is the synthetic count?", "What is the synthetic amount?"]


def baseline_filename(run):
    return run + ".json"


def archive(members):
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        paths = []
        for name, text in members.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            paths.append(path)
        return objstore.tarball(root, paths)


def publish_release(store, model_hash, release_id):
    identity = released.identity({"hash": model_hash, "release": release_id})
    prefix = f"releases/{CLIENT}"
    graph = f"build/stores/{CLIENT}/{model_hash}"
    artifact = f"build/artifacts/{CLIENT}/{model_hash}"
    store.put(f"{prefix}/{model_hash}/{release_id}.tar.gz", archive({
        f"{graph}/{released.RECORD}": json.dumps(identity),
        f"{artifact}/manifest.json": json.dumps({"client": CLIENT}),
    }))
    store.put(f"{prefix}/identity.json", json.dumps(identity).encode())
    store.put(f"{prefix}/current", model_hash.encode() + b"\n")


def publish_baseline(store, run, passing):
    filename = baseline_filename(run)
    baseline = {
        "profile": CLIENT, "run_id": run, "sets": {"golden": {"file": "golden.json", "version": "v1"}},
        "items": {"golden": {str(i): {"graph": {"pass_rate": int(i == passing)}} for i in range(len(QUESTIONS))}},
    }
    store.put(f"clients/{CLIENT}/baselines/{filename}", json.dumps(baseline).encode())
    work = {f"build/{CLIENT}/golden.json": json.dumps({
        "version": "v1", "items": [{"id": str(i), "question": q} for i, q in enumerate(QUESTIONS)],
    })}
    for record in [FIRST_RUN] + ([run] if run != FIRST_RUN else []):
        prefix = f"build/stores/{CLIENT}/run/runs/{record}"
        work[f"{prefix}/manifest.json"] = json.dumps({"run_id": record, "arms": [{"arm": "graph", "mode": "rules"}]})
        work[f"{prefix}/report.html"] = f"<p>Report for {record}</p>"
    store.put(f"work/{CLIENT}.tar.gz", archive(work))

    paths = {name: f"../build/{name}" for name in ("artifacts", "stores", "landing")}
    registry = {"default": CLIENT, "profiles": {CLIENT: {
        "client": CLIENT, "clients": "../clients", "artifacts": paths["artifacts"], "store": paths["stores"],
        "landing": paths["landing"], "warehouses": f"../build/{CLIENT}/warehouses",
        "baseline": f"../clients/{CLIENT}/baselines/{filename}",
    }}}
    store.put(objstore.REGISTRY, yaml.safe_dump(registry).encode())


@pytest.fixture
def pages(tmp_path, monkeypatch):
    from kge import app

    root = tmp_path / "service"
    monkeypatch.setenv("STORE_URL", (tmp_path / "bucket").as_uri())
    monkeypatch.setenv("GRAPH_STORE", "ladybug")
    monkeypatch.setenv("APP_STATE_BACKEND", "files")
    monkeypatch.setattr(jobs, "ROOT", root)
    store = objstore.the_store()
    store.put(f"clients/{CLIENT}/pack.yaml", f"manifest: {{client: {CLIENT}}}\n".encode())
    publish_release(store, FIRST_HASH, "release-1")
    publish_baseline(store, FIRST_RUN, passing=0)
    profile = objstore.pull_config(store, root).serve()
    objstore.pull_work(store, root, profile)
    objstore.fetch(store, root, profile)

    swaps = []

    def open_engine(prof):
        pinned = prof.pin()
        swaps.append(pinned.model_hash())
        return SimpleNamespace(profile=pinned, identity=pinned.identity(), UNIT_ORDER=[], g=SimpleNamespace(),
                               close=lambda: None)

    monkeypatch.setattr(app, "PROFILE", profile)
    monkeypatch.setattr(app, "SERVE_HASH", "")
    monkeypatch.setattr(app, "DEFAULT_ARM", "graph")
    monkeypatch.setattr(app.Engine, "serving", open_engine)
    monkeypatch.setattr(app, "Combined", lambda eng: eng)
    monkeypatch.setattr(app, "Agent", lambda eng: eng)
    monkeypatch.setattr(app, "_engine", open_engine(profile))
    monkeypatch.setattr(app, "_combined", None)
    monkeypatch.setattr(app, "_agent", None)
    monkeypatch.setattr(app, "_references", {})
    monkeypatch.setattr(app, "_retired", {})
    monkeypatch.setattr(app, "UNRELEASED_MESSAGE", None)

    monkeypatch.setattr(app, "principal", lambda request: "reader@example.test")
    monkeypatch.setattr(onboard.core, "permissions", lambda *args, **kwargs: {"participant": True, "release": False})
    monkeypatch.setattr(onboard.core, "show", lambda prof: {"units": []})
    monkeypatch.setattr(quality.identity, "readable_units", lambda *_: [])
    monkeypatch.setattr(quality.service, "suggestions_meta", lambda *_: {})
    api = FastAPI()
    api.include_router(onboard.router)
    api.include_router(quality.router)
    api.dependency_overrides[quality.principal] = lambda: "reader@example.test"

    work_reads = []
    get = type(store).get

    def count_get(bucket, key):
        if bucket.root == store.root and key == objstore.work_key(profile):
            work_reads.append(key)
        return get(bucket, key)

    monkeypatch.setattr(type(store), "get", count_get)
    return SimpleNamespace(http=TestClient(api), store=store, profile=profile, swaps=swaps, work_reads=work_reads)


def response(pages, path):
    result = pages.http.get(path)
    assert result.status_code == 200, (path, result.text)
    return result.json()


def check_baseline(pages, run, passing, first="/ab"):
    other = "/golden" if first == "/ab" else "/ab"
    for path in (first, other):
        result = response(pages, path)
        if path == "/ab":
            assert result["baseline"] == baseline_filename(run), result
            assert result["runs"][0]["run_id"] == run, result
        else:
            [golden] = result["sets"]
            assert golden["questions"] == QUESTIONS
            assert golden["samples"] == [QUESTIONS[passing]]
            assert golden["misses"] == [QUESTIONS[1 - passing]]


@pytest.mark.parametrize("first", ["/ab", "/golden"])
@pytest.mark.parametrize("baseline_before_poll", [True, False], ids=["already-published", "published-after-switch"])
def test_stored_quality_follows_the_current_baseline(pages, baseline_before_poll, first):
    check_baseline(pages, FIRST_RUN, passing=0)
    publish_release(pages.store, SECOND_HASH, "release-2")
    if baseline_before_poll:
        publish_baseline(pages.store, SECOND_RUN, passing=1)
    status = response(pages, "/onboard")
    assert status["serving"] == SECOND_HASH
    if not baseline_before_poll:
        check_baseline(pages, FIRST_RUN, passing=0)
        publish_baseline(pages.store, SECOND_RUN, passing=1)

    check_baseline(pages, SECOND_RUN, passing=1, first=first)
    prior_reads = len(pages.work_reads)
    [current, *_] = response(pages, "/ab")["runs"]
    report = pages.http.get(current["report"])
    assert report.status_code == 200
    assert report.text == f"<p>Report for {SECOND_RUN}</p>"
    check_baseline(pages, SECOND_RUN, passing=1, first=first)
    assert len(pages.work_reads) == prior_reads
    assert pages.swaps == [FIRST_HASH, SECOND_HASH]
    assert pages.store.get(f"clients/{CLIENT}/baselines/{baseline_filename(FIRST_RUN)}") is not None


@pytest.mark.parametrize("pinned", [False, True], ids=["local", "pinned-preview"])
def test_local_and_pinned_quality_keeps_its_own_baseline(pages, pinned, monkeypatch):
    from kge import app

    publish_release(pages.store, SECOND_HASH, "release-2")
    publish_baseline(pages.store, SECOND_RUN, passing=1)
    if pinned:
        monkeypatch.setattr(app, "PROFILE", pages.profile.at(FIRST_HASH))
        monkeypatch.setattr(app, "SERVE_HASH", FIRST_HASH)
    else:
        monkeypatch.delenv("STORE_URL")
    check_baseline(pages, FIRST_RUN, passing=0)
    assert not pages.work_reads
    assert pages.swaps == [FIRST_HASH]
