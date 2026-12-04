"""The shadow log (#516, #450 requirements 6 and 7): append-only, behind the ShadowLog port, as JSON lines under the run
state's shadow/ folder or one object an observation under shadow/<client>/<release>/ in the object store, each
observation its fourteen fields, checked before anything is written. Synthetic observations only."""
from __future__ import annotations

import json
import stat
from dataclasses import asdict, fields, replace
from datetime import datetime, timedelta, timezone

import pytest

from kge.adapters.objstore import open_store
from kge.adapters.shadowlog import shadow_log
from kge.adapters.shadowlog.folder import FolderShadowLog
from kge.adapters.shadowlog.objstore import PREFIX, StoreShadowLog
from kge.adapters.shadowlog.record import MAX_LINE, latest_reviews, line_of, observation_ok, review_line_of
from kge.adapters.shadowlog.retention import drop
from kge.ports import StoreConflict, ShadowLog, ShadowObservation, ShadowReview

KEPT = {"id", "time", "release", "graph_shapes", "coded_shapes", "shapes", "graph_outcome", "coded_outcome",
        "comparison", "served", "fallback", "takeover", "new_phrase", "evidence"}

SIDE = {"outcome": "propose", "plan": {"measures": [{"kind": "measure", "id": "#abc"}]}, "candidates": [],
        "applied": [[0, 4]]}
EVIDENCE = {"graph": SIDE, "coded": {**SIDE, "outcome": "abstain", "plan": None},
            "ledger": [{"kind": "name", "operation": None, "start": 0, "end": 4}]}


def observation(**overrides):
    base = dict(id="ab" * 16, time="2026-11-18T09:00:00.000+00:00", release="rel-1", graph_shapes=("shape.a",),
                coded_shapes=("planshapes.compose:range",), shapes=("planshapes.compose:range", "shape.a"),
                graph_outcome="propose", coded_outcome="propose", comparison="agree", served="coded",
                fallback=False, takeover=False, new_phrase=False, evidence=None)
    return ShadowObservation(**{**base, **overrides})


def disagreement(**overrides):
    return observation(**{"coded_outcome": "abstain", "comparison": "propose_decline", "evidence": EVIDENCE,
                          **overrides})


def review(**overrides):
    base = {"observation": "ab" * 16, "release": "rel-1", "time": "2026-11-18T10:00:00+00:00",
            "outcome": "graph_right", "reviewer": "test-steward@example.org"}
    return ShadowReview(**(base | overrides))


def test_an_observation_holds_the_fourteen_fields_and_no_question_or_principal():
    assert {f.name for f in fields(ShadowObservation)} == KEPT | {"via_terms"}
    with pytest.raises(TypeError):
        ShadowObservation(question="who?", **asdict(observation()))
    with pytest.raises(TypeError):
        ShadowObservation(principal="ana", **asdict(observation()))


def test_member_marker_is_optional_on_the_wire():
    assert set(json.loads(line_of(observation()))) == KEPT
    assert json.loads(line_of(observation(via_terms=True)))["via_terms"] is True
    with pytest.raises(ValueError, match="via_terms"):
        line_of(observation(via_terms="true"))


def test_the_factory_gives_the_folder_log_without_a_store(tmp_path, monkeypatch):
    monkeypatch.delenv("STORE_URL", raising=False)
    log = shadow_log(tmp_path, "client-a")
    assert isinstance(log, ShadowLog) and isinstance(log, FolderShadowLog)
    assert log.folder == tmp_path / "shadow"


def test_the_factory_gives_the_store_log_with_a_store(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_URL", str(tmp_path / "store"))
    log = shadow_log(tmp_path / "state", "client-a")
    assert isinstance(log, ShadowLog) and isinstance(log, StoreShadowLog)
    assert log.prefix == f"{PREFIX}/client-a/"


def test_the_folder_log_appends_json_lines_mode_600_and_reads_them_back(tmp_path, monkeypatch):
    monkeypatch.delenv("STORE_URL", raising=False)
    log = shadow_log(tmp_path, "client-a")
    assert log.releases() == [] and log.read("rel-1") == []
    log.append(observation())
    log.append(disagreement(id="cd" * 16))
    path = tmp_path / "shadow" / "rel-1.jsonl"
    lines = path.read_text().split("\n")[:-1]
    assert [json.loads(line)["comparison"] for line in lines] == ["agree", "propose_decline"]
    assert all(set(json.loads(line)) == KEPT for line in lines)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    log.append(observation(id="ef" * 16, release="rel-2"))
    log.append(observation(id="01" * 16))
    assert path.read_text().split("\n")[:-1][:2] == lines
    assert log.releases() == ["rel-1", "rel-2"]
    assert [o["id"] for o in log.read("rel-1")] == ["ab" * 16, "cd" * 16, "01" * 16]
    assert log.read("rel-1")[1] == json.loads(line_of(disagreement(id="cd" * 16)))
    assert [o["id"] for o in log.read("rel-2")] == ["ef" * 16]


def test_the_store_log_writes_one_object_an_observation_and_overwrites_none(tmp_path):
    store = open_store(str(tmp_path / "store"))
    ticks = iter(datetime(2026, 11, 18, 9, 0, second, tzinfo=timezone.utc) for second in range(10))
    log = StoreShadowLog(store, "client-a", clock=lambda: next(ticks))
    log.append(observation())
    log.append(disagreement(id="cd" * 16))
    log.append(observation(id="ef" * 16, release="rel-2"))
    StoreShadowLog(store, "client-b").append(observation(id="99" * 16, release="rel-9"))
    keys = store.list("shadow/client-a/")
    assert len(keys) == 3
    assert sum(k.startswith("shadow/client-a/rel-1/") for k in keys) == 2
    assert sum(k.startswith("shadow/client-a/rel-2/") for k in keys) == 1
    first = datetime(2026, 11, 18, 9, 0, 0, tzinfo=timezone.utc)
    assert keys[0] == f"shadow/client-a/rel-1/{first:%Y%m%dT%H%M%S%fZ}-" + "ab" * 16 + ".json"
    for key in keys:
        assert set(json.loads(store.get(key))) == KEPT
    with pytest.raises(StoreConflict):
        store.put_version(keys[0], b"{}", "0")
    assert log.releases() == ["rel-1", "rel-2"]
    assert [o["id"] for o in log.read("rel-1")] == ["ab" * 16, "cd" * 16]
    assert [o["id"] for o in log.read("rel-2")] == ["ef" * 16]
    assert log.read("rel-9") == []


def test_the_store_log_refuses_a_client_that_is_not_one_segment(tmp_path):
    with pytest.raises(ValueError):
        StoreShadowLog(open_store(str(tmp_path / "store")), "../other")


@pytest.mark.parametrize("backend", ["folder", "store"])
def test_read_folds_retries_by_id_without_hiding_malformed_records(tmp_path, backend):
    store = open_store(str(tmp_path / "store"))
    ticks = iter(datetime(2026, 11, 18, 9, 0, second, tzinfo=timezone.utc) for second in range(5))
    folder = tmp_path / "shadow"
    log = FolderShadowLog(folder) if backend == "folder" else StoreShadowLog(store, "client-a", clock=lambda: next(ticks))
    first = observation()
    distinct = observation(id="cd" * 16)
    retry = disagreement(time="2026-11-18T09:00:02.000+00:00")
    log.append(first)
    log.append(distinct)
    original = log.read("rel-1")
    assert original == [json.loads(line_of(first)), json.loads(line_of(distinct))]
    log.append(retry)
    prefix = "shadow/client-a/rel-1/"
    malformed = {"id": first.id}
    unknown = json.loads(line_of(first)) | {"unexpected": True}
    for row in (malformed, unknown):
        raw = json.dumps(row).encode() + b"\n"
        if backend == "folder":
            with (folder / "rel-1.jsonl").open("ab") as stream:
                stream.write(raw)
        else:
            store.put_version(f"{prefix}{next(ticks):%Y%m%dT%H%M%S%fZ}-{first.id}.json", raw, "0")

    assert log.read("rel-1") == [*original, malformed, unknown]
    if backend == "folder":
        assert len((folder / "rel-1.jsonl").read_text().splitlines()) == 5
    else:
        assert len(store.list(prefix)) == 5


def test_a_truncated_side_and_a_clarification_are_kept():
    side = {"outcome": "clarify", "plan": None, "candidates": ["measure:x", "col:t.k"], "applied": [[2, 5]]}
    kept = disagreement(coded_outcome="clarify", evidence={**EVIDENCE, "graph": {**SIDE, "plan": None, "truncated": True},
                                                            "coded": side})
    assert json.loads(line_of(kept))["evidence"]["coded"]["candidates"] == ["measure:x", "col:t.k"]


SELECTOR = {
    "specify or below, coded served": ("coded", False, False, "propose", "clarify"),
    "shadow, takeover held, coded served": ("coded", False, False, "propose", "abstain"),
    "shadow, decline takeover": ("graph", False, True, "propose", "clarify"),
    "graph_first, both agree": ("graph", False, False, "propose", "propose"),
    "graph_first, graph over a coded decline": ("graph", False, False, "propose", "abstain"),
    "graph_first, disagree fallback": ("coded", True, False, "propose", "propose"),
    "graph_first, graph declined fallback": ("coded", True, False, "clarify", "propose"),
    "retired, graph proposes over a coded decline": ("graph", False, False, "propose", "clarify"),
    "retired, graph declines": ("graph", False, False, "abstain", "propose"),
    "retired, both decline": ("graph", False, False, "clarify", "abstain"),
}


@pytest.mark.parametrize("served, fallback, takeover, graph_outcome, coded_outcome", list(SELECTOR.values()),
                         ids=list(SELECTOR))
def test_every_answer_the_stage_selector_serves_is_kept(served, fallback, takeover, graph_outcome, coded_outcome):
    """The served side and flags shapestage.select gives at each stage (its from_coded and from_graph branches)."""
    proposals = (graph_outcome == "propose") + (coded_outcome == "propose")
    comparison = ("propose_decline" if proposals == 1 else "plans_differ" if proposals == 2
                  else "agree" if graph_outcome == coded_outcome else "declines_differ")
    sides = {name: {"outcome": outcome, "plan": SIDE["plan"] if outcome == "propose" else None, "candidates": [],
                    "applied": []} for name, outcome in (("graph", graph_outcome), ("coded", coded_outcome))}
    evidence = {**sides, "ledger": []} if comparison != "agree" or takeover else None
    kept = observation(served=served, fallback=fallback, takeover=takeover, graph_outcome=graph_outcome,
                       coded_outcome=coded_outcome, comparison=comparison, evidence=evidence)
    assert json.loads(line_of(kept))["served"] == served


def test_a_pack_shape_id_that_starts_with_a_digit_is_kept():
    kept = observation(graph_shapes=("2-period-change",), shapes=("2-period-change", "planshapes.compose:range"))
    assert json.loads(line_of(kept))["graph_shapes"] == ["2-period-change"]


def test_a_takeover_and_a_model_answer_are_kept():
    assert json.loads(line_of(disagreement(served="graph", takeover=True)))["takeover"] is True
    assert json.loads(line_of(observation(served="model")))["served"] == "model"
    assert json.loads(line_of(observation(served="coded", fallback=True)))["fallback"] is True
    assert json.loads(line_of(observation(graph_shapes=(), shapes=("planshapes.compose:range",))))["graph_shapes"] == []


def nested_forbidden():
    return disagreement(evidence={**EVIDENCE, "graph": {**SIDE, "plan": {"question": "x"}}})


def oversize():
    return disagreement(evidence={**EVIDENCE, "graph": {**SIDE, "plan": {"values": ["v" * MAX_LINE]}}})


BAD = {
    "a dict": lambda: asdict(observation()),
    "an unknown outcome": lambda: observation(graph_outcome="maybe"),
    "an escaping release": lambda: observation(release="../x"),
    "an empty release": lambda: observation(release=""),
    "an id that is not hex": lambda: observation(id="Z" * 32),
    "a time not in UTC": lambda: observation(time="2026-11-18T09:00:00.000+01:00"),
    "unsorted shapes": lambda: observation(shapes=("shape.a", "planshapes.compose:range")),
    "shapes not the union": lambda: observation(shapes=("shape.a",)),
    "a bad shape name": lambda: observation(graph_shapes=("Shape A",), shapes=("Shape A", "planshapes.compose:range")),
    "evidence on an agree": lambda: observation(evidence=EVIDENCE),
    "no evidence on a disagreement": lambda: disagreement(evidence=None),
    "agree beside a decline": lambda: observation(coded_outcome="abstain"),
    "plans differ beside two declines": lambda: disagreement(graph_outcome="clarify", comparison="plans_differ"),
    "declines differ beside two abstains": lambda: disagreement(graph_outcome="abstain", comparison="declines_differ"),
    "a takeover with coded propose": lambda: disagreement(coded_outcome="propose", comparison="plans_differ",
                                                         served="graph", takeover=True),
    "a fallback served by graph": lambda: observation(served="graph", fallback=True),
    "a takeover served by coded": lambda: disagreement(served="coded", takeover=True),
    "a takeover of a graph decline": lambda: disagreement(graph_outcome="clarify", coded_outcome="propose",
                                                          served="graph", takeover=True),
    "a shape name too long": lambda: observation(graph_shapes=("a" * 257,),
                                                 shapes=("a" * 257, "planshapes.compose:range")),
    "a forbidden key nested in evidence": nested_forbidden,
    "evidence with an extra key": lambda: disagreement(evidence={**EVIDENCE, "rows": []}),
    "a ledger piece with its text": lambda: disagreement(
        evidence={**EVIDENCE, "ledger": [{"kind": "name", "operation": None, "start": 0, "end": 4, "value": "x"}]}),
    "a NaN": lambda: disagreement(evidence={**EVIDENCE, "graph": {**SIDE, "plan": {"n": float("nan")}}}),
    "an object that is not JSON": lambda: disagreement(evidence={**EVIDENCE, "graph": {**SIDE, "plan": object()}}),
    "an oversize line": oversize,
    "a time without milliseconds": lambda: observation(time="2026-11-18T09:00:00+00:00"),
    "a time written with Z": lambda: observation(time="2026-11-18T09:00:00.000Z"),
    "a shape named twice": lambda: observation(graph_shapes=("shape.a", "shape.a")),
    "a side outcome unlike the observation's": lambda: disagreement(evidence={**EVIDENCE, "coded": {**SIDE}}),
    "a plan on a declining side": lambda: disagreement(
        evidence={**EVIDENCE, "coded": {**EVIDENCE["coded"], "plan": {"measures": []}}}),
    "a candidate holding a newline": lambda: disagreement(
        evidence={**EVIDENCE, "coded": {**EVIDENCE["coded"], "candidates": ["value:t.s:A\nB"]}}),
    "a candidate longer than an id": lambda: disagreement(
        evidence={**EVIDENCE, "coded": {**EVIDENCE["coded"], "candidates": ["x" * 513]}}),
    "applied that is text": lambda: disagreement(evidence={**EVIDENCE, "graph": {**SIDE, "applied": "words"}}),
    "an applied span backwards": lambda: disagreement(evidence={**EVIDENCE, "graph": {**SIDE, "applied": [[4, 0]]}}),
    "a ledger kind that is words": lambda: disagreement(
        evidence={**EVIDENCE, "ledger": [{"kind": "Some Words", "operation": None, "start": 0, "end": 4}]}),
    "a ledger operation that is a key": lambda: disagreement(
        evidence={**EVIDENCE, "ledger": [{"kind": "name", "operation": "ACC-0042", "start": 0, "end": 4}]}),
    "a ledger position that is text": lambda: disagreement(
        evidence={**EVIDENCE, "ledger": [{"kind": "name", "operation": None, "start": "0", "end": 4}]}),
    "a proposal's plan dropped without the truncated marker": lambda: disagreement(
        evidence={**EVIDENCE, "graph": {**SIDE, "plan": None}}),
    "a ledger piece that ends where it starts": lambda: disagreement(
        evidence={**EVIDENCE, "ledger": [{"kind": "name", "operation": None, "start": 4, "end": 4}]}),
    "truncated that is text": lambda: disagreement(evidence={**EVIDENCE, "graph": {**SIDE, "truncated": "words"}}),
}


@pytest.mark.parametrize("bad", list(BAD.values()), ids=list(BAD))
def test_both_logs_refuse_what_breaks_a_rule_and_write_nothing(tmp_path, bad):
    store = open_store(str(tmp_path / "store"))
    logs = [FolderShadowLog(tmp_path / "shadow"), StoreShadowLog(store, "client-a")]
    for log in logs:
        with pytest.raises(ValueError):
            log.append(bad())
    assert not (tmp_path / "shadow").exists() or not any((tmp_path / "shadow").iterdir())
    assert store.list("") == []


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\x85"])
def test_a_member_holding_a_unicode_line_separator_reads_back_from_both_logs(tmp_path, separator):
    plan = {"filters": [{"kind": "compare", "value": {"kind": "text", "value": f"A{separator}B"}}]}
    kept = disagreement(evidence={**EVIDENCE, "graph": {**SIDE, "plan": plan}})
    store = open_store(str(tmp_path / "store"))
    for log in (FolderShadowLog(tmp_path / "shadow"), StoreShadowLog(store, "client-a")):
        log.append(kept)
        assert log.read("rel-1") == [json.loads(line_of(kept))]


def test_reading_an_escaping_release_is_refused(tmp_path):
    for log in (FolderShadowLog(tmp_path / "shadow"), StoreShadowLog(open_store(str(tmp_path / "store")), "c")):
        with pytest.raises(ValueError):
            log.read("../x")


def test_neither_log_offers_a_rewrite_or_delete():
    for cls in (FolderShadowLog, StoreShadowLog, ShadowLog):
        public = {name for name in dir(cls) if not name.startswith("_")}
        assert public == {"append", "releases", "read", "review", "reviews", "find"}


def test_an_observation_is_frozen():
    with pytest.raises(AttributeError):
        observation().comparison = "plans_differ"
    assert replace(observation(), new_phrase=True).new_phrase is True


@pytest.fixture(params=["folder", "store"])
def review_log(tmp_path, monkeypatch, request):
    if request.param == "store":
        monkeypatch.setenv("STORE_URL", str(tmp_path / "store"))
    else:
        monkeypatch.delenv("STORE_URL", raising=False)
    return shadow_log(tmp_path, "client-a")


def test_review_history_and_observations_use_separate_namespaces(review_log, tmp_path):
    log = review_log
    older = review(time="2026-11-18T10:00:00Z", outcome="needs_test", reproduction="Compare the test total.\nLast year.")
    newer = review(time="2026-11-18T10:00:00.5+00:00", outcome="coded_right", item="shape.test:1")
    unresolved = review(observation="cd" * 16, release="rel-2")
    log.append(disagreement())
    log.review(newer)
    log.review(older)
    log.review(unresolved)
    assert log.releases() == ["rel-1", "rel-2"]
    assert log.read("rel-1") == [json.loads(line_of(disagreement()))]
    assert log.read("rel-2") == []
    assert log.reviews("rel-1") == [asdict(older), asdict(newer)]
    assert log.reviews("rel-2") == [asdict(unresolved)]
    assert latest_reviews(log.reviews("rel-1")) == {older.observation: asdict(newer)}
    assert log.find(older.observation) == log.read("rel-1")[0]
    assert log.find(unresolved.observation) is None
    assert log.find("-bad") is None
    if isinstance(log, FolderShadowLog):
        path = tmp_path / "shadow" / "reviews"
        assert stat.S_IMODE(path.stat().st_mode) == 0o700
        assert stat.S_IMODE((path / "rel-1.jsonl").stat().st_mode) == 0o600


def test_store_review_keys_are_create_only_and_find_only_reads_its_candidate(tmp_path, monkeypatch):
    store = open_store(str(tmp_path / "store"))
    tick = datetime(2026, 11, 18, 9, tzinfo=timezone.utc)
    log = StoreShadowLog(store, "client-a", clock=lambda: tick)
    log.append(disagreement())
    log.append(disagreement(id="cd" * 16, release="rel-2"))
    monkeypatch.setattr("kge.adapters.shadowlog.objstore.secrets.token_hex", lambda size: "ab" * size)
    log.review(review())
    with pytest.raises(StoreConflict):
        log.review(review(outcome="both_wrong"))
    assert log.reviews("rel-1") == [asdict(review())]
    assert len(store.list("shadow/client-a/rel-1/reviews/")) == 1
    listed, read = [], []
    list_keys, get_object = store.list, store.get

    def list_spy(prefix):
        listed.append(prefix)
        return list_keys(prefix)

    def get_spy(key):
        read.append(key)
        return get_object(key)

    monkeypatch.setattr(store, "list", list_spy)
    monkeypatch.setattr(store, "get", get_spy)
    assert log.find("cd" * 16) == json.loads(line_of(disagreement(id="cd" * 16, release="rel-2")))
    assert listed == ["shadow/client-a/"]
    assert read == [f"shadow/client-a/rel-2/{tick:%Y%m%dT%H%M%S%fZ}-{'cd' * 16}.json"]


def test_find_skips_corrupt_candidates_without_hiding_fold_errors(review_log):
    log = review_log
    kept = disagreement()
    if isinstance(log, StoreShadowLog):
        earlier = log.clock() - timedelta(seconds=1)
        log.store.put(f"{log.prefix}{kept.release}/{earlier:%Y%m%dT%H%M%S%fZ}-{kept.id}.json", b"not json")
    else:
        log.folder.mkdir()
        (log.folder / f"{kept.release}.jsonl").write_bytes(b"not json\n")
    log.append(kept)
    assert log.find(kept.id) == json.loads(line_of(kept))
    with pytest.raises(ValueError):
        log.read(kept.release)


@pytest.mark.parametrize("overrides", [
    {"observation": "xyz"}, {"release": "../x"}, {"outcome": "maybe"}, {"outcome": "needs_test"},
    {"reviewer": " "}, {"reviewer": "fake\x7f"}, {"reproduction": "c" * 1001}, {"reproduction": "bad\tb"},
    {"reproduction": "  "}, {"item": "-bad"}, {"time": "2026-11-18T09:00:00+01:00"},
    {"time": "2026-11-18"}, {"reproduction": "\ud800"},
])
def test_invalid_review_does_not_create_a_record(review_log, overrides):
    log = review_log
    with pytest.raises(ValueError):
        log.review(review(**overrides))
    assert log.releases() == []


def test_latest_valid_review_survives_corrupted_and_earlier_decisions():
    stored = json.loads(review_line_of(review(outcome="both_wrong")))
    assert latest_reviews([stored, stored | {"time": "2026-11-18T11:00:00Z", "outcome": "needs_test"},
                           stored | {"time": "2026-11-18T09:00:00Z", "outcome": "graph_right"},
                           stored | {"time": None}, [], None]) == {stored["observation"]: stored}
    with pytest.raises(ValueError):
        review_line_of(stored)


def test_observation_read_validation_reuses_strict_redaction_rules():
    valid = json.loads(line_of(disagreement(via_terms=True)))
    assert observation_ok(valid)
    assert not observation_ok(valid | {"principal": "private"})
    assert not observation_ok(valid | {"evidence": valid["evidence"] | {"question": "private question"}})
    assert not observation_ok(valid | {"comparison": "maybe"})
    assert not observation_ok({key: value for key, value in valid.items() if key != "id"})


def test_prune_keeps_sealed_evidence_manifest_mutex_and_other_release(review_log, tmp_path):
    log = review_log
    log.append(disagreement())
    log.review(review())
    log.append(observation(release="rel-2"))
    if isinstance(log, StoreShadowLog):
        store, prefix = log.store, log.prefix
    else:
        store, prefix = open_store(str(tmp_path / "shadow")), ""
    protected = [f"{prefix}{key}" for key in
                 ("rel-1/_sealed/_tx/prior.json", "_fold-manifest.json", "_fold-lock.json", "rel-1/unknown/record.json")]
    for key in protected:
        store.put(key, b"{}")
    assert drop(tmp_path, "client-a", "rel-1", reviews=log.reviews("rel-1")) == 2
    assert all(store.get(key) == b"{}" for key in protected)
    assert log.read("rel-2") == [json.loads(line_of(observation(release="rel-2")))]
    assert log.reviews("rel-1") == []
    with pytest.raises(ValueError):
        drop(tmp_path, "client-a", "../x")


def test_prune_checks_the_observation_and_review_snapshots(review_log, tmp_path):
    log = review_log
    log.append(disagreement())
    log.review(review())
    old_observations = log.read("rel-1")
    old_reviews = log.reviews("rel-1")
    log.append(disagreement(id="cd" * 16))
    assert drop(tmp_path, "client-a", "rel-1", observations=old_observations, reviews=old_reviews) == 0
    observations = log.read("rel-1")
    log.review(review(time="2026-11-18T11:00:00Z", outcome="both_wrong"))
    assert drop(tmp_path, "client-a", "rel-1", observations=observations, reviews=old_reviews) == 0
    assert len(log.reviews("rel-1")) == 2 and log.read("rel-1") == observations


def test_prune_leaves_store_objects_appended_after_selecting_delete_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_URL", str(tmp_path / "store"))
    log = shadow_log(tmp_path, "client-a")
    log.append(disagreement())
    log.review(review())
    observations = log.read("rel-1")
    reviews = log.reviews("rel-1")
    late = review(time="2026-11-18T11:00:00Z", outcome="both_wrong")
    read_reviews = StoreShadowLog.reviews

    def append_after_read(self, release):
        current = read_reviews(self, release)
        self.review(late)
        return current

    monkeypatch.setattr(StoreShadowLog, "reviews", append_after_read)
    assert drop(tmp_path, "client-a", "rel-1", observations=observations, reviews=reviews) == 2
    assert log.read("rel-1") == []
    assert log.releases() == ["rel-1"]
    assert read_reviews(log, "rel-1") == [asdict(late)]


def test_review_with_evidence_survives_or_refuses_a_completed_prune(review_log, tmp_path):
    log = review_log
    log.append(disagreement())
    original = log.find(review().observation)
    if isinstance(log, StoreShadowLog):
        original["via_terms"] = False
        [key] = log.store.list(f"{log.prefix}rel-1/")
        log.store.put(key, json.dumps(original).encode())
    closed = review(item="test-closed")
    log.review(closed, observation=original)
    assert drop(tmp_path, "client-a", "rel-1", observations=[original], reviews=[asdict(closed)]) == 2
    reopened = review(time="2026-11-18T11:00:00Z", outcome="needs_test", reproduction="A steward-written example.")
    if isinstance(log, FolderShadowLog):
        with pytest.raises(LookupError):
            log.review(reopened, observation=original)
        assert log.find(reopened.observation) is None
        assert log.reviews("rel-1") == []
    else:
        log.review(reopened, observation=original)
        assert log.find(reopened.observation) == original
        assert log.read("rel-1") == [original]
        assert log.reviews("rel-1") == [asdict(reopened)]
        completed = review(time="2026-11-18T12:00:00Z", item="test-closed")
        log.review(completed, observation=original)
        assert log.find(completed.observation) is None
        assert log.read("rel-1") == []
        assert log.reviews("rel-1") == [asdict(reopened), asdict(completed)]


def test_object_log_prefers_canonical_evidence_once_per_observation(tmp_path):
    store = open_store(str(tmp_path / "store"))
    log = StoreShadowLog(store, "client-a")
    log.append(disagreement(via_terms=True))
    original = log.find(review().observation)
    log.review(review(), observation=original)
    keys = store.list("shadow/client-a/rel-1/reviews/")
    assert len(keys) == 1
    record = json.loads(store.get(keys[0]))
    assert record == {"review": asdict(review()), "observation": original}
    assert "reviewer" not in record["observation"]
    assert log.read("rel-1") == [original]
    assert log.find(original["id"]) == original
