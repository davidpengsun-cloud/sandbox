"""Option dependencies a term family declares (#709 requirement 14): the compiler's check (S41), the compiled form, the
pure rules that read them (kge/semantics/readingrules.py) and the response models, on a test pack whose names are none
of the demo client's (tests/term_family_pack.py with_dependencies).

    .venv/bin/python -m pytest tests/unit/test_option_dependencies.py -q

The served side (map_term and get_context on the same pack) is tests/integration/test_term_families_served.py.
"""
from __future__ import annotations

import json

import pytest

from kge.compiler.vocabulary import dependency_chain, option_kind
from kge.semantics.readingrules import GROUPING, dependency_verdict, option_dependencies
from kge.services.ask.models import ContextResponse, FamilyRef, OnlyUnder, OpenItem, OpenItemOption, TermMap
from tests.term_family_pack import DEPENDENCIES, POLICY_ZONE, with_dependencies
from tests.unit.test_term_families import FAMILY, both, compiled, families, vocabulary_rows

VALUE, PREMIUM = f"{FAMILY}[2].dependencies", f"{FAMILY}[0].dependencies"


def test_the_dependencies_compile_into_their_familys_vocabulary_row(capsys, tmp_path):
    code, artifact, found = compiled(capsys, tmp_path, with_dependencies)
    assert code == 0 and not found, found
    rows = {row["id"]: json.loads(row["params"]) for row in vocabulary_rows(artifact) if row["kind"] == "term_family"}
    assert rows["term-family:insured-value"]["dependencies"] == [
        {"option": {"kind": "grouping", "column": POLICY_ZONE},
         "only_under": [{"kind": "term", "id": "opening-tiv"}, {"kind": "term", "id": "ceded-tiv"}]}]
    assert rows["term-family:premium"]["dependencies"] == [
        {"option": {"kind": "term", "id": "ceded-tiv"}, "only_under": [{"kind": "term", "id": "reinstatement-premium"}]}]
    assert "dependencies" not in rows["term-family:paid-loss"]


def test_a_family_that_declares_no_dependency_compiles_to_the_row_it_had(capsys, tmp_path):
    def zones_alone(pack):
        with_dependencies(pack)
        for family in families(pack):
            family.pop("dependencies", None)
    _, plain, _ = compiled(capsys, tmp_path / "plain", zones_alone)
    _, declared, _ = compiled(capsys, tmp_path / "declared", with_dependencies)
    before = {row["id"]: row for row in vocabulary_rows(plain) if row["kind"] == "term_family"}
    after = {row["id"]: row for row in vocabulary_rows(declared) if row["kind"] == "term_family"}
    assert all("dependencies" not in json.loads(row["params"]) for row in before.values())
    assert before["term-family:paid-loss"] == after["term-family:paid-loss"]
    assert plain != declared


def dependency(index: int, at: int = 0, **fields):
    def apply(pack):
        with_dependencies(pack)
        families(pack)[index]["dependencies"][at].update(fields)
    return apply


def added(index: int, option: dict, only_under: list[dict]):
    def apply(pack):
        with_dependencies(pack)
        families(pack)[index].setdefault("dependencies", []).append({"option": option, "only_under": only_under})
    return apply


def cycle(pack):
    """premium's member depends on insured-value, whose member depends on premium already."""
    with_dependencies(pack)
    families(pack)[2]["dependencies"].append({"option": {"term": "booked-premium"}, "only_under": [{"term": "opening-tiv"}]})


def long_cycle(pack):
    """paid-loss on premium, premium on insured-value, insured-value on paid-loss: no pair depends both ways."""
    with_dependencies(pack)
    by_id = {family["id"]: family for family in families(pack)}
    by_id["premium"]["dependencies"] = [{"option": {"context": "paid_loss_cash"}, "only_under": [{"term": "booked-premium"}]}]
    by_id["insured-value"]["dependencies"] = [{"option": {"term": "certified-premium"}, "only_under": [{"term": "opening-tiv"}]}]
    by_id["paid-loss"]["dependencies"] = [{"option": {"term": "ceded-tiv"}, "only_under": [{"context": "paid_loss_booked"}]}]


def earlier(pack):
    with_dependencies(pack)
    pack["manifest"]["meta_model_version"] = "1.6.0"
    pack["schema"]["meta_model"] = "1.6"


REFUSED = [
    ("an option that names two things", dependency(2, option={"term": "booked-premium", "group_by": POLICY_ZONE}),
     "S41", f"{VALUE}[0].option", "an option names a term, a context or a group_by column: one of them"),
    ("an option that names nothing", dependency(2, option={}),
     "S41", f"{VALUE}[0].option", "an option names a term, a context or a group_by column: one of them"),
    ("a group_by column no grouping phrase groups by", dependency(2, option={"group_by": "underwriting.policy.effective_on"}),
     "S41", f"{VALUE}[0].option.group_by", "underwriting.policy.effective_on is not a column a grouping phrase groups by"),
    ("an option that is no declared term", dependency(0, option={"term": "retro-tiv"}),
     "S41", f"{PREMIUM}[0].option.term", "retro-tiv is not a term the pack declares"),
    ("an option that is no declared context", dependency(0, option={"context": "paid_loss_net"}),
     "S41", f"{PREMIUM}[0].option.context", "paid_loss_net is not a context the pack declares"),
    ("an option that is a member of the family itself", dependency(0, option={"term": "certified-premium"}),
     "S41", f"{PREMIUM}[0].option.term", "certified-premium is a member of this family"),
    ("an option that is a member of no family", dependency(0, option={"term": "recovered-loss"}),
     "S41", f"{PREMIUM}[0].option.term", "recovered-loss is a member of no family"),
    ("an option declared twice in one family", added(2, {"group_by": POLICY_ZONE}, [{"term": "audited-tiv"}]),
     "S41", f"{VALUE}[1].option.group_by", f"{POLICY_ZONE} depends already (pack.yaml:terminology.term_families[2].dependencies[0]"
     ".option.group_by): an option depends once, on one family"),
    ("an option that depends on two families", added(1, {"term": "ceded-tiv"}, [{"context": "paid_loss_cash"}]),
     "S41", f"{FAMILY}[1].dependencies[0].option.term", "ceded-tiv depends already (pack.yaml:terminology.term_families[0]"
     ".dependencies[0].option.term): an option depends once, on one family"),
    ("no member to hold under", dependency(2, only_under=[]),
     "S41", f"{VALUE}[0].only_under", "a dependency names at least one member it holds under"),
    ("only_under that names two things", dependency(2, only_under=[{"term": "opening-tiv", "context": "tiv"}]),
     "S41", f"{VALUE}[0].only_under[0]", "only_under names a term or a context: one of them"),
    ("only_under that is another family's member", dependency(2, only_under=[{"term": "booked-premium"}]),
     "S41", f"{VALUE}[0].only_under[0].term", "booked-premium is not one of the family's members"),
    ("only_under that is no member at all", dependency(2, only_under=[{"term": "retro-tiv"}]),
     "S41", f"{VALUE}[0].only_under[0].term", "retro-tiv is not one of the family's members"),
    ("a member listed twice", dependency(2, only_under=[{"term": "opening-tiv"}, {"term": "opening-tiv"}]),
     "S41", f"{VALUE}[0].only_under[1].term", "opening-tiv is listed already"),
    ("every member listed", dependency(2, only_under=[{"term": "opening-tiv"}, {"term": "audited-tiv"}, {"term": "ceded-tiv"}]),
     "S41", f"{VALUE}[0].only_under", "names every member of the family: an option that holds under all of them depends on none"),
    ("two families that depend on each other", cycle,
     "S41", f"{VALUE}[1].option.term", "the dependencies lead back to their start (premium -> insured-value -> premium, each "
     "depending on the next)"),
    ("three families in a ring", long_cycle,
     "S41", f"{VALUE}[0].option.term", "the dependencies lead back to their start (premium -> insured-value -> paid-loss -> "
     "premium, each depending on the next)"),
    ("a stray field", dependency(2, unless=[{"term": "audited-tiv"}]),
     "S01", f"{VALUE}[0].unless", ""),
    ("a pack written for an earlier meta-model", earlier,
     "S39", FAMILY, "needs meta-model 1.7.0 or later"),
]


@pytest.mark.parametrize("name,edit,rule,path,message", REFUSED, ids=[case[0] for case in REFUSED])
def test_a_dependency_the_check_refuses_compiles_nothing(capsys, tmp_path, name, edit, rule, path, message):
    code, artifact, found = compiled(capsys, tmp_path, edit)
    assert code == 2 and not artifact, (code, artifact)
    assert any(r == rule and at == path and message in said for r, at, said in found), found
    assert not (tmp_path / "out").exists()


def test_a_ring_of_dependencies_is_one_finding(capsys, tmp_path):
    for edit in (cycle, long_cycle):
        _, _, found = compiled(capsys, tmp_path / edit.__name__, edit)
        assert len([said for rule, _, said in found if rule == "S41" and "lead back" in said]) == 1, found


def test_a_chain_of_dependencies_that_ends_compiles(capsys, tmp_path):
    chained = both(with_dependencies, lambda pack: families(pack)[2]["dependencies"].append(
        {"option": {"context": "paid_loss_cash"}, "only_under": [{"term": "ceded-tiv"}]}))
    code, _, found = compiled(capsys, tmp_path, chained)
    assert code == 0 and not found, found


def test_an_option_names_exactly_one_kind_and_a_chain_is_found_only_where_it_closes():
    assert option_kind({"group_by": "a.b.c"}) == "group_by" and option_kind({"term": "t"}) == "term"
    assert option_kind({}) is None and option_kind({"term": "t", "context": "c"}) is None
    assert dependency_chain("a", {"a": ["b"], "b": ["c"], "c": ["a"]}) == ["a", "b", "c", "a"]
    assert dependency_chain("a", {"a": ["b"], "b": ["c"]}) is None
    assert dependency_chain("a", {"a": ["b"], "b": ["c"], "c": ["b"]}) is None
    assert dependency_chain("a", {}) is None


COMPILED = [
    {"id": "span", "head_phrases": ["span"], "members": [
        {"kind": "term", "id": "long-span", "term": "Long Span"}, {"kind": "term", "id": "short-span", "term": "Short Span"},
        {"kind": "context", "id": "span_net", "label": "Span, net", "term": "Net Span"}],
     "dependencies": [{"option": {"kind": "grouping", "column": "works.bridge.deck_code"},
                       "only_under": [{"kind": "term", "id": "long-span"}, {"kind": "context", "id": "span_net"}]},
                      {"option": {"kind": "term", "id": "peak-load"}, "only_under": [{"kind": "term", "id": "short-span"}]}]},
    {"id": "load", "head_phrases": ["load"], "members": [
        {"kind": "term", "id": "peak-load", "term": "Peak Load"}, {"kind": "term", "id": "mean-load", "term": "Mean Load"}]},
]
"""Two compiled families of a synthetic pack, with names of no client: a grouping column that holds under two members
of span, and a member of load that holds under one."""


def test_the_declared_dependencies_are_read_from_the_compiled_families_alone():
    found = option_dependencies(COMPILED)
    assert found == {
        (GROUPING, "works.bridge.deck_code"): {"family": "span", "only_under": (("term", "long-span"), ("context", "span_net"))},
        ("term", "peak-load"): {"family": "span", "only_under": (("term", "short-span"),)}}
    assert option_dependencies([family for family in COMPILED if family["id"] == "load"]) == {}
    assert option_dependencies([]) == {}


def test_a_dependency_is_stated_while_its_family_is_open_and_applied_once_the_question_settles_it():
    deck = option_dependencies(COMPILED)[(GROUPING, "works.bridge.deck_code")]
    every = {("term", "long-span"): "long-span", ("term", "short-span"): "short-span", ("context", "span_net"): "span_net"}
    assert dependency_verdict(None, {"span": every}, {}) is None
    assert dependency_verdict(deck, {"span": every}, {}) == {"family": "span", "options": ["long-span", "span_net"]}
    assert dependency_verdict(deck, {"load": {}}, {}) is None
    assert dependency_verdict(deck, {}, {"span": {("term", "long-span")}}) is None
    assert dependency_verdict(deck, {}, {"span": {("term", "short-span")}}) is False
    assert dependency_verdict(deck, {}, {"span": {("term", "long-span"), ("context", "span_net")}}) is None
    assert dependency_verdict(deck, {}, {"span": {("term", "long-span"), ("term", "short-span")}}) is False
    assert dependency_verdict(deck, {}, {"load": {("term", "peak-load")}}) is None


def test_a_hidden_member_is_never_named_and_an_option_that_holds_under_none_the_person_may_pick_is_left_out():
    deck = option_dependencies(COMPILED)[(GROUPING, "works.bridge.deck_code")]
    without_net = {("term", "long-span"): "long-span", ("term", "short-span"): "short-span"}
    assert dependency_verdict(deck, {"span": without_net}, {}) == {"family": "span", "options": ["long-span"]}
    assert dependency_verdict(deck, {"span": {("term", "short-span"): "short-span"}}, {}) is False
    assert dependency_verdict(deck, {"span": without_net}, {"span": {("term", "long-span")}})["options"] == ["long-span"]


def test_an_option_and_a_term_map_carry_a_dependency_only_when_given():
    option = {"label": "Deck", "phrases": ["by deck"]}
    assert "only_under" not in OpenItemOption.model_validate(option).model_dump(exclude_unset=True)
    limited = {**option, "only_under": {"family": "span", "options": ["long-span"]}}
    item = {"item": "grouping", "resolution": "clarify", "text": "deck", "start": 0, "end": 4, "options": [limited]}
    package = {"arm": "treatment", "block": "", "sources": [], "units": [], "certified": {}, "in_window": [], "defines": {},
               "meta": {}, "withheld": [], "needed": [], "bindings": [], "open_items": [item]}
    assert ContextResponse.model_validate(package).model_dump()["open_items"][0] == item
    assert set(OnlyUnder.model_json_schema()["properties"]) == {"family", "options"}
    assert set(FamilyRef.model_json_schema()["properties"]) == {"id", "head_phrases", "default"}
    with pytest.raises(ValueError):
        OpenItem.model_validate({**item, "options": [{**option, "only_under": {"family": "span", "options": ["a"], "hidden": 1}}]})
    base = {"term": "x", "principal": "p", "compact": True, "definition": "", "steward": "", "data_sets": [], "defined_by": [],
            "contexts": [], "standards": []}
    member = {"label": "Long Span", "id": "long-span", "definition": "L.", "kind": "term"}
    family = {"id": "span", "head_phrases": ["span"], "members": [member]}
    assert "dependencies" not in TermMap.model_validate({**base, "family": family}).model_dump(exclude_unset=True)["family"]
    stated = {**family, "dependencies": [{"option": {**option, "kind": "grouping"}, "only_under": ["long-span"]}]}
    assert TermMap.model_validate({**base, "family": stated}).model_dump(exclude_unset=True)["family"] == stated


def test_the_test_packs_dependencies_name_no_term_of_the_demo_clients():
    said = json.dumps(DEPENDENCIES)
    assert "nna" not in said and "certified" not in said
