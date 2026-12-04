"""A declared term family's card in the question telemetry (#709 requirement 9): the portal's card spans are accepted
as ids alone, kept by every reader, and counted per family: the card shown, the member picked, the default picked."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from kge.adapters.telemetry import cloud
from kge.adapters.telemetry.aggregate import Collection
from kge.adapters.telemetry.store import normalized
from kge.adapters.tracing import safe
from kge.pipeline.telemetry import FASTAPI_TELEMETRY_OFF
from kge.pipeline.trace_context import CARD_SPAN, card_event
from kge.services.telemetry import routes
from kge.services.telemetry.engine.models import Overview

START, END = "2026-11-01T00:00:00+00:00", "2026-11-03T00:00:00+00:00"
WHEN = "2026-11-01T12:00:00+00:00"
SESSION, OTHER = str(uuid4()), str(uuid4())
SHOWN = {"kge.card.family": "insured-value", "kge.card.event": "shown"}


def picked(member, default, family="insured-value"):
    return {"kge.card.family": family, "kge.card.event": "picked", "kge.card.member": member, "kge.card.default": default}


def span(trace, sid, name, attrs=None, parent=None, session=SESSION):
    return {"trace_id": f"{trace:032x}", "id": f"{sid:016x}", "parent_id": parent, "name": name,
            "started_at": WHEN, "ended_at": WHEN, "duration_ms": 0,
            "attributes": {"kge.agent": "cerebro", "gen_ai.conversation.id": session, **(attrs or {})}}


def test_a_card_event_is_a_whole_one_or_none():
    assert card_event(CARD_SPAN, SHOWN) == {"family": "insured-value", "event": "shown", "member": None, "default": None}
    assert card_event(CARD_SPAN, picked("audited-tiv", True)) == {"family": "insured-value", "event": "picked",
                                                                   "member": "audited-tiv", "default": True}
    assert card_event("kge.ask", SHOWN) is None
    assert card_event(CARD_SPAN, None) is None
    for attrs in ({"kge.card.event": "shown"}, {**SHOWN, "kge.card.family": "What was TIV?"}, {**SHOWN, "kge.card.event": "asked"},
                  {**SHOWN, "kge.card.member": "audited-tiv"}, {**SHOWN, "kge.card.default": False},
                  {**picked("audited-tiv", True), "kge.card.member": "Audited TIV for a person"},
                  {**picked("audited-tiv", True), "kge.card.default": "true"}, {**picked("audited-tiv", True), "kge.card.default": 1},
                  {"kge.card.family": "insured-value", "kge.card.event": "picked"}, {**SHOWN, "kge.card.family": 7}):
        assert card_event(CARD_SPAN, attrs) is None, attrs


def test_safe_keeps_a_cards_ids_and_drops_free_text():
    assert safe(picked("audited-tiv", False)) == picked("audited-tiv", False)
    assert safe({"kge.card.family": "What was TIV for a person?", "kge.card.event": "typed", "kge.card.member": "a b",
                 "kge.card.default": "yes", "kge.card.question": "What was TIV?"}) == {}
    assert safe({"kge.card.family": ["insured-value"], "kge.card.event": ["shown"], "kge.card.member": {"id": "a"}, "kge.card.default": None}) == {}


def ingesting(monkeypatch):
    app = FastAPI(telemetry=FASTAPI_TELEMETRY_OFF)
    app.include_router(routes.router)
    saved = []
    monkeypatch.setattr(routes, "trusted_portal", lambda request, message: None)
    monkeypatch.setattr(routes.served, "PROFILE", SimpleNamespace(client="meridian"))
    monkeypatch.setattr(routes, "sink", lambda profile: SimpleNamespace(append=lambda rows: saved.extend(rows) or len(rows)))
    return app, saved


def test_ingest_accepts_the_portals_card_spans_and_refuses_anything_else_under_their_name(monkeypatch):
    app, saved = ingesting(monkeypatch)
    base = {"kge.agent": "cerebro", "gen_ai.conversation.id": SESSION}
    sample = {"id": "a" * 16, "trace_id": "b" * 32, "parent_id": "c" * 16, "name": CARD_SPAN,
              "started_at": "2026-11-26T12:00:00Z", "ended_at": "2026-11-26T12:00:00Z"}
    with TestClient(app) as client:
        for attrs in (SHOWN, picked("audited-tiv", True), {**picked("ceded-tiv", False), "kge.client": "meridian"}):
            assert client.post("/telemetry/spans", json={"spans": [{**sample, "attributes": {**base, **attrs}}]}).status_code == 200
        refused = [
            {**sample, "parent_id": None, "attributes": {**base, **SHOWN}},
            {**sample, "attributes": {**base, **SHOWN, "question": "What was TIV?"}},
            {**sample, "attributes": {**base, **SHOWN, "http.route": "/api/cerebro/stream"}},
            {**sample, "attributes": {**base, **SHOWN, "kge.card.member": "audited-tiv"}},
            {**sample, "attributes": {**base, "kge.card.family": "insured-value", "kge.card.event": "picked"}},
            {**sample, "attributes": {**base, **picked("Audited TIV, as a person typed it", True)}},
            {**sample, "attributes": {**base, **SHOWN, "kge.agent": "kge_mcp"}},
            {**sample, "attributes": {**base, **SHOWN, "kge.client": "foreign"}},
            {**sample, "name": "kge.ask", "attributes": {**base, **SHOWN}},
        ]
        for body in refused:
            assert client.post("/telemetry/spans", json={"spans": [body]}).status_code == 422, body
    assert [row["attributes"].get("kge.card.event") for row in saved] == ["shown", "picked", "picked"]
    assert all(row["attributes"]["kge.telemetry.origin"] == "portal" and "kge.outcome" not in row["attributes"] for row in saved)


def test_the_store_keeps_a_card_span_whole():
    kept = normalized({**span(1, 2, CARD_SPAN, picked("audited-tiv", True), f"{1:016x}"), "duration_ms": 0}, "meridian")
    assert kept["name"] == CARD_SPAN
    assert {key: value for key, value in kept["attributes"].items() if key.startswith("kge.card.")} == picked("audited-tiv", True)


def cards():
    root = {"http.request.method": "POST", "http.route": "/api/cerebro/stream", "http.response.status_code": 200, "kge.outcome": "ok"}
    return Collection([
        span(1, 1, "POST /api/cerebro/stream", root),
        span(1, 2, CARD_SPAN, SHOWN, f"{1:016x}"),
        span(1, 3, CARD_SPAN, picked("audited-tiv", True), f"{1:016x}"),
        span(2, 4, "POST /api/cerebro/stream", root),
        span(2, 5, CARD_SPAN, SHOWN, f"{4:016x}"),
        span(2, 6, CARD_SPAN, picked("ceded-tiv", False), f"{4:016x}"),
        span(3, 7, "POST /api/cerebro/stream", root, session=OTHER),
        span(3, 8, CARD_SPAN, SHOWN, f"{7:016x}", session=OTHER),
        span(3, 9, CARD_SPAN, {"kge.card.family": "loss-ratio", "kge.card.event": "shown"}, f"{7:016x}", session=OTHER),
        span(3, 10, CARD_SPAN, picked("paid-ratio", True, "loss-ratio"), f"{7:016x}", session=OTHER),
        span(3, 11, CARD_SPAN, {"kge.card.family": "loss-ratio", "kge.card.event": "picked"}, f"{7:016x}", session=OTHER),
        span(3, 12, "kge.ask", SHOWN, f"{7:016x}", session=OTHER),
    ])


def test_the_overview_counts_each_familys_cards_picks_and_default_picks():
    result = cards().overview(START, END)
    assert result["families"] == [
        {"family": "insured-value", "shown": 3, "picked": 2, "default_picked": 1,
         "members": [{"member": "audited-tiv", "picked": 1}, {"member": "ceded-tiv", "picked": 1}]},
        {"family": "loss-ratio", "shown": 1, "picked": 1, "default_picked": 1, "members": [{"member": "paid-ratio", "picked": 1}]},
    ]
    assert result["summary"]["turns"] == 3
    assert Overview(**result).families[0].default_picked == 1
    one = cards().overview(START, END, session=SESSION)["families"]
    assert [(row["family"], row["shown"], row["picked"]) for row in one] == [("insured-value", 2, 2)]
    assert Collection([span(1, 1, "kge.ask", {"kge.outcome": "ok"})]).overview(START, END)["families"] == []
    assert Overview(summary=result["summary"], daily=[]).families is None


@pytest.mark.parametrize("label, kept", [("true", True), ("false", False)])
def test_cloud_trace_labels_keep_a_cards_ids_and_its_flag(label, kept):
    raw = {"kge.client": "meridian", "kge.agent": "cerebro", "gen_ai.conversation.id": SESSION, "kge.telemetry.origin": "portal",
           "kge.card.family": "insured-value", "kge.card.event": "picked", "kge.card.member": "audited-tiv",
           "kge.card.default": label, "question": "What was TIV?"}
    attrs = cloud._labels(raw, "meridian")
    assert attrs == {"kge.client": "meridian", "kge.agent": "cerebro", "gen_ai.conversation.id": SESSION,
                     "kge.telemetry.origin": "portal", **picked("audited-tiv", kept)}
    shown = cloud._labels({**raw, "kge.card.event": "shown", "kge.card.member": "a member, typed"}, "meridian")
    assert card_event(CARD_SPAN, shown) == {"family": "insured-value", "event": "shown", "member": None, "default": None}
    assert "kge.card.family" not in cloud._labels({**raw, "kge.card.family": "typed by a person"}, "meridian")
