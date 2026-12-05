#@pyrolyze
"""Console: a Python REPL bound to the workspace target."""

from __future__ import annotations

from functools import partial

from grip_pyrolyze import use_grip
from pyrolyze.api import pyrolyze
from PySide6.QtCore import QMargins
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt

from gyldan_admin.data.grips import CONSOLE_BUSY, CONSOLE_CMD
from gyldan_admin.widgets.fmt import GROW, GROW_H, call


@pyrolyze
def console_view(env) -> None:
    ctx = env.ctx
    busy = use_grip(CONSOLE_BUSY, ctx)
    cmd = use_grip(CONSOLE_CMD, ctx)
    with Qt.CQWidget(objectName="surface"):
        with Qt.CQVBoxLayout(contentsMargins=QMargins(10, 10, 10, 10), spacing=8):
            Qt.CQPlainTextEdit(objectName="console-output", readOnly=True, sizePolicy=GROW)
            with Qt.CQWidget():
                with Qt.CQHBoxLayout(contentsMargins=QMargins(0, 0, 0, 0), spacing=8):
                    Qt.CQLabel("…" if busy else "❯", objectName="brand")
                    Qt.CQLineEdit(objectName="console-input", sizePolicy=GROW_H,
                                  placeholderText="rows('Loan')   ·   Enter to run, ↑ ↓ for history")
                    Qt.CQPushButton("Run", objectName="console-run")
                    Qt.CQPushButton("Clear", objectName="ghost", on_clicked=partial(call, cmd, "clear"))
