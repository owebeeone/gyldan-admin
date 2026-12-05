"""The native results table.

Rows are not rendered as widgets: a declared ``CQTableView`` gets one item model
that follows the tab's ROWS grip and updates rows by UUID, so selection and
scroll position survive each delta.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView, QWidget

from ..data.grips import ROWS
from ..data.model import ABSENT, Row, RowSet, short
from ..plugin_api import DESKTOP_OPEN_TOOL, DESKTOP_THEME, TabEnv, ToolLink, intent
from ..shell.theme import palette

FIXED_COLUMNS = ("", "concept")  # label, concept
FLASH_MS = 1600


class RowsModel(QAbstractTableModel):
    columns_reset = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._rows: tuple[Row, ...] = ()
        self._columns: tuple[str, ...] = ()
        self._touched: frozenset[str] = frozenset()
        self._colors = palette("dark")
        self._mono = QFont("Cascadia Mono")
        self._mono.setStyleHint(QFont.StyleHint.Monospace)
        self._italic = QFont()
        self._italic.setItalic(True)
        self._flash = QTimer(self)
        self._flash.setSingleShot(True)
        self._flash.setInterval(FLASH_MS)
        self._flash.timeout.connect(self._clear_flash)
        self.rowset = RowSet()

    def set_theme(self, name: str) -> None:
        self._colors = palette(name)
        if self._rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, self.columnCount() - 1))

    def set_rows(self, rowset: RowSet) -> None:
        """Apply a new row set, keeping rows in place where their UUIDs line up."""
        self.rowset = rowset
        if rowset.state == "loading" and not rowset.rows and self._rows:
            return  # keep showing the previous rows until the snapshot lands
        same_shape = (
            rowset.columns == self._columns and len(rowset.rows) == len(self._rows)
            and all(new.uuid == old.uuid for new, old in zip(rowset.rows, self._rows))
        )
        self._touched = rowset.touched
        if same_shape:
            changed = [i for i, (new, old) in enumerate(zip(rowset.rows, self._rows)) if new.stamp != old.stamp]
            self._rows = rowset.rows
            for index in changed:
                self.dataChanged.emit(self.index(index, 0), self.index(index, self.columnCount() - 1))
        else:
            self.layoutAboutToBeChanged.emit()
            old_uuids = [self._rows[index.row()].uuid if index.row() < len(self._rows) else "" for index in self.persistentIndexList()]
            old_indexes = self.persistentIndexList()
            reset_columns = rowset.columns != self._columns
            self._rows, self._columns = rowset.rows, rowset.columns
            position = {row.uuid: number for number, row in enumerate(self._rows)}
            for index, uuid in zip(old_indexes, old_uuids):
                number = position.get(uuid)
                self.changePersistentIndex(
                    index, self.index(number, index.column()) if number is not None and not reset_columns else QModelIndex())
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


def bind_rows_table(root: QWidget, env: TabEnv, name: str = "rows-table") -> None:
    """Attach the rows model to the declared table view. Safe to call on every reconcile."""
    view = root.findChild(QTableView, name)
    if view is None or view.property("rowsBound"):
        return
    view.setProperty("rowsBound", True)
    model = RowsModel(view)
    view.setModel(model)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    view.setShowGrid(False)
    view.setWordWrap(False)
    view.verticalHeader().setVisible(False)
    view.verticalHeader().setDefaultSectionSize(30)
    header = view.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    header.setStretchLastSection(True)
    header.setDefaultSectionSize(150)
    header.setHighlightSections(False)

    def inspect(index: QModelIndex) -> None:
        row = model.row(index.row())
        if row is None:
            return
        cell = model.cell(index)
        uuid = cell.ref if cell is not None and cell.kind == "ref" else row.uuid
        # The inspection starts at the version displayed when the row was chosen.
        intent(DESKTOP_OPEN_TOOL)(ToolLink("inspector", {"uuid": uuid}, {"version": model.rowset.raw_version}))

    def fit() -> None:
        view.resizeColumnsToContents()
        for column in range(model.columnCount()):
            view.setColumnWidth(column, max(90, min(320, view.columnWidth(column) + 18)))

    model.columns_reset.connect(fit, Qt.ConnectionType.QueuedConnection)
    view.doubleClicked.connect(inspect)
    stops = [env.ctx.watch(ROWS, model.set_rows), env.ctx.watch(DESKTOP_THEME, model.set_theme)]

    def release(*_args: Any) -> None:
        for stop in stops:
            stop()

    view.destroyed.connect(release)
