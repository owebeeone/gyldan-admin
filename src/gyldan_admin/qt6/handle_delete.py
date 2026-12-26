#@pyrolyze
"""The delete action shared by both handle views. It asks before it acts."""

from __future__ import annotations

from grip_pyrolyze import use_grip
from pyrolyze.api import pyrolyze, use_state
from PySide6.QtCore import QMargins
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt

from gyldan_admin.data.grips import CATALOG_CMD, HANDLE_DELETION
from gyldan_admin.widgets.fmt import call


@pyrolyze
def delete_action(handle, ctx) -> None:
    """Offer deletion of the selected child. Main has no such action."""
    cmd = use_grip(CATALOG_CMD, ctx)
    asked, set_asked = use_state("")

    def confirm() -> None:
        set_asked("")
        call(cmd, "delete_handle", handle.id)

    if handle.parents:
        with Qt.CQWidget(objectName="treeSpacer"):
            with Qt.CQVBoxLayout(contentsMargins=QMargins(0, 4, 0, 4), spacing=4):
                if asked != handle.id:
                    Qt.CQPushButton(
                        "Delete handle…", objectName="deleteHandle", enabled=not handle.children,
                        toolTip="Delete its child handles first" if handle.children else
                        "Permanently delete this handle and its files",
                        on_clicked=lambda: set_asked(handle.id),
                    )
                else:
                    Qt.CQLabel(
                        f"Permanently delete {handle.label} and its files? Changes not merged into "
                        "a parent are lost. This cannot be undone.",
                        objectName="error", wordWrap=True,
                    )
                    with Qt.CQWidget(objectName="treeSpacer"):
                        with Qt.CQHBoxLayout(contentsMargins=QMargins(0, 0, 0, 0), spacing=4):
                            Qt.CQPushButton("Cancel", objectName="cancelDelete", on_clicked=lambda: set_asked(""))
                            Qt.CQPushButton("Delete permanently", objectName="confirmDelete", on_clicked=confirm)


@pyrolyze
def deletion_status(ctx) -> None:
    status = use_grip(HANDLE_DELETION, ctx)
    if status[1]:
        Qt.CQLabel(status[1], objectName="deletionStatus", wordWrap=True)
