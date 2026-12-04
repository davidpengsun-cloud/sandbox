"""Approval evidence for worked examples, shared by compile, upload and margin."""
from __future__ import annotations

from typing import NamedTuple

from kge.compiler import checks, standards
from kge.compiler.pack import Pack


class ExampleHold(NamedTuple):
    index: int
    id: str
    shape: str
    draft: bool


def stages(data: dict, preload: standards.Preload | None = None) -> dict[str, str]:
    """Shape stages from the effective pack and its platform preload."""
    preload = preload or standards.load()
    known = {sid: row.get("stage") for sid, row in preload.shapes.items() if isinstance(row, dict)}
    for _, row in checks.rows_of(data, "shapes"):
        sid = row.get("id")
        if isinstance(sid, str):
            known[sid] = row.get("stage")
    return {sid: stage for sid, stage in known.items() if isinstance(stage, str)}


def example_holds(data: dict, shape_stages: dict[str, str]) -> list[ExampleHold]:
    """List unresolved example approvals and distinguish specify drafts from invalid evidence."""
    holds = []
    for index, example in checks.rows_of(data, "examples"):
        ident, shape = example.get("id"), example.get("shape")
        if not isinstance(ident, str) or not isinstance(shape, str):
            continue
        stage = shape_stages.get(shape)
        person = example.get("approved_by")
        if stage in standards.STAGES and isinstance(person, str) and person.strip() and checks.is_date(example.get("approved_on")):
            continue
        draft = stage == "specify" and "approved_by" not in example and "approved_on" not in example
        holds.append(ExampleHold(index, ident, shape, draft))
    return holds


def example_lines(pack: Pack, preload: standards.Preload | None = None) -> list[str]:
    """Located S35 warnings for drafts that can be compiled and uploaded for review."""
    if not checks.rows_of(pack.data, "examples"):
        return []
    return [f"S35 {pack.at(f'examples[{row.index}]')}: draft: {row.id} needs approved_by and approved_on while {row.shape} is at specify"
            for row in example_holds(pack.data, stages(pack.data, preload)) if row.draft]
