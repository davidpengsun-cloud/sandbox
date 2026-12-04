"""Approval holds on the explicit pack and set root that margin checks."""
from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

from kge.compiler import approvals, checks, inputs, standards
from kge.eval import sets


class PendingApproval(NamedTuple):
    rule: str
    where: str
    id: str
    shapes: tuple[str, ...]
    draft: bool


def declares_shapes(data: dict) -> bool:
    """Whether the effective pack holds the shape declarations which can require approval."""
    return any(isinstance(data.get(section), list) and data[section] for section in ("shapes", "shape_tests", "examples"))


def stem(name: str, version: str, declared: Iterable[str] | None) -> str:
    """Resolve a declared test-set name to its file stem, as the upfront check does."""
    key = name if name in {sets.GOLDEN, sets.HELD_OUT} else f"{name}_{version}"
    allowed = tuple(declared) if declared is not None else ()
    if key not in allowed:
        matches = [item for item in allowed if re.sub(r"_v\d+$", "", item) == name]
        if len(matches) == 1:
            return matches[0]
    return key


def unapproved(item: dict) -> bool:
    """Whether a reference SQL is present with neither approval field supplied."""
    return sets.reference_sql(item) is not None and not any(key in item for key in sets.APPROVAL)


def _citations(data: dict, declared: Iterable[str] | None) -> dict[tuple[str, str | None], dict[str, set[str]]]:
    tests = data.get("tests")
    versions = {row["name"]: row["version"] for _, row in checks.rows_of(tests, "sets")
                if isinstance(row.get("name"), str) and isinstance(row.get("version"), str)} if isinstance(tests, dict) else {}
    citations = {}
    for _, row in checks.rows_of(data, "shape_tests"):
        shape, entry = row.get("shape"), row.get("tests")
        if not isinstance(shape, str) or not isinstance(entry, dict):
            continue
        name, items = entry.get("set"), entry.get("items")
        if not isinstance(name, str) or not isinstance(items, list):
            continue
        version = versions.get(name)
        key = stem(name, version, declared) if version is not None and not sets.is_heldout(name) else name
        grouped = citations.setdefault((key, version), {})
        for item in items:
            if isinstance(item, str):
                grouped.setdefault(item, set()).add(shape)
    return citations


def _read_items(path: Path, name: str, version: str | None) -> dict:
    """Read only a known cited set version. Missing or unusable evidence stays unresolved."""
    if version is None or sets.is_heldout(name) or not inputs.STEM.fullmatch(name):
        return {}
    try:
        document = sets.read(path)
    except (OSError, ValueError):
        return {}
    if document["version"] != version:
        return {}
    return {item["id"]: item for item in document["items"] if "variant_of" not in item}


def _item_holds(data: dict, root: Path, declared: Iterable[str] | None, stages: dict[str, str], *,
                isolated: bool) -> list[PendingApproval]:
    holds = []
    for (name, version), cited in _citations(data, declared).items():
        path = sets.shape_path(root, name, isolated=isolated) if declared is None or name in declared else None
        items = _read_items(path, name, version) if path is not None else {}
        locations = None
        for ident, shapes in cited.items():
            item = items.get(ident)
            stages_known = all(stages.get(shape) in standards.STAGES for shape in shapes)
            if item is not None and stages_known and not sets.approval_problems(item) and not unapproved(item):
                continue
            draft = item is not None and unapproved(item) and all(stages.get(shape) == "specify" for shape in shapes)
            if locations is None:
                try:
                    locations = sets.locations(path) if items else {}
                except (OSError, ValueError):
                    locations = {}
            where = f"{name}.json:{locations.get(ident, 'set')}"
            holds.append(PendingApproval("F12", where, ident, tuple(sorted(shapes)), draft))
    return holds


def pending(data: dict, set_root: Path, declared: Iterable[str] | None = None,
            preload: standards.Preload | None = None, *, isolated: bool = False) -> list[PendingApproval]:
    """Read unresolved approvals for the selected input set without falling back to another root."""
    if not declares_shapes(data):
        return []
    shape_stages = approvals.stages(data, preload)
    result = _item_holds(data, set_root, tuple(declared) if declared is not None else None, shape_stages, isolated=isolated)
    result.extend(PendingApproval("S35", f"examples[{row.index}]", row.id, (row.shape,), row.draft)
                  for row in approvals.example_holds(data, shape_stages))
    return result


def counts(holds: Iterable[PendingApproval]) -> dict[str, dict[str, int]]:
    """Genuine drafts per shape, leaving invalid evidence outside the draft counts."""
    result = {}
    for hold in holds:
        if hold.draft:
            kind = "items" if hold.rule == "F12" else "examples"
            for shape in hold.shapes:
                result.setdefault(shape, {"items": 0, "examples": 0})[kind] += 1
    return result
