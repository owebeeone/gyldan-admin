#@pyrolyze
"""Console: a Python REPL bound to the workspace target."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from grip_pyrolyze import use_grip
from pyrolyze.api import pyrolyze, use_state
from PySide6.QtCore import QMargins
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt

from gyldan_admin.data.grips import CONSOLE, CONSOLE_BUSY, CONSOLE_CMD
from gyldan_admin.qt6.native import follow_output, install_history_keys
from gyldan_admin.widgets.fmt import GROW, GROW_H, call

INPUT_NAME = "console-input"
OUTPUT_NAME = "console-output"
RUN_NAME = "console-run"


def _edit(drafts, set_draft, text):
    drafts["line"] = text
    set_draft(text)


def _submit(cmd: Any, drafts: dict, set_draft: Callable[[Any], None]) -> None:
    """Run the input line and clear it.

    The functional update hands over the latest typed text even when Enter
    arrives before the edit has re-rendered. The line's ``text`` is declared:
    ``text`` is the ``QLineEdit`` USER property, which pyrolyze-qt6 writes only
    when the widget holds a different value, so typing keeps the cursor and
    the undo history.
    """

    def take(line: str) -> str:
        call(cmd, "submit", line)
        return ""

    drafts.pop("line", None)
    set_draft(take)


@pyrolyze
def console_view(env) -> None:
    ctx = env.ctx
    transcript = use_grip(CONSOLE, ctx)
    busy = use_grip(CONSOLE_BUSY, ctx)
    cmd = use_grip(CONSOLE_CMD, ctx)
    draft, set_draft = use_state(env.drafts.get("line", ""))
    submit = partial(_submit, cmd, env.drafts, set_draft)
    with Qt.CQWidget(objectName="surface"):
        with Qt.CQVBoxLayout(contentsMargins=QMargins(10, 10, 10, 10), spacing=8):
            Qt.CQPlainTextEdit(objectName=OUTPUT_NAME, readOnly=True, sizePolicy=GROW, plainText=transcript,
                               on_mount=follow_output)
            with Qt.CQWidget():
                with Qt.CQHBoxLayout(contentsMargins=QMargins(0, 0, 0, 0), spacing=8):
                    Qt.CQLabel("…" if busy else "❯", objectName="brand")
                    Qt.CQLineEdit(objectName=INPUT_NAME, sizePolicy=GROW_H, text=draft,
                                  placeholderText="rows('Loan')   ·   Enter to run, ↑ ↓ for history",
                                  on_textChanged=partial(_edit, env.drafts, set_draft), on_returnPressed=submit,
                                  on_mount=partial(install_history_keys, ctx))
                    Qt.CQPushButton("Run", objectName=RUN_NAME, on_clicked=submit)
                    Qt.CQPushButton("Clear", objectName="ghost", on_clicked=partial(call, cmd, "clear"))
