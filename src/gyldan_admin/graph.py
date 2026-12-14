"""Application GRIP graph and lifetime, independent of any presentation toolkit."""

from __future__ import annotations

import asyncio
import traceback
from collections.abc import Callable

from grip_core import GripRegistry, Grok

registry = GripRegistry()
define_grip = registry.add
grok = Grok(registry)
home = grok.main_home_context
main = grok.main_presentation_context


def _drain(timeout: float = 5.0) -> None:
    """Cancel every task on GRIP's engine loop and let each finish its cleanup.

    Stream tasks close their Gyldan sessions and change handles as they unwind.
    """

    async def finish() -> None:
        current = asyncio.current_task()
        tasks = [task for task in asyncio.all_tasks() if task is not current and not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=timeout)

    try:
        asyncio.run_coroutine_threadsafe(finish(), grok.get_async_loop()).result(timeout + 1.0)
    except Exception:
        traceback.print_exc()


_closers: list[Callable[[], None]] = []


def at_shutdown(closer: Callable[[], None]) -> None:
    _closers.append(closer)


def shutdown() -> None:
    for closer in reversed(_closers):
        try:
            closer()
        except Exception:
            traceback.print_exc()
    _closers.clear()
    _drain()
    grok.close()
