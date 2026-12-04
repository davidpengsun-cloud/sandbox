"""The Quality shapes response exposes pack labels and aggregate release evidence."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Stage = Literal["specify", "shadow", "graph_first", "retired"]
ReviewOutcome = Literal["graph_right", "coded_right", "both_wrong", "needs_test"]
PlannerOutcome = Literal["propose", "clarify", "abstain"]
Comparison = Literal["agree", "plans_differ", "propose_decline", "declines_differ"]
ReviewStatus = Literal["open", "reviewed", "all"]


class ShapeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ShapeTests(ShapeBody):
    """Graph test scores, mirror agreement counts, and worked examples replayed."""

    passed: int
    total: int
    agreed: int | None
    compared: int | None
    examples_replayed: int | None
    examples_total: int | None


class ShapeLive(ShapeBody):
    """Live comparison evidence. A mirror's comparison excludes new phrases and governed terms."""

    questions: int
    agreed: int
    enough: bool
    agreement: float | None
    fallbacks: int
    takeovers: int
    new_phrase: int
    via_terms: int


class ShapeDisagreements(ShapeBody):
    """All folded disagreement categories and the review counts."""

    open: int = Field(ge=0)
    reviewed: int
    plans_differ: int
    propose_decline: int
    declines_differ: int


class ShapeDeclines(ShapeBody):
    """Each planner's declines in the evidence used for the shape's comparison."""

    graph: int
    coded: int


class ShapeRow(ShapeBody):
    """One shape's latest folded evidence and the length of its qualifying release run."""

    id: str
    label: str | None
    replaces: str | None
    born: bool
    stage: Stage
    release_event: str | None
    tests: ShapeTests | None
    wrong_figures: int | None
    examples_replayed: bool | None
    live: ShapeLive | None
    disagreements: ShapeDisagreements | None
    declines: ShapeDeclines | None
    releases_held: int


class ShapeBlocker(ShapeBody):
    """The shape and maturity metric holding the group at its current stage."""

    shape: str
    metric: str


class ShapeGroup(ShapeBody):
    """A coupled group's lowest declared stage and next-stage verdict."""

    group: str
    stage: Stage
    mixed_stages: bool
    shapes: list[ShapeRow]
    ready_for: Stage | None
    blocked_by: ShapeBlocker | None


class ShapesView(ShapeBody):
    """The latest folded release event and the live evidence floor used by Quality."""

    release_event: str | None
    evidence_floor: int
    groups: list[ShapeGroup]


class ReviewDecision(ShapeBody):
    """A steward's decision and optional link to its reproducing test."""

    outcome: ReviewOutcome
    item: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
    reproduction: str | None = Field(default=None, min_length=1, max_length=1000)


class ShapeReview(ReviewDecision):
    """A recorded decision, attributed to the signed-in steward."""

    time: str
    reviewer: str


class DisagreementSide(ShapeBody):
    """One planner's normalized proposal or clarification with its applied span positions."""

    outcome: PlannerOutcome
    plan: dict[str, Any] | None
    candidates: list[str]
    applied: list[tuple[int, int]]
    truncated: Literal[True] | None = None


class DisagreementSpan(ShapeBody):
    """One operation and its span positions."""

    kind: str
    operation: str | None
    start: int
    end: int


class DisagreementEvidence(ShapeBody):
    """The retained evidence for a disagreement or takeover."""

    graph: DisagreementSide
    coded: DisagreementSide
    ledger: list[DisagreementSpan]


class Disagreement(ShapeBody):
    """A shareable observation with its latest steward decision and decision count."""

    id: str
    time: str
    release: str
    shapes: list[str]
    graph_shapes: list[str]
    coded_shapes: list[str]
    graph_outcome: PlannerOutcome
    coded_outcome: PlannerOutcome
    comparison: Comparison
    served: Literal["coded", "graph", "model"]
    fallback: bool
    takeover: bool
    new_phrase: bool
    via_terms: bool = False
    evidence: DisagreementEvidence
    review: ShapeReview | None
    reviews: int


class ShapeReviewCounts(ShapeBody):
    """The count of items by review status, before filtering by status."""

    shape: str
    open: int
    reviewed: int


class Disagreements(ShapeBody):
    """A filtered steward review queue and its totals before pagination."""

    status: ReviewStatus
    releases: list[str]
    total: int
    open: int
    reviewed: int
    skipped: int
    shapes: list[ShapeReviewCounts]
    items: list[Disagreement]
