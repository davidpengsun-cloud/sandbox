"""A term family's head with no figure of its own, read from the declaration alone (#709, part 1b), on made-up names:
the question parser reads a bare head as the declared default and a qualified one as its member, "X versus Y <noun>"
reads both members, and the plan vocabulary never reads the head phrase as a context's id.

    .venv/bin/python -m pytest tests/unit/test_family_nouns.py -q

The pure rules are tests/unit/test_reading_rules.py's; the served answers are
tests/integration/test_term_families_served.py's.
"""
from __future__ import annotations

import re
from dataclasses import replace
from types import SimpleNamespace

import pytest

from kge.semantics.coverage import ledger
from kge.semantics.planvocabulary import family_noun_phrases
from kge.semantics.readingrules import family_nouns, family_siblings
from kge.services.ask.engine.question import parse, qualified_phrases, sibling_noun
from tests.plan_fixtures import metric_vocabulary, semantics

FAMILY = [{"id": "gauge", "head_phrases": ["gauge", "gauge reading"],
           "members": [{"kind": "term", "id": "opening-gauge", "term": "Opening Gauge"},
                       {"kind": "term", "id": "stored-gauge", "term": "Stored Gauge"},
                       {"kind": "term", "id": "ledger-gauge", "term": "Ledger Gauge"}],
           "default": {"kind": "term", "id": "stored-gauge"}}]
TERMS = ["Gauge Reading", "Opening Gauge", "Stored Gauge", "Ledger Gauge", "Other Count"]
ALIASES = {"gauge": "Gauge Reading", "stored gauge": "Stored Gauge", "booked gauge": "Ledger Gauge"}
FIGURED = {"Opening Gauge", "Stored Gauge", "Ledger Gauge", "Other Count"}
SIBLINGS = family_siblings(FAMILY, ALIASES, TERMS)
PHRASES = ("Opening Gauge", "Stored Gauge", "Ledger Gauge", "Gauge")


def domain(families=FAMILY, **more):
    nouns = family_nouns(families, ALIASES, TERMS, lambda term: term in FIGURED)
    return SimpleNamespace(ALIASES=dict(ALIASES), UNIT_WORDS={}, FAMILY_NOUNS=nouns,
                           FAMILY_SIBLINGS=family_siblings(families, ALIASES, TERMS),
                           INTENTS={"definitional": re.compile(r"what is\b", re.I)}, **more)


def found(question: str, families=FAMILY) -> list[str]:
    return parse(question, TERMS, domain(families)).terms_found


@pytest.mark.parametrize("question", ["What was gauge for June 2025?", "gauge reading for June 2025",
                                      "Show gauge by region", "Other count and gauge for June 2025"])
def test_a_bare_head_reads_as_the_declared_default_however_it_is_said(question):
    read = parse(question, TERMS, domain())
    assert [t for t in read.terms_found if t != "Other Count"] == ["Stored Gauge"]
    assert "Gauge Reading" not in read.terms_found
    assert read.term == read.terms_found[0]


@pytest.mark.parametrize("question,member", [
    ("What was opening June 2025 gauge?", "Opening Gauge"), ("opening Q2 2024 gauge by region", "Opening Gauge"),
    ("What was opening gauge for June 2025?", "Opening Gauge"), ("booked gauge for June 2025", "Ledger Gauge"),
    ("ledger for June 2025 gauge", "Ledger Gauge")])
def test_a_qualifier_binds_its_member_though_the_noun_has_no_figure(question, member):
    assert found(question) == [member]


def test_a_qualifier_across_a_declared_filter_value_binds_its_member_whatever_its_case():
    value = (re.compile(r"\bzone ([A-Z]+)\b"), "u.events.zone", "=", 1, None)
    read = parse("What was opening zone NORTH gauge for June 2025?", TERMS, domain(FILTERS=(value,), FILTER_COLUMNS=("u.events.zone",)))
    assert read.terms_found == ["Opening Gauge"] and read.term == "Opening Gauge"


@pytest.mark.parametrize("question", ["opening gauge by month for 2025, with cumulative gauge",
                                      "What was opening gauge for June 2025, and gauge by region?"])
def test_a_bare_repeat_of_the_noun_after_a_member_across_read_evidence_adds_no_other_member(question):
    assert found(question) == ["Opening Gauge"]
    assert parse(question, TERMS, domain()).said_alone == []


@pytest.mark.parametrize("question", ["Show gauge and opening gauge for June 2025", "opening gauge vs gauge for June 2025",
                                      "How does gauge differ from opening gauge?", "Which is higher, opening gauge or gauge?",
                                      "opening gauge by month for 2025, with uncounted gauge", "opening gauge and gauge"])
def test_a_head_said_first_joined_by_a_comparison_or_under_an_unread_qualifier_reads_as_a_bare_mention(question):
    read = parse(question, TERMS, domain())
    assert sorted(read.terms_found) == ["Opening Gauge", "Stored Gauge"]
    assert read.said_alone == ["Gauge Reading"]


def test_a_head_phrase_that_overlaps_a_members_phrase_is_no_mention_on_its_own():
    read = parse("opening gauge reading for June 2025", TERMS, domain())
    assert read.terms_found == ["Opening Gauge"] and read.said_alone == []
    joined = parse("opening gauge reading vs gauge reading", TERMS, domain())
    assert sorted(joined.terms_found) == ["Opening Gauge", "Stored Gauge"] and joined.said_alone == ["Gauge Reading"]


def test_a_head_said_on_its_own_beside_the_default_member_still_reads_as_a_bare_mention():
    read = parse("Show gauge and stored gauge for June 2025", TERMS, domain())
    assert read.terms_found == ["Stored Gauge"] and read.said_alone == ["Gauge Reading"]


@pytest.mark.parametrize("question,members", [
    ("opening versus stored gauge for June 2025", ["Stored Gauge", "Opening Gauge"]),
    ("ledger vs. opening gauge", ["Opening Gauge", "Ledger Gauge"]),
    ("Compare opening and booked gauge", ["Opening Gauge", "Ledger Gauge"])])
def test_two_qualifiers_on_one_noun_read_both_members(question, members):
    assert found(question) == members


@pytest.mark.parametrize("question", ["Sum of GAUGE_FLG events for June 2025", "Count by gauge_cd for June 2025",
                                      "What was megagauge for June 2025?", "Show XGAUGE1 by region"])
def test_a_head_read_only_inside_a_longer_word_is_no_bare_mention_and_keeps_the_term_it_was(question):
    plain = SimpleNamespace(ALIASES=dict(ALIASES), UNIT_WORDS={})
    assert found(question) == ["Gauge Reading"] == parse(question, TERMS, plain).terms_found


@pytest.mark.parametrize("question,read", [
    ("Sum of GAUGE_FLG events and gauge for June 2025", ["Stored Gauge"]),
    ("gauges by GAUGE_FLG for June 2025", ["Stored Gauge"]),
    ("gauge-linked events by GAUGE_FLG", ["Stored Gauge"]),
    ("opening gauge by GAUGE_FLG for June 2025", ["Opening Gauge"]),
    ("booked gauge and GAUGE_FLG events", ["Ledger Gauge"])])
def test_a_head_said_as_a_word_beside_a_longer_word_that_spells_it_is_still_read_from_the_declaration(question, read):
    assert found(question) == read


def test_a_definition_keeps_the_head_and_a_figure_asked_as_what_is_does_not():
    assert found("What is gauge?") == ["Gauge Reading"]
    assert found("What is opening gauge?") == ["Opening Gauge"]
    assert found("What is gauge for June 2025?") == ["Stored Gauge"]


def test_with_no_default_declared_the_bare_head_stays_and_a_named_member_still_reads():
    undefaulted = [{key: value for key, value in FAMILY[0].items() if key != "default"}]
    assert found("What was gauge for June 2025?", undefaulted) == ["Gauge Reading"]
    assert found("What was opening June 2025 gauge?", undefaulted) == ["Opening Gauge"]


def test_with_no_family_declared_the_parser_reads_as_before():
    plain = SimpleNamespace(ALIASES=dict(ALIASES), UNIT_WORDS={})
    for question in ("What was gauge for June 2025?", "opening versus stored gauge", "What was opening June 2025 gauge?"):
        assert parse(question, TERMS, plain).terms_found == parse(question, TERMS, domain([])).terms_found, question
    assert parse("What was gauge for June 2025?", TERMS, plain).terms_found == ["Gauge Reading"]
    assert parse("opening versus stored gauge", TERMS, plain).terms_found == ["Stored Gauge", "Gauge Reading"]


@pytest.mark.parametrize("link", ["versus", "vs", "vs.", "against", "and", "or", "compared with", "compared to the", ","])
def test_a_qualifier_shares_the_noun_of_a_sibling_members_phrase_across_a_link(link):
    question = f"Opening {link} Stored Gauge"
    noun = question.index("Gauge")
    assert qualified_phrases(question, PHRASES, compounds=True, siblings=SIBLINGS) == ((0, 7, "Opening Gauge"),)
    assert qualified_phrases(question, PHRASES, compounds=True, siblings=SIBLINGS, nouns=True) == (
        (0, 7, "Opening Gauge", noun, noun + 5),)
    assert qualified_phrases(question, PHRASES, compounds=True) == ()


@pytest.mark.parametrize("question", ["Opening Stored Gauge", "Opening minus Stored Gauge", "Opening versus the Other Gauge",
                                      "Opening versus Stored Gauge Total"])
def test_a_qualifier_is_no_sibling_without_a_link_or_a_sibling_phrase_that_ends_in_the_noun(question):
    phrases = (*PHRASES, "Other Gauge", "Stored Gauge Total")
    assert [q for q in qualified_phrases(question, phrases, compounds=True, siblings=SIBLINGS) if q[2] == "Opening Gauge"] == []


def test_phrases_of_two_families_or_of_one_member_are_no_siblings():
    apart = [{"opening gauge": "Opening Gauge"}, {"stored gauge": "Stored Gauge"}]
    same = [{"opening gauge": "Stored Gauge", "stored gauge": "Stored Gauge"}]
    for siblings in (apart, same, []):
        assert qualified_phrases("Opening versus Stored Gauge", PHRASES, compounds=True, siblings=siblings) == ()
    question = "opening versus stored gauge"
    assert sibling_noun(question, 7, [(15, 27)], "Opening Gauge", SIBLINGS)
    assert not sibling_noun(question, 7, [(15, 27)], "Opening Gauge", apart)
    assert not sibling_noun("opening stored gauge", 7, [(8, 20)], "Opening Gauge", SIBLINGS)


def test_a_mode_qualifier_reads_its_sibling_member_beside_another_mode():
    siblings = [{"current gauge": "Current Gauge", "stored gauge": "Stored Gauge"}]
    phrases = ("Current Gauge", "Stored Gauge", "Gauge")
    assert qualified_phrases("current versus Stored Gauge", phrases, ("Stored", "current"), siblings=siblings) == (
        (0, 7, "Current Gauge"), (15, 21, "Stored Gauge"))
    assert qualified_phrases("current versus Stored Gauge", phrases, ("Stored", "current")) == ((15, 21, "Stored Gauge"),)


def test_the_head_phrases_are_the_nouns_name_and_its_aliases():
    nouns = family_nouns(FAMILY, ALIASES, TERMS, lambda term: term in FIGURED)
    assert set(nouns) == {"Gauge Reading"}
    assert family_noun_phrases(nouns, ALIASES) == {"gauge reading", "gauge"}
    assert family_noun_phrases({}, ALIASES) == frozenset()


def vocabulary_with(nouns: dict):
    """A vocabulary whose first context's id spells the head phrase, as a pack's may: 'gauge' is Opening Gauge's context."""
    sem = semantics(release=True)
    sem.contexts["gauge"] = replace(sem.contexts["ctx"], grain="day", id="gauge", label="Opening gauge", term="Opening Gauge")
    sem.contexts["stored_gauge"] = replace(sem.contexts["ctx"], grain="day", id="stored_gauge", label="Stored gauge", term="Stored Gauge")
    sem.d.ALIASES, sem.d.UNIT_WORDS, sem.d.GROUP_BY = dict(ALIASES), {}, {}
    sem.d.FAMILY_NOUNS = nouns
    sem.d.FAMILY_SIBLINGS = SIBLINGS if nouns else []
    sem.measure_declarations = {}
    return metric_vocabulary(sem, aliases=[("Opening Gauge", "gauge"), ("Stored Gauge", "stored_gauge"), ("gauge", "stored_gauge")])


def named(vocabulary, question: str) -> list[tuple[str, tuple[str, ...]]]:
    return [(piece.text, tuple(c for c in piece.candidates if c in vocabulary.contexts))
            for piece in ledger(question, "turn", vocabulary) if piece.kind == "name"]


def test_the_head_phrase_reads_as_the_declaration_says_and_never_as_a_contexts_id():
    nouns = family_nouns(FAMILY, ALIASES, TERMS, lambda term: term in FIGURED)
    declared, plain = vocabulary_with(nouns), vocabulary_with({})
    assert set(declared.phrases["gauge"]) & set(declared.contexts) == {"stored_gauge"}
    assert set(plain.phrases["gauge"]) & set(plain.contexts) == {"gauge", "stored_gauge"}
    assert "gauge" in declared.contexts and set(declared.phrases["opening gauge"]) & set(declared.contexts) == {"gauge"}
    assert named(declared, "gauge for June 2025") == [("gauge", ("stored_gauge",))]


def test_the_word_check_binds_a_qualifier_apart_from_the_noun_and_both_sides_of_a_comparison():
    nouns = family_nouns(FAMILY, ALIASES, TERMS, lambda term: term in FIGURED)
    declared = vocabulary_with(nouns)
    assert named(declared, "opening June 2025 gauge") == [("opening", ("gauge",)), ("gauge", ("gauge",))]
    assert named(declared, "opening versus stored gauge") == [("opening", ("gauge",)), ("stored gauge", ("stored_gauge",))]
