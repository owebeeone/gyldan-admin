"""What the console view wires natively from ``on_mount``.

Up and Down history keys need key events, which PyRolyze does not declare yet,
and following the output needs the scroll bar the text edit owns.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QLineEdit, QPlainTextEdit

from ...data.grips import CONSOLE_CMD

_HISTORY_STEPS = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1}


class _HistoryKeys(QObject):
    """Up and down recall earlier input from the tab's console history."""

    def __init__(self, field: QLineEdit, ctx: Any) -> None:
        super().__init__(field)
        self._field = field
        self._ctx = ctx
        field.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt override
        if event.type() != QEvent.Type.KeyPress or event.key() not in _HISTORY_STEPS:
            return False
        cmd = self._ctx.get(CONSOLE_CMD)
        if cmd is not None:
            # setText reports the recalled line through the view's on_textChanged.
            self._field.setText(cmd.history.step(_HISTORY_STEPS[event.key()]))
        return True


def install_history_keys(ctx: Any, field: QLineEdit) -> None:
    """``on_mount`` of the input line. The filter lives as long as the line."""
    _HistoryKeys(field, ctx)


def follow_output(output: QPlainTextEdit) -> None:
    """``on_mount`` of the transcript: keep its end in view as it grows.

    ``setPlainText`` scrolls back to the top after it reports ``textChanged``,
    so the scroll to the end is queued for the next event-loop turn.
    """
    bar = output.verticalScrollBar()

    def to_end() -> None:
        bar.setValue(bar.maximum())

    output.textChanged.connect(lambda: QTimer.singleShot(0, output, to_end))
    to_end()
