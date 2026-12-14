#@pyrolyze
"""The results panel shared by every tool that shows a row set."""

from __future__ import annotations

from functools import partial

from grip_pyrolyze import use_grip
from pyrolyze.api import pyrolyze
from PySide6.QtCore import QMargins
from PySide6.QtWidgets import QAbstractItemView
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt

from gyldan_admin.data.grips import ROWS, ROWS_CMD
from gyldan_admin.view_contract import DESKTOP_OPEN_TOOL, DESKTOP_THEME
from gyldan_admin.shell.theme import palette
from gyldan_admin.widgets.fmt import GROW, GROW_H, call, chip_style, plural, rows_chip
from gyldan_admin.widgets.table import attach_rows_model, inspect_row, release_rows_model


@pyrolyze
def rows_panel(ctx, heading: str, appearance=DESKTOP_THEME) -> None:
    """A status line (how these rows were produced) above the table and its native item model."""
    rows = use_grip(ROWS, ctx)
    cmd = use_grip(ROWS_CMD, ctx)
    theme = use_grip(appearance, ctx)
    open_tool = use_grip(DESKTOP_OPEN_TOOL, ctx)
    chip = rows_chip(rows)
    with Qt.CQWidget(objectName="surface", sizePolicy=GROW):
        with Qt.CQVBoxLayout(contentsMargins=QMargins(0, 0, 0, 0), spacing=0):
            with Qt.CQWidget(objectName="bar", minimumHeight=40, maximumHeight=40):
                with Qt.CQHBoxLayout(contentsMargins=QMargins(14, 0, 10, 0), spacing=10):
                    Qt.CQLabel(heading if heading else (rows.title if rows.title else "Results"), objectName="key")
                    Qt.CQLabel(chip[0], objectName="chip", styleSheet=chip_style(palette(theme) if isinstance(theme, str) else theme.palette, chip[1]),
                               toolTip="The committed version of the rows shown below.")
                    Qt.CQLabel(plural(len(rows.rows), "row"), objectName="muted")
                    Qt.CQLabel(rows.last_change, objectName="faint mono",
                               toolTip="Last applied change: added, updated, removed")
                    Qt.CQLabel("", sizePolicy=GROW_H)
                    Qt.CQPushButton("Stop", objectName="ghost", visible=rows.state in ("live", "loading"),
                                    toolTip="Retire this subscription and keep the rows at their version",
                                    on_clicked=partial(call, cmd, "stop"))
                    Qt.CQPushButton("Resume", objectName="ghost", visible=rows.state == "stopped",
                                    toolTip="Start a new subscription from a fresh snapshot",
                                    on_clicked=partial(call, cmd, "resume"))
            if rows.state == "error" or (rows.message != "" and rows.state == "idle"):
                Qt.CQLabel(rows.message, objectName="error pad" if rows.state == "error" else "muted pad", wordWrap=True)
            Qt.CQTableView(objectName="rows-table", alternatingRowColors=False, sizePolicy=GROW,
                           selectionBehavior=QAbstractItemView.SelectionBehavior.SelectRows,
                           selectionMode=QAbstractItemView.SelectionMode.SingleSelection,
                           editTriggers=QAbstractItemView.EditTrigger.NoEditTriggers, showGrid=False, wordWrap=False,
                           on_mount=partial(attach_rows_model, ctx, appearance), on_unmount=release_rows_model,
                           on_doubleClicked=partial(inspect_row, open_tool))
