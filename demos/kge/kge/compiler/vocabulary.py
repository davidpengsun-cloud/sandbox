"""The question parser's vocabulary beyond its aliases, as a pack's terminology gives it (meta-model 1.2): the closed
set the platform knows, which the compiler checks a pack against (S29), and the Vocabulary rows it emits.

  intents             the phrases that mark a question's intent, each intent once (INTENTS)
  value_vocabularies  a column's values: those listed, or a code of a pattern the platform knows (PATTERNS)
  predicates          a condition a phrase sets on a column, by an operator the platform knows (OPS): in or not_in, with values,
                      names a group of two or more values, all text or all numbers, each once
  functional_mailboxes
                      the local parts of the mailboxes that name a function, not a person (MAILBOX), in lower case
                      as the privacy rules compare them

kge/semantics/vocabulary.py turns them into the patterns the runtime's parser reads, and a predicate's operator into what the
planner writes (kge/services/ask/engine/core.py plan_unit). A pack gives words, never a regular expression: a value pattern is a code the
platform names. Names no client.

Term families (meta-model 1.7, #709) travel as Vocabulary entries too (family_entries): a pack's terminology.term_families
declares which head phrases name several meanings, the members a person chooses among (terms or contexts) and the
suggested default. family_aliases gives the phrases the pack declares for a
family's members, and overlaps the filter and segment phrases and source names one of them shares its qualifying words
with: the compiler's collision check (S40) reads both. A family may also declare option dependencies (dependencies):
an option of another item, a member of another family or a column a grouping phrase groups by, that holds only under
some of the family's members (S41). They travel in the family's entry, and only where the pack declares one.
"""
from __future__ import annotations

import re

PATTERNS = {"upper_2": "[A-Z]{2}", "upper_2_3": "[A-Z]{2,3}", "upper_4_plus": "[A-Z]{4,}", "upper_letter": "[A-Z]"}
OPS = {"eq": "=", "ne": "<>", "gt": ">", "lt": "<", "ge": ">=", "le": "<=", "is_null": "IS NULL",
       "is_not_null": "IS NOT NULL", "is_true": "= TRUE", "in": "IN", "not_in": "NOT IN",
       "contains": "CONTAINS", "starts_with": "STARTS WITH"}
NEEDS_VALUE = ("eq", "ne", "gt", "lt", "ge", "le", "contains", "starts_with")
NEEDS_VALUES = ("in", "not_in")
INTENTS = ("definitional", "count", "avg")
MAILBOX = re.compile(r"[a-z0-9][a-z0-9._+-]*")
KINDS = ("intent", "value", "predicate", "mailbox", "code_name_pair", "measure_options", "derived_measure", "moving_average", "count_metric", "join_options", "calendar_options", "band_options", "term_family")
AGGREGATION_CHOICES = ("sum", "count", "avg", "min", "max", "median")
ARITHMETIC = ("ratio", "difference", "percent_change", "share")
JOIN_TYPES = ("inner", "left", "right", "full")
JOIN_CARDINALITIES = ("one-to-one", "one-to-many")
DEFAULT_MOVING_AVERAGE_LENGTHS = (2, 3, 6, 12)
ALIAS_KINDS = ("term", "source", "candidate", "group_by", "entity", "time_mode", "period", "column", "column_wording", "sources")
MEMBER_KINDS = ("term", "context")
OPTION_KINDS = (*MEMBER_KINDS, "group_by")
"""What a dependency's option may name: a member of another family (a term or a context), or the column a declared
grouping phrase groups by."""
WORD = re.compile(r"[^\W_]+")


def phrase_words(text) -> tuple[str, ...]:
    """A phrase's words, case folded: how a family's head phrases, its members' aliases and the phrases they may overlap
    are compared, as kge/semantics/readingrules.py compares phrases at run time."""
    return tuple(WORD.findall(str(text or "").casefold()))


def member_kind(member: dict) -> str | None:
    """Whether a family member, or its default, names a term or a context; None unless it names exactly one."""
    named = [kind for kind in MEMBER_KINDS if kind in member]
    return named[0] if len(named) == 1 else None


def option_kind(option: dict) -> str | None:
    """Whether a dependency's option names a term, a context or a group_by column; None unless it names exactly one."""
    named = [kind for kind in OPTION_KINDS if kind in option]
    return named[0] if len(named) == 1 else None


def dependency_chain(start, edges: dict) -> list | None:
    """The chain of dependencies that leads from start back to start, [start, ..., start], over edges ({a family: the
    families its members' dependencies name}); None where none does. Each family is tried once, so a chain is found in
    time linear in the edges."""
    seen, stack = set(), [(start, [start])]
    while stack:
        at, path = stack.pop()
        for other in edges.get(at, ()):
            if other == start:
                return [*path, start]
            if other not in seen:
                seen.add(other)
                stack.append((other, [*path, other]))
    return None


def held_in(words: tuple[str, ...], within: tuple[str, ...]) -> int:
    """Where words stand in within as whole words in order, or -1."""
    if not words or len(words) > len(within):
        return -1
    return next((i for i in range(len(within) - len(words) + 1) if within[i:i + len(words)] == words), -1)


def qualifying_words(alias: tuple[str, ...], heads: list[tuple[str, ...]]) -> list[tuple[str, ...]]:
    """An alias's words less the family's head phrase it holds, the longest first: the runs of words before and after
    it. An alias that holds no head phrase qualifies with all its words; one that is a head phrase, with none."""
    for head in sorted(heads, key=len, reverse=True):
        at = held_in(head, alias)
        if at >= 0:
            return [run for run in (alias[:at], alias[at + len(head):]) if run]
    return [alias] if alias else []


def family_terms(family: dict, contexts: dict[str, dict]) -> set[str]:
    """The ids of the terms a family's members are: a term member's own, and the term a context member belongs to."""
    out = set()
    for member in family.get("members") or ():
        kind = member_kind(member)
        if kind == "term":
            out.add(member["term"])
        elif kind == "context" and member["context"] in contexts:
            out.add(contexts[member["context"]]["term"])
    return out


def family_aliases(family: dict, pack: dict):
    """(where, phrase) of each phrase the pack declares for one of the family's members, a concept's wordings and
    qualified terms expanded as alias_declarations expands them; a head phrase of the family is no alias of it."""
    contexts = {c["id"]: c for c in pack.get("contexts") or ()}
    terms = family_terms(family, contexts)
    heads = {phrase_words(h) for h in family.get("head_phrases") or ()}
    for _, phrase_at, alias in alias_declarations(pack["terminology"]):
        if alias.get("term") in terms and phrase_words(alias["phrase"]) and phrase_words(alias["phrase"]) not in heads:
            yield phrase_at, alias["phrase"]


def overlap_phrases(pack: dict):
    """(what, where, phrase) of every phrase a family alias may overlap: the filter and segment phrases (a predicate's
    phrases, a code's declared name, a value vocabulary's listed values) and the source names (a source's id and label,
    and each phrase that names a source or a set of them)."""
    terminology = pack["terminology"]
    for i, predicate in enumerate(terminology.get("predicates") or ()):
        for j, phrase in enumerate(predicate.get("phrases") or ()):
            yield "the filter phrase", f"terminology.predicates[{i}].phrases[{j}]", phrase
    for i, pair in enumerate(terminology.get("code_name_pairs") or ()):
        for j, member in enumerate(pair.get("members") or ()):
            yield "the declared name", f"terminology.code_name_pairs[{i}].members[{j}].name", member["name"]
    for i, values in enumerate(terminology.get("value_vocabularies") or ()):
        for j, value in enumerate(values.get("values") or ()):
            yield "the filter value", f"terminology.value_vocabularies[{i}].values[{j}]", value
    for i, source in enumerate(pack.get("sources") or ()):
        yield "the source id", f"sources[{i}].id", source["id"]
        yield "the source label", f"sources[{i}].label", source["label"]
    for at, phrase_at, alias in alias_declarations(terminology):
        if "source" in alias or "sources" in alias:
            yield "the source phrase", phrase_at, alias["phrase"]


def overlaps(alias: str, heads: list[str], others) -> list[tuple[str, str, str]]:
    """The (what, where, phrase) among others that a family alias overlaps: its qualifying words (qualifying_words)
    stand whole and in order inside the other phrase, or the other phrase stands whole inside them. Two phrases that
    only share one word of several, neither holding the other's run of words, do not overlap."""
    runs = qualifying_words(phrase_words(alias), [phrase_words(h) for h in heads])
    out = []
    for what, where, phrase in others:
        other = phrase_words(phrase)
        if other and any(held_in(run, other) >= 0 or held_in(other, run) >= 0 for run in runs):
            out.append((what, where, phrase))
    return out


def band_entries(pack: dict) -> list[dict]:
    """Range declarations travel through the existing extensible vocabulary."""
    return [{'id': 'band-options:' + band['id'], 'kind': 'band_options', 'ordinal': n, 'params': dict(band)}
            for n, band in enumerate(pack.get('banded_dimensions', ()), 1)]


def join_entries(pack: dict) -> list[dict]:
    """Join contracts share the existing extensible vocabulary without changing graph record fields."""
    return [{"id": "join-options:" + join["id"], "kind": "join_options", "ordinal": n,
             "params": {"join": join["id"], **{k: join[k] for k in ("type", "validity_window", "cardinality") if k in join}}}
            for n, join in enumerate(pack.get("joins", []), 1)
            if any(k in join for k in ("type", "validity_window", "cardinality"))]


def alias_declarations(terminology: dict):
    """Every phrase's single target, with its declaration and wording locations.

    A concept declares its target once and gives all the wordings that name it.
    Expanding it here gives the existing Alias graph the same complete vocabulary
    as individual aliases, without a second parser or a new graph node type.
    """
    for i, alias in enumerate(terminology.get("aliases") or []):
        at = f"terminology.aliases[{i}]"
        yield at, at + ".phrase", alias
    for i, concept in enumerate(terminology.get("concepts") or []):
        at = f"terminology.concepts[{i}]"
        target = {kind: concept[kind] for kind in ALIAS_KINDS if kind in concept}
        for j, phrase in enumerate(concept["wordings"]):
            yield at, f"{at}.wordings[{j}]", {"phrase": phrase, **target}
        for j, qualified in enumerate(concept.get("qualified_terms", ())):
            qualified_at = f"{at}.qualified_terms[{j}]"
            if not qualified["noun"].strip():
                continue
            for phrase in concept["wordings"]:
                yield qualified_at, qualified_at + ".noun", {
                    "phrase": phrase.strip() + " " + qualified["noun"].strip(), "term": qualified["term"]}


def alias_entries(terminology: dict) -> list[dict]:
    """The expanded Alias rows in deterministic declaration order."""
    return [alias for _, _, alias in alias_declarations(terminology)]


def entries(terminology: dict, measures=()) -> list[dict]:
    """Terminology and per-measure window policies as Vocabulary entries.

    Window policies have measure-based names, independent of terminology ordinals.
    """
    out = []
    for kind, slot in (("intent", "intents"), ("value", "value_vocabularies"), ("predicate", "predicates"), ("code_name_pair", "code_name_pairs")):
        out += [{"id": f"{kind}-{n}", "kind": kind, "params": dict(x), "ordinal": n} for n, x in enumerate(terminology.get(slot) or [], 1)]
    out += [{"id": f"mailbox-{n}", "kind": "mailbox", "params": {"mailbox": m}, "ordinal": n}
            for n, m in enumerate(terminology.get("functional_mailboxes") or [], 1)]
    out += [{"id": "moving-average:" + m["id"], "kind": "moving_average",
             "params": {"measure": m["id"], "lengths": m["moving_average_lengths"]}, "ordinal": n}
            for n, m in enumerate(measures, 1) if "moving_average_lengths" in m]
    return out


def family_entries(pack: dict) -> list[dict]:
    """Each declared term family as a Vocabulary entry the runtime reads with the rest of the vocabulary (meta-model
    1.7): its id and head phrases, its members in the pack's order (a term by its name, which keys it in the graph,
    and its id; a context by its id, its label and its term's name) and the suggested default where one is declared.
    Where the family declares dependencies, each as {option, only_under}: the option a member of another family (its
    kind and id) or a grouping column (kind grouping, column), and the kinds and ids of the members it holds under; a
    family that declares none has no such key, so its entry is the one it had. S39 and S41 have checked every
    reference."""
    names = {g["id"]: g["name"] for g in pack.get("glossary", [])}
    contexts = {c["id"]: c for c in pack.get("contexts") or ()}

    def member(m: dict) -> dict:
        if "term" in m:
            return {"kind": "term", "id": m["term"], "term": names[m["term"]]}
        context = contexts[m["context"]]
        return {"kind": "context", "id": context["id"], "label": context["label"], "term": names[context["term"]]}

    def reference(m: dict) -> dict:
        return {key: value for key, value in member(m).items() if key in ("kind", "id")}

    def option(o: dict) -> dict:
        return {"kind": "grouping", "column": o["group_by"]} if "group_by" in o else reference(o)
    out = []
    for n, family in enumerate((pack.get("terminology") or {}).get("term_families") or (), 1):
        params = {"id": family["id"], "head_phrases": [h.strip() for h in family["head_phrases"]],
                  "members": [member(m) for m in family["members"]]}
        if family.get("default"):
            params["default"] = {key: value for key, value in member(family["default"]).items() if key in ("kind", "id")}
        if family.get("dependencies"):
            params["dependencies"] = [{"option": option(d["option"]), "only_under": [reference(m) for m in d["only_under"]]}
                                      for d in family["dependencies"]]
        out.append({"id": "term-family:" + family["id"], "kind": "term_family", "ordinal": n, "params": params})
    return out


def measure_entries(pack: dict) -> list[dict]:
    """Optional measure declarations use stable Vocabulary ids without moving terminology entries."""
    names = {g["id"]: g["name"] for g in pack.get("glossary", [])}
    out = [{"id": "measure-options:" + m["id"], "kind": "measure_options", "ordinal": n,
            "params": {"measure": m["id"], **{k: m[k] for k in ('aggregations', 'empty') if k in m}}}
           for n, m in enumerate(pack.get("measures", []), 1) if "aggregations" in m or "empty" in m]
    out += [{"id": "derived-measure:" + m["id"], "kind": "derived_measure", "ordinal": n,
             "params": {**m, "label": names[m["term"]]}}
            for n, m in enumerate(pack.get("derived_measures", []), 1)]
    out += [{"id": "count-metric:" + m["id"], "kind": "count_metric", "ordinal": n,
             "params": {**m, "label": names[m["term"]]}}
            for n, m in enumerate(pack.get("count_metrics", []), 1)]
    return out


def calendar_entries(pack: dict) -> list[dict]:
    """Calendar policies travel through the existing extensible vocabulary on every graph adapter."""
    return [{'id': 'calendar-options:' + c['id'], 'kind': 'calendar_options', 'ordinal': n,
             'params': {'calendar': c['id'], **{k: c[k] for k in ('week_start', 'spine') if k in c}}}
            for n, c in enumerate(pack.get('calendars', []), 1) if 'week_start' in c or 'spine' in c]
