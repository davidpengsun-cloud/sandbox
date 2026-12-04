"""Release-run shape scores join durable live counters without reading question inputs."""
import hashlib
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from kge.adapters.objstore import open_store
from kge.adapters.shadowlog.seals import StoreShadowSeals
from kge.eval import shapefold
from tests.unit.test_shape_fold import by_id


def history(*runs):
    return shapefold.events([{"release": "r0" if i == 2 else f"r{i}", "model_hash": "a" * 64, "run_id": run,
                              "released_at": f"2026-01-0{i + 1}T00:00:00Z",
                              "rollback_of": "r0" if i == 2 else None} for i, run in enumerate(runs)])


def score(passed=2):
    return {"id": "shape.one", "stage": "specify", "tests": {
        "graph": {"passed": passed, "of": 3, "wrong": 0}, "items": ["set:item"],
        "apart": [{"question": "private"}]}, "agreement": {"agreed": 1, "of": 2},
        "examples": {"replayed": 1, "of": 2, "drafts": 1, "failed": [{"id": "example", "why": "private"}]},
        "detail": [{"question": "private", "sql": "private"}]}


def write_run(tmp_path, run="run-1", row=None):
    folder = tmp_path / "runs" / run
    folder.mkdir(parents=True, exist_ok=True)
    report = {"format": 1, "run_id": run, "model_hash": "a" * 64, "shapes": [row or score()]}
    (folder / "shapes.json").write_text(json.dumps(report))
    (folder / "manifest.json").write_text(json.dumps({"run_id": run, "graph": {"artifact": "a" * 64}}))
    return folder


def read(tmp_path, events):
    return shapefold.test_scores(SimpleNamespace(run_dir=lambda: tmp_path), events,
                                {event.index: {"shape.one": "specify"} for event in events})


def test_exact_run_distinguishes_repeated_model_and_rollback_and_keeps_scalar_examples(tmp_path):
    write_run(tmp_path, "run-1")
    write_run(tmp_path, "run-2", score(3))
    events = history("run-1", "run-2", "run-1")
    found = read(tmp_path, events)
    assert [found[i]["shape.one"]["passed"] for i in range(3)] == [2, 3, 2]
    assert found[0]["shape.one"] == found[2]["shape.one"]
    counts = found[0]["shape.one"]
    assert (counts["total"], counts["agreed"], counts["compared"]) == (3, 1, 2)
    assert (counts["examples_passed"], counts["examples_total"], counts["examples_replayed"]) == (1, 2, False)
    assert counts["source_sha256"] == hashlib.sha256((tmp_path / "runs/run-1/shapes.json").read_bytes()).hexdigest()
    assert "private" not in json.dumps(found)


def test_tested_specify_is_folded_and_survives_pruned_report_and_repeated_fold(tmp_path):
    folder = write_run(tmp_path)
    events = history("run-1")
    stages = {0: {"shape.one": "specify"}}
    seals = StoreShadowSeals(open_store(str(tmp_path / "seals")), "client")
    rows, _ = shapefold._durable(events, shapefold.assign([], events), stages, seals, tests=read(tmp_path, events))
    data = by_id(rows)[("shape.one", events[0].id)]
    assert data["stage"] == "specify" and data["event_number"] == 0
    assert data["tests"]["passed"] == 2
    (folder / "shapes.json").unlink()
    repeated, _ = shapefold._durable(events, shapefold.assign([], events), stages, seals, tests=read(tmp_path, events))
    assert repeated == rows


def test_legacy_missing_run_never_uses_latest_same_model_report(tmp_path):
    write_run(tmp_path, "newer")
    assert read(tmp_path, history(None, "missing")) == {}


@pytest.mark.parametrize("file,key,value", [
    ("shapes.json", "run_id", "another"), ("shapes.json", "model_hash", "b" * 64),
    ("shapes.json", "format", True), ("manifest.json", "run_id", "another"),
    ("manifest.json", "graph", {"artifact": "b" * 64}),
])
def test_wrong_run_or_model_is_refused(tmp_path, file, key, value):
    folder = write_run(tmp_path)
    payload = json.loads((folder / file).read_text())
    payload[key] = value
    (folder / file).write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="release run"):
        read(tmp_path, history("run-1"))


@pytest.mark.parametrize("run", ["../escape", "/absolute", 4, "", "run.name"])
def test_invalid_run_never_reads_a_path(tmp_path, run):
    with pytest.raises(ValueError, match="run id"):
        read(tmp_path, history(run))


@pytest.mark.parametrize("change", [
    {"passed": True}, {"passed": 4}, {"wrong": -1}, {"compared": 4}, {"items": ["set:item", "set:item"]},
    {"examples_passed": 3}, {"examples_total": True}, {"examples_replayed": True}, {"question": "private"},
])
def test_invalid_safe_counts_are_refused(tmp_path, change):
    write_run(tmp_path)
    event = history("run-1")[0]
    counts = read(tmp_path, (event,))[0]["shape.one"]
    counts.update(change)
    with pytest.raises(ValueError):
        shapefold._test_counts(counts, event)


def test_sealed_source_cannot_be_replaced_at_the_same_run(tmp_path):
    write_run(tmp_path)
    events = history("run-1")
    stages = {0: {"shape.one": "specify"}}
    seals = StoreShadowSeals(open_store(str(tmp_path / "seals")), "client")
    shapefold._durable(events, shapefold.assign([], events), stages, seals, tests=read(tmp_path, events))
    before = deepcopy(seals.snapshot())
    write_run(tmp_path, row=score(3))
    with pytest.raises(ValueError, match="test evidence changed"):
        shapefold._durable(events, shapefold.assign([], events), stages, seals, tests=read(tmp_path, events))
    assert seals.snapshot() == before


def test_approved_item_ids_keep_upstream_string_semantics(tmp_path):
    row = score()
    row["tests"]["items"] = ["entrée/三", "item/" + "a" * 300]
    write_run(tmp_path, row=row)
    events = history("run-1")
    found = read(tmp_path, events)
    assert found[0]["shape.one"]["items"] == row["tests"]["items"]
    seals = StoreShadowSeals(open_store(str(tmp_path / "seals")), "client")
    rows, _ = shapefold._durable(events, shapefold.assign([], events), {0: {"shape.one": "specify"}},
                                 seals, tests=found)
    assert by_id(rows)[("shape.one", events[0].id)]["tests"]["items"] == row["tests"]["items"]


def test_present_empty_report_cannot_hide_previous_nonempty_sealed_scores(tmp_path):
    folder = write_run(tmp_path)
    events = history("run-1")
    stages = {0: {"shape.one": "specify"}}
    seals = StoreShadowSeals(open_store(str(tmp_path / "seals")), "client")
    shapefold._durable(events, shapefold.assign([], events), stages, seals, tests=read(tmp_path, events))
    before = deepcopy(seals.snapshot())
    report = json.loads((folder / "shapes.json").read_text())
    report["shapes"] = []
    (folder / "shapes.json").write_text(json.dumps(report))
    with pytest.raises(ValueError, match="every compiled declaration"):
        read(tmp_path, events)
    assert seals.snapshot() == before


def test_present_empty_report_cannot_discard_sealed_scores_with_verified_empty_catalogue(tmp_path):
    folder = write_run(tmp_path)
    events = history("run-1")
    seals = StoreShadowSeals(open_store(str(tmp_path / "seals")), "client")
    shapefold._durable(events, shapefold.assign([], events), {0: {"shape.one": "specify"}},
                      seals, tests=read(tmp_path, events))
    before = deepcopy(seals.snapshot())
    report = json.loads((folder / "shapes.json").read_text())
    report["shapes"] = []
    (folder / "shapes.json").write_text(json.dumps(report))
    unavailable = {0: {}}
    found = shapefold.test_scores(SimpleNamespace(run_dir=lambda: tmp_path), events, unavailable)
    with pytest.raises(ValueError, match="test evidence changed"):
        shapefold._durable(events, shapefold.assign([], events), unavailable, seals, tests=found)
    assert seals.snapshot() == before


def test_pruned_exact_run_scores_return_for_rollback_without_borrowing_another_run(tmp_path):
    folder = write_run(tmp_path)
    initial = history("run-1")
    seals = StoreShadowSeals(open_store(str(tmp_path / "seals")), "client")
    first, _ = shapefold._durable(initial, shapefold.assign([], initial), {0: {"shape.one": "specify"}},
                                 seals, tests=read(tmp_path, initial))
    expected = by_id(first)[("shape.one", initial[0].id)]["tests"]
    (folder / "shapes.json").unlink()
    events = history("run-1", "different-run", "run-1")
    stages = {event.index: {"shape.one": "specify"} for event in events}
    rows, _ = shapefold._durable(events, shapefold.assign([], events), stages, seals, tests=read(tmp_path, events))
    got = by_id(rows)
    assert got[("shape.one", events[0].id)]["tests"] == expected
    assert got[("shape.one", events[2].id)]["tests"] == expected
    assert ("shape.one", events[1].id) not in got
    assert got[("shape.one", events[2].id)]["event"]["rollback"] is True
    assert got[("shape.one", events[2].id)]["live"]["compared"] == 0
    assert shapefold._durable(events, shapefold.assign([], events), stages, seals)[0] == rows


def test_rollback_uses_published_identity_run_despite_newer_model_run_in_history(tmp_path):
    folder = write_run(tmp_path, "run-1")
    write_run(tmp_path, "run-2", score(3))
    initial = history("run-1", "run-2")
    seals = StoreShadowSeals(open_store(str(tmp_path / "seals")), "client")
    stages = {event.index: {"shape.one": "specify"} for event in initial}
    before, _ = shapefold._durable(initial, shapefold.assign([], initial), stages, seals, tests=read(tmp_path, initial))
    expected = by_id(before)[("shape.one", initial[0].id)]["tests"]
    (folder / "shapes.json").unlink()
    raw = [{"release": release, "model_hash": "a" * 64, "run_id": run,
            "released_at": f"2026-01-0{i + 1}T00:00:00Z", "rollback_of": "r1" if i > 1 else None}
           for i, (release, run) in enumerate([("r0", "run-1"), ("r1", "run-2"), ("r0", "run-2"), ("r0", "run-2")])]
    events = shapefold.events(raw)
    assert [event.run_id for event in events] == ["run-1", "run-2", "run-1", "run-1"]
    assert raw[2]["run_id"] == "run-2"
    stages = {event.index: {"shape.one": "specify"} for event in events}
    rows, _ = shapefold._durable(events, shapefold.assign([], events), stages, seals, tests=read(tmp_path, events))
    found = by_id(rows)
    assert found[("shape.one", events[1].id)]["tests"]["passed"] == 3
    assert found[("shape.one", events[2].id)]["tests"] == expected
    assert found[("shape.one", events[3].id)]["tests"] == expected
    assert len({event.id for event in events}) == 4


@pytest.mark.parametrize("previous", [[], [{"release": "other", "run_id": "run-1"}],
                                      [{"release": "r0", "run_id": "run-1"}, {"release": "r0", "run_id": "run-2"}],
                                      [{"release": "r0", "run_id": "run-1", "model_hash": "b" * 64}]])
def test_rollback_without_unique_exact_published_run_is_unavailable(previous):
    raw = [{"model_hash": "a" * 64, **row} for row in previous]
    raw.append({"release": "r0", "model_hash": "a" * 64, "run_id": "run-2", "rollback_of": "other"})
    assert shapefold.events(raw)[-1].run_id is None


def test_retained_report_with_pruned_historical_artifact_does_not_block_current_fold(tmp_path, monkeypatch):
    prof = SimpleNamespace(client="client", artifacts=tmp_path / "artifacts", run_dir=lambda: tmp_path)
    vpath = shapefold.versions_path(prof)
    vpath.parent.mkdir(parents=True)
    old_hash, new_hash = "a" * 64, "b" * 64
    old_artifact = prof.artifacts / prof.client / old_hash / "data/nodes/Shape.csv"
    old_artifact.parent.mkdir(parents=True)
    old_artifact.write_text("id,stage\nshape.one,specify\n")
    original = {"release": "r0", "model_hash": old_hash, "run_id": "run-1",
                "released_at": "2026-01-01T00:00:00Z"}
    vpath.write_text(json.dumps(original) + "\n")
    write_run(tmp_path)
    seals = StoreShadowSeals(open_store(str(tmp_path / "seals")), "client")
    written = []
    monkeypatch.setattr(shapefold, "_existing_statuses", lambda conn: set())
    monkeypatch.setattr(shapefold, "write", lambda conn, rows: written.append(rows))
    log = SimpleNamespace(releases=lambda: [], read=lambda release: [])
    assert shapefold.run(prof, conn=object(), log=log, seals=seals).written
    old_event = shapefold.events([original])[0]
    expected = by_id(written[-1])[("shape.one", old_event.id)]["tests"]
    old_artifact.unlink()
    assert shapefold.stages_of(prof, old_hash) is None
    new_artifact = prof.artifacts / prof.client / new_hash / "data/nodes/Shape.csv"
    new_artifact.parent.mkdir(parents=True)
    new_artifact.write_text("id,stage\nshape.one,specify\n")
    folder = write_run(tmp_path, "run-2", score(3))
    for name in ("manifest.json", "shapes.json"):
        value = json.loads((folder / name).read_text())
        if name == "manifest.json":
            value["graph"]["artifact"] = new_hash
        else:
            value["model_hash"] = new_hash
        (folder / name).write_text(json.dumps(value))
    current = {"release": "r1", "model_hash": new_hash, "run_id": "run-2",
               "released_at": "2026-01-02T00:00:00Z"}
    vpath.write_text("\n".join(json.dumps(row) for row in (original, current)) + "\n")
    assert shapefold.run(prof, conn=object(), log=log, seals=seals).written
    events = shapefold.events([original, current])
    result = by_id(written[-1])
    assert result[("shape.one", events[0].id)]["tests"] == expected
    assert result[("shape.one", events[1].id)]["tests"]["passed"] == 3


@pytest.mark.parametrize("failure", ["decode", "permission"])
def test_present_unreadable_catalogue_fails_without_sealing_empty_evidence(tmp_path, monkeypatch, failure):
    from pathlib import Path

    prof = SimpleNamespace(client="client", artifacts=tmp_path / "artifacts", run_dir=lambda: tmp_path)
    model_hash = "a" * 64
    artifact = prof.artifacts / prof.client / model_hash / "data/nodes/Shape.csv"
    artifact.parent.mkdir(parents=True)
    artifact.write_bytes(b"\xff" if failure == "decode" else b"id,stage\nshape.one,specify\n")
    original = Path.open
    if failure == "permission":
        def denied(path, *args, **kwargs):
            if path == artifact:
                raise PermissionError("catalogue permission denied")
            return original(path, *args, **kwargs)
        monkeypatch.setattr(Path, "open", denied)
    shapefold.versions_path(prof).write_text(json.dumps({"release": "r0", "model_hash": model_hash,
                                                       "run_id": "run-1", "released_at": "2026-01-01T00:00:00Z"}) + "\n")
    seals = StoreShadowSeals(open_store(str(tmp_path / "seals")), "client")
    log = SimpleNamespace(releases=lambda: [], read=lambda release: [])
    writes = []
    monkeypatch.setattr(shapefold, "write", lambda conn, rows: writes.append(rows))
    with pytest.raises(shapefold.NotFolded):
        shapefold.run(prof, conn=object(), log=log, seals=seals)
    assert seals.snapshot()[0] == {}
    assert not writes
    assert shapefold.last_report(prof)["written"] is False
