"""Finish owned work before letting cancellation tear down its resources."""

import asyncio
from collections.abc import Awaitable
from typing import TypeVar

_T = TypeVar("_T")


async def settle(operation: Awaitable[_T], *, propagate_cancel: bool = True) -> _T:
    """Defer repeated caller cancellation until the owned operation has settled."""
    task = asyncio.ensure_future(operation)
    interrupted = None
    while not task.done():
        try:
            # Unlike awaiting the task directly, wait doesn't propagate cancellation.
            await asyncio.wait({task})
        except asyncio.CancelledError as exc:
            interrupted = exc
    if interrupted is not None and propagate_cancel:
        if not task.cancelled() and (error := task.exception()) is not None:
            interrupted.add_note(str(error))
            raise interrupted from error
        raise interrupted
    return task.result()
