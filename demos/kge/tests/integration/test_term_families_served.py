"""Term families read from the compiled pack alone (#709), on a served test pack whose names are none of the demo
client's (tests/term_family_pack.py, a scratch copy of the Thornbury sample): map_term shows a head phrase's family,
get_context's term item carries the family's readable members and its declared default, and ask names the meaning and
scope it bound, with its answer text and figures as they are without the declaration.

A family whose head has no figure of its own (insured-value: "TIV" names a term with no measure, context or mapped
column) is read from the declaration alone: a bare mention binds the declared default, by the acronym, the spelled-out
name and in a grouped question alike; a qualifier apart from the noun binds its member; a bare repeat reads as the
member named; "X versus Y <noun>" reads both; and search and map_term report the head with its members.

Option dependencies (requirement 14) are on the same pack with its dependencies declared (with_dependencies): get_context
states only_under on an option the pack declares valid only under some members of a family while that family is open,
applies it where the question itself settles the family, and map_term states it on the family, the same over HTTP and
MCP; with none declared nothing is stated, and ask answers as it does without them.

    .venv/bin/python -m pytest tests/integration/test_term_families_served.py -q

The pack is built from its fixture files into a temporary folder, compiled, loaded and released, as
tests/integration/test_specials.py builds its fixture client. Stop the API first. The file is in the extended tier
(tests/lanes.py EXTENDED), as tests/integration/test_open_items.py is: it runs with make extended, not in the gate tier.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from kge.pipeline.settings import ROOT
from kge.services.ask import service
from kge.services.ask.engine import boundmeaning, openitems
from kge.services.ask.engine.combined import Combined
from kge.services.ask.engine.core import Engine
from kge.services.ask.models import AskResponse, ContextResponse, HistoryEntry, TermMap
from tests.term_family_pack import SAMPLE, undeclared, with_dependencies, write

WHO = "actuary"
PACKAGE = {"arm": "treatment", "block": "", "sources": [], "units": [], "certified": {}, "in_window": [], "defines": {},
           "meta": {}, "withheld": [], "needed": []}
PREMIUM = ["Gross Written Premium", "Booked Premium", "Certified Premium", "Reinstatement Premium"]
TIV = ["Opening TIV", "Audited TIV", "Ceded TIV"]
HEAD = "Insured Value"
BARE = "What was premium for June 2025?"
STEPS = (("kge.estate.from_files",), ("kge.estate.certify",), ("kge.compiler.lock", "--check"))
VOLATILE = ("answer_id", "receipt", "run_trace", "trace", "versions", "history", "bound_meanings", "graph_path", "path")


def run(env: dict, module: str, *args: str) -> str:
    done = subprocess.run([sys.executable, "-m", module, *args], capture_output=True, text=True, cwd=ROOT, env={**os.environ, **env})
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    return done.stdout


def built(root: Path, edit=None):
    """The test pack, edit(pack) applied, built from its fixture, compiled, loaded and released under root: its profile."""
    from kge.pipeline.profile import read
    write(root, edit)
    registry = root / "profiles.yaml"
    registry.write_text(yaml.safe_dump({"default": SAMPLE, "profiles": {SAMPLE: {
        "client": SAMPLE, "clients": "clients", "artifacts": "build/artifacts", "store": "build/stores", "landing": "build/landing",
        "warehouses": f"build/{SAMPLE}/warehouses", "identities": str(ROOT / "deploy" / SAMPLE / "identities.yaml")}}}, sort_keys=False))
    env = {"PROFILES": str(registry), "PROFILE": SAMPLE, "MODEL_PROVIDER": "none"}
    for step in STEPS:
        run(env, *step)
    artifact = run(env, "kge.compiler.compile").strip()
    model_hash = Path(artifact).name
    for step in (("kge.graph.load", "--artifact", artifact), ("kge.pipeline.run", "--hash", model_hash),
                 ("kge.graph.release", "--hash", model_hash, "--mark-loaded"), ("kge.graph.release", "--hash", model_hash, "--ungated")):
        run(env, *step)
    return read(registry)[1][SAMPLE]


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    """The test pack served from a folder of its own: (its engine, its Combined, its profile)."""
    profile = built(tmp_path_factory.mktemp("term_families"))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MODEL_PROVIDER", "none")
        engine = Engine.serving(profile)
        yield engine, Combined(engine, llm=None), profile
        engine.close()


@pytest.fixture(scope="module")
def plain(tmp_path_factory):
    """The same pack with no family declared, served from another folder: what every answer is without the declaration."""
    profile = built(tmp_path_factory.mktemp("no_families"), undeclared)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MODEL_PROVIDER", "none")
        engine = Engine.serving(profile)
        yield engine, Combined(engine, llm=None), profile
        engine.close()


@pytest.fixture()
def reads(served, monkeypatch):
    """Sets the units the person may read, for the test's length."""
    def only(*units):
        monkeypatch.setattr(served[0].g, "readable_units", lambda principal: set(units))
    return only


def report(served, question: str, **more) -> dict:
    found = openitems.report(served[0], question, WHO, combined=served[1], **more)
    ContextResponse.model_validate({**PACKAGE, **found})
    return found


def term_items(found: dict) -> list[dict]:
    return [item for item in found["open_items"] if item["item"] == "term"]


def term_binding(found: dict) -> dict:
    (binding,) = [b for b in found["bindings"] if b["kind"] == "term"]
    return binding


def asked(served, question: str, history=()) -> dict:
    engine, combined, profile = served
    turns = [HistoryEntry.model_validate(turn) for turn in history]
    view = service.ask(combined, profile, question, WHO, "analysis", "graph", combined.default_config(), history=turns)
    AskResponse.model_validate(view)
    return view


def mapped(served, name: str) -> dict:
    out = service.term_map(served[0], name, WHO, compact=True)
    TermMap.model_validate(out)
    return out


def searched(served, query: str, products=None) -> list[dict]:
    from kge.services.search import service as discovery
    from kge.services.search.models import Search
    return discovery.search(served[0], WHO, Search(query=query, kinds=["term"]), products=products).model_dump()["hits"]


def bound(view: dict) -> list[tuple[str, str]]:
    return [(b["family"], b["meaning"]) for b in view.get("bound_meanings") or ()]


def measured(view: dict) -> list[str]:
    """The contexts the answer's plan measured, in order."""
    return [m["context"]["id"] for m in view["history"][-1]["plan"]["measures"]]


def test_map_term_shows_a_head_phrases_family_and_its_declared_default(served):
    for name in ("premium", "Premiums"):
        family = mapped(served, name)["family"]
        assert (family["id"], family["head_phrases"], family["default"]) == ("premium", ["premium", "premiums"], "booked-premium")
        assert [m["label"] for m in family["members"]] == PREMIUM
        assert [m["id"] for m in family["members"]] == ["gross-written-premium", "booked-premium", "certified-premium",
                                                        "reinstatement-premium"]
        assert all(m["kind"] == "term" and m["definition"] and "default_alias" not in m for m in family["members"])
    assert "certified" not in family["default"]


def test_map_term_reports_no_default_where_the_pack_declares_none(served):
    family = mapped(served, "paid loss")["family"]
    assert "default" not in family and family["id"] == "paid-loss"
    assert [(m["label"], m["kind"], m["id"]) for m in family["members"]] == [
        ("Paid loss, booked basis", "context", "paid_loss_booked"), ("Paid loss, cash basis", "context", "paid_loss_cash")]


def test_map_term_for_a_name_in_no_family_carries_no_family(served, monkeypatch):
    for name in ("recovered loss", "Recovered Loss", "booked premium", "Booked Premium", "gwp", "no such thing"):
        assert "family" not in mapped(served, name), name
    declared = {name: mapped(served, name) for name in ("recovered loss", "Recovered Loss", "premium")}
    monkeypatch.setattr(openitems, "families", lambda engine: [])
    for name, with_families in declared.items():
        assert mapped(served, name) == {k: v for k, v in with_families.items() if k != "family"}, name


def test_a_hidden_member_is_never_a_choice_or_the_default_in_the_map(served, reads):
    reads("underwriting")
    family = mapped(served, "premium")["family"]
    assert [m["label"] for m in family["members"]] == PREMIUM[:3] and family["default"] == "booked-premium"
    reads("claims")
    family = mapped(served, "premium")["family"]
    assert [m["label"] for m in family["members"]] == ["Reinstatement Premium"] and "default" not in family
    reads()
    assert "family" not in mapped(served, "premium") and openitems.family_map(served[0], "premium", WHO) is None


def test_a_bare_head_phrase_is_an_open_term_item_with_the_familys_members_and_default(served):
    found = report(served, BARE)
    (item,) = term_items(found)
    assert item["family"] == {"id": "premium", "head_phrases": ["premium", "premiums"], "default": "booked-premium"}
    assert (item["text"], item["resolution"]) == ("premium", "default")
    assert [o["label"] for o in item["options"]] == PREMIUM
    assert [o["label"] for o in item["options"] if o["default_alias"]] == ["Gross Written Premium"]
    assert all(o["kind"] == "term" and o["id"] and o["definition"] for o in item["options"])
    assert (term_binding(found)["term"], term_binding(found)["by"]) == ("Gross Written Premium", "default_alias")
    assert "suggested" not in item and "preselected" not in item


def test_a_declared_qualifier_settles_the_meaning_and_an_undeclared_one_leaves_it_bare(served):
    explicit = report(served, "What was booked premium for June 2025?")
    assert not term_items(explicit) and (term_binding(explicit)["term"], term_binding(explicit)["by"]) == ("Booked Premium", "explicit")
    bare = report(served, "What was special premium for June 2025?")
    (item,) = term_items(bare)
    assert item["family"]["id"] == "premium" and item["text"] == "premium" and [o["label"] for o in item["options"]] == PREMIUM
    assert [b["text"] for b in bare["bindings"] if b["kind"] == "unread"] == ["special"]


def test_a_hidden_member_is_never_a_choice_in_the_open_item(served, reads):
    reads("underwriting")
    (item,) = term_items(report(served, BARE))
    assert [o["label"] for o in item["options"]] == PREMIUM[:3] and item["family"]["default"] == "booked-premium"
    family = next(f for f in openitems.families(served[0]) if f["id"] == "premium")
    reads("claims")
    facts = openitems.family_facts(served[0], family, WHO)
    assert [o["label"] for o in facts["options"]] == ["Reinstatement Premium"] and "default" not in facts["family"]


def test_a_refusal_for_an_unreadable_default_names_the_head_not_the_hidden_member(served, reads):
    """m3 of the independent review: a bare head bound to a default the person may not read is refused under the head's
    name, never the hidden default's."""
    for units in ((), ("claims",)):
        reads(*units)
        answer = asked(served, "What was TIV for June 2025?")
        assert answer["behaviour"] == "refuse" and answer["answer_text"].startswith(f"Refused: {HEAD} needs data you may not read")
        assert "Audited" not in answer["answer_text"]
    reads("claims")
    named = asked(served, "What was audited TIV for June 2025?")
    assert named["behaviour"] == "refuse" and named["answer_text"].startswith("Refused: Audited TIV needs data")


def test_a_family_of_contexts_with_no_default_is_one_item_the_person_picks_from(served):
    for wording in ("What was paid loss for June 2025?", "What were paid losses for June 2025?"):
        found = report(served, wording)
        (item,) = term_items(found)
        assert item["family"] == {"id": "paid-loss", "head_phrases": ["paid loss", "paid losses"]}
        assert item["resolution"] == "clarify" and not any(o["default_alias"] for o in item["options"])
        assert [(o["label"], o["kind"]) for o in item["options"]] == [("Paid loss, booked basis", "context"),
                                                                      ("Paid loss, cash basis", "context")]
        assert not [i for i in found["open_items"] if i["item"] == "meaning"]
        assert (term_binding(found)["term"], term_binding(found)["by"]) == ("Paid Loss", "unsettled")


def test_a_term_of_no_family_reads_as_it_does_with_no_family_declared(served, monkeypatch):
    questions = ("What was recovered loss for June 2025?", "What is recovered loss?")
    declared = {q: report(served, q) for q in questions}
    assert not any(item.get("family") for found in declared.values() for item in found["open_items"])
    monkeypatch.setattr(openitems, "families", lambda engine: [])
    monkeypatch.setattr(boundmeaning, "families", lambda engine: [])
    for q in questions:
        assert report(served, q) == declared[q], q


def test_reporting_a_family_runs_no_warehouse_query(served, monkeypatch):
    monkeypatch.setattr(served[0].w, "run", lambda *a, **k: pytest.fail(f"a warehouse was queried: {a}"))
    assert term_items(report(served, BARE)) and mapped(served, "premium")["family"]


def test_ask_names_the_meaning_it_bound_for_a_bare_family_term(served):
    answer = asked(served, BARE)
    assert answer["behaviour"] == "figure"
    assert answer["bound_meanings"] == [{"family": "premium", "meaning": "Gross Written Premium", "term": "Gross Written Premium",
                                         "context": "Gross written premium", "time_mode": "current",
                                         "scope": [{"kind": "period", "label": "June 2025"}],
                                         "text": "Gross Written Premium; June 2025"}]


def test_ask_names_the_scope_the_question_set_on_the_meaning(served):
    answer = asked(served, "What was premium for line GL in June 2025?")
    (bound,) = answer["bound_meanings"]
    assert bound["meaning"] == "Gross Written Premium"
    (filtered,) = [part for part in bound["scope"] if part["kind"] == "filter"]
    assert filtered["text"] and "GL" in filtered["text"] and filtered["label"]
    assert bound["text"] == f"Gross Written Premium; {filtered['label']}: {filtered['text']}; June 2025"


def test_ask_names_an_explicit_meaning_a_definition_and_each_side_of_a_comparison(served):
    (explicit,) = asked(served, "What was booked premium for June 2025?")["bound_meanings"]
    assert (explicit["family"], explicit["meaning"]) == ("premium", "Booked Premium")
    for question, meaning in (("What is premium?", "Gross Written Premium"), ("What is booked premium?", "Booked Premium")):
        (defined,) = asked(served, question)["bound_meanings"]
        assert (defined["family"], defined["meaning"], defined["scope"], defined["text"]) == ("premium", meaning, [], meaning)
    compared = asked(served, "Compare premium and booked premium for June 2025")["bound_meanings"]
    assert [b["meaning"] for b in compared] == ["Gross Written Premium", "Booked Premium"]


def test_ask_names_the_context_a_pick_bound_and_carries_nothing_on_a_decline(served):
    clarified = asked(served, "What was paid loss for June 2025?")
    assert clarified["behaviour"] == "clarify" and "bound_meanings" not in clarified
    picked = asked(served, "Paid loss, cash basis", history=clarified["history"])
    assert picked["behaviour"] == "figure"
    (bound,) = picked["bound_meanings"]
    assert (bound["family"], bound["meaning"], bound["term"], bound["context"]) == ("paid-loss", "Paid loss, cash basis", "Paid Loss",
                                                                                    "Paid loss, cash basis")
    abstained = asked(served, "What was special premium for June 2025?")
    assert abstained["behaviour"] == "abstain" and "bound_meanings" not in abstained


def test_a_turn_the_request_brought_is_never_read_as_this_answers(served):
    first = asked(served, BARE)
    assert boundmeaning.answered_plan(first, ()) is not None
    assert boundmeaning.answered_plan(first, first["history"]) is None
    assert boundmeaning.answered_plan(first, [HistoryEntry.model_validate(turn) for turn in first["history"]]) is None
    assert boundmeaning.bound_meanings(served[0], {**first, "context": None, "figures": None, "trace": []}, first["history"]) == []


def without_release(value):
    """A value less the ids that name its release: a span's turn, hashed over the release's binding, and a model hash."""
    if isinstance(value, dict):
        return {k: without_release(v) for k, v in value.items() if k not in ("turn", "model_hash")}
    if isinstance(value, list):
        return [without_release(v) for v in value]
    return value


def comparable(view: dict) -> dict:
    """An answer less what names its run or its release: what a person is told, and the query that told it."""
    return without_release({k: v for k, v in view.items() if k not in VOLATILE})


QUESTIONS = (BARE, "What was premium for line GL in June 2025?", "What was booked premium for June 2025?", "What is premium?",
             "Compare premium and booked premium for June 2025", "What was claims premium for June 2025?",
             "What was paid loss for June 2025?", "What was special premium for June 2025?",
             "What was recovered loss for June 2025?", "What is recovered loss?", "Gross written premium for June 2025",
             "What were premiums by line for June 2025?")


@pytest.mark.parametrize("question", QUESTIONS)
def test_asks_answer_is_the_one_it_gives_with_no_family_declared(served, plain, question):
    declared, without = asked(served, question), asked(plain, question)
    assert "bound_meanings" not in without
    assert comparable(declared) == comparable(without)
    assert set(declared) - set(without) <= {"bound_meanings"} and set(without) <= set(declared)
    for field in ("behaviour", "answer_text", "figure", "figures", "sql", "rows", "reason", "clarification"):
        assert without_release(declared.get(field)) == without_release(without.get(field)), field


@pytest.mark.parametrize("question", ["What was TIV_CD for June 2025?", "Sum of TIV_FLG payments by state for June 2025",
                                      "What was recovered loss by TIV_BAND for June 2025?"])
def test_a_head_read_only_inside_a_longer_word_never_binds_the_default(served, plain, question):
    """The letters of a head phrase inside a longer word are no bare mention of its family: ask binds no default for
    them and answers as the same pack does with no family declared, and get_context reports no item for the family."""
    declared, without = asked(served, question), asked(plain, question)
    assert not [named for named in bound(declared) if named[0] == "insured-value"]
    assert "Audited TIV" not in str(declared.get("answer_text")) and "bound_meanings" not in declared
    assert comparable(declared) == comparable(without)
    assert not [item for item in term_items(report(served, question)) if (item.get("family") or {}).get("id") == "insured-value"]


def test_a_head_said_as_a_word_beside_a_longer_word_that_spells_it_still_binds_the_default(served):
    found = report(served, "What was TIV for June 2025 by TIV_CD?")
    assert (term_binding(found)["term"], term_binding(found)["by"]) == ("Audited TIV", "default_alias")
    assert [item["family"]["id"] for item in term_items(found)] == ["insured-value"]


def test_a_pack_with_no_family_declared_reports_none_anywhere(plain):
    assert openitems.families(plain[0]) == [] and "term_families" not in str(plain[0].g.domain().get("vocabulary"))
    for name in ("premium", "paid loss", "recovered loss", "tiv", "insured value"):
        assert "family" not in mapped(plain, name), name
    assert plain[0].FAMILY_NOUNS == {} and plain[0].FAMILY_SIBLINGS == []
    for question in QUESTIONS:
        found = report(plain, question)
        assert not any(item.get("family") for item in found["open_items"]), question


def test_the_family_rows_are_kept_apart_from_the_parsers_vocabulary(served, plain):
    domain = served[0].g.domain()
    assert [family["id"] for family in domain["term_families"]] == ["premium", "paid-loss", "insured-value"]
    assert domain["vocabulary"] == plain[0].g.domain()["vocabulary"]
    assert all(row["kind"] != "term_family" for row in served[0].VOCABULARY)


def test_a_term_of_no_family_reads_the_same_with_and_without_the_declaration(served, plain):
    for question in ("What was recovered loss for June 2025?", "What is recovered loss?", "Gross written premium for June 2025"):
        assert report(served, question) == report(plain, question), question
    for name in ("recovered loss", "Recovered Loss", "gwp", "no such thing"):
        assert mapped(served, name) == mapped(plain, name), name


def test_a_term_member_ask_clarifies_the_contexts_of_keeps_both_questions(tmp_path):
    """A family of terms whose bound member has two contexts: the family item says which term ask binds, and ask's own
    clarification among that term's contexts stays, since no member of the family states it."""
    def terms_only(pack):
        pack["terminology"]["term_families"][1]["members"] = [{"term": "paid-loss"}, {"term": "recovered-loss"}]
    profile = built(tmp_path, terms_only)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MODEL_PROVIDER", "none")
        engine = Engine.serving(profile)
        try:
            found = report((engine, Combined(engine, llm=None), profile), "What was paid loss for June 2025?")
        finally:
            engine.close()
    (item,) = term_items(found)
    assert item["resolution"] == "default" and item["family"]["id"] == "paid-loss"
    assert [(o["label"], o["default_alias"]) for o in item["options"]] == [("Paid Loss", True), ("Recovered Loss", False)]
    (meaning,) = [i for i in found["open_items"] if i["item"] == "meaning"]
    assert [o["label"] for o in meaning["options"]] == ["Paid loss, booked basis", "Paid loss, cash basis"]
    assert (term_binding(found)["term"], term_binding(found)["by"]) == ("Paid Loss", "default_alias")


def test_the_head_with_no_figure_is_its_familys_noun_and_a_head_with_one_is_not(served):
    engine = served[0]
    assert engine.FAMILY_NOUNS == {HEAD: {"family": "insured-value", "members": tuple(TIV), "default": "Audited TIV"}}
    assert not engine.figured(HEAD) and engine.figured("Gross Written Premium")
    assert not engine.semantics.contexts_of(HEAD) and not engine.g.implementations(HEAD)
    assert engine.semantics.contexts["tiv"].term == "Opening TIV"


@pytest.mark.parametrize("question,grouped", [
    ("What was TIV for June 2025?", False), ("What was insured value for June 2025?", False), ("tiv for June 2025", False),
    ("What was TIV by state for June 2025?", True), ("What was insured value by state for June 2025?", True)])
def test_ask_binds_the_declared_default_for_a_bare_head_however_it_is_said(served, question, grouped):
    """Gap 4: the acronym, the spelled-out name and a grouped question bind the same member, the family's declared
    default, never the member whose context id spells the head phrase."""
    answer = asked(served, question)
    assert answer["behaviour"] == "figure" and measured(answer) == ["audited_tiv"]
    assert bound(answer) == [("insured-value", "Audited TIV")]
    (named,) = answer["bound_meanings"]
    assert (named["term"], named["context"]) == ("Audited TIV", "Audited tiv")
    assert any(part["kind"] == "grouping" for part in named["scope"]) is grouped
    assert "Audited TIV" in answer["answer_text"] and "Opening TIV" not in answer["answer_text"]


def test_a_bare_head_with_no_figure_is_an_open_item_whose_bound_member_is_the_declared_default(served):
    for wording, text in (("What was TIV for June 2025?", "TIV"), ("What was insured value for June 2025?", "insured value")):
        found = report(served, wording)
        (item,) = term_items(found)
        assert item["family"] == {"id": "insured-value", "head_phrases": ["tiv", "insured value"], "default": "audited-tiv"}
        assert (item["text"], item["resolution"]) == (text, "default")
        assert [o["label"] for o in item["options"]] == TIV
        assert [o["label"] for o in item["options"] if o["default_alias"]] == ["Audited TIV"]
        assert (term_binding(found)["term"], term_binding(found)["by"]) == ("Audited TIV", "default_alias")


@pytest.mark.parametrize("question,context,member", [
    ("What was opening June 2025 TIV?", "tiv", "Opening TIV"),
    ("What was opening segment SMALL TIV for June 2025?", "tiv", "Opening TIV"),
    ("What was ceded June 2025 TIV?", "ceded_tiv", "Ceded TIV"),
    ("What was audited June 2025 TIV?", "audited_tiv", "Audited TIV"),
    ("What was audited underwriting TIV for June 2025?", "audited_tiv", "Audited TIV")])
def test_a_qualifier_apart_from_the_noun_binds_its_member_though_the_noun_has_no_figure(served, question, context, member):
    """Gap 1: a period, a segment value or, for a concept's wording, a source name stands between the qualifier and the
    family's noun."""
    answer = asked(served, question)
    assert answer["behaviour"] == "figure" and measured(answer) == [context]
    assert bound(answer) == [("insured-value", member)]
    assert member in answer["answer_text"]
    found = report(served, question)
    assert not term_items(found)
    assert {(b["term"], b["by"]) for b in found["bindings"] if b["kind"] == "term"} == {(member, "explicit")}


def test_an_undeclared_qualifier_binds_no_member(served):
    answer = asked(served, "What was undeclared June 2025 TIV?")
    assert answer["behaviour"] == "abstain" and "bound_meanings" not in answer
    found = report(served, "What was undeclared TIV for June 2025?")
    assert [b["text"] for b in found["bindings"] if b["kind"] == "unread"] == ["undeclared"]
    assert [item["family"]["id"] for item in term_items(found)] == ["insured-value"]


def test_a_bare_repeat_of_the_noun_reads_as_the_member_named(served):
    """Gap 2."""
    running = asked(served, "Show opening TIV by month for 2025 with cumulative TIV")
    assert running["behaviour"] in ("figure", "combined") and measured(running) == ["tiv"]
    assert bound(running) == [("insured-value", "Opening TIV")]
    assert "Running total" in running["answer_text"] and "Audited" not in running["answer_text"]
    again = asked(served, "What was opening TIV for June 2025, and TIV by state?")
    assert measured(again) == ["tiv"] and bound(again) == [("insured-value", "Opening TIV")]
    found = report(served, "Show opening TIV by month for 2025 with cumulative TIV")
    assert not term_items(found)
    assert {b["term"] for b in found["bindings"] if b["kind"] == "term"} == {"Opening TIV"}


@pytest.mark.parametrize("question", [
    "Show TIV and audited TIV for June 2025", "audited TIV vs TIV for June 2025",
    "How does TIV differ from audited TIV for June 2025?", "Show audited TIV and undeclared TIV for June 2025"])
def test_a_head_said_on_its_own_beside_a_member_keeps_the_card_and_binds_the_default(served, question):
    """M1 of the independent review: the head said first, joined to the member by a comparison, or under an unread
    qualifier is a bare mention, though the member the question names is the declared default."""
    found = report(served, question)
    (item,) = term_items(found)
    assert (item["text"], item["resolution"], item["family"]["id"]) == ("TIV", "default", "insured-value")
    assert [o["label"] for o in item["options"]] == TIV
    heads = [b for b in found["bindings"] if b["kind"] == "term" and b["text"] == "TIV"]
    assert [(b["term"], b["by"]) for b in heads] == [("Audited TIV", "default_alias")]


@pytest.mark.parametrize("question,members", [
    ("Show TIV and opening TIV for June 2025", ["Audited TIV", "Opening TIV"]),
    ("opening TIV vs TIV for June 2025", ["Opening TIV", "Audited TIV"])])
def test_ask_reads_a_head_said_on_its_own_beside_another_member_as_the_default(served, question, members):
    answer = asked(served, question)
    assert answer["behaviour"] == "combined" and sorted(bound(answer)) == sorted(("insured-value", m) for m in members)
    assert [item["family"]["id"] for item in term_items(report(served, question))] == ["insured-value"]


@pytest.mark.parametrize("question,members", [
    ("What was opening versus audited TIV for June 2025?", ["Opening TIV", "Audited TIV"]),
    ("What was audited vs opening TIV for June 2025?", ["Audited TIV", "Opening TIV"]),
    ("Compare opening and audited TIV for June 2025", ["Opening TIV", "Audited TIV"])])
def test_two_qualifiers_on_one_noun_read_both_members_from_the_declaration(served, question, members):
    """Gap 3: no alias joins the two; "opening" is read from its term's name and the family's declaration."""
    assert not [phrase for phrase in served[0].ALIASES if "opening" in phrase]
    answer = asked(served, question)
    assert answer["behaviour"] in ("figure", "combined")
    assert bound(answer) == [("insured-value", member) for member in members]
    found = report(served, question)
    assert not term_items(found)
    assert [b["term"] for b in found["bindings"] if b["kind"] == "term"] == members


def test_a_qualifier_written_straight_before_another_members_phrase_is_no_sibling_of_it(served):
    answer = asked(served, "What was audited opening TIV for June 2025?")
    assert measured(answer) == ["tiv"] and bound(answer) == [("insured-value", "Opening TIV")]


def test_search_reports_the_head_with_no_figure_together_with_its_members(served, reads):
    """Gap 5."""
    for query, score, kind in (("TIV", .95, "synonym"), ("insured value", 1.0, "term")):
        hits = searched(served, query)
        head = [h for h in hits if h["id"] == "insured-value"]
        assert [(h["unit"], h["title"], h["score"], h["why"]["kind"]) for h in head] == [
            ("claims", HEAD, score, kind), ("underwriting", HEAD, score, kind)]
        assert {h["title"] for h in hits if h["id"] != "insured-value"} == set(TIV)
        assert hits.index(head[0]) == 0
    through = {h["title"]: h for h in searched(served, "insured value") if h["id"] != "insured-value"}
    assert all(h["why"]["via"] == ["insured-value"] and h["score"] == .9 for h in through.values())
    assert {h["title"]: h["unit"] for h in through.values()} == {"Opening TIV": "underwriting", "Audited TIV": "underwriting",
                                                                "Ceded TIV": "claims"}
    reads("claims")
    assert [(h["unit"], h["title"]) for h in searched(served, "insured value")] == [("claims", HEAD), ("claims", "Ceded TIV")]
    reads()
    assert searched(served, "insured value") == []


def test_search_scoped_to_a_product_reports_the_head_only_with_a_member_in_scope(served):
    assert [(h["unit"], h["title"]) for h in searched(served, "insured value", products=["claims.payment"])] == [
        ("claims", HEAD), ("claims", "Ceded TIV")]
    assert searched(served, "insured value", products=["claims.claim"]) == []


def test_search_for_a_term_of_no_family_or_a_head_with_a_figure_is_as_with_no_family_declared(served, plain):
    for query in ("premium", "recovered loss", "gross written premium", "paid loss"):
        assert searched(served, query) == searched(plain, query), query
    assert searched(plain, "insured value") == [] and {h["title"] for h in searched(plain, "TIV")} == set(TIV)


def test_map_term_reports_the_head_with_no_figure_with_its_members_and_the_default_ask_binds(served, reads):
    """Gap 5."""
    for name in ("TIV", "tiv", "Insured Value", "insured value"):
        family = mapped(served, name)["family"]
        assert (family["id"], family["default"]) == ("insured-value", "audited-tiv")
        assert [m["label"] for m in family["members"]] == TIV
    alias, own = mapped(served, "TIV"), mapped(served, "Insured Value")
    assert {m["label"]: m["default_alias"] for m in alias["resolves_to"]} == {"Opening TIV": False, "Audited TIV": True,
                                                                             "Ceded TIV": False}
    assert own["definition"].startswith("What the insurer stands to pay") and not own["contexts"] and "resolves_to" not in own
    reads("claims")
    hidden = mapped(served, "TIV")
    assert [m["label"] for m in hidden["family"]["members"]] == ["Ceded TIV"] and "default" not in hidden["family"]
    assert [(m["label"], m["default_alias"]) for m in hidden["resolves_to"]] == [("Ceded TIV", False)]


def test_a_definition_question_defines_the_head_itself_and_a_members_its_own(served):
    head = asked(served, "What is TIV?")
    assert head["behaviour"] == "glossary_definition" and head["answer_text"].startswith(HEAD + ":")
    assert "bound_meanings" not in head
    (member,) = asked(served, "What is opening TIV?")["bound_meanings"]
    assert (member["family"], member["meaning"]) == ("insured-value", "Opening TIV")


def test_a_bare_head_whose_default_the_person_may_not_read_is_refused_as_any_hidden_term_is(served, reads):
    reads("claims")
    refused, aliased = asked(served, "What was TIV for June 2025?"), asked(served, BARE)
    assert refused["behaviour"] == aliased["behaviour"] == "refuse" and "bound_meanings" not in refused
    found = report(served, "What was TIV for June 2025?")
    assert [item["item"] for item in found["open_items"]] == ["access"] and not term_items(found)
    assert asked(served, "What was ceded TIV for June 2025?")["behaviour"] == "figure"


def test_without_the_declaration_the_bare_head_is_read_by_accident_or_not_at_all(plain):
    """What the family adds. With none declared the head is a term with no certified implementation: the spelled-out
    name answers nothing, and the acronym is answered only because a context's id happens to spell it."""
    spelled = asked(plain, "What was insured value for June 2025?")
    assert spelled["behaviour"] == "abstain" and "no certified implementation" in spelled["reason"]
    acronym = asked(plain, "What was TIV for June 2025?")
    assert acronym["behaviour"] == "figure" and measured(acronym) == ["tiv"] and "bound_meanings" not in acronym
    assert asked(plain, "What was opening TIV for June 2025?")["behaviour"] == "figure"


ZONED = "What was TIV by zone for June 2025?"
POLICY_ZONE, INSURED_ZONE = ["by policy zone"], ["by insured zone", "state"]


@pytest.fixture(scope="module")
def dependent(tmp_path_factory):
    """The test pack with its option dependencies declared, served from a folder of its own."""
    profile = built(tmp_path_factory.mktemp("dependencies"), with_dependencies)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MODEL_PROVIDER", "none")
        engine = Engine.serving(profile)
        yield engine, Combined(engine, llm=None), profile
        engine.close()


def zones(found: dict) -> list[dict]:
    """The grouping item's options, each as (its phrases, its only_under or None)."""
    (item,) = [i for i in found["open_items"] if i["item"] == "grouping"]
    return [(option["phrases"], option.get("only_under")) for option in item["options"]]


def members(found: dict, family: str) -> dict[str, dict | None]:
    """{label: only_under or None} of the options of the term item of a family."""
    (item,) = [i for i in term_items(found) if i["family"]["id"] == family]
    return {option["label"]: option.get("only_under") for option in item["options"]}


def test_kge_states_a_declared_dependency_on_the_option_while_the_family_it_names_is_open(dependent):
    """Requirement 14's acceptance line, KGE's half: with a dependency declared in a test pack, KGE states it."""
    found = report(dependent, ZONED)
    assert zones(found) == [(POLICY_ZONE, {"family": "insured-value", "options": ["opening-tiv", "ceded-tiv"]}),
                            (INSURED_ZONE, None)]
    (item,) = term_items(found)
    assert item["family"]["id"] == "insured-value" and [o["id"] for o in item["options"]] == ["opening-tiv", "audited-tiv", "ceded-tiv"]
    assert members(found, "insured-value") == {"Opening TIV": None, "Audited TIV": None, "Ceded TIV": None}


def test_a_member_that_depends_on_another_family_says_so_while_that_family_is_open(dependent):
    found = report(dependent, "What was premium and TIV for June 2025?")
    assert members(found, "insured-value") == {"Opening TIV": None, "Audited TIV": None,
                                               "Ceded TIV": {"family": "premium", "options": ["reinstatement-premium"]}}
    assert members(found, "premium") == dict.fromkeys(PREMIUM)
    assert [item["family"]["id"] for item in term_items(found)] == ["premium", "insured-value"]


@pytest.mark.parametrize("question,listed", [
    ("What was opening TIV by zone for June 2025?", [POLICY_ZONE, INSURED_ZONE]),
    ("What was audited TIV by zone for June 2025?", [INSURED_ZONE]),
    ("What was opening TIV versus audited TIV by zone for June 2025?", [INSURED_ZONE]),
    ("What was premium by zone for June 2025?", [POLICY_ZONE, INSURED_ZONE])])
def test_a_question_that_settles_the_family_lists_only_the_options_that_hold_and_states_nothing(dependent, question, listed):
    assert zones(report(dependent, question)) == [(phrases, None) for phrases in listed]


def test_a_member_is_listed_only_where_it_holds_under_the_member_the_question_names(dependent):
    found = report(dependent, "What was booked premium and TIV for June 2025?")
    assert members(found, "insured-value") == {"Opening TIV": None, "Audited TIV": None}
    assert [o["label"] for o in term_items(found)[0]["options"] if o["default_alias"]] == ["Audited TIV"]


def test_the_member_ask_binds_is_never_left_out(dependent, monkeypatch):
    """Audited TIV is what ask binds for a bare TIV. Declared valid only under Reinstatement Premium, it stays listed
    beside a question that names Booked Premium, and beside one a person who may not read Reinstatement Premium asks:
    what ask does is not the report's to change. Ceded TIV, which ask does not bind, is left out as before."""
    def audited_too(engine):
        return [{**family, "dependencies": [*family["dependencies"], {
            "option": {"kind": "term", "id": "audited-tiv"}, "only_under": [{"kind": "term", "id": "reinstatement-premium"}]}]}
            if family["id"] == "premium" else family for family in engine.TERM_FAMILIES]
    monkeypatch.setattr(openitems, "families", audited_too)
    settled = report(dependent, "What was booked premium and TIV for June 2025?")
    assert members(settled, "insured-value") == {"Opening TIV": None, "Audited TIV": None}
    (item,) = term_items(settled)
    assert [o["label"] for o in item["options"] if o["default_alias"]] == ["Audited TIV"]
    assert term_binding_of(settled, "TIV")["term"] == "Audited TIV"
    open_both = report(dependent, "What was premium and TIV for June 2025?")
    only = {"family": "premium", "options": ["reinstatement-premium"]}
    assert members(open_both, "insured-value") == {"Opening TIV": None, "Audited TIV": only, "Ceded TIV": only}
    monkeypatch.setattr(dependent[0].g, "readable_units", lambda principal: {"underwriting"})
    hidden = report(dependent, "What was premium and TIV for June 2025?")
    assert members(hidden, "insured-value") == {"Opening TIV": None, "Audited TIV": None}
    assert "reinstatement" not in str(hidden).casefold()


def term_binding_of(found: dict, text: str) -> dict:
    (binding,) = [b for b in found["bindings"] if b["kind"] == "term" and b["text"] == text]
    return binding


def test_a_dependency_names_only_members_the_person_may_read(dependent, monkeypatch):
    monkeypatch.setattr(dependent[0].g, "readable_units", lambda principal: {"underwriting"})
    found = report(dependent, ZONED)
    assert zones(found) == [(POLICY_ZONE, {"family": "insured-value", "options": ["opening-tiv"]}), (INSURED_ZONE, None)]
    assert "ceded" not in str(found).casefold() and "reinstatement" not in str(found).casefold()
    family = mapped(dependent, "tiv")["family"]
    assert [m["label"] for m in family["members"]] == TIV[:2] and not any("only_under" in m for m in family["members"])
    assert [(d["option"]["phrases"], d["only_under"]) for d in family["dependencies"]] == [(POLICY_ZONE, ["opening-tiv"])]
    assert "dependencies" not in mapped(dependent, "premium")["family"]


def test_map_term_states_the_dependencies_of_a_family_and_of_its_members(dependent, monkeypatch):
    value, premium = mapped(dependent, "tiv")["family"], mapped(dependent, "premium")["family"]
    assert [(m["label"], m.get("only_under")) for m in value["members"]] == [
        ("Opening TIV", None), ("Audited TIV", None), ("Ceded TIV", {"family": "premium", "options": ["reinstatement-premium"]})]
    (zone,) = value["dependencies"]
    assert zone["only_under"] == ["opening-tiv", "ceded-tiv"] and zone["option"]["kind"] == "grouping"
    assert zone["option"]["phrases"] == POLICY_ZONE and zone["option"]["label"] and "id" not in zone["option"]
    assert not any("only_under" in m for m in premium["members"])
    assert premium["dependencies"] == [{"option": {"label": "Ceded TIV", "id": "ceded-tiv", "kind": "term",
                                                   "definition": "Insured value passed to a reinsurer."},
                                        "only_under": ["reinstatement-premium"]}]
    assert "dependencies" not in mapped(dependent, "paid loss")["family"]
    assert mapped(dependent, "insured value")["family"] == value
    monkeypatch.setattr(dependent[0].g, "readable_units", lambda principal: {"claims"})
    alone = mapped(dependent, "tiv")["family"]
    assert [(m["label"], m["only_under"]) for m in alone["members"]] == [
        ("Ceded TIV", {"family": "premium", "options": ["reinstatement-premium"]})] and "dependencies" not in alone


def test_stating_a_dependency_runs_no_warehouse_query(dependent, monkeypatch):
    monkeypatch.setattr(dependent[0].w, "run", lambda *a, **k: pytest.fail(f"a warehouse was queried: {a}"))
    assert zones(report(dependent, ZONED))[0][1] and mapped(dependent, "tiv")["family"]["dependencies"]


def without_dependencies(engine) -> list[dict]:
    return [{key: value for key, value in family.items() if key != "dependencies"} for family in engine.TERM_FAMILIES]


def test_with_no_dependency_declared_nothing_is_stated_and_every_option_is_listed(dependent, served, monkeypatch):
    questions = (ZONED, "What was audited TIV by zone for June 2025?", "What was premium and TIV for June 2025?",
                 "What was booked premium and TIV for June 2025?")
    stated = {question: report(dependent, question) for question in questions}
    monkeypatch.setattr(openitems, "families", without_dependencies)
    for question in questions:
        found = report(dependent, question)
        assert "only_under" not in str(found) and found["bindings"] == stated[question]["bindings"], question
        assert [item["item"] for item in found["open_items"]] == [item["item"] for item in stated[question]["open_items"]]
    assert zones(report(dependent, "What was audited TIV by zone for June 2025?")) == [(POLICY_ZONE, None), (INSURED_ZONE, None)]
    assert list(members(report(dependent, "What was booked premium and TIV for June 2025?"), "insured-value")) == TIV
    for name in ("tiv", "premium"):
        family = mapped(dependent, name)["family"]
        assert "dependencies" not in family and not any("only_under" in m for m in family["members"])
    monkeypatch.undo()
    for name in ("tiv", "premium", "paid loss"):
        family = mapped(served, name)["family"]
        assert "dependencies" not in family and not any("only_under" in m for m in family["members"])
    for question in (*QUESTIONS, "What was premium and TIV for June 2025?", "What was TIV by state for June 2025?"):
        assert "only_under" not in str(report(served, question)), question


@pytest.mark.parametrize("question", [BARE, "What was TIV for June 2025?", "What was TIV by state for June 2025?",
                                      "What was booked premium and TIV for June 2025?", "What was ceded TIV for June 2025?",
                                      "What was opening TIV versus audited TIV for June 2025?", "What is TIV?", ZONED])
def test_asks_answer_is_the_one_it_gives_with_no_dependency_declared(dependent, served, question):
    declared, without = asked(dependent, question), asked(served, question)
    assert comparable(declared) == comparable(without) and set(declared) == set(without)
    assert declared.get("bound_meanings") == without.get("bound_meanings")
    assert "only_under" not in str(declared)


READINGS = ROOT / "portal" / "server" / "test" / "fixtures" / "option-dependency-readings.json"
"""KGE's reading of two questions on the test pack with its dependencies, as get_context gives it: what the portal's
card is tested on (portal/server/test/cerebro-before-ask.test.js), so the two sides hold one contract. Recorded from
this pack with RECORD_DEPENDENCY_READINGS=1; a reading KGE no longer gives fails the test below."""
RECORDED = (ZONED, "What was premium and TIV for June 2025?")


def test_the_readings_the_portals_card_is_tested_on_are_the_ones_kge_gives(dependent):
    given = [{"question": question, **report(dependent, question)} for question in RECORDED]
    if os.environ.get("RECORD_DEPENDENCY_READINGS"):
        READINGS.write_text(json.dumps({"readings": given}, indent=1, ensure_ascii=False) + "\n")
    assert json.loads(READINGS.read_text())["readings"] == given
    assert "only_under" in json.dumps(given[0]["open_items"]) and "only_under" in json.dumps(given[1]["open_items"])


def test_http_and_mcp_state_the_same_dependency(dependent):
    import anyio.lowlevel
    from fastapi.testclient import TestClient

    import kge.app as appmod
    from kge.adapters.kgetools.mcp import McpKgeTools
    from kge.services.identity.service import Identities
    engine, combined, profile = dependent
    identities = Identities(profile.run_dir(), (), role_ids=[WHO])
    token = identities.token_for(WHO)
    with pytest.MonkeyPatch.context() as patch:
        for name, value in (("PROFILE", profile), ("_engine", engine), ("_combined", combined), ("_agent", None), ("_ids", identities)):
            patch.setattr(appmod, name, value)
        patch.setattr(engine, "close", lambda: None)
        with TestClient(appmod.app) as client:
            headers = {"authorization": f"Bearer {token}"}
            tools = McpKgeTools("http://kge", token, app=appmod.app, loop=client.portal.call(anyio.lowlevel.current_token))
            answered = client.post("/context", json={"question": ZONED, "open_items": True}, headers=headers)
            assert answered.status_code == 200, answered.text
            over_http = answered.json()
            over_mcp = tools.call("/mcp", "get_context", {"question": ZONED, "open_items": True})
            ContextResponse.model_validate(over_mcp)
            assert over_mcp["open_items"] == over_http["open_items"] and over_mcp["bindings"] == over_http["bindings"]
            (grouping,) = [item for item in over_http["open_items"] if item["item"] == "grouping"]
            assert [option.get("only_under") for option in grouping["options"]] == [
                {"family": "insured-value", "options": ["opening-tiv", "ceded-tiv"]}, None]
            mapped_http = client.get("/map/tiv", headers=headers).json()["family"]
            assert tools.call("/mcp", "map_term", {"term": "tiv"})["family"] == mapped_http
            assert mapped_http["dependencies"][0]["only_under"] == ["opening-tiv", "ceded-tiv"]
            assert mapped_http["members"][2]["only_under"] == {"family": "premium", "options": ["reinstatement-premium"]}
