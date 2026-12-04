"""The ShadowLog port (kge/ports.py), with separate append-only observations and steward reviews per release.
Callers take a log from shadow_log; the fold job prunes raw evidence through retention.drop."""
from __future__ import annotations

from pathlib import Path

from kge.adapters.objstore import open_store
from kge.pipeline.settings import settings
from kge.ports import ShadowLog, ShadowObservation, ShadowReview, ShadowSeals

__all__ = ["ShadowLog", "ShadowObservation", "ShadowReview", "ShadowSeals", "shadow_log", "shadow_seals"]


def shadow_log(state_dir: Path, client: str) -> ShadowLog:
    """The log this deployment keeps: the object store STORE_URL names, else <state_dir>/shadow/."""
    url = (settings().STORE_URL or "").strip()
    if url:
        from kge.adapters.shadowlog.objstore import StoreShadowLog
        return StoreShadowLog(open_store(url, private=True), client)
    from kge.adapters.shadowlog.folder import FolderShadowLog
    return FolderShadowLog(Path(state_dir) / "shadow")


def shadow_seals(state_dir: Path, client: str) -> ShadowSeals:
    """The job's durable event records, in the same deployment store as the shadow log."""
    from kge.adapters.shadowlog.seals import StoreShadowSeals
    url = (settings().STORE_URL or "").strip()
    if url:
        return StoreShadowSeals(open_store(url, private=True), client)
    root = (Path(state_dir) / "shadow").resolve()
    return StoreShadowSeals(open_store(str(root), private=True), None)
