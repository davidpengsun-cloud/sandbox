"""Candidate declaration and question roots stay separate from served graph and document inputs."""
import json
from contextlib import nullcontext
from dataclasses import FrozenInstanceError
from types import SimpleNamespace

import pytest
import yaml

from kge.eval import harness, margin, sets, stages


def write_set(root, name, label, version):
    (root / f"{name}.json").write_text(json.dumps({"version": version, "items": [
        {"id": label, "question": label, "kind": "within", "expect": {}}]}))


@pytest.fixture
def roots(tmp_path):
    live, proposed = tmp_path / "live", tmp_path / "proposed"
    for root, label, version in ((live, "live", "v2"), (proposed, "candidate", "v3")):
        root.mkdir()
        (root / "pack.yaml").write_text(yaml.safe_dump({
            "manifest": {"inputs": {"estate": {"fixture": "fixture"}, "sets": ["golden"]}},
            "tests": {"sets": [{"name": "golden", "version": version}]}}))
        write_set(root, "golden", label, version)
        (root / "documents.json").write_text(json.dumps([{"doc_id": label, "shelf": "uncertified"}]))
        (root / "summary.json").write_text(json.dumps({"seed": label, "generator": label}))
    return live, sets.Candidate(proposed, proposed)


def test_candidate_is_frozen_and_legacy_declarations_are_unchanged(roots):
    live, candidate = roots
    assert sets.declared(live / "pack.yaml") == {"golden": "v2"}
    assert sets.declared(live / "pack.yaml", candidate=candidate) == {"golden": "v3"}
    assert sets.declared_files(live, candidate=candidate) == ["golden"]
    with pytest.raises(FrozenInstanceError):
        candidate.pack = live


def test_selection_loading_description_and_version_use_candidate_root(roots):
    live, candidate = roots
    declared = sets.declared(live / "pack.yaml")
    assert harness.choose_sets("all", live, declared, live) == ["golden"]
    assert harness.choose_sets("all", live, declared, live, candidate=candidate) == ["golden"]
    assert harness.load(live, ["golden"], None)["golden"][0]["id"] == "live"
    questions = harness.load(live, ["golden"], None, candidate=candidate)
    assert questions["golden"][0]["id"] == "candidate"
    assert harness.describe_sets(live, questions, declared, candidate=candidate)["golden"]["version"] == "v3"
    assert harness.stale(live, "golden", declared, candidate=candidate) is None
    write_set(candidate.sets, "golden", "wrong-version", "v2")
    with pytest.raises(SystemExit, match="v3"):
        harness.choose_sets("all", live, declared, live, candidate=candidate)


def test_candidate_versions_follow_includes_without_changing_legacy_reads(roots):
    live, candidate = roots
    raw = yaml.safe_load(candidate.pack_file.read_text())
    tests = raw.pop("tests")
    raw["manifest"]["includes"] = ["declarations/tests.yaml"]
    candidate.pack_file.write_text(yaml.safe_dump(raw))
    included = candidate.pack / "declarations/tests.yaml"
    included.parent.mkdir()
    included.write_text(yaml.safe_dump({"tests": tests}))
    assert sets.declared(candidate.pack_file) == {}
    assert sets.declared(live / "pack.yaml", candidate=candidate) == {"golden": "v3"}
    assert harness.choose_sets("all", live, sets.declared(live / "pack.yaml"), live, candidate=candidate) == ["golden"]
    write_set(candidate.sets, "golden", "stale", "v2")
    with pytest.raises(SystemExit, match="v3"):
        harness.choose_sets("all", live, sets.declared(live / "pack.yaml"), live, candidate=candidate)


def test_candidate_versions_include_applicable_unit_drafts(roots):
    live, candidate = roots
    draft = candidate.pack / "units" / "extra" / "draft.yaml"
    draft.parent.mkdir(parents=True)
    draft.write_text(yaml.safe_dump({"format": 1, "unit": "extra", "items": [
        {"id": "question", "kind": "question", "pack": {"tests.sets": [{"name": "team_extra", "version": "v7"}]}}]}))
    assert sets.declared(live / "pack.yaml", candidate=candidate) == {"golden": "v3", "team_extra": "v7"}
    assert sets.declared(candidate.pack_file) == {"golden": "v3"}


@pytest.mark.parametrize("args", [["--pack", "candidate"], ["--sets-root", "candidate"],
                                  ["--pack", "candidate", "--sets-root", "sets"]])
def test_margin_requires_pair_and_hash_before_profile_reads(monkeypatch, args):
    monkeypatch.setattr(margin, "resolve", lambda _: pytest.fail("profile read before pair validation"))
    with pytest.raises(SystemExit) as raised:
        margin.check(args)
    assert raised.value.code == 2


def test_standalone_harness_cli_does_not_gain_candidate_flags(monkeypatch):
    monkeypatch.setattr(harness, "resolve", lambda _: pytest.fail("profile read before argument validation"))
    with pytest.raises(SystemExit) as raised:
        harness.main(["--pack", "candidate", "--sets-root", "sets"])
    assert raised.value.code == 2


@pytest.mark.parametrize("problem,words", [("pack", "no candidate pack"), ("client", "is not client"),
                                          ("sets", "no candidate set root")])
def test_margin_rejects_invalid_explicit_candidate_roots_before_graph_reads(roots, monkeypatch, capsys, problem, words):
    _, candidate = roots
    prof = SimpleNamespace(client="wrong" if problem == "client" else candidate.pack.name)
    prof.at = lambda model_hash: prof
    monkeypatch.setattr(margin, "resolve", lambda _: prof)
    monkeypatch.setattr(margin, "thresholds", lambda _: pytest.fail("artifact read before candidate validation"))
    if problem == "pack":
        candidate.pack_file.unlink()
    root = candidate.sets / "absent" if problem == "sets" else candidate.sets
    assert margin.check(["--hash", "abc", "--pack", str(candidate.pack), "--sets-root", str(root)]) == 2
    assert words in capsys.readouterr().err


def test_missing_explicit_pack_never_falls_back_to_live_declarations(roots):
    live, candidate = roots
    candidate.pack_file.unlink()
    with pytest.raises(ValueError, match="candidate pack"):
        sets.declared(live / "pack.yaml", candidate=candidate)
    with pytest.raises(SystemExit, match="candidate pack"):
        harness.choose_sets("all", live, sets.declared(live / "pack.yaml"), live, candidate=candidate)


def test_missing_uses_candidate_sets_and_profile_graph_and_warehouses(roots, monkeypatch):
    live, candidate = roots
    graph = live / "graph"
    graph.touch()
    prof = SimpleNamespace(estate=lambda: live, graph_path=lambda: graph, warehouses=live, pinned=None)
    monkeypatch.setattr(margin, "estate_of", lambda prof: SimpleNamespace(present=lambda: True))
    (live / "golden.json").unlink()
    assert margin.missing(prof, ["golden"], candidate=candidate) is None
    (candidate.sets / "golden.json").unlink()
    assert str(candidate.sets) in margin.missing(prof, ["golden"], candidate=candidate)


def test_harness_runs_candidate_questions_but_keeps_served_estate_and_documents(roots, tmp_path, monkeypatch):
    live, candidate = roots
    prof = SimpleNamespace(id="client", estate=lambda: live, asking=lambda principal: "reader", landing=live,
                           paths=lambda: {"pack": live / "pack.yaml"}, run_dir=lambda: tmp_path / "run")
    arms = SimpleNamespace(about=lambda: {}, describe=lambda arm: {"arm": arm, "mode": "rules"})
    monkeypatch.setattr(harness.metrics, "load_landing", lambda *args: {})
    monkeypatch.setattr(harness.metrics, "prices", lambda *args: {})
    monkeypatch.setattr(harness.report, "write", lambda *args: None)
    asked = []
    def one(arms, arm, item, set_name, repeat, run_id, principal, described, landing, price, uncertified, **kwargs):
        asked.append((item["id"], uncertified))
        return {"id": item["id"], "ok": True, "set": set_name, "arm": arm}
    monkeypatch.setattr(harness, "one", one)
    result = harness.run(prof, arms, ["control"], ["golden"], 1, candidate=candidate, echo=lambda _: None)
    manifest = json.loads((result / "manifest.json").read_text())
    assert asked == [("candidate", {"live"})]
    assert manifest["sets"]["golden"]["version"] == "v3"
    assert manifest["estate"] == {"seed": "live", "generator": "live"}
    assert manifest["candidate"] == {"pack": str(candidate.pack), "sets": str(candidate.sets)}


def test_shape_report_changes_only_the_phrasing_root(roots, monkeypatch):
    live, candidate = roots
    eng, prof = SimpleNamespace(g=SimpleNamespace(as_roles=nullcontext)), object()
    monkeypatch.setattr(margin.shapescore, "declared", lambda value: ["compiled shape"] if value is eng else None)
    seen = []

    def score(engine, shapes, root, principal, *, declared_sets, isolated):
        seen.append((engine, shapes, root, principal, declared_sets, isolated))
        return []

    monkeypatch.setattr(margin.shapescore, "score", score)
    monkeypatch.setattr(margin.shapescore, "live", lambda value, rows: {} if value is prof else None)
    assert margin.shape_report(eng, prof, live, "reader") == []
    assert margin.shape_report(eng, prof, live, "reader", candidate=candidate, declared_sets=["golden"]) == []
    assert seen == [
        (eng, ["compiled shape"], live, "reader", None, False),
        (eng, ["compiled shape"], candidate.sets, "reader", ["golden"], True),
    ]


def test_pre_release_snapshot_keeps_candidate_questions_and_live_documents(roots, tmp_path, monkeypatch):
    live, candidate = roots
    run = tmp_path / "run"
    run.mkdir()
    (run / "summary.json").write_text("{}")
    (run / "report.md").write_text("report")
    prof = SimpleNamespace(estate=lambda: live, model_hash=lambda: "model", graph_path=lambda: live / "graph")
    monkeypatch.setattr(stages.report, "load", lambda folder: ({"sets": {"golden": {}}}, [], None))
    monkeypatch.setattr(stages.report, "load_apart", lambda folder: [])
    monkeypatch.setattr(stages, "grades", lambda records, questions: {})
    saved = []
    monkeypatch.setattr(stages.released, "write_evaluation", lambda *args: saved.append(args))
    result = stages.keep_pre(prof, run, True, candidate=candidate)
    assert result["questions"]["golden"][0]["id"] == "candidate"
    assert result["uncertified"] == ["live"]
    assert saved == [(live, "pre", result)]


def test_margin_passes_the_candidate_to_every_downstream_reader(roots, tmp_path, monkeypatch):
    from tests.unit.test_set_changes import margin_setup, manifest, records

    _, candidate = roots
    b, prof, engine = margin_setup(tmp_path, monkeypatch)
    prof.client = candidate.pack.name
    engine.profile = SimpleNamespace(graph_path=lambda: tmp_path / "graph", model_hash=lambda: "abc")
    seen = {}
    monkeypatch.setattr(margin, "chunks", lambda _: True)
    monkeypatch.setattr(margin, "EvidenceArms", lambda *args, **kwargs: None)
    monkeypatch.setattr(harness, "choose_sets", lambda *args, **kwargs: seen.update(choose=(args, kwargs)) or ["golden"])
    monkeypatch.setattr(margin, "missing", lambda *args, **kwargs: seen.update(missing=(args, kwargs)))
    monkeypatch.setattr(harness, "run", lambda *args, **kwargs: seen.update(run=(args, kwargs)) or tmp_path)
    monkeypatch.setattr(margin, "shape_report", lambda *args, **kwargs: seen.update(shape=(args, kwargs)) or [])
    monkeypatch.setattr(margin.report, "load", lambda _: (manifest(), records(), b))
    monkeypatch.setattr(margin, "v05_proposal", lambda _: [])
    monkeypatch.setattr(margin, "mark_gate", lambda *args: None)
    monkeypatch.setattr(stages, "keep_pre", lambda *args, **kwargs: seen.update(pre=(args, kwargs)))
    assert margin.check(["--hash", "abc", "--pack", str(candidate.pack), "--sets-root", str(candidate.sets)]) == 0
    assert all(value[1]["candidate"] == candidate for value in seen.values())
    assert seen["choose"][0][1:4] == (candidate.sets, {"golden": "v3"}, candidate.pack_file)
    assert seen["shape"][0][2] == candidate.sets
