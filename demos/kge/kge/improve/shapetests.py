"""Draft a proposed shape's candidate tests from the learnable misses that proposed it."""
from __future__ import annotations

from kge.adapters.graphstore import GraphLocked
from kge.adapters.warehouse import check_readonly_reference_sql, strip_schema_placeholder
from kge.compiler import inputs, plans, standards
from kge.eval import sets as setfiles
from kge.improve import edits as edit_rules
from kge.ports import QueryRefused
from kge.services.ask import Engine, draft_shape_examples


def _draft(prof, edit, questions):
    """Draft examples against the released graph while keeping the proposed template in memory."""
    try:
        engine = Engine.serving(prof, plan_only=True)
        try:
            return draft_shape_examples(engine, prof.asking(None), edit["shape"], edit["recipe"], questions)
        finally:
            engine.close()
    except GraphLocked:
        reason = "the served graph is locked. Stop the local API before drafting worked examples"
    except FileNotFoundError:
        reason = "the released graph needed to draft worked examples is unavailable"
    return {question: {"none": reason} for question in questions}


def _sources(edit, diagnoses, verified_sources, refuse):
    """Read draft SQL only from distinct learnable misses in the proposed signature."""
    signature = edit_rules.signature({"ledger": edit["signature"]})
    eligible = {f"{d['set']}:{d['id']}": d for d in diagnoses
                if d.get("source") == "ab" and d.get("set") and d.get("id")
                and edit_rules._learnable_template_miss(d) and signature == edit_rules.signature(d)}
    seen = set()
    for item in edit["set"]["document"]["items"]:
        origin = item.get("drafted_from")
        if isinstance(origin, str) and setfiles.is_heldout(origin.partition(":")[0]):
            refuse("held-out records never supply candidate tests")
            continue
        source = eligible.get(origin) if isinstance(origin, str) else None
        if source is None or setfiles._phrasing(source["question"]) != setfiles._phrasing(item.get("question", "")):
            refuse("a candidate test does not match a learnable miss of the proposed signature")
            continue
        if origin not in verified_sources:
            refuse("the before run does not prove the same revision of a learnable item")
            continue
        phrasing = setfiles._phrasing(source["question"])
        if phrasing in seen:
            continue
        sql = setfiles.reference_sql(source)
        if sql is None:
            refuse("a learnable miss has no reference SQL to draft from")
            continue
        try:
            check_readonly_reference_sql(strip_schema_placeholder(sql))
        except QueryRefused:
            refuse("a learnable miss has no valid read-only reference SQL")
            continue
        seen.add(phrasing)
        yield source, sql


def _completed(edit, sources, drafted, minimum):
    """Build the bounded edit and its set using the existing candidate set format and item ids."""
    shape_id = edit["shape"]["id"]
    stem, document, ids = edit_rules.set_document(shape_id, [source for source, _ in sources], minimum)
    for item, (_, sql) in zip(document["items"], sources, strict=True):
        item["reference_sql"] = sql
        item["expect"].pop("reference_sql", None)
    examples = [{"id": f"{shape_id}-example-{index:02d}", "shape": shape_id, "question": item["question"],
                 "plan": drafted[item["question"]]["plan"]} for index, item in enumerate(document["items"], 1)]
    name = stem.removesuffix("_v1")
    return {**edit, "title": f"Template {edit['shape'].get('label') or shape_id} (stage specify) with {len(ids)} candidate tests",
            "shape_test": {"shape": shape_id, "tests": {"set": name, "items": ids}}, "examples": examples,
            "set": {"stem": stem, "name": name, "version": "v1", "items": ids, "document": document},
            "items": [source["id"] for source, _ in sources], "questions": [source["question"] for source, _ in sources]}


def materialise(prof, edits, *, evidence, diagnoses):
    """Complete a shape bundle from checked draft evidence. Other eligible edits keep their order."""
    if not any(edit.get("section") == "shapes" for edit in edits):
        return edits, []
    declared = inputs.read_declared(prof.clients / prof.client)
    occupied = set(declared.sets if declared is not None else ()) | set(evidence.get("before_sets") or ())
    verified_sources = set(evidence.get("verified_draft_sources") or ())
    minimum = standards.load().min_also_asked_as
    prof = prof.at(evidence["served_hash"]) if evidence.get("served_hash") else prof
    kept, refused = [], []
    for edit in edits:
        if edit.get("section") != "shapes":
            kept.append(edit)
            continue

        def refuse(reason):
            entry = {"edit": edit_rules._summary(edit), "proposer": edit.get("proposer", "rules"),
                     "reason": f"refused: {reason}"}
            if entry not in refused:
                refused.append(entry)

        stem = edit_rules.set_stem(edit["shape"]["id"])
        if stem in occupied:
            refuse(f"the pack already declares the set {stem}")
            continue
        sources = list(_sources(edit, diagnoses, verified_sources, refuse))
        if len(sources) >= minimum + 1:
            drafted = _draft(prof, edit, [source["question"] for source, _ in sources])
            checked = []
            for source, sql in sources:
                result = drafted.get(source["question"], {})
                plan = result.get("plan")
                if not isinstance(plan, dict) or plans.plan_problems(plan):
                    refuse(result.get("none") or "a learnable miss has no valid drafted worked example")
                else:
                    checked.append((source, sql))
            sources = checked
        if len(sources) < minimum + 1:
            refuse(f"the shape has {len(sources)} candidate tests with draft evidence and needs at least {minimum + 1}")
            continue
        kept.append(_completed(edit, sources, drafted, minimum))
        occupied.add(stem)
    return kept, refused
