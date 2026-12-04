"""The meaning and scope an answer bound, for a term of a declared family (#709 requirements 8 and 11).

Where the served pack declares a term family and an answer measures, or defines, one of its members, the answer says
which: the family, the member (a term, or a context of one), and the scope the question set on it (its filters, its
groupings and its period), in business names. An agent that sends a bare family term straight to ask is told the
meaning ask bound, so it cannot present a silent guess. Facts only: nothing here changes what ask reads or answers, and
an answer on a pack that declares no family, or for a term in no family, carries nothing.

Read from the answer itself (its checked plan, as its history carries it, else its context or the term it defines) and
the per-release snapshots: no graph read, no warehouse query and no model call. Names no client, term or value.
"""
from __future__ import annotations

from kge.semantics.readingrules import family_member
from kge.services.ask.engine.openitems import column_labels, families
from kge.services.ask.engine.reading import period_of, term_of
from kge.services.ask.engine.wording import DECLINES


def entry_of(turn) -> dict:
    """A history entry as a mapping, whether the answer holds it as one or as its model."""
    return turn if isinstance(turn, dict) else turn.model_dump(mode="json")


def answered_plan(answer: dict, earlier=()) -> dict | None:
    """The plan this answer ran, from the turn its history gained: None where the last turn is one the request brought
    (earlier), or holds no plan (a clarification, a definition, a decline)."""
    turns = [entry_of(turn) for turn in answer.get("history") or ()]
    brought = {entry_of(turn).get("turn_id") for turn in earlier or ()}
    if not turns or turns[-1].get("turn_id") in brought:
        return None
    plan = turns[-1].get("plan")
    return plan if isinstance(plan, dict) else None


def named_columns(node, known) -> list[str]:
    """The columns a plan node names, in order, each once: every id under it that is a column the release holds."""
    found: list[str] = []

    def walk(value) -> None:
        if isinstance(value, dict):
            identifier = value.get("id")
            if isinstance(identifier, str) and identifier in known and identifier not in found:
                found.append(identifier)
            for child in value.values():
                walk(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                walk(child)
    walk(node)
    return found


def said_for(plan: dict, node_id: str, question: str, turn_id: str | None) -> str:
    """The person's own words for a plan node: the spans of this turn's question its obligations rest on."""
    words = []
    for obligation in plan.get("obligations") or ():
        if node_id not in (obligation.get("targets") or ()):
            continue
        for span in obligation.get("spans") or ():
            if span.get("turn") == turn_id and isinstance(span.get("start"), int) and isinstance(span.get("end"), int):
                text = question[span["start"]:span["end"]].strip()
                if text and text not in words:
                    words.append(text)
    return " ".join(words)


def literal(node) -> str:
    """A filter's value as written in the plan: its value, or its values, as text."""
    value = node.get("value") if isinstance(node, dict) else None
    if isinstance(value, dict):
        value = value.get("value", value.get("values"))
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v.get("value") if isinstance(v, dict) else v) for v in value)
    return "" if value is None else str(value)


def scope(engine, answer: dict, plan: dict | None, measure: dict | None, turn_id: str | None) -> list[dict]:
    """What the question set on the meaning, in business names: each filter (the column's label, and the person's words
    for it, else its value), each grouping (its column's label) and the period, in words. The filters are the plan's
    own and the measure's."""
    out: list[dict] = []
    if plan is not None:
        known = engine.g.column_descriptions().keys() | (engine.g.domain().get("business") or {}).keys()
        question = answer.get("question") or ""
        filters = [*(plan.get("filters") or ()), *((measure or {}).get("filters") or ())]
        dimensions = plan.get("dimensions") or ()
        labels = column_labels(engine, [c for node in (*filters, *dimensions) for c in named_columns(node, known)])
        for node in filters:
            columns = named_columns(node, known)
            said = said_for(plan, node.get("id") or "", question, turn_id) or literal(node)
            if columns:
                out.append({"kind": "filter", "label": ", ".join(labels[c] for c in columns), **({"text": said} if said else {})})
        for node in dimensions:
            columns = named_columns(node, known)
            if columns:
                out.append({"kind": "grouping", "label": labels[columns[0]]})
    period = period_of(answer)
    if period:
        out.append({"kind": "period", "label": period})
    return out


def in_words(meaning: str, parts: list[dict]) -> str:
    """One line: the meaning, then its scope."""
    said = []
    for part in parts:
        if part["kind"] == "filter":
            said.append(f"{part['label']}: {part['text']}" if part.get("text") else part["label"])
        elif part["kind"] == "grouping":
            said.append(f"by {part['label']}")
        else:
            said.append(part["label"])
    return "; ".join([meaning, *said])


def bound_meanings(engine, answer: dict, earlier=()) -> list[dict]:
    """Each member of a declared term family the answer bound: {family, meaning, term, context, time_mode, scope, text}.
    [] for a decline, for a pack that declares no family and for an answer that binds no member, so every such
    response is unchanged. earlier: the history the request brought, so a turn it already held is never read as this
    answer's."""
    declared = families(engine)
    if not declared or answer.get("behaviour") in DECLINES:
        return []
    from kge.services.ask.engine.planrules import snapshot
    contexts = snapshot(engine).contexts
    plan = answered_plan(answer, earlier)
    turn_id = entry_of(answer["history"][-1]).get("turn_id") if plan is not None else None
    bound: list[tuple[str, object, dict | None]] = []
    for measure in (plan or {}).get("measures") or ():
        context = contexts.get(((measure.get("context") or {}).get("id")) or "")
        if context is not None:
            bound.append((context.term, context, measure))
    if not bound:
        held = answer.get("context") if isinstance(answer.get("context"), dict) else {}
        context = contexts.get(held.get("id") or held.get("context") or "")
        named = [context.term] if context is not None else [term_of(answer), (answer.get("definition_citation") or {}).get("term")]
        named += [figure.get("term") for figure in answer.get("figures") or () if isinstance(figure, dict)]
        if answer.get("behaviour") == "cite_certified" and not any(named):
            named += [d.get("term") for d in (answer.get("certified_definitions") or ())[:1]]
        bound = [(term, context if context is not None and context.term == term else None, None)
                 for term in dict.fromkeys(t for t in named if t)]
    out, seen = [], set()
    for term, context, measure in bound:
        hit = family_member(declared, term, context.id if context is not None else None)
        if hit is None:
            continue
        family, member = hit
        meaning = context.label if member["kind"] == "context" and context is not None else term
        if (family["id"], meaning) in seen:
            continue
        seen.add((family["id"], meaning))
        parts = scope(engine, answer, plan, measure, turn_id)
        out.append({"family": family["id"], "meaning": meaning, "term": term,
                    **({"context": context.label} if context is not None else {}),
                    **({"time_mode": measure["mode"]} if measure and measure.get("mode") else {}),
                    "scope": parts, "text": in_words(meaning, parts)})
    return out
