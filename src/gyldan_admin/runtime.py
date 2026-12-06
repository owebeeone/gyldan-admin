"""The one shared GRIP runtime and the bridge between it, Qt and PyRolyze.

Every package mints its grips through :func:`define_grip` so the shell and all
plugins resolve them in the same graph of contexts.
"""

from __future__ import annotations

import asyncio
import traceback
from collections.abc import Callable
from typing import Any

from grip_core import GripContext
from grip_pyrolyze import GRIP_DEFAULT_GROK, GRIP_DEFAULT_REGISTRY, define_grip
from pyrolyze.runtime import ExternalStoreRef
from PySide6.QtWidgets import QWidget
from pyrolyze_qt6.native_host import QtRoot, QtUiPoster, on_ui_thread
from pyrolyze_qt6.native_host import mount_root as _mount_root

__all__ = [
    "UiCtx",
    "define_grip",
    "grok",
    "home",
    "main",
    "mount_root",
    "on_ui_thread",
    "shutdown",
    "ui_ctx",
    "ui_post",
]

registry = GRIP_DEFAULT_REGISTRY
grok = GRIP_DEFAULT_GROK
home: GripContext = grok.main_home_context
main: GripContext = grok.main_presentation_context


_delivering = True


def ui_post(callback: Callable[[], None]) -> None:
    """Queue ``callback`` for the Qt thread through ``QtUiPoster``. Safe from any thread.

    Callbacks still queued when :func:`shutdown` runs are dropped.
    """

    def deliver() -> None:
        if _delivering:
            callback()

    QtUiPoster.instance().post(deliver)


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


class UiCtx:
    """A grip context view for components and native code.

    Taps and grip's own parameter delivery publish from worker threads.
    Components read grips through :meth:`lookup_grip`; PyRolyze moves an
    off-thread change to the Qt thread through the root's flush poster.
    Native code outside any root uses :meth:`watch`, which posts each change
    to the Qt thread itself.
    """

    def __init__(self, context: GripContext) -> None:
        self.context = context

    # GripContextLike: use_grip(grip, ctx) resolves grips through these.
    def get_grip_consumer_context(self) -> GripContext:
        return self.context.get_grip_consumer_context()

    def get_grip_home_context(self) -> GripContext:
        return self.context.get_grip_home_context()

    def get_grok(self) -> Any:
        return self.context.get_grok()

    def child(self, key: str) -> "UiCtx":
        return UiCtx(self.context.get_or_create_child_context(key))

    def drip(self, grip: Any):
        return grok.query(grip, self.context.get_grip_consumer_context())

    def get(self, grip: Any) -> Any:
        return self.drip(grip).get()

    def watch(self, grip: Any, listener: Callable[[Any], None]) -> Callable[[], None]:
        """Call ``listener(value)`` on the Qt thread now and on every change."""
        drip = self.drip(grip)
        live = [True]

        def deliver() -> None:
            if live[0]:
                listener(drip.get())

        unsubscribe = drip.subscribe_priority(lambda _value: ui_post(deliver))

        def stop() -> None:
            live[0] = False
            unsubscribe()

        return stop

    def lookup_grip(self, grip: Any) -> ExternalStoreRef:
        """The grip as a PyRolyze store.

        Notifications go straight to PyRolyze: from another thread it posts
        them through the root's flush poster, which runs on the Qt thread.
        """
        drip = self.drip(grip)

        def subscribe(listener: Callable[[], None]) -> Callable[[], None]:
            state = {"first": True, "live": True}

            def on_change(_value: object) -> None:
                if state["first"]:
                    state["first"] = False
                    return
                if state["live"]:
                    listener()

            unsubscribe = drip.subscribe_priority(on_change)

            def stop() -> None:
                state["live"] = False
                unsubscribe()

            return stop

        return ExternalStoreRef(identity=drip, subscribe=subscribe, get=drip.get)


def ui_ctx(context: GripContext | None = None) -> UiCtx:
    return UiCtx(context or main)


def mount_root(component: Any, *args: Any, after: Callable[[QWidget], None] | None = None) -> QtRoot:
    """Mount ``component(*args)`` as its own root (``pyrolyze_qt6.native_host.mount_root``).

    ``after(root_widget)`` runs after the first reconcile and after the
    reconcile that follows each flush. Tools use it to wire the native signals
    and item models the declarative layer does not cover.
    """
    root = _mount_root(component, *args)
    if after is None:
        return root

    def run_after() -> None:
        if not root.closed and root.widget is not None:
            after(root.widget)

    def post_flush(flush: Callable[[], None]) -> None:
        # The poster runs callbacks in posting order: this follows the flush
        # and its reconcile.
        root.post_flush(flush)
        root.poster.post(run_after)

    root.context.set_flush_poster(post_flush)
    run_after()
    return root


_closers: list[Callable[[], None]] = []


def at_shutdown(closer: Callable[[], None]) -> None:
    _closers.append(closer)


def shutdown() -> None:
    global _delivering
    _delivering = False
    for closer in reversed(_closers):
        try:
            closer()
        except Exception:
            traceback.print_exc()
    _closers.clear()
    _drain()
    grok.close()
