"""Console plugin: a Python REPL over a read-only session on the target."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QPushButton

from ...data import service
from ...data.grips import CONSOLE_CMD
from ...data.taps import ConsoleTap
from ...plugin_api import AdminPlugin, ToolDef, add_entry
from ...runtime import define_grip
from .ui import INPUT_NAME, OUTPUT_NAME, RUN_NAME, console_view

CONSOLE_PLUGIN = define_grip("Console.Plugin", value_type=object)

_HISTORY_STEPS = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1}


class _HistoryKeys(QObject):
    """Up and down recall earlier input from the tab's console history."""

    def __init__(self, field: QLineEdit, env) -> None:
        super().__init__(field)
        self._field = field
        self._env = env
        field.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt override
        if event.type() != QEvent.Type.KeyPress or event.key() not in _HISTORY_STEPS:
            return False
        cmd = self._env.ctx.get(CONSOLE_CMD)
        if cmd is not None:
            # setText reports the recalled line through the view's on_textChanged.
            self._field.setText(cmd.history.step(_HISTORY_STEPS[event.key()]))
        return True


def _follow_output(output: QPlainTextEdit) -> None:
    bar = output.verticalScrollBar()
    bar.setValue(bar.maximum())


def _bind(root, env) -> None:
    """Install what has no declarative form yet: the history keys, clearing the
    submitted line and following the output.

    The clear is connected after the declared submit, so it runs once the line
    has been handed over.
    """
    field = root.findChild(QLineEdit, INPUT_NAME)
    output = root.findChild(QPlainTextEdit, OUTPUT_NAME)
    run = root.findChild(QPushButton, RUN_NAME)
    if field is None or output is None or run is None or field.property("consoleBound"):
        return
    field.setProperty("consoleBound", True)
    _HistoryKeys(field, env)
    field.returnPressed.connect(field.clear)
    run.clicked.connect(field.clear)
    output.textChanged.connect(lambda: _follow_output(output))
    _follow_output(output)


add_entry(CONSOLE_PLUGIN, AdminPlugin(
    name="Console",
    description="A Python REPL bound to the selected database through a read-only session.",
    tools={
        "console": ToolDef(
            label="Console", glyph="❯", role="pulse", view=console_view, reuse="single",
            description="Python console on the selected database",
            tab_taps=lambda tab_id, params, transient: [ConsoleTap(service.sessions)],
            native=_bind,
        ),
    },
))
