"""Synthetic HTTP and privacy checks for certifying stewards' shape decisions."""
import hashlib
import json
from dataclasses import asdict, replace
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from kge.adapters.roleaudit import role_audit_log
from kge.adapters.shadowlog import shadow_log
from kge.ports import StoreError
from kge.semantics.coverage import Piece
from kge.semantics.plan import Abstain, Clarify, Name, Propose, Span
from kge.semantics.planvocabulary import Entry
from kge.services import http
from kge.services.ask.engine.shadow import observe
from kge.services.quality import routes, service

PATH = "/shapes/disagreements"
MOUNTED_MODEL = "2" * 64
TEST_KEY = "Private Entity 0042"
QUESTION_TEXT = "The asker's private words"
PROCESSES = {
    "steward_all": {"certification", "querying"},
    "steward_a": {"certification", "querying"},
    "business_team": {"accepting", "querying"},
    "engineer": {"building"},
    "analyst": {"querying"},
    "admin": set(),
    "access_only": set(),
}


class Rights:
    people = SimpleNamespace(is_admin=lambda who: who == "access_only")

    def acting_roles(self, who):
        return {who}

    def role_templates(self):
        return {who: {"processes": processes} for who, processes in PROCESSES.items()}

    def may(self, who, process):
        return process in PROCESSES[who]

    def readable_units(self, who):
        return {"unit_a"} if who == "steward_a" else {"unit_a", "unit_b"}

    def q(self, *_):
        pytest.fail("A review should only read the log and cached access metadata")


def subject(request: Request):
    return request.headers["who"]


def keep_artifact(profile, units, *, columns=()):
    files = {
        "data/nodes/Unit.csv": "id,key_column\n" + "".join(f"{unit},entity_key\n" for unit in units),
        "data/nodes/Col.csv": "id,unit,name,is_key\n" + "".join(
            f"{column},{column.split('.')[0]},{column.split('.')[-1]},{str(is_key).lower()}\n"
            for column, is_key in columns
        ),
        "data/edges/IDENTIFIED_BY__Entity__Col.csv": "from,to\n",
    }
    digests = {name: hashlib.sha256(data.encode()).hexdigest() for name, data in sorted(files.items())}
    model = hashlib.sha256("".join(f"{digest}  {name}\n" for name, digest in digests.items()).encode()).hexdigest()
    artifact = profile.artifacts / profile.client / model
    for name, data in files.items():
        (artifact / name).parent.mkdir(parents=True, exist_ok=True)
        (artifact / name).write_text(data)
    (artifact / "manifest.json").write_text(json.dumps({"client": profile.client, "model_hash": model, "files": digests}))
    return model


def release_models(profile, *entries):
    history = profile.artifacts / profile.client / "versions.jsonl"
    history.parent.mkdir(parents=True, exist_ok=True)
    history.write_text("".join(json.dumps({"release": release, "model_hash": model}) + "\n"
                               for release, model in entries))


@pytest.fixture
def review_api(monkeypatch, tmp_path):
    monkeypatch.delenv("STORE_URL", raising=False)
    profile = SimpleNamespace(run_dir=lambda: tmp_path, client="synthetic", artifacts=tmp_path / "artifacts")
    older = keep_artifact(profile, ("unit_a", "unit_b"))
    release_models(profile, ("r1", older), ("r2", MOUNTED_MODEL))
    bridge = SimpleNamespace(id="path.bridge", source="unit_a.facts", target="unit_b.facts", through=None, required=False)
    contexts = {
        f"ctx:{side}": SimpleNamespace(id=f"ctx:{side}", unit=f"unit_{side}", term=f"term:{side}",
                                       measure=f"measure:{side}", joins=(bridge,) if side == "a" else ())
        for side in ("a", "b")
    }
    semantics = SimpleNamespace(contexts=contexts, declared={bridge.id: bridge},
                                tables={"unit_a.facts": {"entity_key": "VARCHAR", "status": "VARCHAR"},
                                        "unit_b.facts": {"amount": "INT"}},
                                entities={"entity:a": {"table": "unit_a.facts", "key": ["entity_key"]}})
    vocabulary = [
        {"kind": "derived_measure", "params": {"id": f"ratio:{side}", "formula": {
            "numerator": "measure:a", "denominator": f"measure:{side}",
        }}}
        for side in ("a", "b")
    ]
    vocabulary.append({"kind": "value", "params": {"column": "unit_a.facts.status", "values": ["open"]}})
    engine = SimpleNamespace(g=Rights(), semantics=semantics, UNIT_ORDER=["unit_a", "unit_b"],
                             CALENDARS={"calendar": {}}, VOCABULARY=vocabulary, UNIT_KEY={}, KEY_TABLE={},
                             identity={"release": "r2", "hash": MOUNTED_MODEL},
                             SOURCE_SETS={"one source": ("unit_a",), "both sources": ("unit_a", "unit_b")})
    served = SimpleNamespace(PROFILE=profile, engine=lambda: engine)
    monkeypatch.setattr(http, "served", served)
    monkeypatch.setattr(routes, "served", served)
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[http.principal] = subject
    with TestClient(app) as client:
        yield client, shadow_log(tmp_path, profile.client), role_audit_log(tmp_path, profile.client)


def name(identifier):
    return {"id": identifier, "evidence": []}


def propose(side, *, filters=(), mode="current"):
    return Propose(kind="propose", base_turn=None, plan={
        "schema": "query-plan/v1", "layout": "aligned",
        "measures": [{"kind": "measure", "id": "sum", "measure": name(f"measure:{side}"),
                      "context": name(f"ctx:{side}"), "mode": mode, "filters": []}],
        "dimensions": [], "filters": filters, "time": {"kind": "latest_released", "calendar": name("calendar")},
        "comparisons": [], "derived": [], "order": [], "limit": None, "obligations": [],
    })


def observation(number, *, graph=None, coded=None, release="r2", takeover=False, new_phrase=False, pieces=()):
    if graph is None:
        graph = propose("a")
    if coded is None:
        coded = Abstain(kind="abstain", spans=(), missing=(QUESTION_TEXT,))
    column = "unit_a.facts.entity_key"
    return observe(release=release, graph=graph, coded=coded, graph_shapes=("shape.alpha",),
                   served="graph" if takeover else "coded", takeover=takeover, new_phrase=new_phrase,
                   pieces=pieces, vocab=SimpleNamespace(entries={column: Entry(column, "column", "Key", "unit_a",
                                                                                 column=column)}),
                   now=datetime(2026, 1, 1, 0, 0, number, tzinfo=timezone.utc),
                   new_id=lambda: f"{number:032x}")


def headers(who="steward_all"):
    return {"who": who}


@pytest.mark.parametrize("who", PROCESSES)
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_review_roles_are_audited_at_the_route_template(review_api, who, method):
    client, log, audit = review_api
    row = observation(1)
    log.append(row)
    if method == "GET":
        response = client.get(PATH, headers=headers(who))
        endpoint = f"GET {PATH}"
    else:
        response = client.post(f"{PATH}/{row.id}", headers=headers(who), json={"outcome": "graph_right"})
        endpoint = f"POST {PATH}/{{id}}"

    allowed = who in ("steward_all", "steward_a")
    expected_status = {"GET": 200, "POST": 201}[method] if allowed else 403
    assert response.status_code == expected_status, response.text
    if who == "business_team":
        assert "certification identity" in response.json()["detail"]
    if who in ("engineer", "analyst", "admin", "access_only"):
        assert "Review candidates" in response.json()["detail"]
    [entry] = audit.newest(10)
    assert entry == {"time": entry["time"], "who": who, "cerebro_roles": entry["cerebro_roles"],
                     "row": "review", "endpoint": endpoint, "outcome": "allowed" if allowed else "refused"}
    assert QUESTION_TEXT not in json.dumps(entry) and row.id not in json.dumps(entry)


def test_list_filters_before_status_and_limit(review_api):
    client, log, _ = review_api
    agree = observation(1, coded=propose("a"))
    plans = observation(2, coded=propose("a", mode="as_reported"), release="r1")
    declines = observation(3, graph=Clarify(kind="clarify", spans=(), candidates=(Name(id="ctx:a", evidence=()),)))
    takeover = observation(4, takeover=True, new_phrase=True)
    for row in (agree, plans, declines, takeover):
        log.append(row)
    assert client.post(f"{PATH}/{plans.id}", headers=headers(), json={"outcome": "graph_right"}).status_code == 201
    body = client.get(PATH, headers=headers(), params={"limit": 1}).json()
    assert body["releases"] == ["r1", "r2"]
    assert (body["total"], body["open"], body["reviewed"]) == (3, 2, 1)
    assert [row["id"] for row in body["items"]] == [takeover.id]
    alpha = next(row for row in body["shapes"] if row["shape"] == "shape.alpha")
    assert alpha == {"shape": "shape.alpha", "open": 2, "reviewed": 1}
    assert client.get(PATH, headers=headers(), params={"status": "reviewed"}).json()["items"][0]["id"] == plans.id
    filtered = client.get(PATH, headers=headers(), params={
        "status": "all", "release": "r2", "shape": "shape.alpha", "comparison": "declines_differ",
    }).json()
    assert [row["id"] for row in filtered["items"]] == [declines.id]
    assert filtered["total"] == 1
    assert client.get(PATH, headers=headers(), params={"release": "../private"}).status_code == 422
    assert client.get(PATH, headers=headers(), params={"limit": 201}).status_code == 422


def test_scoped_steward_cannot_read_or_review_the_other_side_or_unresolved_history(review_api):
    client, log, _ = review_api
    own = observation(1)
    other = observation(2, coded=propose("b"))
    history = observation(3, coded=propose("retired"), release="r1")
    joined = observation(4, graph=propose("a", filters=({
        "kind": "null", "id": "join", "is_null": False, "evidence": [],
        "left": {"kind": "column", "name": name("unit_a.facts.entity_key"), "path": [name("path.bridge")]},
    },)))
    before_truncation = observation(5)
    truncated = replace(before_truncation, evidence={
        **before_truncation.evidence,
        "graph": {**before_truncation.evidence["graph"], "plan": None, "truncated": True},
    })
    for row in (own, other, history, joined, truncated):
        log.append(row)
    scoped = client.get(PATH, headers=headers("steward_a")).json()
    assert scoped["releases"] == ["r2"] and scoped["total"] == 1
    assert [row["id"] for row in scoped["items"]] == [own.id]
    assert client.get(PATH, headers=headers()).json()["total"] == 5
    missing = client.post(f"{PATH}/{'f' * 32}", headers=headers("steward_a"), json={"outcome": "coded_right"})
    for row in (other, history, joined, truncated):
        response = client.post(f"{PATH}/{row.id}", headers=headers("steward_a"), json={"outcome": "coded_right"})
        assert response.status_code == missing.status_code == 404
        assert response.json() == missing.json()
    assert log.reviews("r1") == log.reviews("r2") == []


@pytest.mark.parametrize("candidate, visible", [
    ("ratio:a", True), ("ratio:b", False), ("sources:unit_a", True), ("sources:unit_a,unit_b", False),
])
def test_scoped_review_resolves_the_sources_of_declared_choices(review_api, candidate, visible):
    client, log, _ = review_api
    clarify = Clarify(kind="clarify", spans=(), candidates=(Name(id=candidate, evidence=()),))
    row = observation(1, coded=clarify)
    log.append(row)
    response = client.get(PATH, headers=headers("steward_a"))
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["items"]] == ([row.id] if visible else [])


@pytest.mark.parametrize("reuse_current_release_id", [False, True])
def test_moved_context_cannot_make_old_evidence_available_to_current_stewards(review_api, reuse_current_release_id):
    client, log, _ = review_api
    profile = routes.served.PROFILE
    routes.served.engine().UNIT_ORDER = ["unit_a"]
    original = keep_artifact(profile, ("unit_b",))
    current = keep_artifact(profile, ("unit_a",))
    old_release = "r2" if reuse_current_release_id else "r1"
    routes.served.engine().identity["hash"] = current
    release_models(profile, (old_release, original), ("r2", current))
    row = observation(1, release=old_release)
    log.append(row)
    path = f"{PATH}/{row.id}"

    scoped = client.get(PATH, headers=headers("steward_a")).json()
    assert scoped["releases"] == scoped["items"] == [] and scoped["total"] == 0
    refused = client.post(path, headers=headers("steward_a"), json={"outcome": "graph_right"})
    absent = client.post(f"{PATH}/{'f' * 32}", headers=headers("steward_a"), json={"outcome": "graph_right"})
    assert refused.status_code == absent.status_code == 404 and refused.json() == absent.json()

    [allowed] = client.get(PATH, headers=headers()).json()["items"]
    assert allowed["id"] == row.id
    assert client.post(path, headers=headers(), json={"outcome": "graph_right"}).status_code == 201


def test_missing_or_unverified_original_artifact_hides_history_for_full_current_scope(review_api):
    client, log, _ = review_api
    profile = routes.served.PROFILE
    tampered = keep_artifact(profile, ("unit_a",))
    (profile.artifacts / profile.client / tampered / "data/nodes/Unit.csv").write_text("id,key_column\nunit_b,account\n")
    release_models(profile, ("r0", "0" * 64), ("r1", tampered), ("r2", MOUNTED_MODEL))
    records = [observation(number, release=f"r{number}") for number in (0, 1, 2)]
    for row in records:
        log.append(row)
    visible = client.get(PATH, headers=headers()).json()
    assert visible["releases"] == ["r2"] and [item["id"] for item in visible["items"]] == [records[-1].id]
    for row in records[:2]:
        assert client.post(f"{PATH}/{row.id}", headers=headers(), json={"outcome": "graph_right"}).status_code == 404


@pytest.mark.parametrize("legacy_identity", [{}, {"release": None}])
@pytest.mark.parametrize("mounted", [False, True])
def test_legacy_observations_keyed_by_model_hash_can_be_reviewed(review_api, legacy_identity, mounted):
    client, log, _ = review_api
    profile = routes.served.PROFILE
    original = keep_artifact(profile, ("unit_b",))
    engine = routes.served.engine()
    if mounted:
        engine.identity = {"hash": original, **legacy_identity}
    history = profile.artifacts / profile.client / "versions.jsonl"
    rows = [{"model_hash": original, **legacy_identity}, {"release": "r2", "model_hash": MOUNTED_MODEL}]
    history.write_text("".join(json.dumps(row) + "\n" for row in rows))
    row = observation(1, release=original)
    log.append(row)
    path = f"{PATH}/{row.id}"

    if not mounted:
        assert client.get(PATH, headers=headers("steward_a")).json()["items"] == []
        assert client.post(path, headers=headers("steward_a"), json={"outcome": "graph_right"}).status_code == 404
    [visible] = client.get(PATH, headers=headers()).json()["items"]
    assert visible["id"] == row.id
    assert client.post(path, headers=headers(), json={"outcome": "graph_right"}).status_code == 201


@pytest.mark.parametrize("candidate, visible", [
    ("value:unit_a.facts.entity_key:" + TEST_KEY, False),
    ("value:unit_a.facts.unknown:" + TEST_KEY, False),
    ("typed-value:unit_a.facts.entity_key:" + TEST_KEY, False),
    ("typed-value:unit_a.facts.entity_key:text", True),
    ("value:unit_a.facts.status:open", True),
])
def test_clarification_candidates_hide_entity_keys_and_keep_safe_declared_members(review_api, candidate, visible):
    client, log, _ = review_api
    clarify = Clarify(kind="clarify", spans=(), candidates=(Name(id="ctx:a", evidence=()),))
    original = observation(1, coded=clarify)
    row = replace(original, evidence={**original.evidence,
                                       "coded": {**original.evidence["coded"], "candidates": [candidate]}})
    log.append(row)
    for who in ("steward_a", "steward_all"):
        response = client.get(PATH, headers=headers(who), params={"status": "all"})
        assert response.status_code == 200, response.text
        assert [entry["id"] for entry in response.json()["items"]] == ([row.id] if visible else [])
        assert TEST_KEY not in response.text
        review = client.post(f"{PATH}/{row.id}", headers=headers(who), json={"outcome": "graph_right"})
        assert review.status_code == (201 if visible else 404)
        assert TEST_KEY not in review.text


def test_history_filters_candidates_using_original_columns_even_if_their_key_status_changed(review_api):
    client, log, _ = review_api
    profile = routes.served.PROFILE
    columns = [("unit_a.facts.status", True), ("unit_a.facts.category", False)]
    original_model = keep_artifact(profile, ("unit_a",), columns=columns)
    release_models(profile, ("r1", original_model), ("r2", MOUNTED_MODEL))
    records = []
    for number, value in enumerate(("value:unit_a.facts.status:" + TEST_KEY,
                                    "value:unit_a.facts.category:ordinary"), 1):
        clarify = Clarify(kind="clarify", spans=(), candidates=(Name(id=value, evidence=()),))
        row = observation(number, coded=clarify, release="r1")
        records.append(row)
        log.append(row)
    response = client.get(PATH, headers=headers())
    assert [item["id"] for item in response.json()["items"]] == [records[1].id]
    assert TEST_KEY not in response.text
    for status, row in zip((404, 201), records):
        review = client.post(f"{PATH}/{row.id}", headers=headers(), json={"outcome": "graph_right"})
        assert review.status_code == status and TEST_KEY not in review.text


def test_production_redaction_and_read_defense_keep_entity_keys_and_question_text_out(review_api):
    client, log, _ = review_api
    span = Span(turn="turn", start=0, end=7)
    query = propose("a", filters=({
        "kind": "compare", "id": "identifier", "op": "eq", "evidence": [span],
        "left": {"kind": "column", "name": name("unit_a.facts.entity_key"), "path": []},
        "value": {"kind": "text", "value": TEST_KEY},
    },))
    real = observation(1, graph=query, pieces=(Piece(span, QUESTION_TEXT, "entity", operation="eq"),))
    log.append(real)
    raw = asdict(observation(2, graph=query))
    raw["evidence"]["graph"]["plan"]["filters"][0]["value"]["value"] = TEST_KEY
    text = asdict(observation(3))
    text["evidence"]["graph"]["plan"]["question"] = QUESTION_TEXT
    with (log.folder / "r2.jsonl").open("a") as stream:
        for row in (raw, text):
            stream.write(json.dumps(row) + "\n")

    response = client.get(PATH, headers=headers())
    assert (response.status_code, response.json()["skipped"]) == (200, 2)
    [entry] = response.json()["items"]
    assert entry["id"] == real.id and entry["evidence"]["graph"]["plan"]["filters"][0]["value"] == {"kind": "text"}
    assert entry["evidence"]["ledger"] == [{"kind": "entity", "operation": "eq", "start": 0, "end": 7}]
    assert all(private not in response.text for private in (QUESTION_TEXT, TEST_KEY))
    for row in (raw, text):
        refused = client.post(f"{PATH}/{row['id']}", headers=headers(), json={"outcome": "both_wrong"})
        assert refused.status_code == 404
        assert all(private not in refused.text for private in (QUESTION_TEXT, TEST_KEY))


def test_post_decision_is_append_only_and_requires_steward_authored_reproduction(review_api):
    client, log, _ = review_api
    row = observation(1)
    log.append(row)
    path = f"{PATH}/{row.id}"
    for body in ({"outcome": "needs_test"}, {"outcome": "needs_test", "reproduction": "   "},
                 {"outcome": "unexpected"}, {"outcome": "coded_right", "principal": "fake"}):
        assert client.post(path, headers=headers(), json=body).status_code == 422
    assert client.post(f"{PATH}/not-hex", headers=headers(), json={"outcome": "graph_right"}).status_code == 404
    agree = observation(2, coded=propose("a"))
    log.append(agree)
    assert client.post(f"{PATH}/{agree.id}", headers=headers(), json={"outcome": "graph_right"}).status_code == 404
    decisions = ["graph_right", "coded_right", "both_wrong", "needs_test"]
    for outcome in decisions:
        body = {"outcome": outcome}
        if outcome == "needs_test":
            body.update(reproduction="  Steward's test  ", item="test.shape.alpha")
        response = client.post(path, headers=headers(), json=body)
        assert response.status_code == 201, response.text
        assert response.json()["review"]["outcome"] == outcome
    assert [record["outcome"] for record in log.reviews("r2")] == decisions
    [listed] = client.get(PATH, headers=headers(), params={"status": "reviewed"}).json()["items"]
    assert listed["reviews"] == 4
    assert listed["review"] == {"time": listed["review"]["time"], "outcome": "needs_test", "reviewer": "steward_all",
                                "reproduction": "Steward's test", "item": "test.shape.alpha"}
    assert client.get(PATH, headers=headers()).json()["items"] == []


def test_expired_observation_cannot_be_reopened_without_evidence(review_api, monkeypatch):
    client, log, _ = review_api
    row = observation(1)
    log.append(row)
    append = log.review

    def expired(review, *, observation):
        (log.folder / "r2.jsonl").unlink()
        return append(review, observation=observation)

    monkeypatch.setattr(log, "review", expired)
    monkeypatch.setattr(service, "shadow_log", lambda *_: log)
    response = client.post(f"{PATH}/{row.id}", headers=headers(), json={
        "outcome": "needs_test", "reproduction": "Reviewer's reproduction",
    })
    assert response.status_code == 404, response.text
    assert log.reviews("r2") == []


def test_post_returns_its_committed_decision_if_raw_evidence_is_pruned_after_append(review_api, monkeypatch):
    client, log, _ = review_api
    row = observation(1)
    log.append(row)
    path = f"{PATH}/{row.id}"
    assert client.post(path, headers=headers(), json={"outcome": "graph_right"}).status_code == 201
    append = log.review

    def prune(review, *, observation):
        append(review, observation=observation)
        (log.folder / "r2.jsonl").unlink()
        (log.folder / "reviews" / "r2.jsonl").unlink()

    monkeypatch.setattr(log, "review", prune)
    monkeypatch.setattr(service, "shadow_log", lambda *_: log)
    response = client.post(path, headers=headers(), json={"outcome": "coded_right"})
    assert response.status_code == 201, response.text
    assert response.json()["review"]["outcome"] == "coded_right"
    assert response.json()["reviews"] == 2 and log.reviews("r2") == []


def test_shadow_storage_failure_is_service_unavailable(review_api, monkeypatch):
    client, _, _ = review_api

    def unavailable(*_):
        raise StoreError("private folder path")

    monkeypatch.setattr(service, "shadow_log", unavailable)
    get = client.get(PATH, headers=headers())
    post = client.post(f"{PATH}/{'a' * 32}", headers=headers(), json={"outcome": "graph_right"})
    assert get.status_code == post.status_code == 503
    assert get.json() == post.json() == {"detail": "The shadow log is unavailable. Try again shortly."}
