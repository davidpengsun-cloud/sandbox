"""Project the review facts needed by shape maturity, under question-shapes Q4, Q10 and Q12.

The fold keeps opaque observation ids, the latest outcome and its time, takeover flags and declared test item ids.
Review authors, steward reproductions and the raw observation remain in the steward's protected queue.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from kge.adapters.shadowlog.record import ID, ITEM, review_time
from kge.eval import maturity
from kge.ports import SHADOW_GRAPH_WRONG, SHADOW_REVIEW_OUTCOMES


def in_queue(observation: Mapping) -> bool:
    """Disagreements and takeovers carry evidence and require steward review."""
    return observation["comparison"] != "agree" or observation["takeover"]


def complete(outcome: str | None) -> bool:
    """A needs-test decision records progress but leaves the review open for maturity and retention."""
    return outcome in SHADOW_REVIEW_OUTCOMES and outcome != "needs_test"


def _counts(records: Iterable[Mapping]) -> dict[str, int]:
    counts = dict.fromkeys(maturity.REVIEW_COUNTER_KEYS, 0)
    for record in records:
        counts["queued"] += 1
        outcome = record["outcome"]
        if outcome is None:
            counts["open"] += 1
        else:
            counts["reviewed"] += 1
            counts[outcome] += 1
            counts["graph_wrong"] += outcome in SHADOW_GRAPH_WRONG
    return counts


def _lineage(counters: Mapping) -> list[dict]:
    known = counters.get("review_records", [])
    if not isinstance(known, list):
        raise ValueError("folded review records must be a list")
    seen = set()
    for row in known:
        if not isinstance(row, dict) or set(row) != {"observation", "takeover", "outcome", "item", "reviewed_at"}:
            raise ValueError("folded review has unexpected fields")
        observation, item, outcome = row["observation"], row["item"], row["outcome"]
        if not isinstance(observation, str) or not ID.fullmatch(observation) or observation in seen:
            raise ValueError("folded reviews must have distinct opaque observation ids")
        if type(row["takeover"]) is not bool or (item is not None and (not isinstance(item, str) or not ITEM.fullmatch(item))):
            raise ValueError("folded review has an invalid takeover flag or test item")
        if outcome is None:
            if item is not None or row["reviewed_at"] is not None:
                raise ValueError("an unreviewed observation has no test or decision time")
        elif outcome in SHADOW_REVIEW_OUTCOMES and isinstance(row["reviewed_at"], str):
            review_time(row["reviewed_at"])
        else:
            raise ValueError("folded review has an invalid outcome or decision time")
        seen.add(observation)
    if known or "reviews" in counters:
        counts = counters.get("reviews")
        if (not isinstance(counts, dict) or set(counts) != set(maturity.REVIEW_COUNTER_KEYS)
                or dict(maturity.review_counters(counts)) != _counts(known)):
            raise ValueError("folded review counts differ from review records")
    return known


def maturity_reviews(shape: str, event: str, counters: Mapping) -> tuple[maturity.Review, ...]:
    """Read validated per-observation maturity evidence, with no records on earlier projection versions."""
    return tuple(maturity.Review(row["observation"], event, (shape,), row["takeover"], row["outcome"], row["item"])
                 for row in _lineage(counters))


def project(counters: dict, observations: Iterable[Mapping], latest: Mapping[str, Mapping]) -> None:
    """Join the event's validated rows and latest decisions, retaining decisions after raw evidence expires."""
    known = {row["observation"]: row for row in _lineage(counters)}
    for observation in observations:
        if in_queue(observation):
            identity = observation["id"]
            known.setdefault(identity, {"observation": identity, "takeover": observation["takeover"],
                                        "outcome": None, "item": None, "reviewed_at": None})
    for identity, row in known.items():
        review = latest.get(identity)
        if review is not None and (row["reviewed_at"] is None
                                   or review_time(review["time"]) >= review_time(row["reviewed_at"])):
            row.update(outcome=review["outcome"], item=review.get("item"), reviewed_at=review["time"])
    if known:
        counters["review_records"] = [known[identity] for identity in sorted(known)]
        counters["reviews"] = _counts(known.values())
