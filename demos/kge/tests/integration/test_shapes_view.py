"""Shape maturity from the served graph, exercised with synthetic release histories and observations."""
from __future__ import annotations

import json
import shutil
from collections import Counter
from threading import RLock
from types import SimpleNamespace

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from kge.adapters.shadowlog.folder import FolderShadowLog
from kge.compiler import emit
from kge.compiler import pack as packs
from kge.compiler.compile import VERSION
from kge.eval import maturity, shapefold
from kge.graph.history import versions_path
from kge.graph.schema import meta_model
from kge.pipeline.settings import ROOT
from kge.ports import ShadowObservation
from kge.services.ask.engine.graphview import Graph
from kge.services.ask.engine.shapestage import Declarations, ShapeDeclaration
from kge.services.http import principal
from kge.services.quality import routes
from tests.scratch import profile_of, scratch_build
from tests.unit.test_shape_graph import SAMPLE, SECTIONS, load


DECLARATIONS = Declarations({
    "pd": ShapeDeclaration("pd", "shadow", "one", False),
    "one": ShapeDeclaration("one", "shadow", "one", True),
    "solo": ShapeDeclaration("solo", "specify", "solo", True),
})
RELEASES = ("r1", "r2", "r1", "r4")
FLOOR = maturity.M5_VOLUME


@pytest.fixture(scope="module")
def shape_artifact(tmp_path_factory):
    root = tmp_path_factory.mktemp("shapes-view-artifact")
    clients = root / "clients"
    shutil.copytree(ROOT / "clients" / SAMPLE, clients / SAMPLE)
    config = clients / SAMPLE / "pack.yaml"
    data = yaml.safe_load(config.read_text())
    data["manifest"]["meta_model_version"] = "1.6.0"
    data["manifest"]["platform"]["meta_model"] = "^1.6"
    data["schema"]["meta_model"] = "1.6"
    mirror, born = SECTIONS["shapes"]
    data["recipes"] = SECTIONS["recipes"]
    data["shapes"] = [
        {**mirror, "id": "pd"},
        {**born, "id": "one", "stage": "shadow"},
        {**born, "id": "solo", "requires": ["from_to"], "forbids": ["asks_one"]},
    ]
    config.write_text(yaml.safe_dump(data, sort_keys=False))
    pack = packs.read(clients, SAMPLE)
    assert not pack.findings, pack.findings
    artifact = emit.build(pack, meta_model(), VERSION)
    assert yaml.safe_load(artifact.files["graph-model.yaml"])["shape_groups"] == [["one", "pd"], ["solo"]]
    folder, _ = emit.write(artifact, root / "artifacts", SAMPLE)
    return folder


@pytest.fixture
def demo(tmp_path, shape_artifact, monkeypatch):
    monkeypatch.setenv("STORE_URL", "")
    artifact_home = tmp_path / "artifacts" / SAMPLE
    artifact_home.mkdir(parents=True)
    (artifact_home / shape_artifact.name).symlink_to(shape_artifact, target_is_directory=True)
    state = tmp_path / "run"
    state.mkdir()
    graph = Graph.__new__(Graph)
    released = SimpleNamespace(released=lambda: graph.identity)
    profile = SimpleNamespace(client=SAMPLE, artifacts=artifact_home.parent, run_dir=lambda: state,
                              current=lambda: shape_artifact, at=lambda _: SimpleNamespace(serve=lambda: released))
    graph.db, graph.conn = load(shape_artifact, tmp_path / "graph.ladybug")
    graph._snapshot_lock = RLock()
    graph.writes = 0
    graph.may = lambda who, process: who == "builder" and process == "building"
    graph.acting_roles = lambda who: set()
    engine = SimpleNamespace(g=graph)
    monkeypatch.setattr(routes, "served", SimpleNamespace(engine=lambda: engine, ids=lambda: SimpleNamespace(is_admin=lambda who: False)))
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[principal] = lambda: "builder"
    try:
        with TestClient(app) as client:
            yield SimpleNamespace(client=client, graph=graph, profile=profile, model_hash=shape_artifact.name)
    finally:
        graph.close()


def observation(day, sequence, *, shapes=("one", "pd"), graph="propose", coded="propose", comparison="agree",
                fallback=False, takeover=False, new_phrase=False, via_terms=False):
    def side(outcome):
        return {"outcome": outcome, "plan": {} if outcome == "propose" else None, "candidates": [], "applied": []}
    evidence = None
    if comparison != "agree" or takeover:
        evidence = {"graph": side(graph), "coded": side(coded), "ledger": []}
        evidence["graph"]["candidates"] = ["synthetic-review-candidate"]
    return ShadowObservation(
        id=f"{day * 100000 + sequence:032x}",
        time=f"2026-01-{day:02d}T12:00:{sequence // 1000:02d}.{sequence % 1000:03d}+00:00",
        release=RELEASES[day - 1], graph_shapes=shapes, coded_shapes=(), shapes=shapes, graph_outcome=graph,
        coded_outcome=coded, comparison=comparison, served="graph" if takeover else "coded", fallback=fallback,
        takeover=takeover, new_phrase=new_phrase, evidence=evidence, via_terms=via_terms,
    )


def live_observations(day):
    if day != 4:
        return [observation(day, n) for n in range(FLOOR - (day == 1))]
    return [
        *(observation(day, n) for n in range(FLOOR)),
        observation(day, FLOOR, comparison="plans_differ", fallback=True),
        observation(day, FLOOR + 1, graph="abstain", comparison="propose_decline", fallback=True),
        observation(day, FLOOR + 2, graph="clarify", coded="abstain", comparison="declines_differ"),
        observation(day, FLOOR + 3, graph="abstain", comparison="propose_decline", new_phrase=True),
        observation(day, FLOOR + 4, comparison="plans_differ", via_terms=True),
        observation(day, FLOOR + 5, shapes=("one",), coded="abstain", comparison="propose_decline", takeover=True),
    ]


def score(day, shape):
    total = day + 2
    failed = int(day == 4 and shape == "pd")
    return maturity.Tests(total - failed, total, failed, total - 1 - failed, total - 1,
                          not failed, items=frozenset({f"item-{shape}"}))


def seed(demo, days):
    """Write run-bound shape scores and real folder-log records, then run the released graph's fold."""
    rows = []
    log = FolderShadowLog(demo.profile.run_dir() / "shadow")
    for day in range(1, days + 1):
        run_id = f"run-{day}"
        row = {"release": RELEASES[day - 1], "model_hash": demo.model_hash, "released_at": f"2026-01-{day:02d}T00:00:00Z",
               "run_id": run_id}
        if day == 3:
            row["rollback_of"] = "r1"
        rows.append(row)
        folder = demo.profile.run_dir() / "runs" / run_id
        folder.mkdir(parents=True)
        (folder / "manifest.json").write_text(json.dumps({"run_id": run_id, "graph": {"artifact": demo.model_hash}}))
        scores = []
        for shape in DECLARATIONS.shapes.values():
            tests = score(day, shape.id)
            scores.append({
                "id": shape.id, "stage": shape.stage,
                "tests": {"items": sorted(tests.items), "graph": {"passed": tests.passed, "of": tests.total, "wrong": tests.wrong}},
                "agreement": {"agreed": tests.agreed, "of": tests.compared},
                "examples": {"replayed": 1 + tests.examples_replayed, "of": 2, "drafts": 0},
            })
        (folder / "shapes.json").write_text(json.dumps({"format": 1, "run_id": run_id, "model_hash": demo.model_hash, "shapes": scores}))
        for recorded in live_observations(day):
            log.append(recorded)
    versions_path(demo.profile).write_text("".join(json.dumps(row) + "\n" for row in rows))
    demo.graph.identity = {"release": rows[-1]["release"], "hash": demo.model_hash}
    report = shapefold.run(demo.profile, log=log, conn=demo.graph.conn)
    assert report.written and report.events == days and report.rows == days * len(DECLARATIONS.shapes), report
    assert report.malformed == report.unassigned == report.release_mismatch == 0
    return shapefold.events(rows)


def hand_count(day, shape, *, baseline=False):
    """Count the original observations independently of the fold and the HTTP response."""
    counts = Counter()
    for row in live_observations(day):
        if shape in row.shapes and not (baseline and (row.new_phrase or row.via_terms)):
            counts["compared"] += 1
            counts["agreed" if row.comparison == "agree" else row.comparison] += 1
            counts["graph_declines"] += row.graph_outcome != "propose"
            counts["coded_declines"] += row.coded_outcome != "propose"
            counts["fallbacks"] += row.fallback
            counts["takeovers"] += row.takeover
            counts["new_phrase"] += row.new_phrase
    return maturity.Live(**counts)


def get_view(demo):
    response = demo.client.get("/shapes")
    assert response.status_code == 200, response.text
    assert "synthetic-review-candidate" not in response.text
    result = response.json()
    return result, {shape["id"]: shape for group in result["groups"] for shape in group["shapes"]}


def test_folded_counts_and_the_view_agree_with_the_observations(demo):
    history = seed(demo, 4)
    body, shapes = get_view(demo)
    assert body["release_event"] == history[-1].id
    assert body["evidence_floor"] == FLOOR
    assert set(shapes) == set(DECLARATIONS.shapes)
    assert shapes["pd"]["stage"] == "shadow"
    assert shapes["pd"]["replaces"] == "planshapes.compose:explicit_period"
    assert shapes["pd"]["born"] is False and shapes["one"]["born"] is True
    for sid in ("pd", "one"):
        row = shapes[sid]
        selected = hand_count(4, sid, baseline=sid == "pd")
        all_counts = hand_count(4, sid)
        assert row["release_event"] == history[-1].id
        assert row["live"]["questions"] == selected.compared
        assert row["live"]["agreed"] == selected.agreed
        assert row["live"]["agreement"] == pytest.approx(selected.agreed / selected.compared)
        assert row["live"]["fallbacks"] == all_counts.fallbacks
        assert row["live"]["takeovers"] == all_counts.takeovers
        assert row["live"]["new_phrase"] == all_counts.new_phrase
        assert row["live"]["via_terms"] == sum(sid in item.shapes and item.via_terms for item in live_observations(4))
        assert row["disagreements"]["open"] == all_counts.disagreements
        assert row["disagreements"]["reviewed"] == 0
        assert row["declines"] == {"graph": selected.graph_declines, "coded": selected.coded_declines}
    assert shapes["pd"]["wrong_figures"] == 1
    assert shapes["pd"]["tests"]["examples_replayed"] == 1
    assert shapes["pd"]["tests"]["examples_total"] == 2
    assert shapes["one"]["tests"]["agreed"] is None


@pytest.mark.parametrize("days,mirror_held", [(2, 1), (3, 0), (4, 0)])
def test_releases_held_and_ready_for_follow_the_history(demo, days, mirror_held):
    releases = seed(demo, days)
    body, shapes = get_view(demo)
    assert len({event.model_hash for event in releases}) == 1
    assert len({event.id for event in releases}) == days
    assert body["release_event"] == releases[-1].id
    assessed = {}
    for shape in DECLARATIONS.shapes.values():
        history = []
        for day, release in enumerate(releases, start=1):
            all_counts = hand_count(day, shape.id)
            selected = all_counts if shape.born else hand_count(day, shape.id, baseline=True)
            event = maturity.Event(release.id, release.release, release.rollback)
            score_day = 1 if day == 3 else day
            history.append(maturity.ShapeEvent(event, shape.stage, score(score_day, shape.id), selected, all_counts))
        assessed[shape.id] = maturity.assess(shape, history, ())
        row = shapes[shape.id]
        assert row["release_event"] == releases[-1].id
        assert row["tests"]["total"] == history[-1].tests.total
        assert row["releases_held"] == assessed[shape.id].held
    assert shapes["pd"]["releases_held"] == mirror_held
    for group in body["groups"]:
        expected = maturity.readiness(DECLARATIONS, group["group"], assessed)
        assert group["ready_for"] == (expected.next if expected.ready else None)
        if expected.blockers:
            assert group["blocked_by"] == {"shape": expected.blockers[0].shape, "metric": expected.blockers[0].metric}
        else:
            assert group["blocked_by"] is None


def test_below_the_floor_keeps_folded_scores_visible(demo):
    seed(demo, 1)
    _, shapes = get_view(demo)
    mirror = shapes["pd"]
    assert mirror["live"]["questions"] == FLOOR - 1
    assert mirror["live"]["agreement"] is None
    assert mirror["live"]["enough"] is False
    assert mirror["tests"]["passed"] == score(1, "pd").passed
    assert shapes["solo"]["tests"]["total"] == score(1, "solo").total
    assert shapes["solo"]["live"] is None


def test_the_built_demo_serves_an_empty_view_to_engineers_only(tmp_path, monkeypatch):
    import kge.app as appmod
    from kge.services.identity.service import token_for

    profile = profile_of(scratch_build(tmp_path / "build"))
    monkeypatch.setenv("MODEL_PROVIDER", "none")
    for name, value in (("PROFILE", profile), ("_engine", None), ("_combined", None), ("_agent", None), ("_ids", None)):
        monkeypatch.setattr(appmod, name, value)

    def headers(role):
        return {"Authorization": f"Bearer {token_for(profile.run_dir(), f'{role}.{profile.client}@example.com')}"}

    with TestClient(appmod.app) as client:
        allowed = client.get("/shapes", headers=headers("knowledge_engineer"))
        denied = client.get("/shapes", headers=headers(profile.asker_role))
    assert allowed.status_code == 200, allowed.text
    assert allowed.json() == {"release_event": None, "evidence_floor": FLOOR, "groups": []}
    assert denied.status_code == 403
