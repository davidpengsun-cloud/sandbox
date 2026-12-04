"""Generic reading rules over a pack's own declarations (#707): names, aliases, grouping phrases, filter phrases and
the start of the year a year label names. Nothing here names a client, a term, a dimension or a value: each rule is tested on a synthetic
pack beside the demo client's own (tests/unit/test_reading_rules.py).

  meanings            the terms a name resolves to: the term an alias names, and every term whose name or alias ends in
                      the name's words (#707 requirement 2, map_term and the term item)
  grouping_options    the declared grouping dimensions an unread grouping word names: the one a declared phrase it spells
                      with other separators names, else those whose declared phrases or names hold it word-bounded as
                      the rules match a grouping phrase, hyphens and spaces alike (decision 20); never a description
  column_label        a column's business label for every reply: business name, else description, else its name
  filter_phrases      the declared filter phrases a query names (requirement 1, search)
  labelled_year_window  a year label's first and last day from the month the pack's labelled year starts in
                        (decision 19)
  declared_families   the term families the pack declares, from the compiled vocabulary (#709)
  family_headed       the declared family a phrase is a head phrase of
  family_choice       a family's members a person may read, in the pack's order, and its suggested default where the
                      person may read it: a hidden member is never a choice or the default
  family_member       the member of a declared family a bound context, or its term, is
  family_nouns        the terms that only head a declared family: a head phrase's term with no figure of its own
  said_as_a_word      whether a text holds a phrase as words of its own, not as letters inside a longer word
  heads_inside_words  the heads a question holds only inside a longer word: no bare mention of the family
  open_heads          the heads a question says on their own: not only as a member's noun or a repeat after one
  family_reading      the terms a question names, each such head read as the member the declaration gives
  family_defaulted    the heads a question names that read as their family's suggested default
  family_figures      the member terms a head's phrase stands for in a question
  family_siblings     the phrases that name the members of each declared family
  option_dependencies the options the pack declares valid only under some members of a family (#709 requirement 14)
  dependency_verdict  whether such an option is stated as conditional, listed as it was, or left out, for one reading
"""
from __future__ import annotations

import datetime
import re

from kge.compiler.vocabulary import WORD as WORD
from kge.compiler.vocabulary import phrase_words as phrase_words

FAMILY_KIND = "term_family"


def meanings(phrase: str, names: dict[str, list[str]]) -> list[dict]:
    """The terms a name resolves to, by the pack's own names and aliases alone, case folded. names: each readable
    term's name and its aliases. A term is the phrase's own when the phrase is its name or one of its aliases (an
    alias's term is the default the alias binds: default_alias); and a term is a further meaning when its name or one
    of its aliases ends in the phrase's words and is longer than it. A phrase that names no term and ends none
    resolves to nothing. The phrase's own terms come first, then the others by name."""
    asked = phrase_words(phrase)
    if not asked:
        return []
    found: dict[str, dict] = {}
    for name, aliases in names.items():
        alias = any(phrase_words(a) == asked for a in aliases)
        own = alias or phrase_words(name) == asked
        ends = any(len(words) > len(asked) and words[-len(asked):] == asked
                   for words in map(phrase_words, (name, *aliases)))
        if own or ends:
            found[name] = {"term": name, "default_alias": alias, "named": own}
    return sorted(found.values(), key=lambda item: (not item["named"], item["term"].casefold()))


def spaced(text: str) -> str:
    """A phrase with its hyphens read as spaces, case folded: day-part and day part alike."""
    return " ".join(phrase_words(text))


def joined(text: str) -> str:
    """A phrase with no separators at all, case folded: day-part, day part and daypart alike."""
    return "".join(phrase_words(text))


def word_in(word: str, phrase: str) -> bool:
    """Whether word stands in phrase as whole words, as the rules match a grouping phrase in a question
    (r"\b" + phrase + r"\b"), with hyphens and spaces alike."""
    return bool(spaced(word)) and re.search(r"\b" + re.escape(spaced(word)) + r"\b", spaced(phrase)) is not None


def grouping_options(word: str, phrases: dict[str, str], labels: dict[str, str], operator: str = "",
                     names: dict[str, str] | None = None) -> list[dict]:
    """The declared grouping dimensions an unread grouping word names (decision 20). phrases: each declared grouping
    phrase and the dimension it groups by; labels: each dimension's label, shown and never matched; operator: the
    grouping word before it (by); names: each dimension's declared name, where the pack gives one.

    A declared phrase or name the words spell with other separators (day part or daypart for a declared day-part,
    with or without the operator) names its dimension alone. Otherwise every dimension one of whose declared phrases,
    or whose declared name, holds the words as whole words, hyphens and spaces alike. One option a dimension, with its
    label and its declared phrases, by label."""
    names = names or {}
    said = {joined(word), joined(f"{operator} {word}")} - {""}
    declared = {**{p: d for p, d in phrases.items()}, **{n: d for d, n in names.items() if n and d in phrases.values()}}
    spelled = {dimension for phrase, dimension in declared.items() if joined(phrase) in said}
    found = spelled or {dimension for phrase, dimension in declared.items() if word_in(word, phrase)}
    options = []
    for dimension in found:
        own = sorted({p for p, d in phrases.items() if d == dimension})
        options.append({"dimension": dimension, "label": labels.get(dimension) or (own[0] if own else dimension),
                        "phrases": own})
    return sorted(options, key=lambda option: (option["label"].casefold(), option["dimension"]))


def column_label(column: str, business: dict[str, str], descriptions: dict[str, str]) -> str:
    """A column's business label, one rule for every reply: the pack's business name for it, else its catalogue
    description, else its bare name."""
    return business.get(column) or descriptions.get(column) or column.rsplit(".", 1)[-1]


def filter_phrases(query: str, rows: list[dict]) -> list[dict]:
    """The declared filter phrases a query names: each row is {phrase, column, value}; a phrase matches when its words
    are the query's (score 1), or one holds the other's words in order (.9). The best match of each row's phrase."""
    asked = " ".join(phrase_words(query))
    if not asked:
        return []
    hits = []
    for row in rows:
        said = " ".join(phrase_words(row["phrase"]))
        if not said:
            continue
        if said == asked:
            score = 1.0
        elif f" {said} " in f" {asked} " or f" {asked} " in f" {said} ":
            score = .9
        else:
            continue
        hits.append({**row, "score": score})
    return hits


def labelled_year_window(value: str, start_month: int) -> tuple[datetime.date, datetime.date]:
    """A year label's first and last day, from the month the pack's labelled year starts in (its calendar whose quarters
    carry an FY label). value is the label as the parser gives it: FY25, FY2025 or 2025. A year that starts in January
    is its calendar year; one that starts later is named for the calendar year it ends in, as a quarter label is
    (FY26-Q1 on a year from April is 2025-Q2)."""
    digits = str(value).upper().removeprefix("FY")
    year = 2000 + int(digits) if len(digits) == 2 else int(digits)
    first = datetime.date(year - (start_month > 1), start_month, 1)
    after = datetime.date(first.year + 1, first.month, 1)
    return first, after - datetime.timedelta(days=1)


def declared_families(vocabulary) -> list[dict]:
    """The term families the pack declares, in its order: the params of the compiled vocabulary's term_family entries
    ({kind, params} rows). A pack that declares none gives none, and nothing else reads as a family."""
    return [row["params"] for row in vocabulary or () if row.get("kind") == FAMILY_KIND]


def family_headed(phrase: str, families: list[dict]) -> dict | None:
    """The declared family phrase is a head phrase of, by its words, case folded; None for any other phrase."""
    asked = phrase_words(phrase)
    if not asked:
        return None
    return next((f for f in families if any(phrase_words(h) == asked for h in f.get("head_phrases") or ())), None)


def family_choice(family: dict, terms: set[str], contexts: set[str]) -> dict:
    """{members, default}: the family's members a person may read, in the pack's order, and the id of its suggested
    default, None where the pack declares none or the person may not read it. terms: the names of the terms the person
    may read; contexts: the ids of the contexts in units they may read. A term member is readable by its term's name,
    a context member by its own id: a hidden member is never a choice or the default."""
    members = [m for m in family.get("members") or ()
               if (m["term"] in terms if m["kind"] == "term" else m["id"] in contexts)]
    default = family.get("default")
    shown = default is not None and any((m["kind"], m["id"]) == (default["kind"], default["id"]) for m in members)
    return {"members": members, "default": default["id"] if shown else None}


def family_member(families: list[dict], term: str, context: str | None = None) -> tuple[dict, dict] | None:
    """(family, member) for a bound meaning: the declared family that holds the context as a member, else the one that
    holds its term; None where no declared family holds either. term is the term's name, context the context's id."""
    for kind, key, field in (("context", context, "id"), ("term", term, "term")):
        for family in families:
            for member in family.get("members") or ():
                if key is not None and member["kind"] == kind and member[field] == key:
                    return family, member
    return None


def family_nouns(families: list[dict], aliases: dict[str, str], terms, figured) -> dict[str, dict]:
    """{term: {family, members, default}} for each term that only heads a declared family: the term a head phrase names
    (as an alias, else as a term's own name) where it is no member of the family and has no figure of its own
    (figured(term) is false). members: the names of the members' terms, in the pack's order; default: the name of the
    suggested default's term (for a default that is a context, the term it belongs to, so the choice among that term's
    contexts stays the question's), None where the pack declares none. Such a term is the family's noun: what it
    measures is read from the declaration. A head phrase that names a member, or a term with a figure, is not here, so the pack's
    own alias still says what it binds."""
    known = set(terms)
    named = {phrase_words(t): t for t in known}
    by_phrase = {phrase_words(p): t for p, t in aliases.items() if t in known}
    out: dict[str, dict] = {}
    for family in families:
        members = tuple(dict.fromkeys(m["term"] for m in family.get("members") or ()))
        default = family.get("default")
        chosen = next((m["term"] for m in family.get("members") or ()
                       if default and (m["kind"], m["id"]) == (default["kind"], default["id"])), None)
        for phrase in family.get("head_phrases") or ():
            words = phrase_words(phrase)
            term = by_phrase.get(words) or named.get(words)
            if term is None or term in members or term in out or figured(term):
                continue
            out[term] = {"family": family["id"], "members": members, "default": chosen}
    return out


def said_as_a_word(phrases, text: str) -> bool:
    """Whether text holds one of phrases as words of its own, case folded, a plural s allowed: never as a run of
    letters inside a longer word, such as a column's or a code's name that happens to spell it."""
    folded = text.casefold()
    return any(re.search(r"(?<!\w)" + re.escape(phrase.casefold()) + r"s?(?!\w)", folded) for phrase in phrases if phrase)


def heads_inside_words(found, nouns: dict[str, dict], aliases: dict[str, str], text: str) -> set[str]:
    """The terms among found that only head a family (family_nouns) and that text never says as a word: each was read
    from letters inside a longer word alone, by none of its own name or the phrases that name it standing as words.
    Such a head is no bare mention of its family."""
    return {term for term in found if term in nouns
            and not said_as_a_word((term, *(phrase for phrase, target in aliases.items() if target == term)), text)}


def family_reading(found: list[str], nouns: dict[str, dict], definitional: bool = False, inside=(), bare=()) -> list[str]:
    """The terms a question names, each term that only heads a family (family_nouns) read by its declaration: left out
    where the question names a member of its family and the head is not one of bare (open_heads: said on its own, not
    only as a member's noun or a repeat of it), its noun then being the member's; else replaced, in place, by the
    family's suggested default, unless the question asks what the term means (definitional), the pack declares no
    default, or the head is one of inside (heads_inside_words: read only from letters inside a longer word, so no bare
    mention of the family), where it stays. Every other term is kept, in order, once."""
    swapped = {head: default for default, head in family_defaulted(found, nouns, definitional, inside, bare).items()}
    out: list[str] = []
    for term in found:
        noun = nouns.get(term)
        if noun is not None and term not in swapped and term not in bare and any(other in noun["members"] for other in found):
            continue
        term = swapped.get(term, term)
        if term not in out:
            out.append(term)
    return out


def family_defaulted(found: list[str], nouns: dict[str, dict], definitional: bool = False, inside=(), bare=()) -> dict[str, str]:
    """{default: head} for each head among found that family_reading reads as its family's suggested default: a bare
    mention (one of bare, or a head beside no member of its family), not inside a longer word, in a question that does
    not ask what it means, of a family that declares a default."""
    return {noun["default"]: term for term in found if (noun := nouns.get(term)) is not None
            and (term in bare or not any(other in noun["members"] for other in found))
            and not definitional and noun["default"] is not None and term not in inside}


REPEAT_GAP = re.compile(r"(?:\s|,|\b(?:for|in|during|on|at|of|the|and|with|by)\b)*", re.I)
"""What may stand between a member and a repeat of its family's noun, once the read evidence is blanked out."""


def open_heads(text: str, heads: dict[str, tuple[str, ...]], members: list[tuple[int, int]], evidence) -> set[str]:
    """The heads among heads ({term: the phrases that say it}) that text says on their own: some mention of one, as a
    word of its own (a plural s allowed), overlaps none of members (the spans that read a member of its family: a
    member's phrase, or the noun a member's qualifier reads), and is no repeat of the member before it. A repeat follows
    a member with read evidence alone between them (evidence: the spans of the periods, filters, groupings and
    operations the question reads, at least one) beside REPEAT_GAP's words; a mention that comes first, one a comparison
    or any other word joins to the member, or one an unread qualifier sits on is said on its own."""
    folded = text.casefold()
    out = set()
    for term, phrases in heads.items():
        for phrase in phrases:
            for said in re.finditer(r"(?<!\w)" + re.escape(phrase.casefold()) + r"s?(?!\w)", folded):
                if any(start < said.end() and said.start() < end for start, end in members):
                    continue
                before = max((end for _, end in members if end <= said.start()), default=None)
                gap = list(folded[before:said.start()]) if before is not None else None
                read = [(max(s, before), min(e, said.start())) for s, e in evidence
                        if before is not None and s < said.start() and before < e]
                for start, end in read:
                    gap[start - before:end - before] = " " * (end - start)
                if gap is None or not read or not REPEAT_GAP.fullmatch("".join(gap)):
                    out.add(term)
    return out


def family_figures(term: str, nouns: dict[str, dict], found=(), alone=()) -> tuple[str, ...]:
    """The terms whose figures a phrase for term names in a question that names found: for a term that only heads a
    family, its suggested default where the question says the head on its own (alone, open_heads) and the pack declares
    one, else its members among found, else that default; for any other term, itself."""
    noun = nouns.get(term)
    if noun is None:
        return (term,)
    if term in alone and noun["default"] is not None:
        return (noun["default"],)
    said = tuple(m for m in noun["members"] if m in found)
    return said or ((noun["default"],) if noun["default"] is not None else ())


def family_siblings(families: list[dict], aliases: dict[str, str], terms=()) -> list[dict[str, str]]:
    """For each declared family, {phrase: term} of the phrases that name its members' terms, case folded: each member
    term's own name and every alias the pack declares for it. Two of one family's phrases that end in the same noun are
    sibling readings of it: what "X versus Y <noun>" is read from."""
    out = []
    for family in families:
        members = {m["term"] for m in family.get("members") or ()}
        phrases = {t.casefold(): t for t in terms if t in members}
        phrases.update({p.casefold(): t for p, t in aliases.items() if t in members})
        out.append(phrases)
    return out


GROUPING = "grouping"
"""The kind of a dependency's option that is a column a grouping phrase groups by."""


def option_dependencies(families: list[dict]) -> dict[tuple[str, str], dict]:
    """{(kind, key): {family, only_under}} for each option the pack declares valid only under some members of a family
    (a family entry's dependencies, which the compiler's S41 has checked): kind term or context with the member's id,
    or grouping with the column; family: the id of the family that declares it; only_under: the (kind, id) of that
    family's members the option holds under. A pack that declares none gives {}."""
    out: dict[tuple[str, str], dict] = {}
    for family in families:
        for dependency in family.get("dependencies") or ():
            option = dependency["option"]
            key = (GROUPING, option["column"]) if option["kind"] == GROUPING else (option["kind"], option["id"])
            out[key] = {"family": family["id"], "only_under": tuple((m["kind"], m["id"]) for m in dependency["only_under"])}
    return out


def dependency_verdict(dependency: dict | None, open_options: dict[str, dict], settled: dict[str, set]) -> dict | bool | None:
    """What one reading of a question says of an option with a declared dependency ({family, only_under}, None for an
    option with none). open_options: {family id: {(kind, id) of each member the person may pick: its option's id}} for
    the families the question leaves open; settled: {family id: the (kind, id) of the members the question itself
    binds} for the families it names and settles.

      None   the option is listed as it was: it has no dependency, or the question does not name the family
      {family, options}
             the family is open: the option holds only once the pick is one of these options, by id, in the order the
             family lists them
      False  the option is left out: the family is open and the person may pick no member it holds under, or the
             question settles the family on a member it does not hold under (every one of them, where it binds several)
    """
    if dependency is None:
        return None
    family = dependency["family"]
    if family in open_options:
        ids = [option for member, option in open_options[family].items() if member in dependency["only_under"]]
        return {"family": family, "options": ids} if ids else False
    if settled.get(family):
        return None if settled[family] <= set(dependency["only_under"]) else False
    return None
