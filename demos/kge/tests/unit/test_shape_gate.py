"""Synthetic V07 transitions bind current scores to exact sealed release history."""
import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from kge.eval import maturity, shapefold, shapegate, shadowreview


def row(sid="shape.a", stage="graph_first", group="g", born=False, **scores):
    graph = {"passed": 4, "of": 4, "wrong": 0, **scores}
    return {"id": sid, "stage": stage, "group": group, "replaces": None if born else "coded.a",
            "tests": {"graph": graph, "items": ["one"]}, "agreement": {"agreed": 4, "of": 4},
            "examples": {"of": 1, "replayed": 1, "drafts": 0}}


@pytest.fixture
def profile(tmp_path):
    identity = {"hash": "a" * 64, "release": "r1"}
    prof = SimpleNamespace(artifacts=tmp_path, client="client", serve=lambda: SimpleNamespace(identity=lambda: identity))
    prof.current = lambda: Path(identity["hash"])
    prof.at = lambda model_hash: prof
    def declarations(values):
        folder = tmp_path / "client" / identity["hash"]
        data = "id,stage\n" + "".join(f"{key},{value}\n" for key, value in values.items())
        path = folder / "data/nodes/Shape.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data)
        (folder / "manifest.json").write_text(json.dumps({"files": {
            "data/nodes/Shape.csv": hashlib.sha256(data.encode()).hexdigest()}}))
        return prof
    return declarations


def evidence(sid="shape.a", stage="shadow", live=None, tests=None):
    live = live or maturity.Live(compared=100, agreed=100)
    tests = tests or maturity.Tests(4, 4, 0, 4, 4, True, items=frozenset({"one"}))
    return {"stage": stage, "tests": {**asdict(tests), "items": sorted(tests.items)},
            "live": asdict(live), "new_phrase": asdict(maturity.Live.ZERO), "via_terms": asdict(maturity.Live.ZERO)}


def histories(monkeypatch, entries):
    history = shapefold.events([{"release": f"r{i + 1}", "model_hash": "a" * 64,
                                 "released_at": f"2026-01-0{i + 1}T00:00:00Z"}
                                for i in range(len(entries))])
    monkeypatch.setattr(shapefold, "sealed_history", lambda prof: (history, dict(enumerate(entries))))
    return history


def test_empty_catalogue_never_reads_profile_or_seals(monkeypatch):
    monkeypatch.setattr(shapefold, "sealed_history", lambda prof: pytest.fail("unexpected seal read"))
    assert shapegate.v07(object(), []) == [(None, "V07 no question shape declared: nothing to check")]


@pytest.mark.parametrize("target", ["specify", "shadow"])
def test_q14_hold_and_lower_need_no_sealed_evidence(profile, monkeypatch, target):
    prof = profile({"shape.a": "shadow"})
    monkeypatch.setattr(shapefold, "sealed_history", lambda prof: pytest.fail("unexpected seal read"))
    assert shapegate.v07(prof, [row(stage=target)])[0][0] is True


def test_mixed_group_is_refused_before_sealed_evidence(profile, monkeypatch):
    prof = profile({})
    monkeypatch.setattr(shapefold, "sealed_history", lambda prof: pytest.fail("unexpected seal read"))
    result = shapegate.v07(prof, [row("shape.b"), row(stage="shadow")])
    assert result == [(False, "V07 group g: shape.a shadow, shape.b graph_first; "
                             "every shape must declare the same stage: failed")]


def test_raised_mirror_uses_current_tests_not_old_passes(profile, monkeypatch):
    prof = profile({"shape.a": "shadow"})
    histories(monkeypatch, [{"shape.a": evidence()}])
    candidate = row(wrong=1)
    result = shapegate.v07(prof, [candidate])
    assert result[0][0] is False and "M2" in result[0][1]
    assert shapegate.v07(prof, [row()])[0][0] is True


def test_unchanged_member_of_raised_group_still_meets_target(profile, monkeypatch):
    prof = profile({"shape.a": "shadow", "shape.b": "graph_first"})
    histories(monkeypatch, [{"shape.a": evidence(), "shape.b": evidence(stage="graph_first")}])
    assert shapegate.v07(prof, [row(), row("shape.b", wrong=1)])[0][0] is False


def test_m1_uses_current_agreement_and_separate_denominator(profile, monkeypatch):
    prof = profile({"shape.a": "shadow"})
    histories(monkeypatch, [{"shape.a": evidence()}])
    candidate = row()
    candidate["agreement"] = {"agreed": 1, "of": 2}
    result = shapegate.v07(prof, [candidate])
    assert not result[0][0] and "M1" in result[0][1]


def test_unreviewed_disagreement_cannot_qualify(profile, monkeypatch):
    prof = profile({"shape.a": "shadow"})
    histories(monkeypatch, [{"shape.a": evidence(live=maturity.Live(compared=100, agreed=99, plans_differ=1))}])
    result = shapegate.v07(prof, [row()])
    assert not result[0][0] and "M4" in result[0][1]


@pytest.mark.parametrize(("outcome", "blocker"), [("graph_right", None), ("needs_test", "M4"), ("coded_right", "M7")])
def test_v07_uses_folded_decisions_without_changing_historical_agreement(profile, monkeypatch, outcome, blocker):
    prof = profile({"shape.a": "shadow"})
    counters = evidence(live=maturity.Live(compared=100, agreed=99, plans_differ=1))
    observation = {"id": "1" * 32, "comparison": "plans_differ", "takeover": False}
    shadowreview.project(counters, [observation], {
        observation["id"]: {"outcome": outcome, "item": "one", "time": "2026-01-01T14:00:00Z"},
    })
    histories(monkeypatch, [{"shape.a": counters}])
    result = shapegate.v07(prof, [row()])[0]
    if blocker is None:
        assert result[0] is True
    else:
        assert result[0] is False and blocker in result[1]
    assert counters["live"]["agreed"] == 99 and counters["reviews"]["reviewed"] == 1


def test_v07_wrong_takeover_requires_a_released_reproduction(profile, monkeypatch):
    prof = profile({"shape.a": "shadow"})
    wrong = evidence(live=maturity.Live(compared=100, agreed=99, propose_decline=1, coded_declines=1, takeovers=1))
    observation = {"id": "1" * 32, "comparison": "propose_decline", "takeover": True}
    shadowreview.project(wrong, [observation], {
        observation["id"]: {"outcome": "coded_right", "item": "one", "time": "2026-01-01T14:00:00Z"},
    })
    histories(monkeypatch, [{"shape.a": wrong}])
    attempted = shapegate.v07(prof, [row(born=True)])[0]
    assert attempted[0] is False and "Q15" in attempted[1]

    prof.serve().identity()["release"] = "r2"
    histories(monkeypatch, [{"shape.a": wrong}, {"shape.a": evidence()}])
    assert shapegate.v07(prof, [row(born=True)])[0][0] is True


def test_missing_mirror_evidence_fails_closed(profile, monkeypatch):
    prof = profile({"shape.a": "shadow"})
    histories(monkeypatch, [{}])
    result = shapegate.v07(prof, [row()])
    assert not result[0][0] and "M5" in result[0][1]


def test_served_identity_must_match_latest_history(profile, monkeypatch):
    prof = profile({"shape.a": "shadow"})
    histories(monkeypatch, [{"shape.a": evidence()}, {"shape.a": evidence()}])
    assert shapegate.v07(prof, [row()]) == [(False, "V07 release evidence is unavailable or invalid: failed")]


def test_initial_born_shape_uses_tests_without_creating_a_release(profile, monkeypatch):
    prof = profile({})
    monkeypatch.setattr(shapefold, "sealed_history", lambda prof: ((), {}))
    assert shapegate.v07(prof, [row(born=True)])[0][0] is True


def test_target_requirements_do_not_change_existing_meets_hold_semantics():
    declaration = maturity.ShapeDeclaration("shape.a", "graph_first", "g", False)
    entry = maturity.ShapeEvent(maturity.Event("e", "r", False), "shadow", maturity.Tests(1, 1, 1, 1, 1, True),
                               maturity.Live.ZERO, maturity.Live.ZERO)
    assessed = maturity.assess(declaration, [entry], ())
    assert maturity.meets(assessed, "graph_first") == ()
    assert maturity.requirements(assessed, "graph_first")


def test_gap_breaks_retirement_streak(profile, monkeypatch):
    prof = profile({"shape.a": "graph_first"})
    prof.serve().identity()["release"] = "r3"
    histories(monkeypatch, [{"shape.a": evidence(stage="graph_first")}, {},
                           {"shape.a": evidence(stage="graph_first")}])
    result = shapegate.v07(prof, [row(stage="retired")])
    assert not result[0][0] and "M7" in result[0][1]


def test_missing_latest_is_not_treated_as_a_verified_accruing_event(profile, monkeypatch):
    prof = profile({"shape.a": "graph_first"})
    prof.serve().identity()["release"] = "r3"
    histories(monkeypatch, [{"shape.a": evidence(stage="graph_first")},
                           {"shape.a": evidence(stage="graph_first")}, {}])
    result = shapegate.v07(prof, [row(stage="retired")])
    assert not result[0][0] and "current release evidence is unavailable" in result[0][1]


def test_rollback_breaks_the_streak_with_same_model(profile, monkeypatch):
    prof = profile({"shape.a": "graph_first"})
    prof.serve().identity()["release"] = "r1"
    history = shapefold.events([
        {"release": "r1", "model_hash": "a" * 64, "run_id": "run1"},
        {"release": "r2", "model_hash": "a" * 64, "run_id": "run2"},
        {"release": "r1", "model_hash": "a" * 64, "run_id": "run2", "rollback_of": "r2"},
    ])
    monkeypatch.setattr(shapefold, "sealed_history", lambda prof: (
        history, {index: {"shape.a": evidence(stage="graph_first")} for index in range(3)}))
    result = shapegate.v07(prof, [row(stage="retired")])
    assert not result[0][0] and "rollback" in result[0][1]


def test_born_takeover_cannot_bypass_missing_review_provenance(profile, monkeypatch):
    prof = profile({"shape.a": "graph_first"})
    prof.serve().identity()["release"] = "r3"
    histories(monkeypatch, [{"shape.a": evidence(stage="graph_first")},
                           {"shape.a": evidence(stage="graph_first")},
                           {"shape.a": evidence(stage="graph_first", live=maturity.Live(compared=100, agreed=100,
                                                                                       takeovers=1))}])
    result = shapegate.v07(prof, [row(stage="retired", born=True)])
    assert not result[0][0] and "Q15" in result[0][1]


def test_served_catalogue_digest_must_match(profile, monkeypatch):
    prof = profile({"shape.a": "shadow"})
    path = prof.artifacts / prof.client / ("a" * 64) / "data/nodes/Shape.csv"
    path.write_text("id,stage\nshape.a,specify\n")
    monkeypatch.setattr(shapefold, "sealed_history", lambda prof: pytest.fail("unexpected seal read"))
    assert shapegate.v07(prof, [row()]) == [(False, "V07 release evidence is unavailable or invalid: failed")]


def test_candidate_pin_never_defines_the_served_baseline(profile, monkeypatch):
    prof = profile({"shape.a": "shadow"})
    served = prof.serve()
    candidate = SimpleNamespace(artifacts=prof.artifacts, client=prof.client, current=prof.current,
                                serve=lambda: pytest.fail("candidate pin used as baseline"))
    candidate.at = lambda model_hash: SimpleNamespace(serve=lambda: served)
    histories(monkeypatch, [{"shape.a": evidence()}])
    assert shapegate.v07(candidate, [row(wrong=1)])[0][0] is False


@pytest.mark.parametrize("historic_tests", [None, maturity.Tests(4, 4, 0, 3, 4, True)])
def test_current_good_scores_do_not_repair_latest_sealed_m1(profile, monkeypatch, historic_tests):
    prof = profile({"shape.a": "shadow"})
    historic = evidence()
    historic["tests"] = None if historic_tests is None else {**asdict(historic_tests), "items": []}
    histories(monkeypatch, [{"shape.a": historic}])
    result = shapegate.v07(prof, [row()])
    assert not result[0][0] and "M1" in result[0][1]


def test_current_failed_scores_do_not_rewrite_historic_streak():
    declaration = maturity.ShapeDeclaration("shape.a", "shadow", "g", False)
    history = shapefold.events([{"release": "r1"}])
    assessed, _, _ = shapegate._assessment(declaration, row(wrong=1), history, {0: {"shape.a": evidence()}})
    assert assessed.held == 1
    assert assessed.events[0].qualifies
    assert assessed.tests.wrong == 1
    assert "M2" in {blocker.metric for blocker in maturity.requirements(assessed, "graph_first")}


def test_unsigned_retirement_with_qualifying_history_fails_only_m8(profile, monkeypatch):
    from kge.adapters import shadowlog
    from kge.adapters.objstore import open_store
    from kge.adapters.shadowlog.seals import StoreShadowSeals
    from tests.unit.test_shape_fold import observation

    prof = profile({"shape.a": "graph_first"})
    prof.serve().identity()["release"] = "r2"
    prof.run_dir = lambda: prof.artifacts / "run"
    source = [{"release": f"r{i}", "model_hash": "a" * 64, "run_id": f"run{i}",
               "released_at": f"2026-01-0{i}T00:00:00Z"} for i in (1, 2)]
    shapefold.versions_path(prof).write_text("\n".join(json.dumps(item) for item in source) + "\n")
    history = shapefold.events(source)
    observations = [observation(id=f"{i * 100 + n:032x}", release=f"r{i}", shapes=("shape.a",),
                                at=f"2026-01-0{i}T12:00:00.000+00:00") for i in (1, 2) for n in range(100)]
    tests = {event.index: {"shape.a": {"passed": 4, "total": 4, "wrong": 0, "agreed": 4, "compared": 4,
                                      "examples_replayed": True, "drafts": 0, "items": ["one"],
                                      "examples_passed": 1, "examples_total": 1, "run_id": event.run_id,
                                      "model_hash": event.model_hash, "source_sha256": "b" * 64}}
             for event in history}
    seals = StoreShadowSeals(open_store(str(prof.artifacts / "seals")), "client")
    shapefold._durable(history, shapefold.assign(observations, history),
                      {event.index: {"shape.a": "graph_first"} for event in history}, seals, tests=tests)
    before = seals.snapshot()
    monkeypatch.setattr(shadowlog, "shadow_seals", lambda *args: seals)
    assert shapegate.v07(prof, [row(stage="retired")]) == [
        (False, "V07 group g to retired: g M8: owner sign-off, recorded in the retirement change: failed")]
    assert seals.snapshot() == before


def test_held_retired_stage_needs_no_new_retirement_approval(profile, monkeypatch):
    prof = profile({"shape.a": "retired"})
    monkeypatch.setattr(shapefold, "sealed_history", lambda prof: pytest.fail("unexpected seal read"))
    assert shapegate.v07(prof, [row(stage="retired")]) == [
        (True, "V07 group g: stage held or lowered; no maturity evidence needed: passed")]


def test_leading_gap_cannot_hide_a_born_shapes_first_release_reviews(profile, monkeypatch):
    prof = profile({"shape.a": "shadow"})
    prof.serve().identity()["release"] = "r2"
    histories(monkeypatch, [{}, {"shape.a": evidence(stage="shadow")}])
    result = shapegate.v07(prof, [row(born=True)])
    assert not result[0][0] and "Q2" in result[0][1]


def test_new_born_shape_with_historical_absence_proved_by_artifact_can_advance(profile, monkeypatch):
    prof = profile({})
    prof.serve().identity()["release"] = "r2"
    histories(monkeypatch, [{}, {}])
    assert shapegate.v07(prof, [row(born=True)]) == [
        (True, "V07 group g to graph_first: every shape meets its stage: passed")]


def test_unknown_historical_presence_cannot_be_assumed_absent(profile, monkeypatch):
    prof = profile({})
    prof.serve().identity()["release"] = "r2"
    history = shapefold.events([{"release": "r1", "model_hash": "b" * 64},
                                {"release": "r2", "model_hash": "a" * 64}])
    monkeypatch.setattr(shapefold, "sealed_history", lambda prof: (history, {0: {}, 1: {}}))
    result = shapegate.v07(prof, [row(born=True)])
    assert not result[0][0] and "Q2" in result[0][1]


def test_proven_interior_absence_breaks_a_real_sealed_mirror_streak(tmp_path, monkeypatch):
    from kge.adapters import shadowlog
    from kge.adapters.objstore import open_store
    from kge.adapters.shadowlog.seals import StoreShadowSeals
    from tests.unit.test_shape_fold import observation

    hashes = [letter * 64 for letter in "abc"]
    prof = SimpleNamespace(artifacts=tmp_path / "artifacts", client="client", run_dir=lambda: tmp_path / "run")
    prof.current = lambda: Path(hashes[-1])
    prof.at = lambda model_hash: SimpleNamespace(serve=lambda: SimpleNamespace(
        identity=lambda: {"hash": model_hash, "release": "r3"}))
    source = [{"release": f"r{i + 1}", "model_hash": model_hash, "run_id": f"run{i + 1}",
               "released_at": f"2026-01-0{i + 1}T00:00:00Z"} for i, model_hash in enumerate(hashes)]
    for index, model_hash in enumerate(hashes):
        data = "id,stage\n" + ("shape.a,shadow\n" if index != 1 else "")
        folder = prof.artifacts / prof.client / model_hash
        path = folder / "data/nodes/Shape.csv"
        path.parent.mkdir(parents=True)
        path.write_text(data)
        (folder / "manifest.json").write_text(json.dumps({"files": {
            "data/nodes/Shape.csv": hashlib.sha256(data.encode()).hexdigest()}}))
    shapefold.versions_path(prof).write_text("\n".join(json.dumps(item) for item in source) + "\n")
    history = shapefold.events(source)
    observations = [observation(id=f"{i:032x}", release="r1", shapes=("shape.a",)) for i in range(100)]
    observations.append(observation(id=f"{200:032x}", release="r3", shapes=("shape.a",),
                                    at="2026-01-03T12:00:00.000+00:00"))
    tests = {event.index: {"shape.a": {"passed": 4, "total": 4, "wrong": 0, "agreed": 4, "compared": 4,
                                      "examples_replayed": True, "drafts": 0, "items": ["one"],
                                      "examples_passed": 1, "examples_total": 1, "run_id": event.run_id,
                                      "model_hash": event.model_hash, "source_sha256": "d" * 64}}
             for event in (history[0], history[2])}
    seals = StoreShadowSeals(open_store(str(tmp_path / "seals")), "client")
    shapefold._durable(history, shapefold.assign(observations, history),
                      {0: {"shape.a": "shadow"}, 1: {}, 2: {"shape.a": "shadow"}}, seals, tests=tests)
    before = seals.snapshot()
    monkeypatch.setattr(shadowlog, "shadow_seals", lambda *args: seals)
    result = shapegate.v07(prof, [row()])
    assert result[0][0] is False and "M1" in result[0][1]
    assert "Q2" not in result[0][1]
    released, folded = shapefold.sealed_history(prof)
    assessed, _, missing = shapegate._assessment(
        maturity.ShapeDeclaration("shape.a", "shadow", "g", False), row(), released, folded, {1: {}})
    assert assessed.held == 0
    assert len(assessed.events) == 3 and assessed.events[1].stage == "specify"
    assert not assessed.events[1].qualifies and assessed.events[2].pending
    assert missing is False
    assert seals.snapshot() == before


def test_sealed_reader_uses_exact_history_without_observation_reads_or_writes(tmp_path, monkeypatch):
    from kge.adapters import shadowlog
    from kge.adapters.objstore import open_store
    from kge.adapters.shadowlog.seals import StoreShadowSeals
    from tests.unit.test_shape_fold import observation

    prof = SimpleNamespace(artifacts=tmp_path, client="client", run_dir=lambda: tmp_path / "run")
    path = shapefold.versions_path(prof)
    path.parent.mkdir(parents=True)
    source = {"release": "r1", "model_hash": "a" * 64, "released_at": "2026-01-01T00:00:00Z"}
    path.write_text(json.dumps(source) + "\n")
    history = shapefold.events([source])
    seals = StoreShadowSeals(open_store(str(tmp_path / "seals")), "client")
    shapefold._durable(history, shapefold.assign([observation()], history), {0: {"s.a": "shadow"}}, seals)
    before = seals.snapshot()
    monkeypatch.setattr(shadowlog, "shadow_seals", lambda *args: seals)
    monkeypatch.setattr(shadowlog, "shadow_log", lambda *args: pytest.fail("unexpected raw observation read"))
    result, folded = shapefold.sealed_history(prof)
    assert result == history
    assert folded[0]["s.a"]["live"]["compared"] == 1
    assert seals.snapshot() == before
    source["model_hash"] = "b" * 64
    path.write_text(json.dumps(source) + "\n")
    with pytest.raises(ValueError, match="sealed event counters are invalid"):
        shapefold.sealed_history(prof)
    assert seals.snapshot() == before
