"""Draft approvals are read from the selected pack and set root before crediting a shape."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from kge.compiler import approvals as example_approvals
from kge.compiler.pack import Pack
from kge.eval import approvals, sets

SQL_APPROVAL = {"reference_sql_approved_by": "Reviewer", "reference_sql_approved_on": "2026-11-29"}
EXAMPLE_APPROVAL = {"approved_by": "Reviewer", "approved_on": "2026-11-29"}
EXAMPLE = {"id": "shape-example", "shape": "one"}
ITEM = {"id": "q1", "kind": "within", "question": "How many widgets?", "reference_sql": "SELECT 1"}


def data(*stages):
    return {"shapes": [{"id": shape, "stage": stage} for shape, stage in stages],
            "shape_tests": [{"shape": shape, "tests": {"set": "checks", "items": ["q1"]}} for shape, _ in stages],
            "tests": {"sets": [{"name": "checks", "version": "v1", "items": ["q1"]}]}}


def write_set(root, item=ITEM, *, stem="checks_v1", version="v1"):
    root.mkdir(parents=True, exist_ok=True)
    (root / f"{stem}.json").write_text(json.dumps({"version": version, "items": [item]}))


def test_candidate_approval_holds_use_only_its_declared_set_root(tmp_path):
    pack = data(("one", "specify"))
    pack["examples"] = [{**EXAMPLE, **EXAMPLE_APPROVAL}]
    live, candidate = tmp_path / "live", tmp_path / "candidate"
    write_set(live, {**ITEM, **SQL_APPROVAL})
    write_set(candidate)
    hold = approvals.PendingApproval("F12", "checks_v1.json:items[0]", "q1", ("one",), True)
    assert approvals.pending(pack, candidate, ["checks_v1"]) == [hold]
    assert approvals.pending(pack, live, ["checks_v1"]) == []
    write_set(live)
    write_set(candidate, {**ITEM, **SQL_APPROVAL})
    assert approvals.pending(pack, candidate, ["checks_v1"]) == []
    assert approvals.pending(pack, live, ["checks_v1"]) == [hold]


@pytest.mark.parametrize("target", ["sibling", "heldout"])
def test_candidate_set_symlink_cannot_supply_approval(tmp_path, monkeypatch, target):
    pack = data(("one", "specify"))
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    target_root = tmp_path / "candidate-neighbor" if target == "sibling" else candidate
    target_stem = "checks_v1" if target == "sibling" else "heldout_synthetic_v1"
    write_set(target_root, {**ITEM, **SQL_APPROVAL}, stem=target_stem)
    selected = candidate / "checks_v1.json"
    selected.symlink_to(target_root / f"{target_stem}.json")

    original_read = sets.read
    reads = []

    def audited_read(path):
        reads.append(path.resolve())
        return original_read(path)

    monkeypatch.setattr(sets, "read", audited_read)
    [hold] = approvals.pending(pack, candidate, ["checks_v1"], isolated=True)
    assert hold == approvals.PendingApproval("F12", "checks_v1.json:set", "q1", ("one",), False)
    assert reads == []

    selected.unlink()
    write_set(candidate, {**ITEM, **SQL_APPROVAL})
    assert approvals.pending(pack, candidate, ["checks_v1"], isolated=True) == []
    assert reads == [selected.resolve()]


def test_shared_citations_and_located_example_counts(tmp_path):
    document = data(("one", "specify"), ("two", "specify"))
    document["examples"] = [EXAMPLE]
    document["shape_tests"].append(document["shape_tests"][0])
    write_set(tmp_path, {"id": "q1", "kind": "within", "question": "How many widgets?",
                         "expect": {"reference_sql": "SELECT 1"}})
    held = approvals.pending(document, tmp_path)
    assert held == [approvals.PendingApproval("F12", "checks_v1.json:items[0]", "q1", ("one", "two"), True),
                    approvals.PendingApproval("S35", "examples[0]", "shape-example", ("one",), True)]
    assert approvals.counts(held) == {"one": {"items": 1, "examples": 1}, "two": {"items": 1, "examples": 0}}
    pack = Pack("sample", tmp_path, data=document, origin={"examples": "more/examples.yaml"})
    assert example_approvals.example_lines(pack) == [
        "S35 more/examples.yaml:examples[0]: draft: shape-example needs approved_by and approved_on while one is at specify"]


@pytest.mark.parametrize("stage,item,version", [
    ("shadow", ITEM, "v1"),
    ("unknown", ITEM, "v1"),
    ("specify", {**ITEM, "reference_sql_approved_by": "Reviewer"}, "v1"),
    ("specify", {**ITEM, **SQL_APPROVAL, "reference_sql_approved_on": "bad"}, "v1"),
    ("specify", {**ITEM, **SQL_APPROVAL}, "v2"),
    ("specify", {**ITEM, **SQL_APPROVAL, "variant_of": "elsewhere"}, "v1"),
])
def test_invalid_sql_evidence_is_not_a_draft(tmp_path, stage, item, version):
    pack = data(("one", "specify"), ("two", stage))
    write_set(tmp_path, item, version=version)
    [hold] = approvals.pending(pack, tmp_path)
    assert hold.rule == "F12" and hold.shapes == ("one", "two") and not hold.draft
    assert approvals.counts([hold]) == {}


@pytest.mark.parametrize("stage,example", [
    ("shadow", EXAMPLE),
    ("someday", EXAMPLE),
    ("specify", {**EXAMPLE, "approved_by": "Reviewer"}),
    ("specify", {**EXAMPLE, **EXAMPLE_APPROVAL, "approved_by": " "}),
    ("specify", {**EXAMPLE, **EXAMPLE_APPROVAL, "approved_on": "2026-02-30"}),
])
def test_invalid_example_approval_stays_out_of_warnings(tmp_path, stage, example):
    document = {"shapes": [{"id": "one", "stage": stage}], "examples": [example]}
    assert approvals.pending(document, tmp_path) == [
        approvals.PendingApproval("S35", "examples[0]", "shape-example", ("one",), False)]
    assert example_approvals.example_lines(Pack("sample", tmp_path, data=document)) == []


def test_preload_stage_and_single_declared_match(tmp_path):
    document = data(("one", "specify"))
    document.pop("shapes")
    preload = SimpleNamespace(shapes={"one": {"stage": "specify"}})
    write_set(tmp_path, stem="checks_v2")
    [hold] = approvals.pending(document, tmp_path, ["checks_v2"], preload)
    assert hold.draft and hold.where == "checks_v2.json:items[0]"
    assert approvals.stem("checks", "v1", iter(["checks_v2"])) == "checks_v2"
    assert approvals.stem("checks", "v1", ["checks_v2", "checks_v3"]) == "checks_v1"


@pytest.mark.parametrize("name", ["heldout", "heldout_synthetic", "../../untrusted"])
def test_ineligible_reference_is_refused_without_opening_a_set(tmp_path, monkeypatch, name):
    document = data(("one", "specify"))
    document["shape_tests"][0]["tests"]["set"] = name
    document["tests"]["sets"][0]["name"] = name
    monkeypatch.setattr(sets, "read", lambda *_: pytest.fail("ineligible set read"))
    monkeypatch.setattr(sets, "locations", lambda *_: pytest.fail("ineligible set location read"))
    [hold] = approvals.pending(document, tmp_path)
    assert hold.rule == "F12" and not hold.draft


def test_undeclared_source_cannot_supply_approval(tmp_path, monkeypatch):
    document = data(("one", "specify"))
    write_set(tmp_path, {**ITEM, **SQL_APPROVAL})
    monkeypatch.setattr(sets, "read", lambda *_: pytest.fail("undeclared set read"))
    [hold] = approvals.pending(document, tmp_path, ["other_v1"])
    assert hold.id == "q1" and not hold.draft


def test_pack_without_shape_declarations_reads_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(sets, "read", lambda *_: pytest.fail("unexpected set read"))
    monkeypatch.setattr(example_approvals, "stages", lambda *_: pytest.fail("unexpected stage read"))
    assert approvals.pending({"tests": {"sets": [{"name": "checks", "version": "v1"}]}}, tmp_path) == []
