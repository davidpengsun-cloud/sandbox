"""Term families a pack declares (#709): the compiler's checks (S39), its collision check (S40) and the Vocabulary rows
it compiles them into, on a test pack whose names are none of the demo client's (tests/term_family_pack.py: a scratch
copy of the Thornbury sample with three invented families), and the response models that carry a family.

    .venv/bin/python -m pytest tests/unit/test_term_families.py -q

The served side (map_term, get_context and ask on the same pack) is tests/integration/test_term_families_served.py; the
generic reading rules are tests/unit/test_reading_rules.py.
"""
from __future__ import annotations

import csv
import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

from kge.compiler import compile as compiler
from kge.compiler.vocabulary import held_in, overlaps, phrase_words, qualifying_words
from kge.pipeline.settings import ROOT
from kge.services.ask.models import AskResponse, BoundMeaning, ContextResponse, FamilyRef, OpenItem, TermMap
from tests.term_family_pack import FAMILIES, SAMPLE, write

FINDING = re.compile(r"^(S\d\d) (\S+): (.+)$")
FAMILY = "pack.yaml:terminology.term_families"


def compiled(capsys, tmp_path: Path, edit=None) -> tuple[int, str, list[tuple[str, str, str]]]:
    """compile.py's exit code, its printed artifact path and its findings, for the test pack with edit(pack) applied."""
    clients = write(tmp_path, edit)
    code = compiler.main(["--client", SAMPLE, "--clients", str(clients), "--out", str(tmp_path / "out")])
    got = capsys.readouterr()
    return code, got.out.strip(), [m.groups() for m in map(FINDING.match, got.err.splitlines()) if m]


def families(pack: dict) -> list[dict]:
    return pack["terminology"]["term_families"]


def vocabulary_rows(artifact: str) -> list[dict]:
    with (Path(artifact) / "data" / "nodes" / "Vocabulary.csv").open(newline="") as f:
        return list(csv.DictReader(f))


def test_the_test_pack_names_nothing_of_the_demo_clients(tmp_path):
    demo = yaml.safe_load((ROOT / "clients" / "meridian" / "pack.yaml").read_text())
    theirs = {g["name"].casefold() for g in demo["glossary"]} | {g["id"] for g in demo["glossary"]}
    theirs |= {a["phrase"].casefold() for a in demo["terminology"]["aliases"]}
    pack = yaml.safe_load((write(tmp_path) / SAMPLE / "pack.yaml").read_text())
    ours = {g["name"].casefold() for g in pack["glossary"]} | {g["id"] for g in pack["glossary"]}
    ours |= {a["phrase"].casefold() for a in pack["terminology"]["aliases"]} | {f["id"] for f in families(pack)}
    ours |= {phrase.casefold() for family in families(pack) for phrase in family["head_phrases"]}
    assert not ours & theirs, sorted(ours & theirs)
    assert all("certified" not in name for name in ("booked-premium", FAMILIES[0]["default"]["term"]))


def test_the_families_compile_into_vocabulary_rows_the_runtime_reads(capsys, tmp_path):
    code, artifact, found = compiled(capsys, tmp_path)
    assert code == 0 and not found, found
    rows = {row["id"]: row for row in vocabulary_rows(artifact) if row["kind"] == "term_family"}
    assert list(rows) == ["term-family:insured-value", "term-family:paid-loss", "term-family:premium"]
    premium, paid = json.loads(rows["term-family:premium"]["params"]), json.loads(rows["term-family:paid-loss"]["params"])
    assert json.loads(rows["term-family:insured-value"]["params"]) == {
        "id": "insured-value", "head_phrases": ["tiv", "insured value"],
        "members": [{"kind": "term", "id": "opening-tiv", "term": "Opening TIV"},
                    {"kind": "term", "id": "audited-tiv", "term": "Audited TIV"},
                    {"kind": "term", "id": "ceded-tiv", "term": "Ceded TIV"}],
        "default": {"kind": "term", "id": "audited-tiv"}}
    assert premium == {
        "id": "premium", "head_phrases": ["premium", "premiums"],
        "members": [{"kind": "term", "id": "gross-written-premium", "term": "Gross Written Premium"},
                    {"kind": "term", "id": "booked-premium", "term": "Booked Premium"},
                    {"kind": "term", "id": "certified-premium", "term": "Certified Premium"},
                    {"kind": "term", "id": "reinstatement-premium", "term": "Reinstatement Premium"}],
        "default": {"kind": "term", "id": "booked-premium"}}
    assert paid == {
        "id": "paid-loss", "head_phrases": ["paid loss", "paid losses"],
        "members": [{"kind": "context", "id": "paid_loss_booked", "label": "Paid loss, booked basis", "term": "Paid Loss"},
                    {"kind": "context", "id": "paid_loss_cash", "label": "Paid loss, cash basis", "term": "Paid Loss"}]}
    assert [int(rows["term-family:" + family["id"]]["ordinal"]) for family in FAMILIES] == [1, 2, 3]
    manifest = json.loads((Path(artifact) / "manifest.json").read_text())
    assert manifest["meta_model_version"] == yaml.safe_load((ROOT / "meta-model.yaml").read_text())["version"] == "1.7.0"


def test_a_pack_that_declares_no_family_compiles_with_no_family_row(capsys, tmp_path):
    def none(pack):
        del pack["terminology"]["term_families"]
    code, artifact, found = compiled(capsys, tmp_path, none)
    assert code == 0 and not found, found
    assert not [row for row in vocabulary_rows(artifact) if row["kind"] == "term_family"]


def test_a_pack_written_for_an_earlier_meta_model_may_not_declare_a_family(capsys, tmp_path):
    def earlier(pack):
        pack["manifest"]["meta_model_version"] = "1.6.0"
        pack["schema"]["meta_model"] = "1.6"
    code, _, found = compiled(capsys, tmp_path, earlier)
    assert code == 2 and found == [("S39", FAMILY, "needs meta-model 1.7.0 or later")], found


def set_field(index: int, **fields):
    return lambda pack: families(pack)[index].update(fields)


def add_alias(phrase: str, term: str):
    return lambda pack: pack["terminology"]["aliases"].append({"phrase": phrase, "term": term})


def both(*edits):
    def apply(pack):
        for edit in edits:
            edit(pack)
    return apply


REFUSED = [
    ("member-undeclared-term", set_field(1, members=[{"term": "ceded-premium"}, {"context": "paid_loss_cash"}]),
     "S39", f"{FAMILY}[1].members[0].term", "ceded-premium is not a term the pack declares"),
    ("member-undeclared-context", set_field(1, members=[{"context": "paid_loss_net"}, {"context": "paid_loss_cash"}]),
     "S39", f"{FAMILY}[1].members[0].context", "paid_loss_net is not a context the pack declares"),
    ("member-term-and-context", set_field(1, members=[{"term": "paid-loss", "context": "paid_loss_cash"}, {"context": "paid_loss_booked"}]),
     "S39", f"{FAMILY}[1].members[0]", "a member names a term or a context: one of them"),
    ("member-neither", set_field(1, members=[{}, {"context": "paid_loss_booked"}]),
     "S39", f"{FAMILY}[1].members[0]", "a member names a term or a context: one of them"),
    ("member-twice", set_field(1, members=[{"context": "paid_loss_cash"}, {"context": "paid_loss_cash"}]),
     "S39", f"{FAMILY}[1].members[1].context", "paid_loss_cash is listed already"),
    ("member-of-two-families", set_field(1, members=[{"context": "paid_loss_cash"}, {"term": "booked-premium"}]),
     "S39", f"{FAMILY}[1].members[1].term", "booked-premium is a member of terminology.term_families[0] too"),
    ("one-member", set_field(1, members=[{"context": "paid_loss_cash"}]),
     "S39", f"{FAMILY}[1].members", "a family has two or more members"),
    ("default-undeclared-term", set_field(0, default={"term": "ceded-premium"}),
     "S39", f"{FAMILY}[0].default.term", "ceded-premium is not a term the pack declares"),
    ("default-undeclared-context", set_field(1, default={"context": "paid_loss_net"}),
     "S39", f"{FAMILY}[1].default.context", "paid_loss_net is not a context the pack declares"),
    ("default-not-a-member", set_field(0, default={"term": "paid-loss"}),
     "S39", f"{FAMILY}[0].default.term", "paid-loss is not one of the family's members"),
    ("default-term-and-context", set_field(1, default={"term": "paid-loss", "context": "paid_loss_cash"}),
     "S39", f"{FAMILY}[1].default", "a default names a term or a context: one of them"),
    ("head-names-no-term", set_field(1, head_phrases=["paid loss", "indemnity"]),
     "S39", f"{FAMILY}[1].head_phrases[1]", "'indemnity' names no term"),
    ("head-of-two-families", set_field(1, head_phrases=["paid loss", "Premium"]),
     "S39", f"{FAMILY}[1].head_phrases[1]", "'Premium' heads terminology.term_families[0] too"),
    ("head-twice", set_field(1, head_phrases=["paid loss", "Paid  Loss"]),
     "S39", f"{FAMILY}[1].head_phrases[1]", "'Paid  Loss' is listed already"),
    ("head-blank", set_field(1, head_phrases=["paid loss", " "]), "S01", f"{FAMILY}[1].head_phrases[1]", "is a text"),
    ("head-without-a-word", set_field(1, head_phrases=["paid loss", "--"]),
     "S39", f"{FAMILY}[1].head_phrases[1]", "a head phrase holds at least one word"),
    ("no-head", set_field(1, head_phrases=[]),
     "S39", f"{FAMILY}[1].head_phrases", "a family names at least one head phrase"),
    ("id-twice", set_field(1, id="premium"),
     "S39", f"{FAMILY}[1].id", "'premium' is terminology.term_families[0]'s already"),
    ("id-not-a-slug", set_field(1, id="Paid Loss"),
     "S39", f"{FAMILY}[1].id", "'Paid Loss' is not an id"),
    ("stray-field", set_field(0, suggested="booked-premium"), "S01", f"{FAMILY}[0].suggested", ""),
    ("members-not-a-list", set_field(0, members="booked-premium"), "S01", f"{FAMILY}[0].members", ""),
    ("ambiguous-aliases-is-no-field", set_field(0, ambiguous_aliases=["booked premium"]), "S01", f"{FAMILY}[0].ambiguous_aliases", ""),
    ("collision-with-a-source-name", add_alias("claims premium", "reinstatement-premium"),
     "S40", "pack.yaml:terminology.aliases[17].phrase", "'claims premium', a phrase for a member of the term family premium, also reads as "
     "the source id 'claims' (pack.yaml:sources[1].id); the source label 'Claims' (pack.yaml:sources[1].label); "
     "the source phrase 'claims' (pack.yaml:terminology.aliases[7].phrase)"),
    ("collision-with-a-filter-phrase", add_alias("still open premium", "booked-premium"),
     "S40", "pack.yaml:terminology.aliases[17].phrase", "also reads as the filter phrase 'open' (pack.yaml:terminology.predicates[0].phrases[0]); "
     "the filter phrase 'still open' (pack.yaml:terminology.predicates[0].phrases[1])"),
    ("collision-with-a-filter-value", add_alias("gl premium", "certified-premium"),
     "S40", "pack.yaml:terminology.aliases[17].phrase", "also reads as the filter value 'GL' (pack.yaml:terminology.value_vocabularies[0].values[1])"),
]


@pytest.mark.parametrize("name,edit,rule,path,message", REFUSED, ids=[case[0] for case in REFUSED])
def test_a_declaration_the_checks_refuse_compiles_nothing(capsys, tmp_path, name, edit, rule, path, message):
    code, artifact, found = compiled(capsys, tmp_path, edit)
    assert code == 2 and not artifact, (code, artifact)
    assert any(r == rule and at == path and message in said for r, at, said in found), found
    assert not (tmp_path / "out").exists()


def test_a_collision_names_how_the_author_resolves_it_and_the_reworded_pack_compiles(capsys, tmp_path):
    code, _, found = compiled(capsys, tmp_path / "flagged", add_alias("claims premium", "reinstatement-premium"))
    (said,) = [message for rule, _, message in found if rule == "S40"]
    assert code == 2 and said.endswith("reword one of them, so they no longer overlap") and "ambiguous" not in said
    reworded = compiled(capsys, tmp_path / "reworded", add_alias("reinstated premium", "reinstatement-premium"))
    assert reworded[0] == 0 and not reworded[2]


def test_restoring_the_demo_clients_dropped_alias_is_refused_by_the_collision_check(capsys, tmp_path):
    """Acceptance 2's demo half: the alias Q3 dropped from the demo client's NNA family overlaps a sub-segment's name."""
    clients = tmp_path / "clients"
    shutil.copytree(ROOT / "clients" / "meridian", clients / "meridian", ignore=shutil.ignore_patterns("fixture", "baselines"))
    pack = clients / "meridian" / "pack.yaml"
    kept = "    - {phrase: finance nna, term: certified-nna}\n"
    pack.write_text(pack.read_text().replace(kept, kept + "    - {phrase: retail nna, term: branch-sales-nna}\n"))
    code = compiler.main(["--client", "meridian", "--clients", str(clients), "--out", str(tmp_path / "out")])
    found = [m.groups() for m in map(FINDING.match, capsys.readouterr().err.splitlines()) if m]
    assert code == 2 and not (tmp_path / "out").exists()
    assert any(rule == "S40" and "'retail nna'" in said and "Retail Investor" in said for rule, _, said in found), found


def test_a_head_phrase_may_name_a_term_with_no_figure_of_its_own(capsys, tmp_path):
    code, _, found = compiled(capsys, tmp_path)
    pack = yaml.safe_load((tmp_path / "clients" / SAMPLE / "pack.yaml").read_text())
    (head,) = [g for g in pack["glossary"] if g["id"] == "insured-value"]
    assert code == 0 and not found, found
    assert not [m for m in pack["measures"] if m["term"] == head["id"]]
    assert not [c for c in pack["contexts"] if c["term"] == head["id"]]
    assert not [m for m in pack["mappings"] if m["term"] == head["id"]]
    assert {"term": head["id"]} not in families(pack)[2]["members"]
    assert [c["id"] for c in pack["contexts"] if c["term"] == "opening-tiv"] == ["tiv"]


def test_an_alias_that_only_shares_a_word_with_another_phrase_is_not_a_collision(capsys, tmp_path):
    def near(pack):
        pack["terminology"]["predicates"].append({"phrases": ["gross of recoveries"], "column": "claims.claim.closed_on", "op": "is_null"})
    code, _, found = compiled(capsys, tmp_path, near)
    assert code == 0 and not found, found


def test_a_concepts_qualified_term_is_a_family_alias_the_collision_check_reads(capsys, tmp_path):
    def qualified(pack):
        pack["terminology"]["concepts"] = [{"id": "open_basis", "time_mode": "restated", "wordings": ["open"],
                                           "qualified_terms": [{"noun": "premium", "term": "certified-premium"}]}]
    code, _, found = compiled(capsys, tmp_path, qualified)
    assert code == 2 and [(rule, path) for rule, path, _ in found if rule == "S40"] == [
        ("S40", "pack.yaml:terminology.concepts[0].qualified_terms[0].noun")], found


def test_the_qualifying_words_of_an_alias_are_its_words_less_the_head_phrase():
    heads = [phrase_words("premium"), phrase_words("net premium")]
    assert qualifying_words(phrase_words("claims premium"), heads) == [("claims",)]
    assert qualifying_words(phrase_words("claims net premium"), heads) == [("claims",)]
    assert qualifying_words(phrase_words("premium booked late"), heads) == [("booked", "late")]
    assert qualifying_words(phrase_words("early premium booked"), heads) == [("early",), ("booked",)]
    assert qualifying_words(phrase_words("gwp"), heads) == [("gwp",)]
    assert qualifying_words(phrase_words("Premium"), heads) == []
    assert held_in(("b", "c"), ("a", "b", "c")) == 1 and held_in(("a", "c"), ("a", "b", "c")) == -1 and held_in((), ("a",)) == -1


def test_an_overlap_is_a_whole_run_of_words_either_way_and_never_the_head_phrase():
    others = [("the filter phrase", "p[0]", "Still Open"), ("the source phrase", "a[1]", "claims"),
              ("the filter phrase", "p[2]", "premium"), ("the filter value", "v[3]", "open late")]
    assert [o[1] for o in overlaps("open premium", ["premium"], others)] == ["p[0]", "v[3]"]
    assert [o[1] for o in overlaps("claims handling premium", ["premium"], others)] == ["a[1]"]
    assert overlaps("opening premium", ["premium"], others) == []
    assert overlaps("premium", ["premium"], others) == []


def test_an_open_item_and_a_term_map_carry_a_family_only_when_given():
    base = {"term": "x", "principal": "p", "compact": True, "definition": "", "steward": "", "data_sets": [], "defined_by": [],
            "contexts": [], "standards": []}
    assert "family" not in TermMap.model_validate(base).model_dump(exclude_unset=True)
    member = {"label": "Alpha", "id": "alpha", "definition": "A.", "kind": "term"}
    mapped = TermMap.model_validate({**base, "family": {"id": "f", "head_phrases": ["a"], "default": "alpha", "members": [member]}})
    assert mapped.model_dump(exclude_unset=True)["family"] == {"id": "f", "head_phrases": ["a"], "default": "alpha", "members": [member]}
    item = {"item": "term", "resolution": "default", "text": "a", "start": 0, "end": 1,
            "family": {"id": "f", "head_phrases": ["a"]}, "options": [{**member, "default_alias": True}]}
    package = {"arm": "treatment", "block": "", "sources": [], "units": [], "certified": {}, "in_window": [], "defines": {},
               "meta": {}, "withheld": [], "needed": [], "bindings": [], "open_items": [item]}
    assert ContextResponse.model_validate(package).model_dump()["open_items"][0] == item
    plain = {key: value for key, value in item.items() if key != "family"}
    assert "family" not in OpenItem.model_validate(plain).model_dump(exclude_unset=True)
    assert set(FamilyRef.model_json_schema()["properties"]) == {"id", "head_phrases", "default"}
    with pytest.raises(ValueError):
        OpenItem.model_validate({**item, "family": {"id": "f", "head_phrases": ["a"], "suggested": True}})


def test_asks_response_declares_the_bound_meanings_and_leaves_them_out_unless_given():
    schema = AskResponse.model_json_schema()
    assert "bound_meanings" in schema["properties"] and "bound_meanings" not in schema.get("required", [])
    bound = {"family": "f", "meaning": "Alpha", "term": "Alpha", "context": "Alpha, booked", "time_mode": "current",
             "scope": [{"kind": "filter", "label": "Line", "text": "GL"}, {"kind": "period", "label": "June 2025"}],
             "text": "Alpha; Line: GL; June 2025"}
    assert BoundMeaning.model_validate(bound).model_dump(exclude_unset=True) == bound
    with pytest.raises(ValueError):
        BoundMeaning.model_validate({**bound, "scope": [{"kind": "card", "label": "x"}]})
