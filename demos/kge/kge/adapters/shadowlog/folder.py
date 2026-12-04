"""The demo's shadow log: observations and reviews in separate JSON-lines files per release, mode 600."""
from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path

from kge.adapters.shadowlog.record import (ID, line_of, matching_observation, release_segment, review_evidence,
                                           review_line_of, review_rows, unique_observations)
from kge.ports import ShadowObservation, ShadowReview

REVIEWS = "reviews"


@contextmanager
def evidence_lock(folder: Path, *, exclusive: bool = False):
    """Serialize job pruning against local appends, leaving the lock inode in place."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = os.open(folder / ".prune.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        yield
    finally:
        os.close(handle)


def _append(path: Path, line: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(handle, line)
    finally:
        os.close(handle)


def _lines(path: Path) -> list[bytes]:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return []
    return [line for line in data.split(b"\n") if line.strip()]


class FolderShadowLog:
    """<folder>/<release>.jsonl, appended to and read a release at a time. A line ends at a newline alone: a declared
    member may hold U+2028 or U+0085, which the JSON keeps unescaped."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def append(self, observation: ShadowObservation) -> None:
        line = line_of(observation)
        with evidence_lock(self.folder):
            _append(self.folder / f"{observation.release}.jsonl", line)

    def releases(self) -> list[str]:
        return sorted({path.stem for folder in (self.folder, self.folder / REVIEWS) for path in folder.glob("*.jsonl")
                       if path.is_file()})

    def read(self, release: str) -> list[dict]:
        path = self.folder / f"{release_segment(release)}.jsonl"
        return unique_observations(json.loads(line.decode("utf-8")) for line in _lines(path))

    def review(self, review: ShadowReview, *, observation: dict | None = None) -> None:
        line = review_line_of(review)
        if observation is not None:
            review_evidence(review, observation)
        with evidence_lock(self.folder):
            if observation is not None and self._find(release=review.release, identity=review.observation) != observation:
                raise LookupError("the observation is no longer retained")
            _append(self.folder / REVIEWS / f"{review.release}.jsonl", line)

    def reviews(self, release: str) -> list[dict]:
        path = self.folder / REVIEWS / f"{release_segment(release)}.jsonl"
        return review_rows(_lines(path), release)

    def find(self, observation: str) -> dict | None:
        if not isinstance(observation, str) or not ID.fullmatch(observation):
            return None
        for release in self.releases():
            if (row := self._find(release, observation)) is not None:
                return row
        return None

    def _find(self, release: str, identity: str) -> dict | None:
        for line in _lines(self.folder / f"{release}.jsonl"):
            if (row := matching_observation(line, release, identity)) is not None:
                return row
        return None
