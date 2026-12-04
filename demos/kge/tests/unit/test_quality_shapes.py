"""The shapes route reports aggregate evidence from the mounted release."""
import json
from dataclasses import asdict
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from kge.eval import shadowreview
from kge.eval.maturity import Live, M5_VOLUME
from kge.eval.shapescore import SHAPES
from kge.services.http import principal
from kge.services.quality import routes, service


def declaration(shape="shape.alpha", *, group="group.alpha", stage="shadow", replaces="builder.alpha", label=None):
    return {"id": shape, "label": label or shape, "stage": stage, "replaces": replaces,
            "coupled_group": group, "defined_in": "pack"}


def folded(shape="shape.alpha", *, index=0, stage="shadow", rollback=False, live=Live.ZERO,
           new_phrase=Live.ZERO, via_terms=Live.ZERO, scored=False):
    release = "release.example"
    release_event = f"{index:04d}-{release}"
    tests = {"passed": 2, "total": 3, "wrong": 0, "agreed": 1, "compared": 1, "examples_replayed": False,
             "examples_passed": 1, "examples_total": 2, "items": ["private-test-item"]} if scored else None
    counters = {"version": 1, "stage": stage, "event_number": 0 if stage == "specify" else index + 1,
                "event": {"index": index, "release": release, "model_hash": "model.example",
                          "released_at": "2026-01-01T00:00:00Z", "rollback": rollback, "open": True},
                "live": asdict(live), "new_phrase": asdict(new_phrase), "via_terms": asdict(via_terms),
                "release_mismatch": 0, "tests": tests}
    return {"id": f"{shape}@{release_event}", "shape": shape, "release_event": release_event,
            "counters": json.dumps(counters)}


class Graph:
    def __init__(self, declarations, rows, *, processes=("building",), roles=()):
        self.declarations = declarations
        self.rows = rows
        self.processes = processes
        self.roles = roles
        self.queries = []

    def may(self, who, process):
        return who == "person@example.com" and process in self.processes

    def acting_roles(self, who):
        return self.roles if who == "person@example.com" else ()

    def q(self, query):
        self.queries.append(query)
        if query == SHAPES:
            result = self.declarations
        elif query == service.SHAPE_STATUS:
            result = self.rows
        else:
            pytest.fail(f"Unexpected graph read: {query}")
        if isinstance(result, Exception):
            raise result
        return result


def app_for(monkeypatch, graph, *, access_admin=False):
    engine = SimpleNamespace(g=graph)
    identities = SimpleNamespace(is_admin=lambda who: access_admin and who == "person@example.com")
    monkeypatch.setattr(routes, "served", SimpleNamespace(engine=lambda: engine, ids=lambda: identities))
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[principal] = lambda: "person@example.com"
    return app


def get_shapes(monkeypatch, graph, **settings):
    with TestClient(app_for(monkeypatch, graph, **settings)) as client:
        return client.get("/shapes")


@pytest.mark.parametrize("processes,roles,access_admin,status", [
    (("building",), (), False, 200),
    (("querying",), ("admin",), False, 200),
    ((), (), True, 200),
    (("querying",), (), False, 403),
    (("certification",), ("steward",), False, 403),
    ((), (), False, 403),
])
def test_shapes_uses_evaluator_admission(monkeypatch, processes, roles, access_admin, status):
    graph = Graph([], [], processes=processes, roles=roles)
    response = get_shapes(monkeypatch, graph, access_admin=access_admin)
    assert response.status_code == status
    if status == 403:
        assert graph.queries == []
    else:
        assert response.json() == {"release_event": None, "evidence_floor": M5_VOLUME, "groups": []}


@pytest.mark.parametrize("node_type", ["Shape", "ShapeStatus"])
def test_shapes_handles_only_missing_legacy_graph_types(monkeypatch, node_type):
    missing = RuntimeError(f"Table {node_type} does not exist")
    graph = Graph(missing if node_type == "Shape" else [declaration()], missing)
    response = get_shapes(monkeypatch, graph)
    assert response.status_code == 200
    body = response.json()
    assert body["release_event"] is None
    if node_type == "Shape":
        assert body["groups"] == []
    else:
        shape = body["groups"][0]["shapes"][0]
        assert shape["tests"] is None and shape["live"] is None
    unavailable = RuntimeError("read temporarily unavailable")
    with pytest.raises(RuntimeError, match="read temporarily unavailable"):
        get_shapes(monkeypatch, Graph([declaration()], unavailable))


@pytest.mark.parametrize("count, enough", [(0, False), (M5_VOLUME - 1, False), (M5_VOLUME, True)])
def test_shapes_reports_agreement_only_at_m5(monkeypatch, count, enough):
    graph = Graph([declaration()], [folded(live=Live(compared=count, agreed=count))])
    response = get_shapes(monkeypatch, graph)
    assert response.status_code == 200
    live = response.json()["groups"][0]["shapes"][0]["live"]
    assert live["enough"] == enough
    assert (live["questions"], live["agreed"]) == (count, count)
    assert live["agreement"] == (1.0 if enough else None)


def test_shapes_keeps_mirror_comparison_and_declines_separate_from_all_disagreements(monkeypatch):
    baseline = Live(compared=2, agreed=2)
    phrase = Live(compared=1, propose_decline=1, graph_declines=1)
    terms = Live(compared=1, propose_decline=1, coded_declines=1)
    mirror, born = "shape.alpha", "shape.beta"
    graph = Graph([declaration(mirror), declaration(born, replaces=None)], [
        folded(shape, live=baseline, new_phrase=phrase, via_terms=terms) for shape in (mirror, born)
    ])
    response = get_shapes(monkeypatch, graph)
    assert response.status_code == 200
    shapes = {shape["id"]: shape for shape in response.json()["groups"][0]["shapes"]}
    assert (shapes[mirror]["live"]["questions"], shapes[born]["live"]["questions"]) == (2, 4)
    assert shapes[mirror]["born"] is False and shapes[born]["born"] is True
    for shape in shapes.values():
        assert shape["disagreements"]["open"] == 2
        assert shape["disagreements"]["reviewed"] == 0
    assert shapes[mirror]["declines"] == {"graph": 0, "coded": 0}
    assert shapes[born]["declines"] == {"graph": 1, "coded": 1}


@pytest.mark.parametrize("disagreements", [1, 2])
def test_shapes_uses_folded_review_counts_without_returning_review_lineage(monkeypatch, disagreements):
    observation_id = "a" * 32
    row = folded(live=Live(compared=M5_VOLUME, agreed=M5_VOLUME - disagreements, plans_differ=disagreements), scored=True)
    counters = json.loads(row["counters"])
    observation = {"id": observation_id, "comparison": "plans_differ", "takeover": False}
    shadowreview.project(counters, [observation], {
        observation_id: {"time": "2026-01-01T00:01:00+00:00", "outcome": "coded_right", "item": "private-review-item"},
    })
    row["counters"] = json.dumps(counters)
    response = get_shapes(monkeypatch, Graph([declaration()], [row]))
    assert response.status_code == 200, response.text
    shape = response.json()["groups"][0]["shapes"][0]
    assert shape["disagreements"] == {"open": disagreements - 1, "reviewed": 1, "plans_differ": disagreements,
                                      "propose_decline": 0, "declines_differ": 0}
    assert shape["releases_held"] == 0
    assert observation_id not in response.text and "private-review-item" not in response.text


@pytest.mark.parametrize("replaces, agreed, compared", [("builder.alpha", 1, 1), (None, None, None)])
def test_shapes_reports_tested_specify_without_live_evidence(monkeypatch, replaces, agreed, compared):
    row = folded(stage="specify", scored=True)
    graph = Graph([declaration(stage="specify", replaces=replaces)], [row])
    response = get_shapes(monkeypatch, graph)
    assert response.status_code == 200
    shape = response.json()["groups"][0]["shapes"][0]
    assert shape["release_event"] == row["release_event"]
    assert shape["tests"] == {"passed": 2, "total": 3, "agreed": agreed, "compared": compared,
                              "examples_replayed": 1, "examples_total": 2}
    assert shape["wrong_figures"] == 0
    assert shape["examples_replayed"] is False
    assert shape["live"] is None and shape["declines"] is None and shape["disagreements"] is None
    assert "private-test-item" not in response.text


def test_shapes_uses_folded_event_order_and_reports_rollback_blocker(monkeypatch):
    baseline = Live(compared=M5_VOLUME, agreed=M5_VOLUME)
    before = folded(index=9999, live=baseline, scored=True)
    after = folded(index=10000, live=baseline, rollback=True, scored=True)
    graph = Graph([declaration()], [after, before])
    response = get_shapes(monkeypatch, graph)
    assert response.status_code == 200
    body = response.json()
    group = body["groups"][0]
    shape = group["shapes"][0]
    assert body["release_event"] == shape["release_event"] == after["release_event"]
    assert shape["releases_held"] == 0
    assert group["ready_for"] is None and group["blocked_by"]["metric"] == "M7"


@pytest.mark.parametrize("last_index, held, metric", [(1, 2, "M8"), (2, 1, "M7")])
def test_shapes_requires_adjacent_release_events_for_a_mirror_streak(monkeypatch, last_index, held, metric):
    baseline = Live(compared=M5_VOLUME, agreed=M5_VOLUME)
    first = folded(stage="graph_first", live=baseline, scored=True)
    latest = folded(index=last_index, stage="graph_first", live=baseline, scored=True)
    declarations = [declaration(stage="graph_first"), declaration("shape.beta", group="group.beta")]
    rows = [latest, first]
    if last_index == 2:
        rows.append(folded("shape.beta", index=1, rollback=True))
    response = get_shapes(monkeypatch, Graph(declarations, rows))
    assert response.status_code == 200
    body = response.json()
    group = body["groups"][0]
    shape = group["shapes"][0]
    assert body["release_event"] == shape["release_event"] == latest["release_event"]
    assert shape["tests"]["total"] == 3 and shape["live"]["questions"] == M5_VOLUME
    assert shape["releases_held"] == held
    assert group["ready_for"] is None and group["blocked_by"]["metric"] == metric


def test_shapes_uses_lowest_group_stage_and_ignores_status_for_removed_shapes(monkeypatch):
    rows = [declaration("shape.beta", stage="graph_first"), declaration()]
    current = folded(index=2)
    graph = Graph(rows, [folded("shape.removed", index=9), current])
    response = get_shapes(monkeypatch, graph)
    assert response.status_code == 200
    body = response.json()
    group = body["groups"][0]
    assert body["release_event"] == current["release_event"]
    assert group["stage"] == "shadow" and group["mixed_stages"] is True
    assert [shape["id"] for shape in group["shapes"]] == ["shape.alpha", "shape.beta"]
    absent = group["shapes"][1]
    assert absent["tests"] is None and absent["live"] is None and absent["release_event"] is None
    assert absent["releases_held"] == 0


@pytest.mark.parametrize("shape_count", [1, 30])
def test_shapes_uses_one_status_read_and_returns_json_text(monkeypatch, shape_count):
    label = "<em>Local & distinct</em>"
    declarations = [declaration(f'shape."{index}"', label=label) for index in range(shape_count)]
    graph = Graph(declarations, [folded(row["id"]) for row in declarations])
    response = get_shapes(monkeypatch, graph)
    assert response.status_code == 200
    assert graph.queries == [SHAPES, service.SHAPE_STATUS]
    assert response.headers["content-type"].startswith("application/json")
    shapes = response.json()["groups"][0]["shapes"]
    assert {shape["id"]: shape["label"] for shape in shapes} == {row["id"]: label for row in declarations}


def test_shapes_is_a_typed_internal_quality_operation(monkeypatch):
    app = app_for(monkeypatch, Graph([], []))
    operation = app.openapi()["paths"]["/shapes"]["get"]
    assert operation["tags"] == ["internal: quality"]
    assert operation["description"].startswith("Internal:")
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema["$ref"].endswith("/ShapesView")
