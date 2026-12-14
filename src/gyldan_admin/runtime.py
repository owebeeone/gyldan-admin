"""The one shared GRIP runtime and the bridge between it, Qt and PyRolyze.

Every package mints its grips through :func:`define_grip` so the shell and all
plugins resolve them in the same graph of contexts.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from grip_core import GripContext

from . import graph
from .graph import at_shutdown, define_grip, grok, home, main, registry
from pyrolyze_qt6.native_host import QtRoot, QtUiPoster, mount_root, on_ui_thread

__all__ = [
    "QtRoot",
    "registry",
    "at_shutdown",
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

_delivering = True


def ui_post(callback: Callable[[], None]) -> None:
    """Queue ``callback`` for the Qt thread through ``QtUiPoster``. Safe from any thread.

    Callbacks still queued when :func:`shutdown` runs are dropped.
    """

    def deliver() -> None:
        if _delivering:
            callback()

    QtUiPoster.instance().post(deliver)


class UiCtx:
    """A grip context view for components and native code.

    Taps and grip's own parameter delivery publish from other threads.
    Components pass it to ``use_grip(grip, ctx)`` as a ``GripContextLike``;
    PyRolyze moves an off-thread change to the Qt thread through the root's
    flush poster. Native code outside any root uses :meth:`watch`, which posts
    each change to the Qt thread itself.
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


def ui_ctx(context: GripContext | None = None) -> UiCtx:
    return UiCtx(context or main)


def shutdown() -> None:
    global _delivering
    _delivering = False
    graph.shutdown()
