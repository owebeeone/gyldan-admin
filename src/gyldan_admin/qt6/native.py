"""What the console and catalog views wire natively from ``on_mount``.

Up and Down history keys need key events, which PyRolyze does not declare yet,
and following the output needs the scroll bar the text edit owns.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QBoxLayout, QLineEdit, QPlainTextEdit, QScrollArea, QWidget

from ..data.grips import CONSOLE_CMD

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


class _CatalogActions(QObject):
    """Keep the actions inside the viewport even when a long database name overflows."""

    def __init__(self, row: QWidget) -> None:
        super().__init__(row)
        self.row = row
        self.viewport: QWidget | None = None
        row.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() not in (QEvent.Show, QEvent.Resize, QEvent.LayoutRequest):
            return False
        if self.viewport is None:
            area = self.row.parentWidget()
            while area and not isinstance(area, QScrollArea):
                area = area.parentWidget()
            if area is None:
                return False
            self.viewport = area.viewport()
            self.viewport.installEventFilter(self)
        layout = self.row.layout()
        if not layout or not layout.count():
            return False
        available = self.viewport.width() - self.row.parentWidget().layout().contentsMargins().left()
        needed = sum(layout.itemAt(i).sizeHint().width() for i in range(layout.count()))
        needed += layout.spacing() * (layout.count() - 1)
        direction = QBoxLayout.LeftToRight if needed <= min(self.row.width(), available) else QBoxLayout.TopToBottom
        if layout.direction() != direction:
            layout.setDirection(direction)
        if layout.alignment() != Qt.AlignLeft:
            layout.setAlignment(Qt.AlignLeft)
        return False


def install_catalog_actions(row: QWidget) -> None:
    _CatalogActions(row)


class _RevealConcept(QObject):
    """Scroll only when the selected property header enters the layout."""

    def eventFilter(self, header, event):
        if event.type() in (QEvent.Show, QEvent.Move):
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, header, self.reveal)
        return False

    def reveal(self):
        header = self.parent()
        area = header.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None:
            area.ensureWidgetVisible(header, 0, min(145, area.viewport().height() // 3))


def reveal_concept(header: QWidget) -> None:
    observer = _RevealConcept(header)
    header.installEventFilter(observer)
    observer.reveal()
