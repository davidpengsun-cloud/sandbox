"""The readable answer of every behaviour: answer_text, worded by a template from the answer's own fields.

A combined answer brings its own text (kge/services/ask/engine/combined.py, phrase: the template, or a model's wording
that passed the number and citation checks). Every other answer is worded here, by code, after it has run, and never by
a model: phrased_by is "template". The answer is otherwise unchanged, so whatever reads the engine's dicts (the A/B
harness, the margin, parity) reads what it read before.

What the text says, by behaviour:

  a figure       its value as the answer holds it, unrounded; its currency, where the query does not count; the term
                 and the column; the period; and a [n] marker for each citation it is bound to
  parts or sums  each unit's value, the total where the answer adds them, and the reason it gives
  a definition   what is cited, each with its marker where the answer numbers its citations, and what is not cited
  a refusal      what was refused and why; role guidance for access, identity and privacy refusals, never by name
  an abstention  what is missing

No text names a unit the caller may not read, nor a qualified table or column of such a unit, nor a snake_case one
only such a unit holds: each is withheld by Hidden.withheld wherever an answer's own reason would name one. Every number in a text is one the answer holds, and every
[n] one of its citations (stray_numbers, bad_markers: the checks the tests hold every answer to).
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from kge.services.ask.engine.combined import names, numbers
from kge.services.ask.engine.difference import worded as difference_text
from kge.services.ask.engine.question import CATALOGUE_ABSTENTION, parse
from kge.services.ask.engine.reading import currency_of, group_phrase, grouped, period_of, term_of

TEMPLATE = "template"
WITHHELD = "(withheld)"
MARKER = re.compile(r"\[(\d+)\]")
DOC_EDGE = r"(?<![\w-]){}(?![\w-])"
NAME_EDGE = r"(?<![\w-]){}(?![\w-])"
UNREADABLE = r"may not read [\w-]+(?:(?:\s*,\s*|\s+and\s+)[\w-]+)*"


@lru_cache(maxsize=8192)
def edge(template: str, value: str, flags: int = 0) -> re.Pattern:
    """The compiled pattern for value at a word edge (DOC_EDGE or NAME_EDGE), compiled once per value: a catalogue
    names more columns than re's own cache of 512 holds, so withholding them one re.sub at a time recompiled every
    pattern on every answer. Only the catalogue's names and documents come here; a question's own values never do, so
    the cache does not grow with what people ask."""
    return re.compile(template.format(re.escape(value)), flags)

STEWARD = "Ask the data steward if it should be answerable."
OWNER = "Ask the business team that owns that data if you need access."
IDENTITY = "Ask the business team that manages your access for an identity that may ask questions."
POLICY = "The data steward can explain the policy that governs it."
ROUTED = "The data steward reviews it from the queue."

FIGURES = ("figure",)
SUMS = ("sum_with_verdict", "sum_without_verdict", "parts_with_reason")
DEFINITIONS = ("cite", "cite_certified", "glossary_definition")
REFUSALS = ("refuse", "blocked_access")
ABSTENTIONS = ("abstain", "abstain_route_steward", "abstain_with_reason")
BEHAVIOURS = ("clarify", "combined", *FIGURES, *SUMS, *DEFINITIONS, *REFUSALS, *ABSTENTIONS)


CERTIFIED_LABEL = "Certified: "
AI_GENERATED_LABEL = "AI-Generated: "
LABELS = {"certified": CERTIFIED_LABEL, "ai_generated": AI_GENERATED_LABEL}
DECLINES = ("clarify", *REFUSALS, *ABSTENTIONS)


def worded(a: dict, e) -> dict:
    """State the checked exclusion's null policy in every answer presentation; an answer's text begins with its label,
    Certified or AI-Generated, and a decline's with neither. An answer already worded is worded from its text without
    its label, so its path reads as the first wording's did."""
    from kge.semantics.filtergrammar import exclusion
    from kge.semantics.plan import QueryPlan
    label = LABELS.get(a.get('answer_mode'))
    if label and (a.get('answer_text') or '').startswith(label):
        a = {**a, 'answer_text': a['answer_text'].removeprefix(label)}
    out = _worded(a, e)
    history = out.get('history') or []
    raw = history[-1].get('plan') if history else None
    if isinstance(raw, dict) and raw.get('schema') == 'query-plan/v1' and out.get('behaviour') in FIGURES + SUMS + ('combined',):
        plan = QueryPlan.model_validate(raw)
        if any(exclusion(node) is not None for node in plan.nodes()):
            notice = 'Rows with no value in an excluded column are kept by that exclusion; other requested filters still apply.'
            if notice not in out['answer_text']:
                out['answer_text'] += '\n' + notice
    return labelled(out)


def labelled(out: dict) -> dict:
    """The answer with its text begun by its label, Certified or AI-Generated, per its answer_mode: once, and never on a
    decline. Every path that serves a figure (/ask, /answer, /agent) labels it here."""
    label = LABELS.get(out.get('answer_mode'))
    if (label and out.get('answer_text') and out.get('behaviour') not in DECLINES
            and not out['answer_text'].startswith(tuple(LABELS.values()))):
        out = {**out, 'answer_text': label + out['answer_text']}
    return out


def _worded(a: dict, e) -> dict:
    """The answer with its answer_text and phrased_by: its own where it has them (a combined answer's), else the template's.
    e: the Engine that answered, for the units' labels and what the caller may read."""
    from kge.services.ask.engine.contextpath import build_graph_path
    from kge.services.ask.engine.path import build_path
    if a.get("answer_text") and "certified_definitions" in a:
        out = dict(a)
        out["path"] = build_path(e, out)
        out["graph_path"] = build_graph_path(e, out)
        out.pop("_skipped_runtimes", None)
        return out
    hidden = Hidden.of(e, a.get("principal") or "")
    definitions = a["certified_definitions"] if (a.get("difference") or {}).get("rows") is not None else certified_definitions(a, e)
    if definitions:
        protected = [a.get("question"), a.get("term")]
        safe = [{**d, "definition": hidden.withheld(d["definition"], protected)} for d in definitions]
        a = {**a, "certified_definitions": safe}
        if a.get("definition"):
            a = {**a, "definition": hidden.withheld(a["definition"], protected)}
        if any(d["definition"] != original["definition"] for d, original in zip(safe, definitions)):
            reason = "Some certified definition details are (withheld) because they name data you may not read."
            a = {**a, "reason": ((a.get("reason") or "") + " " + reason).strip()}
    protected = protected_values(a)
    if a.get("difference"):
        a = {**a, "difference": withheld_all(a["difference"], hidden, [*protected, *(a.get("terms") or [])])}
    if a.get("reason"):
        a = {**a, "reason": hidden.withheld(a["reason"], protected)}
    if a.get("answer_text"):
        explanation = definition_lines(a)
        provenance = outside_sources(a)
        text = a["answer_text"] + ("\n" + explanation if explanation else "") + ("\n" + provenance if provenance else "")
        out = {**a, "answer_text": hidden.withheld(text, protected)}
        out["path"] = build_path(e, out)
        out["graph_path"] = build_graph_path(e, out)
        out.pop("_skipped_runtimes", None)
        return out
    out = {**a, "answer_text": template(a, e), "phrased_by": TEMPLATE}
    out["path"] = build_path(e, out)
    out["graph_path"] = build_graph_path(e, out)
    out.pop("_skipped_runtimes", None)
    return out



def certified_definitions(a: dict, e) -> list[dict]:
    """Pack definitions backed by readable certification, never model prose.

    Document-defined terms require a current, AI-ready gold or silver definer. A glossary-only
    term is explained when its certified context produced the figure. A page supplies context;
    ordinary access still limits every certifying document.
    """
    if a.get("behaviour") not in FIGURES + SUMS + ("combined", "cite_certified", "glossary_definition"):
        return []
    req = parse(a.get("question") or "", e.term_names, e)
    terms = list(dict.fromkeys([term_of(a), *req.terms_found,
                               *[f.get("term") for f in a.get("figures") or []]]))
    readable = e.g.readable_units(a.get("principal") or "")
    terms = [term for term in terms if term and term in e.term_names]
    rows = e.g.q("MATCH (t:Term) OPTIONAL MATCH (d:Document)-[:DEFINES]->(t) "
                 "OPTIONAL MATCH (d)-[:SUPERSEDED_BY]->(n:Document) "
                 "RETURN t.name AS term, t.definition AS definition, d.id AS doc, d.unit AS unit, d.shelf AS shelf, "
                 "d.ai_ready AS ai_ready, d.tier AS tier, n.id AS superseded_by") if terms else []
    rows = [r for r in rows if r.get("term") in terms]
    definitions = {r["term"]: r["definition"] for r in rows if r.get("term") and r.get("definition")}
    missing = [term for term in terms if term not in definitions]
    if missing:
        definitions.update({r["term"]: r["definition"] for r in e.g.q(
            "MATCH (t:Term) RETURN t.name AS term, t.definition AS definition") if r["term"] in missing})
    cited = set(a.get("cite") or []) | {c["doc"] for c in a.get("citations") or []}
    eligible = [r for r in rows if r["doc"] and r["shelf"] == "certified"
                and r["ai_ready"] and r["tier"] in ("gold", "silver")
                and (not r["unit"] or r["unit"] in readable)
                and (not cited or r["doc"] in cited)
                and (r["doc"] in cited or not r["superseded_by"])]
    docs = sorted({r["doc"] for r in eligible})
    usable = e.g.definition_documents(a.get("purpose", "analysis")) if docs else set()
    context_rows = None
    out = []
    for term in terms:
        allowed = sorted({r["doc"] for r in eligible if r["term"] == term and r["doc"] in usable})
        has_defining_docs = any(r["term"] == term and r["doc"] for r in rows)
        if not allowed and has_defining_docs:
            continue
        contexts = []
        if not allowed:
            if context_rows is None:
                context_rows = list({r["id"]: r for r in e.g.q(
                    "MATCH (t:Term)-[:RESOLVES_TO]->(c:Context)-[:SPECIALIZES]->(m:Measure), (c)-[:USES_FACT]->(f:Tbl) "
                    "RETURN c.id AS id, t.name AS term, m.id AS measure, f.id AS fact ORDER BY c.id")}.values())
            contexts = [c for c in context_rows if c["term"] == term and c["fact"].split(".", 1)[0] in readable]
        if not allowed and not contexts:
            continue
        if definitions.get(term):
            out.append({"term": term, "definition": definitions[term], "documents": allowed})
    return out


def withheld_all(value, hidden, protected: list):
    """Every text in a value as the caller may read it: the identifiers of data they may not read withheld."""
    if isinstance(value, dict):
        return {k: withheld_all(v, hidden, protected) for k, v in value.items()}
    if isinstance(value, list):
        return [withheld_all(v, hidden, protected) for v in value]
    return hidden.withheld(value, protected) if isinstance(value, str) else value


def definition_lines(a: dict) -> str:
    """The accepted pack's wording verbatim, paired with the answer's own citation markers."""
    cites = {c["doc"]: c.get("n") for c in a.get("citations") or []}
    return "\n".join(f"{d['term']}: {d['definition']}" + "".join(
        f" [{cites[doc]}]" for doc in d["documents"] if cites.get(doc) is not None)
        for d in a.get("certified_definitions") or [])


def protected_values(a: dict) -> list[str | None]:
    """The caller's wording and semantic answer values that identifier redaction must keep intact."""
    protected = [a.get("question"), a.get("term"), a.get("definition")]
    question_words = {word.lower() for word in re.findall(r"[\w-]+", a.get("question") or "")}
    for phrase in re.findall(r"'([^']+)'", a.get("reason") or ""):
        if {word.lower() for word in re.findall(r"[\w-]+", phrase)} <= question_words:
            protected.append(phrase)
    for clause in re.findall(UNREADABLE, a.get("reason") or "", re.I):
        protected.extend(unit for unit in re.findall(r"[\w-]+", clause)[3:] if unit.lower() in question_words)
    return protected


def template(a: dict, e) -> str:
    b = a.get("behaviour")
    hidden = Hidden.of(e, a.get("principal") or "")
    if b == "clarify":
        text = (a.get("reason") or "Choose the intended meaning.") + " " + "; ".join(c["label"] for c in (a.get("clarification") or {}).get("choices", []))
    elif b in FIGURES:
        if a.get("result") and (sum(c["kind"] == "dimension" for c in a["result"]["columns"]) > 1
                or any(r.get('end') or r.get('dimension_labels') for r in a['result']['rows'])):
            from kge.services.ask.engine.planpublic import render
            text = render(a["result"], labelled_breakdown=any(r.get("dimension_labels") for r in a["result"]["rows"]))
            source = " · ".join(str(x) for x in (a.get("unit"), a.get("column")) if x)
            text += f" ({source})." if source else ""
        else:
            text = figure_text(a, e)
            result = a.get('result') or {}
            totals = [r for r in result.get('rows', []) if r.get('total')]
            if totals:
                from kge.services.ask.engine.planpublic import render
                text += '\n' + render({**result, 'rows': totals}, labelled_breakdown=True, named=False)
    elif b in SUMS:
        text = sums_text(a, e)
    elif b in DEFINITIONS and (a.get("difference") or {}).get("rows") is not None:
        text = difference_text(a)
    elif b in DEFINITIONS:
        text = definition_text(a, hidden.docs)
    elif b in REFUSALS:
        text = refusal_text(a)
    else:
        text = abstention_text(a)
    if b in FIGURES + SUMS:
        explanation = definition_lines(a)
        text += "\n" + explanation if explanation else ""
    if (a.get("difference") or {}).get("clarification"):
        text += " " + a["difference"]["clarification"]
    provenance = outside_sources(a)
    if provenance:
        text += "\n" + provenance
    return hidden.withheld(text, protected_values(a))


def outside_sources(a: dict) -> str:
    """Name certified physical sources outside the page after the ordinary access gate passed."""
    products = a.get("products")
    if products is None or a.get("behaviour") not in FIGURES + SUMS + ("combined",):
        return ""
    final_sources = next((step for step in reversed(a.get("trace") or []) if step.get("step") == "sources"), {})
    sources = set(final_sources.get("tables") or [])
    context = a.get("context") or {}
    if context.get("fact"):
        sources.add(context["fact"])
    parts = a.get("parts")
    for part in parts if isinstance(parts, list) else a.get("plan") or []:
        if isinstance(part, dict) and part.get("status") == "ok" and part.get("column"):
            sources.add(f"{part['unit']}.{part['column'].rsplit('.', 1)[0]}")
    if a.get("behaviour") == "combined":
        mapped = next((step for step in reversed(a.get("trace") or []) if step.get("step") == "map"), {})
        sources.update(f"{a['unit']}.{item['column'].rsplit('.', 1)[0]}"
                       for item in mapped.get("columns") or [] if item.get("column"))
    outside = sorted(source for source in sources if source.lower() not in products)
    return f"From {', '.join(outside)}, the certified source{'s' if len(outside) > 1 else ''} for {term_of(a) or 'these figures'}." if outside else ""


def exact(v) -> str:
    """A value as the answer holds it, grouped by thousands and never rounded: 176, 6,400.62, 0.125."""
    if v is None:
        return "no value"
    f = float(v)
    return f"{f:,.0f}" if f.is_integer() else f"{f:,}"


def marks(a: dict) -> str:
    """The markers of the citations a figure is bound to: an answer's numbered citations, in their order."""
    cites = [c for c in a.get("citations") or [] if isinstance(c, dict) and isinstance(c.get("n"), int)]
    return "".join(f" [{c['n']}]" for c in cites)


def lead(a: dict) -> str:
    """The figure's name and period: a count reads as a heading, its name then its period after a comma; any other
    figure as its measure for its period."""
    term, period = term_of(a), period_of(a)
    joined = ", " if (a.get("context") or {}).get("count") and term else " for "
    return (term or "The figure") + (joined + period if period else "")


def figure_text(a: dict, e) -> str:
    where = " · ".join(str(x) for x in (a.get("unit"), a.get("column")) if x)
    source = f" ({where})" if where else ""
    context = a.get("context") or {}
    modes = set(getattr(e, "TIME_MODES", {}) or {})
    explicit_basis = any(re.search(r"\b" + re.escape(phrase) + r"\b", a.get("question") or "", re.I) for phrase in modes)
    if explicit_basis and context.get("fact") in getattr(getattr(e, "semantics", None), "scd2", {}):
        basis = "as reported at the month's freeze date" if context.get("time_mode") == "as_reported" else "restated using current row versions"
        source += f"; basis: {basis}"
    currency = currency_of(a, e)
    if isinstance(a.get("rows"), dict):
        listed = "; ".join(f"{k} {exact(v)}" for k, v in grouped(a)) or "no group has a value"
        return f"{lead(a)} {group_phrase(a, e)}" + (f", in {currency}" if currency else "") + f": {listed}{source}{marks(a)}."
    if a.get("figure") is None:
        return f"{lead(a)}: the query returned no value{source}."
    money = f"{currency} {exact(a['figure'])}" if currency else exact(a["figure"])
    return f"{lead(a)}: {money}{source}{marks(a)}." + (f" {a['reason']}" if a.get("reason") else "")


def sums_text(a: dict, e) -> str:
    plan = a.get("plan") if isinstance(a.get("plan"), list) else []
    currency = {p.get("unit"): p.get("currency") for p in plan if isinstance(p, dict)}
    parts = a.get("parts") if isinstance(a.get("parts"), dict) else {}

    def part(unit: str, v) -> str:
        cur = currency.get(unit) or ""
        return f"{e.UNIT_LABEL.get(unit, unit)} " + (f"{cur} " if cur and v is not None else "") + exact(v)
    listed = "; ".join(part(u, v) for u, v in parts.items())
    reason = a.get("reason") or ""
    if a["behaviour"] == "sum_with_verdict":
        return f"{lead(a)}: {exact(a.get('figure'))} in all, the sum of {listed}." + (f" They add: {reason}." if reason else "")
    if a["behaviour"] == "sum_without_verdict":
        return f"{lead(a)}: {exact(a.get('figure'))}, summed as written, with no verdict on whether the parts add: {listed}."
    return f"{lead(a)}: not added, {reason or 'the parts do not add'}. By unit: {listed}."


def definition_text(a: dict, hidden: set[str] = frozenset()) -> str:
    """A definition's text: what it cites and what it does not, never a document of a unit the caller may not read
    (hidden), which is said to be held back."""
    b = a["behaviour"]
    said = "No. " + (a.get("reason") or "") + " " if a.get("answer") == "no" else ""
    if b == "glossary_definition":
        if citation := a.get("definition_citation"):
            return (f"{a.get('term')}: {a.get('definition')} "
                    f"Source: {citation['source']} for {citation['client']}, certified through "
                    f"{', '.join(citation['contexts'])}. No document is cited as this definition's authority.")
        through = f" It is certified through its context {', '.join(a['contexts'])}." if a.get("contexts") else ""
        return (f"{a.get('term')}: {a.get('definition')} This is the pack's glossary's definition: no document defines it, "
                f"so nothing is cited as its definition.{through}")
    if b == "cite":
        found = [f"{d['doc']} ({d.get('shelf') or 'no'} shelf)" for d in a.get("cited_docs") or [] if d["doc"] not in hidden]
        return said + "Found by search, with no shelf rule in this arm: " + (", ".join(found) or "nothing") + "."
    citations = [c for c in a.get("citations") or [] if isinstance(c, dict)]
    if citations:
        cited = "; ".join(f"{c['doc']}" + (f" {c['title']}" if c.get("title") else "") + f" [{c['n']}]"
                          + (f", {c['cited_as']}" if c.get("cited_as") else "") for c in citations if c["doc"] not in hidden)
    else:
        cited = ", ".join(str(d) for d in a.get("cite") or [] if d not in hidden)
    explanation = definition_lines(a)
    text = said + (explanation + "\n" if explanation else "") + (f"Cited: {cited}." if cited else "Nothing here may be cited.")
    held = [("superseded", a.get("superseded_not_cited") or []),
            ("not AI-ready", [d.get("doc") for d in a.get("not_ai_ready") or [] if isinstance(d, dict)]),
            ("uncertified", [d.get("id") for d in a.get("uncertified_definition_not_cited") or [] if isinstance(d, dict)])]
    held = [(why, [d for d in docs if d not in hidden]) for why, docs in held]
    not_cited = "; ".join(f"{why}: {', '.join(str(d) for d in docs)}" for why, docs in held if docs)
    if not_cited:
        text += f" Not cited: {not_cited}."
    if a.get("not_readable") or any(d in hidden for d in a.get("cite") or []):
        text += " Documents of a unit you may not read are held back, not cited."
    return text.replace("  ", " ")


def refusal_text(a: dict) -> str:
    reason = a.get("reason") or ""
    if a.get("denied_warehouses"):
        across = (" A join across warehouses runs only if you may read every warehouse in it."
                  if a["behaviour"] == "blocked_access" else "")
        return f"Refused: {a.get('asked_as') or term_of(a) or 'the question'} needs data you may not read, so no warehouse was queried.{across} {OWNER}"
    if reason.endswith("is not a querying identity."):
        return f"Refused: you are not signed in as an identity that may ask questions. {IDENTITY}"
    if a.get("restricted") or reason.startswith("Restricted personal data"):
        if " You can ask for " in reason:
            return f"Refused: {reason} {POLICY}"
        return ("Refused: the question asks for restricted personal data, which the assistant does not return under any purpose, "
                f"so no warehouse was queried. {POLICY}")
    if reason.startswith("SQL gate"):
        return "Refused: the query this question needs did not pass the SQL gate, so it did not run."
    return f"Refused: {reason or 'the platform will not answer this question as asked.'}"


def abstention_text(a: dict) -> str:
    reason = a.get("reason") or "the question could not be answered from what is certified."
    if reason == CATALOGUE_ABSTENTION and a.get("behaviour") != "abstain_route_steward":
        return f"No answer: {reason}"
    uncertified = any(word in reason.lower() for word in ("not certified", "no certified definition", "no certified implementation", "not a glossary term", "uncertified shelf"))
    guidance = ROUTED if a.get("behaviour") == "abstain_route_steward" else STEWARD if uncertified else ""
    return f"No answer: {reason}" + (f" {guidance}" if guidance else "")


COLUMNS = "MATCH (c:Col) RETURN c.unit AS unit, c.tbl AS tbl, c.name AS name"
DOCUMENTS = "MATCH (d:Document) RETURN d.id AS id, d.unit AS unit"
KEPT = 4
_catalogues: dict[str, tuple[list[dict], list[dict]]] = {}


def catalogue(e) -> tuple[list[dict], list[dict]]:
    """Every column by its unit and table, and every document by its unit, of the release e serves: read once per
    release (Engine.identity, its hash, graph generation and chunks pinned together), never once per answer."""
    key = json.dumps(e.identity, sort_keys=True, default=str)
    if key not in _catalogues:
        while len(_catalogues) >= KEPT:
            _catalogues.pop(next(iter(_catalogues)))
        snapshot = e.g.catalogue()
        columns = [{'unit': table.split('.', 1)[0], 'tbl': table.split('.', 1)[1], 'name': column}
                   for table, names in snapshot.columns.items() for column in names]
        _catalogues[key] = (columns, [{'id': d['id'], 'unit': d['unit']} for d in snapshot.documents])
    return _catalogues[key]


class Hidden:
    """What a text for one principal must not name: each unit the principal may not read, by its id and label, its
    qualified tables and columns and each snake_case table or column only such units hold (names: a name a readable
    column has as its business name, BUSINESS, is one the principal reads), and each document of such a unit (docs)."""

    def __init__(self, names: list[str], docs: set[str], shown: list[str]):
        self.names, self.docs, self.shown = names, docs, shown

    @classmethod
    def of(cls, e, principal: str) -> "Hidden":
        readable = e.g.readable_units(principal) if principal else set()
        hidden = [u for u in e.UNIT_LABEL if u not in readable]
        cols, documents = catalogue(e)
        docs = {d["id"] for d in documents if d["unit"] and d["unit"] not in readable}
        shown = sorted({d["id"] for d in documents} - docs, key=len, reverse=True)
        if not hidden:
            return cls([], docs, shown)
        labels = {e.UNIT_LABEL[u] for u in hidden} | set(hidden)
        visible = {e.UNIT_LABEL.get(u, u) for u in readable} | set(readable)
        qualified = {name for c in cols if c["unit"] in hidden
                     for name in (f"{c['unit']}.{c['tbl']}", f"{c['unit']}.{c['tbl']}.{c['name']}")}
        business = getattr(e, "BUSINESS", None) or {}
        seen = {n for c in cols if c["unit"] in readable
                for n in (c["tbl"], c["name"], *business.get(f"{c['tbl']}.{c['name']}", "").split(".")) if n}
        held = {n for c in cols if c["unit"] in hidden for n in (c["tbl"], c["name"]) if "_" in n} - seen
        return cls(sorted((labels - visible) | qualified | held, key=len, reverse=True), docs, shown)

    def withheld(self, text: str, protected: list[str | None] | None = None) -> str:
        """text with each hidden document and name withheld; a document the caller may see is kept whole, whatever
        names its id carries (the document identifier)."""
        kept: list[str] = []

        def protect(value: str) -> str:
            kept.append(value)
            return f"\x00{len(kept) - 1}\x00"

        def keep(m: re.Match) -> str:
            return protect(m.group(0))
        values = {v for v in protected or [] if v}
        named_back: set[str] = set()

        def keep_named_back(m: re.Match) -> str:
            clause = m.group(0)
            for value in sorted(values, key=len, reverse=True):
                pattern = re.compile(NAME_EDGE.format(re.escape(value)), re.I)
                if pattern.search(clause):
                    clause = pattern.sub(keep, clause)
                    named_back.add(value)
            return clause
        text = re.sub(UNREADABLE, keep_named_back, text, flags=re.I)
        for value in sorted(values - named_back, key=len, reverse=True):
            text = text.replace(value, protect(value))
        for doc in sorted(self.docs, key=len, reverse=True):
            if doc in text:
                text = edge(DOC_EDGE, doc).sub(WITHHELD, text)
        for doc in self.shown:
            if doc in text:
                text = edge(DOC_EDGE, doc).sub(keep, text)
        folded = text.lower() if text.isascii() else None
        for name in self.names:
            if folded is not None and name.isascii() and name.lower() not in folded:
                continue
            text = edge(NAME_EDGE, name, re.I).sub(WITHHELD, text)
            folded = text.lower() if text.isascii() else None
        return re.sub("\x00(\\d+)\x00", lambda m: kept[int(m.group(1))], text)

    def leaks(self, text: str, protected: list[str | None] | None = None) -> list[str]:
        """The hidden documents and names text carries: none, once withheld."""
        for value in sorted({v for v in protected or [] if v}, key=len, reverse=True):
            text = text.replace(value, " ")
        said = [d for d in self.docs if edge(DOC_EDGE, d).search(text)]
        for doc in self.shown:
            text = edge(DOC_EDGE, doc).sub(" ", text)
        return said + [n for n in self.names if edge(NAME_EDGE, n, re.I).search(text)]


def held_numbers(a: dict) -> set[float]:
    """Every number the answer holds, outside its text and its run trace (whose timings would hold any number): its
    values, and the numbers in its strings, but for the digits of a name (FY26-Q1, v2)."""
    body = {k: v for k, v in a.items() if k not in ("answer_text", "phrased_by", "run_trace", "queried_at", "path", "graph_path")}
    out: set[float] = set()

    def walk(v) -> None:
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, (int, float)):
            out.add(float(v))
        elif isinstance(v, str):
            out.update(float(x.replace(",", "")) for x in numbers(v, names(v)))
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(k)
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
    walk(json.loads(json.dumps(body, default=str)))
    from kge.services.ask.engine.planner import display_value
    result = a.get('result') or {}
    outputs = [c for c in result.get('columns', []) if c['kind'] != 'dimension']
    for row in result.get('rows', []):
        for column, cell in zip(outputs, row['cells']):
            if column.get('format') and cell['value']['kind'] != 'null':
                out.update(float(x.replace(',', '')) for x in numbers(display_value(column, cell), set()))
    return out


def stray_numbers(a: dict) -> list[str]:
    """The numbers in the answer's text that the answer does not hold (but for the digits of a name it carries)."""
    text = MARKER.sub("", a.get("answer_text") or "")
    held = held_numbers(a)
    known = names(json.dumps({k: v for k, v in a.items() if k not in ("answer_text", "run_trace", "queried_at", "path", "graph_path")}, default=str))
    return [x for x in numbers(text, known) if float(x.replace(",", "")) not in held]


def bad_markers(a: dict) -> list[int]:
    """The [n] markers in the answer's text that name none of its citations."""
    cited = {c.get("n") for c in a.get("citations") or [] if isinstance(c, dict)}
    return sorted({int(m) for m in MARKER.findall(a.get("answer_text") or "")} - cited)
