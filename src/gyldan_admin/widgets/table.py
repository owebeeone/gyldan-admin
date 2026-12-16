"""The native results table.

Rows are not rendered as widgets: a declared ``CQTableView`` gets one item model
that follows the tab's ROWS grip and updates rows by UUID, so selection and
scroll position survive each delta.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import QHeaderView, QTableView, QWidget

from ..data.grips import ROWS
from ..data.model import ABSENT, LABEL_FIELDS, Row, RowSet, short
from ..view_contract import ToolLink
from ..shell.theme import palette

FIXED_COLUMNS = ("", "concept")  # label, concept
FLASH_MS = 1600


class RowsModel(QAbstractTableModel):
    columns_reset = Signal()

    def __init__(self, parent: QWidget, appearance) -> None:
        super().__init__(parent)
        self._rows: tuple[Row, ...] = ()
        self._columns: tuple[str, ...] = ()
        self._touched: frozenset[str] = frozenset()
        self.set_theme(appearance)
        self._mono = QFont("Cascadia Mono")
        self._mono.setStyleHint(QFont.StyleHint.Monospace)
        self._italic = QFont()
        self._italic.setItalic(True)
        self._flash = QTimer(self)
        self._flash.setSingleShot(True)
        self._flash.setInterval(FLASH_MS)
        self._flash.timeout.connect(self._clear_flash)
        self.rowset = RowSet()
        self.show_concept = False
        self.sort_column = -1
        self.sort_order = Qt.SortOrder.AscendingOrder
        self.watches: list[Any] = []  # stops for the grip watches feeding the model

    def set_theme(self, appearance) -> None:
        self._colors = palette(appearance) if isinstance(appearance, str) else appearance.palette
        if self._rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, self.columnCount() - 1))

    def set_rows(self, rowset: RowSet) -> None:
        """Apply a new row set, keeping rows in place where their UUIDs line up."""
        self.rowset = rowset
        if rowset.state == "loading" and not rowset.rows and self._rows:
            return  # keep showing the previous rows until the snapshot lands
        # Track a property by name across changes to the query's column set.
        if self.sort_column >= len(FIXED_COLUMNS):
            field = self._columns[self.sort_column - len(FIXED_COLUMNS)]
            self.sort_column = (len(FIXED_COLUMNS) + rowset.columns.index(field)
                                if field in rowset.columns else -1)
        # Keep the concept column when it also explains how a query matched.
        show_concept = any(
            row.concept != rowset.rows[0].concept or any(rule not in ("all", "match") for rule in row.rules)
            for row in rowset.rows
        )
        if not show_concept and self.sort_column == 1:
            self.sort_column = -1
        reset_columns = rowset.columns != self._columns or show_concept != self.show_concept
        self.show_concept = show_concept
        self._apply(rowset, reset_columns)

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        if not -1 <= column < self.columnCount():
            return
        self.sort_column, self.sort_order = column, order
        if self.rowset.rows:
            self._apply(self.rowset, False)

    def _ordered(self, rowset: RowSet) -> tuple[Row, ...]:
        column = self.sort_column
        if column < 0:
            return rowset.rows
        descending = self.sort_order == Qt.SortOrder.DescendingOrder
        if column == 0:
            return tuple(sorted(rowset.rows, key=lambda row: row.uuid, reverse=descending))
        if column == 1:
            return tuple(sorted(rowset.rows, key=lambda row: row.concept.casefold(), reverse=descending))
        field = rowset.columns[column - len(FIXED_COLUMNS)]

        def key(row):
            cell = row.cells[field]
            if cell.kind == "ref":
                return ("ref", cell.text.casefold(), cell.ref)
            if cell.kind in ("number", "bigint"):
                return ("number", cell.sort if cell.sort is not None else float(cell.text))
            return (cell.kind, cell.sort if cell.sort is not None else cell.text.casefold())

        present, missing = [], []
        for row in rowset.rows:
            cell = row.cells.get(field, ABSENT)
            (missing if cell.kind in ("absent", "null", "empty-ref") else present).append(row)
        present.sort(key=key, reverse=descending)
        return tuple(present + missing)

    def _apply(self, rowset: RowSet, reset_columns: bool) -> None:
        rows = self._ordered(rowset)
        same_shape = (
            not reset_columns and len(rows) == len(self._rows)
            and all(new.uuid == old.uuid for new, old in zip(rows, self._rows))
        )
        self._touched = rowset.touched
        if same_shape:
            changed = [i for i, (new, old) in enumerate(zip(rows, self._rows)) if new.stamp != old.stamp]
            self._rows = rows
            for index in changed:
                self.dataChanged.emit(self.index(index, 0), self.index(index, self.columnCount() - 1))
        else:
            self.layoutAboutToBeChanged.emit()
            old_indexes = self.persistentIndexList()
            old_rows = self._rows
            self._rows, self._columns = rows, rowset.columns
            position = {row.uuid: number for number, row in enumerate(self._rows)}
            # Move selections together so a swap cannot remap the same index twice.
            moved = []
            for index in old_indexes:
                number = position.get(old_rows[index.row()].uuid)
                moved.append(self.index(number, index.column())
                             if number is not None and index.column() < self.columnCount() else QModelIndex())
            self.changePersistentIndexList(old_indexes, moved)
            self.layoutChanged.emit()
            if reset_columns:
                self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, max(0, self.columnCount() - 1))
                self.columns_reset.emit()
        if self._touched:
            self._flash.start()

    def _clear_flash(self) -> None:
        touched, self._touched = self._touched, frozenset()
        for number, row in enumerate(self._rows):
            if row.uuid in touched:
                self.dataChanged.emit(self.index(number, 0), self.index(number, self.columnCount() - 1))

    def row(self, number: int) -> Row | None:
        return self._rows[number] if 0 <= number < len(self._rows) else None

    def cell(self, index: QModelIndex):
        row = self.row(index.row())
        if row is None or index.column() < len(FIXED_COLUMNS):
            return None
        return row.cells.get(self._columns[index.column() - len(FIXED_COLUMNS)], ABSENT)

    # ---- Qt model interface ----------------------------------------------

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802, B008
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802, B008
        return 0 if parent.isValid() else len(FIXED_COLUMNS) + len(self._columns)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:  # noqa: N802
        if orientation is not Qt.Orientation.Horizontal:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            if section == 0:
                return "object"
            if section == 1:
                return "concept"
            return self._columns[section - len(FIXED_COLUMNS)]
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        row = self.row(index.row())
        if row is None:
            return None
        column = index.column()
        colors = self._colors
        if role == Qt.ItemDataRole.BackgroundRole:
            return QBrush(QColor(colors.flash)) if row.uuid in self._touched else None
        if column == 0:
            if role == Qt.ItemDataRole.DisplayRole:
                return row.label
            if role == Qt.ItemDataRole.ToolTipRole:
                return f"{row.uuid}\nDouble-click to inspect at this version"
            if role == Qt.ItemDataRole.ForegroundRole:
                return QBrush(QColor(colors.link))
            if role == Qt.ItemDataRole.FontRole and row.label == short(row.uuid):
                return self._mono
            return None
        if column == 1:
            if role == Qt.ItemDataRole.DisplayRole:
                via = tuple(rule for rule in row.rules if rule not in ("all", "match"))
                return row.concept + (f"  ·  via {', '.join(via)}" if via else "")
            if role == Qt.ItemDataRole.ForegroundRole:
                return QBrush(QColor(colors.muted))
            return None
        cell = row.cells.get(self._columns[column - len(FIXED_COLUMNS)], ABSENT)
        if role == Qt.ItemDataRole.DisplayRole:
            if cell.kind == "absent":
                return "—"
            if cell.kind == "ref":
                return f"→ {cell.text}"
            return cell.text
        if role == Qt.ItemDataRole.ToolTipRole:
            if cell.kind == "ref":
                return f"reference to {cell.ref}\nDouble-click to inspect the target at this version"
            return {"absent": "absent: no value stored", "null": "explicit null",
                    "empty-ref": "a reference with no target"}.get(cell.kind, cell.kind)
        if role == Qt.ItemDataRole.ForegroundRole:
            if cell.kind in ("absent", "null", "empty-ref"):
                return QBrush(QColor(colors.faint))
            if cell.kind == "ref":
                return QBrush(QColor(colors.link))
            if cell.kind in ("number", "bigint"):
                return QBrush(QColor(colors.number))
            if cell.kind == "boolean":
                return QBrush(QColor(colors.ok if cell.text == "true" else colors.warn))
            return None
        if role == Qt.ItemDataRole.FontRole:
            if cell.kind in ("null", "empty-ref"):
                return self._italic
            if cell.kind in ("number", "bigint", "bytes"):
                return self._mono
            return None
        if role == Qt.ItemDataRole.TextAlignmentRole and cell.kind in ("number", "bigint"):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None


def attach_rows_model(ctx: Any, appearance: Any, view: QTableView) -> None:
    """``on_mount`` of the declared table: give it a rows model fed by the tab's grips."""
    model = RowsModel(view, ctx.get(appearance))
    view.setModel(model)
    view.verticalHeader().setVisible(False)
    view.verticalHeader().setDefaultSectionSize(30)
    header = view.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    header.setStretchLastSection(False)
    header.setMinimumSectionSize(64)
    header.setDefaultSectionSize(150)
    header.setHighlightSections(False)
    header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
    view.setSortingEnabled(True)
    view.setColumnHidden(1, True)

    def fit() -> None:
        # A previous stretch width includes the spare viewport space. Measure
        # intrinsic sizes before choosing the flexible label for this result.
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        view.setColumnHidden(1, not model.show_concept)
        if header.sortIndicatorSection() != model.sort_column:
            header.setSortIndicator(model.sort_column, model.sort_order)
        view.resizeColumnsToContents()
        for column in range(model.columnCount()):
            if not view.isColumnHidden(column):
                view.setColumnWidth(column, min(320, view.columnWidth(column) + 12))

        columns = model.rowset.columns
        label = next((key for key in LABEL_FIELDS if key in columns), None)
        if label is None:
            label = next((key for key in columns
                          if any(row.cells.get(key, ABSENT).kind == "ref" for row in model.rowset.rows)), None)
        flexible = len(FIXED_COLUMNS) + columns.index(label) if label else 0
        header.setSectionResizeMode(flexible, QHeaderView.ResizeMode.Stretch)

    model.columns_reset.connect(fit, Qt.ConnectionType.QueuedConnection)
    model.watches = [ctx.watch(ROWS, model.set_rows), ctx.watch(appearance, model.set_theme)]


def release_rows_model(view: QTableView) -> None:
    """``on_unmount`` of the declared table: stop the model's grip watches."""
    model = view.model()
    if isinstance(model, RowsModel):
        for stop in model.watches:
            stop()
        model.watches = []


def inspect_row(open_tool: Any, index: QModelIndex) -> None:
    """``on_doubleClicked``: inspect the row, or the target of a reference cell,
    at the version the table showed."""
    model = index.model()
    if not isinstance(model, RowsModel) or not callable(open_tool):
        return
    row = model.row(index.row())
    if row is None:
        return
    cell = model.cell(index)
    uuid = cell.ref if cell is not None and cell.kind == "ref" else row.uuid
    open_tool(ToolLink("inspector", {"uuid": uuid}, {"version": model.rowset.raw_version}))
