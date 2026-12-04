"""Object-backed shadow log: observations under shadow/<client>/<release>/ and steward reviews in its reviews/
subfolder. Each write creates one object (version "0"); the job prunes raw records after folding."""
from __future__ import annotations

import json
import re
import secrets
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Callable

from kge.adapters.shadowlog.record import (ID, latest_reviews, line_of, matching_observation, observation_ok,
                                           release_segment, review_entries, review_object, review_time, unique_observations)
from kge.ports import ObjectStore, ShadowObservation, ShadowReview

PREFIX = "shadow"
OBSERVATION_KEY = re.compile(r"\d{8}T\d{12}Z-[0-9a-f]{32}\.json")
REVIEW_KEY = re.compile(r"reviews/([0-9a-f]{32})-\d{8}T\d{12}Z-[0-9a-f]{16}\.json")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class StoreShadowLog:
    """shadow/<client>/<release>/<UTC time>-<observation id>.json in store."""

    def __init__(self, store: ObjectStore, client: str, clock: Callable[[], datetime] = utc_now):
        self.store = store
        self.prefix = f"{PREFIX}/{release_segment(client)}/"
        self.clock = clock

    def append(self, observation: ShadowObservation) -> None:
        data = line_of(observation)
        now = self.clock()
        key = f"{self.prefix}{observation.release}/{now:%Y%m%dT%H%M%S%fZ}-{observation.id}.json"
        self.store.put_version(key, data, "0")

    def releases(self) -> list[str]:
        releases = set()
        for key in self.store.list(self.prefix):
            release, _, path = key[len(self.prefix):].partition("/")
            if path and not path.startswith("_sealed/"):
                releases.add(release)
        return sorted(releases)

    def read(self, release: str) -> list[dict]:
        prefix = f"{self.prefix}{release_segment(release)}/"
        keys = sorted(self.store.list(prefix))
        rows = [json.loads(data) for key in keys if not reserved_key(key[len(self.prefix):])
                if (data := self.store.get(key)) is not None]
        review_keys = [(key, match[1]) for key in keys if (match := REVIEW_KEY.fullmatch(key[len(prefix):]))]
        reviewed = {identity for _, identity in review_keys}
        recorded = {row["id"] for row in rows if isinstance(row, dict) and isinstance(row.get("id"), str)
                    and row["id"] in reviewed and observation_ok(row)}
        possible = [key for key, identity in review_keys if identity not in recorded]
        return unique_observations(rows + self._recover(possible, release))

    def review(self, review: ShadowReview, *, observation: dict | None = None) -> None:
        data = review_object(review, observation)
        when = review_time(review.time)
        name = f"{review.observation}-{when:%Y%m%dT%H%M%S%fZ}-{secrets.token_hex(8)}.json"
        key = f"{self.prefix}{review.release}/reviews/{name}"
        self.store.put_version(key, data, "0")

    def reviews(self, release: str) -> list[dict]:
        prefix = f"{self.prefix}{release_segment(release)}/reviews/"
        return [row for row, _ in self._entries(sorted(self.store.list(prefix)), release)]

    def _entries(self, keys: Iterable[str], release: str) -> list[tuple[dict, dict | None]]:
        return review_entries((data for data in self.store.get_many(keys) if data is not None), release)

    def _recover(self, keys: Iterable[str], release: str) -> list[dict]:
        entries = self._entries(keys, release)
        latest = latest_reviews(row for row, _ in entries)
        return [observation for row, observation in entries
                if observation is not None and latest[row["observation"]] is row]

    def find(self, observation: str) -> dict | None:
        if not isinstance(observation, str) or not ID.fullmatch(observation):
            return None
        recovery = defaultdict(list)
        for key in sorted(self.store.list(self.prefix)):
            release, _, filename = key[len(self.prefix):].partition("/")
            if (match := REVIEW_KEY.fullmatch(filename)) and match[1] == observation:
                recovery[release].append(key)
            if not filename.endswith(f"-{observation}.json") or not OBSERVATION_KEY.fullmatch(filename):
                continue
            if (data := self.store.get(key)) is not None:
                if (row := matching_observation(data, release, observation)) is not None:
                    return row
        for release, keys in recovery.items():
            for row in self._recover(keys, release):
                if row["id"] == observation:
                    return row
        return None


def reserved_key(relative: str) -> bool:
    """Recognize the reserved seal and review namespaces, leaving unrelated malformed records visible to the fold."""
    parts = relative.split("/")
    return len(parts) >= 3 and parts[1] in {"_sealed", "reviews"}
