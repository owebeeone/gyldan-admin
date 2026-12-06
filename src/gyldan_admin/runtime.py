"""The one shared GRIP runtime and the bridge between it, Qt and PyRolyze.

Every package mints its grips through :func:`define_grip` so the shell and all
plugins resolve them in the same graph of contexts.
"""

from __future__ import annotations

import asyncio
import threading
import time
import traceback
from collections.abc import Callable
from typing import Any

from grip_core import GripContext
from grip_pyrolyze import GRIP_DEFAULT_GROK, GRIP_DEFAULT_REGISTRY, define_grip
from pyrolyze.runtime import ExternalStoreRef, RenderContext, dirtyof
from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot
from PySide6.QtWidgets import QApplication, QWidget
from pyrolyze_qt6.native_host import create_host, reconcile_window_content

__all__ = [
    "Root",
    "UiCtx",
    "define_grip",
    "grok",
    "home",
    "loop",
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


class _UiDispatcher(QObject):
    """Runs callables on the Qt thread, whichever thread asked."""

    requested = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.active = True
        self.requested.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _deliver(self, callback: Callable[[], None]) -> None:
        if not self.active:
            return
        try:
            callback()
        except Exception:  # keep the event loop alive; a tool error is not fatal
            traceback.print_exc()


_dispatcher: _UiDispatcher | None = None
_lock = threading.Lock()


def _ui() -> _UiDispatcher:
    global _dispatcher
    if _dispatcher is None:
        with _lock:
            if _dispatcher is None:
                app = QApplication.instance()
                if app is None:
                    raise RuntimeError("create the QApplication before using the runtime")
                dispatcher = _UiDispatcher()
                dispatcher.moveToThread(app.thread())
                _dispatcher = dispatcher
    return _dispatcher


def on_ui_thread() -> bool:
    app = QApplication.instance()
    return app is not None and QThread.currentThread() is app.thread()


def ui_post(callback: Callable[[], None]) -> None:
    """Queue ``callback`` for the Qt thread. Safe from any thread."""
    _ui().requested.emit(callback)


_loop: asyncio.AbstractEventLoop | None = None


def loop() -> asyncio.AbstractEventLoop:
    """The application's asyncio loop: Qt's event loop, on the Qt thread.

    GRIP's async taps start their work on the running loop of the thread that
    asks, so the Qt thread has one for as long as the application lives. Tap
    coroutines then run, and publish, on the Qt thread.
    """
    global _loop
    if _loop is None:
        from PySide6.QtAsyncio.events import QAsyncioEventLoop

        app = QApplication.instance()
        if app is None:
            raise RuntimeError("create the QApplication before using the runtime")
        created = QAsyncioEventLoop(app, quit_qapp=False)
        try:  # shutdown() closes the loop after its tasks have finished
            app.aboutToQuit.disconnect(created._about_to_quit_cb)
        except (AttributeError, RuntimeError, TypeError):
            pass
        asyncio.events._set_running_loop(created)
        _loop = created
    return _loop


def on_loop(fn: Callable[..., None], *args: Any) -> None:
    """Run ``fn`` on the Qt thread, where the asyncio loop runs: now if already there."""
    if on_ui_thread():
        fn(*args)
    else:
        loop().call_soon_threadsafe(fn, *args)


def _drain(timeout: float = 5.0) -> None:
    """Cancel every task on the loop and let each finish its cleanup."""
    global _loop
    if _loop is None:
        return
    app = QApplication.instance()
    tasks = [task for task in asyncio.all_tasks(_loop) if not task.done()]
    for task in tasks:
        task.cancel()
    deadline = time.monotonic() + timeout
    while app is not None and time.monotonic() < deadline and any(not task.done() for task in tasks):
        app.processEvents()
        time.sleep(0.005)
    asyncio.events._set_running_loop(None)
    try:
        _loop.close()
    except Exception:
        traceback.print_exc()
    _loop = None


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


class Root:
    """One mounted PyRolyze root component and the native widget it owns."""

    def __init__(self, component: Any, args: tuple[Any, ...], after: Callable[[QWidget], None] | None) -> None:
        self._component = component
        self._args = args
        self._after = after
        self._host = create_host()
        self._ctx = RenderContext()
        self._closed = False
        self._ctx.set_flush_poster(self._post_flush)
        self._ctx.mount(self._render)
        self._reconcile()

    @property
    def widget(self) -> QWidget:
        return self._host.root_widget

    def _render(self) -> None:
        self._component._pyrolyze_meta._func(self._ctx, dirtyof(), *self._args)

    def _reconcile(self) -> None:
        reconcile_window_content(self._host, self._ctx.committed_ui())
        if self._after is not None and self._host.root_widget is not None:
            self._after(self._host.root_widget)

    def _post_flush(self, callback: Callable[[], None]) -> None:
        def run() -> None:
            if self._closed:
                return
            callback()
            self._reconcile()

        ui_post(run)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._ctx.close_app_contexts()
        except Exception:
            traceback.print_exc()


def mount_root(component: Any, *args: Any, after: Callable[[QWidget], None] | None = None) -> Root:
    """Mount ``component(*args)`` as its own root.

    ``after(root_widget)`` runs after every reconcile. Tools use it to wire the
    native signals and item models the declarative layer does not cover.
    """
    return Root(component, args, after)


_closers: list[Callable[[], None]] = []


def at_shutdown(closer: Callable[[], None]) -> None:
    _closers.append(closer)


def shutdown() -> None:
    if _dispatcher is not None:
        _dispatcher.active = False
    for closer in reversed(_closers):
        try:
            closer()
        except Exception:
            traceback.print_exc()
    _closers.clear()
    _drain()
    grok.close()
