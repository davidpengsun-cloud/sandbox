"""Job-only deletion of raw shadow evidence after the fold commits and projects it."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from kge.adapters.objstore import open_store
from kge.adapters.shadowlog.folder import REVIEWS, FolderShadowLog, evidence_lock
from kge.adapters.shadowlog.objstore import OBSERVATION_KEY, REVIEW_KEY, StoreShadowLog
from kge.adapters.shadowlog.record import release_segment
from kge.pipeline.settings import settings
from kge.ports import ShadowLog


def _matches(log: ShadowLog, release: str, observations: Sequence[dict] | None, reviews: Sequence[dict] | None) -> bool:
    return ((observations is None or log.read(release) == list(observations))
            and (reviews is None or log.reviews(release) == list(reviews)))


def drop(state_dir: Path, client: str, release: str, *, observations: Sequence[dict] | None = None,
         reviews: Sequence[dict] | None = None) -> int:
    """Prune the release's raw observation and review files if its folded snapshot still matches.

    Observe objects before comparing the snapshot, so a later object append is never deleted. A local write and the
    comparison and unlink share a filesystem lock. Committed seals and the fold mutex are outside the raw namespaces.
    """
    release_segment(client)
    release_segment(release)
    url = (settings().STORE_URL or "").strip()
    if url:
        store = open_store(url, private=True)
        log = StoreShadowLog(store, client)
        prefix = f"{log.prefix}{release}/"
        keys = store.list(prefix)
        if not _matches(log, release, observations, reviews):
            return 0
        selected = [key for pattern in (OBSERVATION_KEY, REVIEW_KEY) for key in keys
                    if pattern.fullmatch(key[len(prefix):])]
        for key in selected:
            store.delete(key)
        return len(selected)

    folder = Path(state_dir) / "shadow"
    if not folder.is_dir():
        return 0
    with evidence_lock(folder, exclusive=True):
        if not _matches(FolderShadowLog(folder), release, observations, reviews):
            return 0
        removed = 0
        for path in (folder / f"{release}.jsonl", folder / REVIEWS / f"{release}.jsonl"):
            try:
                path.unlink()
                removed += 1
            except FileNotFoundError:
                pass
        return removed
