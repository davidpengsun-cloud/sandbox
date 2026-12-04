"""V07 compares declared group stages with verified release evidence and the current shape test run."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace

from kge.eval import maturity, shapefold, shapescore, shadowreview
from kge.ports import StoreError


def _served(prof):
    """Read the served artifact's stages with its manifest digest, never the candidate pointer."""
    current = prof.current()
    if current is None:
        return {}, {}
    identity = prof.at(current.name).serve().identity()
    model_hash = identity.get("hash")
    if not model_hash:
        return identity, {}
    stages = shapefold.verified_stages(prof, model_hash)
    if stages is None:
        raise ValueError("served shape declarations are unavailable")
    return identity, stages


def _assessment(declaration, current, history, folded, historical=None):
    """Keep sealed event scores immutable, supplying the candidate tests separately after assessing history."""
    evidence = []
    reviews = []
    missing_review = False
    seen, missing = False, False
    for event in history:
        row = folded.get(event.index, {}).get(declaration.id)
        live = total = maturity.Live.ZERO
        tests = None
        counts = None
        stage = "specify"
        if row is not None:
            seen = True
            stage = row["stage"] or "specify"
            buckets = {key: maturity.Live.of(row[key]) for key in maturity.BUCKETS}
            total = maturity.total(buckets)
            live = total if declaration.born else buckets["live"]
            scores = row.get("tests")
            if scores is not None:
                tests = maturity.Tests(**{key: scores[key] for key in maturity.Tests.__dataclass_fields__
                                          if key in scores})
            records = shadowreview.maturity_reviews(declaration.id, event.id, row)
            counts = row.get("reviews")
            reviews.extend(records)
            missing_review |= sum(review.takeover and shadowreview.complete(review.outcome) for review in records) < total.takeovers
        else:
            known = (historical or {}).get(event.index)
            if known is not None and declaration.id not in known:
                if not seen:
                    continue
                known = {}
            stage = known.get(declaration.id, "specify") if known is not None else "specify"
            missing |= known is None or stage != "specify"
        evidence.append(maturity.ShapeEvent(maturity.Event(event.id, event.release or "", event.rollback),
                                             stage, tests, live, total, counts))
    tested = shapescore.maturity_tests(current)
    if not evidence:
        evidence = [maturity.ShapeEvent(maturity.Event("unreleased", "", False), "specify", None,
                                       maturity.Live.ZERO, maturity.Live.ZERO)]
    result = replace(maturity.assess(declaration, evidence, reviews), tests=tested)
    return result, missing_review, missing or (not seen and declaration.stage != "specify")


def v07(prof, shape_rows):
    """Require one group stage and evidence for every member when any member advances; Q14 exempts lower stages."""
    if not shape_rows:
        return [(None, "V07 no question shape declared: nothing to check")]
    try:
        rows = {row["id"]: row for row in shape_rows}
        if len(rows) != len(shape_rows):
            raise ValueError("repeated candidate shape")
        declarations = maturity.Declarations.of({**row, "coupled_group": row["group"]} for row in shape_rows)
        identity, previous = _served(prof)
        groups = defaultdict(list)
        for declaration in declarations.shapes.values():
            groups[declaration.group].append(declaration)
        findings, raised = [], []
        for group, members in sorted(groups.items()):
            stages = {member.stage for member in members}
            if len(stages) != 1:
                conflict = ", ".join(f"{member.id} {member.stage}" for member in sorted(members, key=lambda s: s.id))
                findings.append((False, f"V07 group {group}: {conflict}; every shape must declare the same stage: failed"))
                continue
            target = next(iter(stages))
            if any(maturity.STAGES.index(target) > maturity.STAGES.index(previous.get(member.id, "specify"))
                   for member in members):
                raised.append((group, members, target))
            else:
                findings.append((True, f"V07 group {group}: stage held or lowered; no maturity evidence needed: passed"))
        if not raised:
            return findings
        history, folded = shapefold.sealed_history(prof)
        if identity.get("hash") and history and (history[-1].model_hash != identity["hash"]
                                                or history[-1].release != identity.get("release")):
            raise ValueError("release history does not match the served identity")
        historical, cached = {}, {}
        for event in history:
            if any(member.id not in folded.get(event.index, {}) for _, members, _ in raised for member in members):
                if event.model_hash not in cached:
                    cached[event.model_hash] = (shapefold.verified_stages(prof, event.model_hash)
                                                if event.model_hash else None)
                historical[event.index] = cached[event.model_hash]
        for group, members, target in raised:
            blockers = []
            if target == "retired":
                blockers.append(maturity.Blocker(group, "M8", "owner sign-off, recorded in the retirement change"))
            for member in members:
                baseline = replace(member, stage=previous.get(member.id, "specify"))
                assessed, missing_review, missing = _assessment(baseline, rows[member.id], history, folded, historical)
                blockers.extend(maturity.requirements(assessed, target))
                if (target != "shadow" and baseline.stage != "specify"
                        and (not history or member.id not in folded.get(history[-1].index, {}))):
                    blockers.append(maturity.Blocker(member.id, "M7", "current release evidence is unavailable"))
                if member.born and missing and target != "shadow":
                    blockers.append(maturity.Blocker(member.id, "Q2", "release review evidence is unavailable"))
                if missing_review and target != "shadow":
                    blockers.append(maturity.Blocker(member.id, "Q15" if member.born else "M4",
                                                     "takeover review evidence is unavailable"))
            if blockers:
                details = "; ".join(f"{item.shape} {item.metric}: {item.detail}" for item in blockers)
                findings.append((False, f"V07 group {group} to {target}: {details}: failed"))
            else:
                findings.append((True, f"V07 group {group} to {target}: every shape meets its stage: passed"))
        return findings
    except (OSError, ValueError, TypeError, KeyError, StoreError):
        return [(False, "V07 release evidence is unavailable or invalid: failed")]
