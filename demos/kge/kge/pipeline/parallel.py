"""Run independent work on the bounded pool shared by tagging and evaluation."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from typing import Callable, Iterable, TypeVar

from kge.pipeline.settings import eval_concurrency

Item = TypeVar("Item")
Result = TypeVar("Result")


def each(call: Callable[[Item], Result], items: Iterable[Item], workers: int | None = None) -> list[Result]:
    """Run independent calls in their own contexts and return results in input order."""
    items = list(items)
    workers = eval_concurrency() if workers is None else workers
    if workers <= 1 or len(items) <= 1:
        return [call(item) for item in items]
    with ThreadPoolExecutor(max_workers=min(workers, len(items)), thread_name_prefix="kge-worker") as pool:
        futures = [pool.submit(copy_context().run, call, item) for item in items]
        try:
            return [future.result() for future in futures]
        finally:
            for future in futures:
                future.cancel()
