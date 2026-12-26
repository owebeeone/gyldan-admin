#@pyrolyze
"""Handles: the handle tree of the target's database, and the handle every tool reads."""

from __future__ import annotations

from functools import partial

from grip_pyrolyze import use_grip
from pyrolyze.api import keyed, pyrolyze
from PySide6.QtCore import QMargins
from PySide6.QtCore import Qt as QtCore
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt

from gyldan_admin.data.grips import CATALOG_CMD, HANDLES, SCHEMA, TARGET
from gyldan_admin.qt6.handle_delete import delete_action, deletion_status
from gyldan_admin.widgets.fmt import GROW_H, GROW_V, call, plural

NO_BAR = QtCore.ScrollBarPolicy.ScrollBarAlwaysOff
SELECTABLE = QtCore.TextInteractionFlag.TextSelectableByMouse
INDENT = 18


def _row_text(handle) -> str:
    kind = "root" if not handle.parents else (
        "child of " + ", ".join(parent[:8] for parent in handle.parents))
    return f"{handle.label}   ·   {kind}"


@pyrolyze
def handle_card(handle, ctx) -> None:
    schema = use_grip(SCHEMA, ctx)
    facts = handle.facts
    if schema.state == "live" and schema.handle_id == handle.id:
        facts = (*facts, ("committed", schema.version), ("own changes", str(schema.change)))
    with Qt.CQWidget(objectName="card"):
        with Qt.CQVBoxLayout(contentsMargins=QMargins(10, 8, 10, 8), spacing=3):
            Qt.CQLabel("TARGET HANDLE", objectName="section")
            for fact in keyed(facts, key=lambda fact: fact[0]):
                with Qt.CQWidget():
                    with Qt.CQHBoxLayout(contentsMargins=QMargins(0, 0, 0, 0), spacing=8):
                        Qt.CQLabel(fact[0], objectName="key")
                        Qt.CQLabel(fact[1], objectName="muted mono", wordWrap=True, sizePolicy=GROW_H,
                                   textInteractionFlags=SELECTABLE)


@pyrolyze
def handles_view(env) -> None:
    ctx = env.ctx
    handles = use_grip(HANDLES, ctx)
    target = use_grip(TARGET, ctx)
    cmd = use_grip(CATALOG_CMD, ctx)
    current = "" if target is None else target.handle
    with Qt.CQScrollArea(widgetResizable=True, objectName="surface", horizontalScrollBarPolicy=NO_BAR):
        with Qt.CQWidget(objectName="surface"):
            with Qt.CQVBoxLayout(contentsMargins=QMargins(12, 10, 12, 12), spacing=6):
                Qt.CQLabel(
                    f"HANDLES · {plural(len(handles.handles), 'handle')}" if handles.state == "live" else "HANDLES",
                    objectName="section",
                )
                if target is None:
                    Qt.CQLabel("Select a database in the Catalog.", objectName="faint")
                if handles.state == "opening":
                    Qt.CQLabel("Reading handles…", objectName="muted")
                if handles.state == "error":
                    Qt.CQLabel(handles.message, objectName="error", wordWrap=True)
                for handle in keyed(handles.handles, key=lambda handle: handle.id):
                    with Qt.CQWidget():
                        with Qt.CQHBoxLayout(contentsMargins=QMargins(handle.depth * INDENT, 0, 0, 0), spacing=0):
                            Qt.CQPushButton(
                                _row_text(handle), objectName="item", checkable=True,
                                checked=current == handle.key, sizePolicy=GROW_H,
                                toolTip=f"{handle.id}\nClick to make this the handle every tool reads",
                                on_clicked=partial(call, cmd, "select_handle", handle.key, handle.path),
                            )
                    if current == handle.key:
                        handle_card(handle, ctx)
                        delete_action(handle, ctx)
                deletion_status(ctx)
                if handles.state == "live":
                    Qt.CQPushButton("Refresh handles", on_clicked=partial(call, cmd, "refresh_handles"))
                Qt.CQLabel("", sizePolicy=GROW_V)
