"""Console plugin: a Python REPL over a read-only session on the target."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QPushButton

from ...data import service
from ...data.grips import CONSOLE, CONSOLE_CMD
from ...data.taps import ConsoleTap
from ...plugin_api import AdminPlugin, ToolDef, add_entry
from ...runtime import define_grip
from .ui import console_view

CONSOLE_PLUGIN = define_grip("Console.Plugin", value_type=object)


class _History(QObject):
    """Up and down recall earlier input, as in a terminal."""

    def __init__(self, field: QLineEdit) -> None:
        super().__init__(field)
        self._field = field
        self._lines: list[str] = []
        self._at = 0
        field.installEventFilter(self)

    def add(self, line: str) -> None:
        if line and (not self._lines or self._lines[-1] != line):
            self._lines.append(line)
        self._at = len(self._lines)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self._at = max(0, min(len(self._lines), self._at + (-1 if event.key() == Qt.Key.Key_Up else 1)))
            self._field.setText(self._lines[self._at] if self._at < len(self._lines) else "")
            return True
        return False


def _bind(root, env) -> None:
    """Wire the input line and follow the output: neither has a declarative event in rc1."""
    field = root.findChild(QLineEdit, "console-input")
    output = root.findChild(QPlainTextEdit, "console-output")
    run = root.findChild(QPushButton, "console-run")
    if field is None or output is None or run is None or field.property("consoleBound"):
        return
    field.setProperty("consoleBound", True)
    history = _History(field)

    def submit() -> None:
        line = field.text()
        field.clear()
        history.add(line)
        cmd = env.ctx.get(CONSOLE_CMD)
        if cmd is not None:
            cmd.submit(line)

    def show(text: str) -> None:
        output.setPlainText(text or "")
        bar = output.verticalScrollBar()
        bar.setValue(bar.maximum())

    field.returnPressed.connect(submit)
    run.clicked.connect(submit)
    stop = env.ctx.watch(CONSOLE, show)
    output.destroyed.connect(lambda *_: stop())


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
