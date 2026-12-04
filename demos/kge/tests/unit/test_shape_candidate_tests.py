"""Candidate draft evidence uses synthetic A/B misses and the graph planner without backend calls."""
from __future__ import annotations

import json
from collections import defaultdict
from copy import deepcopy
from types import SimpleNamespace

import pytest

from kge.adapters.graphstore import GraphLocked
from kge.compiler.plans import plan_problems
from kge.eval import sets as setfiles
from kge.improve import edits, gather, rules, shapetests
from kge.services.ask import Engine, draft_shape_examples
from kge.services.ask.engine import core, planrules
from kge.services.ask.engine.openitems import Reading
from kge.services.ask.engine.wording import Hidden
from tests.plan_fixtures import model
from tests.unit.test_graph_planner import PERIOD_COMPARISON, declared, fresh, templates

__all__ = ["declared"]

SHAPE = {**PERIOD_COMPARISON, "id": "candidate-period", "label": "Candidate period comparison",
         "recipe": PERIOD_COMPARISON["recipe"]["id"], "stage": "specify"}
RECIPE = PERIOD_COMPARISON["recipe"]
SIGNATURE = {"names": ["comparison"], "slots": {"measure": 1, "period": 2}}
SQL = "SELECT SUM(value) FROM ${SCHEMA}.events"
ALIAS = {"section": "terminology.aliases", "phrase": "amount", "term": "metric"}


def misses(count=4):
    return [{"source": "ab", "set": "learnable_v1", "id": f"source-{i}", "kind": "figure",
             "question": f"Metric for month {i} versus month {i + 1}", "diagnosis": "missing_template",
             "ledger": deepcopy(SIGNATURE),
             "expect": {"figure": i, "reference_sql": SQL, "reference_sql_approved_by": "synthetic",
                        "reference_sql_approved_on": "2026-01-01"}}
            for i in range(count)]


def bundle(sources):
    stem, document, ids = edits.set_document(SHAPE["id"], sources, minimum=0)
    return {"section": "shapes", "signature": deepcopy(SIGNATURE), "shape": deepcopy(SHAPE), "recipe": deepcopy(RECIPE),
            "set": {"stem": stem, "document": document, "items": ids, "name": stem.removesuffix("_v1"), "version": "v1"},
            "examples": [], "shape_test": {}, "proposer": "rules"}


def draft_evidence(sources):
    return {"verified_draft_sources": [f"{source['set']}:{source['id']}" for source in sources]}


@pytest.fixture
def profile(tmp_path):
    return SimpleNamespace(clients=tmp_path, client="synthetic", asking=lambda named: "build-role")


@pytest.fixture
def drafter(monkeypatch):
    calls = []

    def drafting(prof, edit, questions):
        calls.append((prof, edit, questions))
        return {question: {"plan": model().model_dump(mode="json", by_alias=True)} for question in questions}

    monkeypatch.setattr(shapetests, "_draft", drafting)
    return calls


def test_only_corroborated_misses_make_drafts_and_alternates(profile, drafter):
    sources = misses(6)
    sources[4]["set"] = "heldout_canary"
    sources[5]["ledger"]["names"] = ["difference"]
    sources[0]["reference_sql"] = SQL + " WHERE value > 0"
    del sources[0]["expect"]["reference_sql"]
    proposed = bundle(sources)
    original = deepcopy(proposed)
    [kept, alias], refused = shapetests.materialise(profile, [proposed, ALIAS], evidence=draft_evidence(sources), diagnoses=sources)
    assert alias is ALIAS and proposed == original
    assert [r["reason"] for r in refused] == [
        "refused: held-out records never supply candidate tests",
        "refused: a candidate test does not match a learnable miss of the proposed signature",
    ]
    questions = [source["question"] for source in sources[:4]]
    assert drafter == [(profile, proposed, questions)]
    stem, document = edits.candidate_set([kept])
    ids = [f"candidate-period-{i:02d}" for i in range(1, 5)]
    assert stem == "shapes_candidate_period_v1"
    assert kept["set"]["items"] == ids
    assert kept["shape_test"] == {"shape": SHAPE["id"], "tests": {"set": stem.removesuffix("_v1"), "items": ids}}
    assert [item["drafted_from"] for item in document["items"]] == [f"learnable_v1:source-{i}" for i in range(4)]
    for item, question in zip(document["items"], questions, strict=True):
        assert item["question"] == question
        assert item["also_asked_as"] == [other for other in questions if other != question]
        assert item["expect"] == {"figure": questions.index(question)}
        assert setfiles.reference_sql(item) == (sources[0]["reference_sql"] if question == questions[0] else SQL)
        assert not setfiles.approved(item)
    expanded = setfiles.expand_suite_items("candidate", deepcopy(document))
    assert setfiles.alternates(expanded) == dict.fromkeys(ids, 3)
    assert kept["questions"] == questions
    assert [(example["id"], example["question"]) for example in kept["examples"]] == [
        (f"candidate-period-example-{i:02d}", question) for i, question in enumerate(questions, 1)]
    assert all(not plan_problems(example["plan"]) and "approved_by" not in example
               for example in kept["examples"])


@pytest.mark.parametrize("revision", ["exact", "changed_sql", "changed_question", "no_hash"])
def test_draft_sources_match_the_before_run_item_revision(profile, tmp_path, monkeypatch, drafter, revision):
    estate, before = (tmp_path / name for name in ("estate", "before"))
    estate.mkdir()
    before.mkdir()
    profile.estate = lambda: estate
    profile.run_dir = lambda: tmp_path
    profile.overlay_dir = lambda: tmp_path / "overlay"
    profile.store = tmp_path / "store"
    profile.model_hash = lambda: "a" * 64
    profile.at = lambda _hash: profile
    items = [{"id": source["id"], "kind": "figure", "question": source["question"], "expect": {"figure": i},
              "reference_sql": SQL} for i, source in enumerate(misses())]
    hashes = setfiles.item_hashes(items)
    records = [{"set": "learnable_v1", "id": item["id"], "arm": "treatment", "ok": False, "question": item["question"]}
               for item in items]
    if revision == "changed_sql":
        items[0]["reference_sql"] = SQL + " WHERE value > 0"
    elif revision == "changed_question":
        items[0]["question"] += " including tax"
    elif revision == "no_hash":
        del hashes[items[0]["id"]]
    (estate / "learnable_v1.json").write_text(json.dumps(items))
    (before / "manifest.json").write_text(json.dumps({"sets": {"learnable_v1": {"item_sha256": hashes}}}))
    (before / "records.jsonl").write_text("".join(json.dumps(record) + "\n" for record in records))
    monkeypatch.setattr(gather, "find_before_run_dirs", lambda *a: [before])
    monkeypatch.setattr(gather.packs, "read", lambda *a, **kw: SimpleNamespace(data={}, lock={}, hash="pack", drafts=[]))
    monkeypatch.setattr(gather.packstore, "for_profile", lambda prof: SimpleNamespace(list=lambda prefix: []))
    gathered = gather.gather(profile)
    evidence = gathered["evidence"]
    diagnoses = [{**rules.diagnose_miss(miss, evidence), "diagnosis": "missing_template", "ledger": SIGNATURE}
                 for miss in gathered["ab_misses"]]
    assert setfiles.reference_sql(diagnoses[0]) == items[0]["reference_sql"]
    kept, refused = shapetests.materialise(profile, [ALIAS, bundle(diagnoses)], evidence=evidence, diagnoses=diagnoses)
    assert kept[0] is ALIAS
    expected = records if revision == "exact" else records[1:]
    assert evidence["verified_draft_sources"] == [f"{record['set']}:{record['id']}" for record in expected]
    if revision == "exact":
        assert not refused and len(kept) == 2 and len(drafter) == 1
    else:
        assert kept == [ALIAS] and not drafter
        assert any("does not prove the same revision" in refusal["reason"] for refusal in refused)


@pytest.mark.parametrize("variation, reason", [
    ("missing_sql", "no reference SQL"), ("write_sql", "no valid read-only reference SQL"),
    ("unbound", "a needed slot is absent"), ("invalid_plan", "no valid drafted worked example"),
    ("duplicate", "has 3 candidate tests"), ("changed_question", "does not match a learnable miss"),
])
def test_an_incomplete_shape_does_not_block_an_alias(profile, drafter, monkeypatch, variation, reason):
    sources = misses()
    if variation == "missing_sql":
        del sources[0]["expect"]["reference_sql"]
    elif variation == "write_sql":
        sources[0]["expect"]["reference_sql"] = "DELETE FROM events"
    elif variation == "duplicate":
        sources[1]["question"] = sources[0]["question"].upper() + "  "
    proposed = bundle(sources)
    if variation == "changed_question":
        proposed["set"]["document"]["items"][0]["question"] += " in another source"
    if variation in ("unbound", "invalid_plan"):
        def drafting(prof, edit, questions):
            values = {question: {"plan": model().model_dump(mode="json", by_alias=True)} for question in questions}
            values[questions[0]] = {"none": "a needed slot is absent"} if variation == "unbound" else {"plan": {}}
            return values

        monkeypatch.setattr(shapetests, "_draft", drafting)
    kept, refused = shapetests.materialise(profile, [ALIAS, proposed], evidence=draft_evidence(sources), diagnoses=sources)
    assert kept == [ALIAS]
    assert any(reason in entry["reason"] for entry in refused)
    assert any("needs at least 4" in entry["reason"] for entry in refused)


def test_a_shape_with_enough_remaining_drafts_has_consistent_links(profile, monkeypatch):
    sources = misses(5)
    proposed = bundle(sources)
    excluded = sources[2]["question"]
    monkeypatch.setattr(shapetests, "_draft", lambda prof, edit, questions: {
        question: {"plan": model().model_dump(mode="json", by_alias=True)} if question != excluded else {"none": "unbound"}
        for question in questions})
    [kept], [refused] = shapetests.materialise(profile, [proposed], evidence=draft_evidence(sources), diagnoses=sources)
    _, document = edits.candidate_set([kept])
    questions = [source["question"] for source in sources if source["question"] != excluded]
    assert refused["reason"] == "refused: unbound"
    assert [item["question"] for item in document["items"]] == questions
    assert [example["question"] for example in kept["examples"]] == questions
    assert [item["id"] for item in document["items"]] == kept["shape_test"]["tests"]["items"]
    assert all(excluded not in item["also_asked_as"] for item in document["items"])


def test_an_existing_manifest_stem_is_refused_before_the_graph_opens(profile, drafter):
    folder = profile.clients / profile.client
    folder.mkdir()
    (folder / "pack.yaml").write_text(
        "manifest:\n  inputs:\n    estate:\n      generator: sample\n"
        "    catalogue: null\n    sets: [shapes_candidate_period_v1]\n")
    sources = misses()
    kept, [refused] = shapetests.materialise(profile, [bundle(sources)], evidence={}, diagnoses=sources)
    assert kept == [] and not drafter
    assert "already declares the set shapes_candidate_period_v1" in refused["reason"]


def test_a_locked_release_refuses_the_shape_and_keeps_the_alias(profile, monkeypatch):
    def locked(prof, *, plan_only):
        assert plan_only
        raise GraphLocked("locked")

    monkeypatch.setattr(Engine, "serving", locked)
    sources = misses()
    kept, refused = shapetests.materialise(profile, [bundle(sources), ALIAS], evidence=draft_evidence(sources), diagnoses=sources)
    assert kept == [ALIAS]
    assert any("Stop the local API" in entry["reason"] for entry in refused)


@pytest.mark.parametrize("plan_only", [False, True])
def test_the_draft_engine_skips_warehouse_setup_and_ordinary_reads_keep_it(profile, monkeypatch, plan_only):
    released = SimpleNamespace(pin=lambda: released, client=profile.client, asker=lambda: "build-role")
    profile.serve = lambda: released
    calls = []
    wh = SimpleNamespace(configure_runtimes=lambda routes: calls.append("configure"),
                         close=lambda: calls.append("close warehouse"))
    graph = SimpleNamespace(domain=lambda: defaultdict(dict), rights=lambda: None, catalogue=lambda: None,
                            release=lambda: None, terms=list, vocabulary=lambda: {"release": "synthetic"},
                            member_terms=lambda: SimpleNamespace(names=()), mailboxes=frozenset,
                            warehouse_versions=dict, warehouse_inputs=dict, runtime_subgraph=dict,
                            warm_release_periods=lambda *args: calls.append("warm periods"),
                            close=lambda: calls.append("close graph"))

    def open_warehouse(*args, **kwargs):
        calls.append("open")
        return wh

    def prepare_shadow_inputs(engine):
        calls.append("warm shadow")
        return True

    def open_graph(prof, **kwargs):
        assert prof is released
        assert kwargs == ({"plan_only": True} if plan_only else {})
        return graph

    monkeypatch.setattr(core, "Graph", open_graph)
    monkeypatch.setattr(core, "Semantics", lambda graph, domain: SimpleNamespace())
    monkeypatch.setattr(core, "open_warehouses", open_warehouse)
    monkeypatch.setattr(Engine, "_warm_shadow_inputs", prepare_shadow_inputs)
    engine = Engine.serving(profile, plan_only=True) if plan_only else Engine.serving(profile)
    assert engine.semantics.graph_vocabulary == {"release": "synthetic"}
    engine.close()
    if plan_only:
        assert engine.w is None
        assert calls == ["close graph"]
    else:
        assert engine.w is wh
        assert calls == ["open", "configure", "warm periods", "warm shadow", "close graph", "close warehouse"]


def test_candidate_copy_preserves_nested_fixture_and_include_paths(profile, tmp_path):
    source = profile.clients / profile.client
    source.mkdir()
    (source / "pack.yaml").write_text("manifest:\n  version: 1.0.0\n")
    for path in ("proposals/steward.yaml", "versions/old.yaml", "samples/versions/current.json", "bundles/proposals/readme.yaml"):
        (source / path).parent.mkdir(parents=True, exist_ok=True)
        (source / path).write_text(path)
    destination = tmp_path / "candidates"
    result = edits.write_candidate_pack(profile.clients, profile.client, destination, [])
    assert result == ("1.1.0", [], [])
    copied = destination / profile.client
    assert not (copied / "proposals").exists() and not (copied / "versions").exists()
    for path in ("samples/versions/current.json", "bundles/proposals/readme.yaml"):
        assert (copied / path).read_text() == path


def test_the_checked_rules_draft_uses_the_proposed_in_memory_recipe(declared, profile, monkeypatch):
    released = templates()
    declared.g = SimpleNamespace(templates=lambda: released, may=lambda who, process: (who, process) == ("build-role", "querying"))
    declared.semantics.mapping_declarations = ()
    declared.term_names = ["Metric", "Certified Metric"]
    declared.stamped = lambda cfg: cfg
    closed = []
    declared.close = lambda: closed.append(True)

    class UnusedWarehouse:
        def __getattr__(self, name):
            raise AssertionError(f"a draft asked the warehouse for {name}")

    declared.w = UnusedWarehouse()
    monkeypatch.setattr(Engine, "serving", lambda prof, *, plan_only: declared if plan_only else pytest.fail("expected draft mode"))
    monkeypatch.setattr(planrules, "vocabulary", lambda *args: fresh(declared))
    monkeypatch.setattr(Hidden, "of", lambda *args: Hidden([], set(), []))
    comparison = "Metric for March 2025 vs April 2025"
    plain = "Metric for April 2025"
    result = shapetests._draft(profile, {"shape": SHAPE, "recipe": RECIPE}, [comparison, plain])
    assert released.shapes == {} and closed == [True]
    plan = result[comparison]["plan"]
    assert not plan_problems(plan) and plan["comparisons"][0]["kind"] == "explicit_period"
    assert result[plain] == {"none": "the proposed template did not match"}
    assert "none" in draft_shape_examples(declared, "other-role", SHAPE, RECIPE, [comparison])[comparison]
    declared.g.templates = lambda: pytest.fail("an ordinary reading requested draft templates")
    assert Reading(declared, plain, "build-role").plan is not None
