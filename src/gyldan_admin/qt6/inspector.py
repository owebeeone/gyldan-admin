#@pyrolyze
"""Inspector: one object, its typed values and its references in one fixed view."""

from __future__ import annotations

from functools import partial

from grip_pyrolyze import use_grip
from pyrolyze.api import keyed, pyrolyze
from PySide6.QtCore import QMargins
from PySide6.QtCore import Qt as QtCore
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt

from gyldan_admin.data.grips import CATALOG_CMD, HANDLE_LINK_ERROR, INSPECTION, INSPECTION_CMD
from gyldan_admin.view_contract import DESKTOP_OPEN_TOOL, DESKTOP_SET_TAB_PARAMS, DESKTOP_TABS, ToolLink
from gyldan_admin.shell.theme import palette
from gyldan_admin.widgets.fmt import GROW_H, GROW_V, call, chip_style, launch

NO_MARGIN = QMargins(0, 0, 0, 0)
SELECTABLE = QtCore.TextInteractionFlag.TextSelectableByMouse
TOP = QtCore.AlignmentFlag.AlignTop
NO_BAR = QtCore.ScrollBarPolicy.ScrollBarAlwaysOff

VALUE_CLASS = {
    "number": "number", "bigint": "number", "bytes": "mono", "boolean": "ok",
    "null": "faint", "absent": "faint", "empty-ref": "faint", "unknown": "mono",
}
VALUE_TEXT = {"absent": "— absent", "null": "null (explicit)", "empty-ref": "reference with no target"}


def _kept(tabs, tab_id: str) -> bool:
    for tab in tabs or ():
        if tab.id == tab_id:
            return bool(tab.params.get("keep"))
    return False


def _follow_reference(env, version, uuid: str) -> None:
    ctx = env.ctx
    if _kept(ctx.get(DESKTOP_TABS), env.tab_id):
        link = ToolLink("inspector", {"uuid": uuid}, {"version": version, "beside": env.tab_id})
        launch(ctx.get(DESKTOP_OPEN_TOOL), link)
    else:
        call(ctx.get(INSPECTION_CMD), "follow", uuid)


@pyrolyze
def value_cell(cell, follow, open_handle, kept: bool, label: str, resolved: bool) -> None:
    if cell.kind == "ref" and resolved:
        action = "Open in another Inspector at this version" if kept else "Follow in this same view"
        Qt.CQPushButton(f"→ {label}", objectName="link", toolTip=f"{cell.ref}\n{action}",
                        on_clicked=partial(follow, cell.ref))
    if cell.kind == "ref" and not resolved:
        Qt.CQLabel(f"▲ {cell.ref}", objectName="warn mono", toolTip="This target cannot be resolved in this view.",
                   textInteractionFlags=SELECTABLE)
    if cell.kind == "handle":
        Qt.CQPushButton(f"→ {cell.text}", objectName="link", toolTip="Use this handle for all tools",
                        accessibleName=f"Use handle {cell.text}", on_clicked=partial(open_handle, cell.ref))
    if cell.kind not in ("ref", "handle"):
        Qt.CQLabel(VALUE_TEXT.get(cell.kind, cell.text), objectName=VALUE_CLASS.get(cell.kind, "value"),
                   wordWrap=True, sizePolicy=GROW_H, textInteractionFlags=SELECTABLE)


@pyrolyze
def field_row(field, follow, open_handle, kept: bool) -> None:
    with Qt.CQWidget(objectName="row"):
        with Qt.CQHBoxLayout(contentsMargins=QMargins(14, 7, 14, 7), spacing=10):
            with Qt.CQWidget(minimumWidth=128, maximumWidth=128):
                with Qt.CQVBoxLayout(contentsMargins=NO_MARGIN, spacing=0):
                    Qt.CQLabel(field.name, objectName="key")
                    Qt.CQLabel(
                        (f"→ {field.target}" if field.target else field.type)
                        + (" map" if field.keyed else "") + (" · required" if field.required else ""),
                        objectName="faint mono",
                    )
            with Qt.CQWidget(sizePolicy=GROW_H):
                with Qt.CQVBoxLayout(contentsMargins=NO_MARGIN, spacing=2):
                    if not field.keyed:
                        value_cell(field.cell, follow, open_handle, kept, field.ref_label, field.resolved)
                    if field.keyed and len(field.entries) == 0:
                        Qt.CQLabel("— no entries", objectName="faint")
                    for entry in keyed(field.entries, key=lambda entry: entry.key):
                        with Qt.CQWidget():
                            with Qt.CQHBoxLayout(contentsMargins=NO_MARGIN, spacing=8):
                                Qt.CQLabel(entry.key, objectName="muted mono", minimumWidth=70)
                                value_cell(entry.cell, follow, open_handle, kept, entry.ref_label, entry.resolved)


@pyrolyze
def inspector_view(env) -> None:
    ctx = env.ctx
    item = use_grip(INSPECTION, ctx)
    cmd = use_grip(INSPECTION_CMD, ctx)
    catalog = use_grip(CATALOG_CMD, ctx)
    linked_tab, linked_record, handle_error = use_grip(HANDLE_LINK_ERROR, ctx)
    theme = use_grip(env.appearance, ctx)
    tabs = use_grip(DESKTOP_TABS, ctx)
    set_params = use_grip(DESKTOP_SET_TAB_PARAMS, ctx)
    kept = _kept(tabs, env.tab_id)
    follow = partial(_follow_reference, env, item.raw_version)

    def open_handle(handle_id):
        call(catalog, "follow_handle", handle_id, env.tab_id, item.uuid)

    with Qt.CQWidget(objectName="surface"):
        with Qt.CQVBoxLayout(contentsMargins=NO_MARGIN, spacing=0):
            with Qt.CQWidget(objectName="bar"):
                with Qt.CQVBoxLayout(contentsMargins=QMargins(14, 10, 10, 10), spacing=6):
                    with Qt.CQWidget():
                        with Qt.CQHBoxLayout(contentsMargins=NO_MARGIN, spacing=8):
                            Qt.CQLabel(item.label if item.label else "Inspector", objectName="title",
                                       textInteractionFlags=SELECTABLE)
                            Qt.CQLabel(item.concept, objectName="chip", visible=item.concept != "")
                            Qt.CQLabel("", sizePolicy=GROW_H)
                            Qt.CQLabel(
                                f"◆ pinned  {item.version}", objectName="chip", visible=item.version != "",
                                styleSheet=chip_style(palette(theme) if isinstance(theme, str) else theme.palette, "accent"),
                                toolTip="Every value and reference hop here is read at this one committed version.",
                            )
                    Qt.CQLabel(item.uuid, objectName="faint mono", textInteractionFlags=SELECTABLE,
                               visible=item.uuid != "")
                    with Qt.CQWidget():
                        with Qt.CQHBoxLayout(contentsMargins=NO_MARGIN, spacing=6):
                            Qt.CQPushButton("◂ Back", enabled=len(item.trail) > 0,
                                            toolTip="Return to the previous object in this view",
                                            on_clicked=partial(call, cmd, "back"))
                            Qt.CQPushButton("Latest", enabled=item.uuid != "",
                                            toolTip="Read this object again at a newly captured version",
                                            on_clicked=partial(call, cmd, "latest"))
                            Qt.CQPushButton(
                                "Kept ✓" if kept else "Keep", checkable=True, checked=kept,
                                toolTip="Keep this inspection as evidence: the next object opens in a new tab",
                                on_clicked=partial(launch, set_params, env.tab_id, {"keep": not kept}),
                            )
                            Qt.CQLabel("", sizePolicy=GROW_H)
                    if len(item.trail) > 0:
                        Qt.CQLabel("via  " + "  ›  ".join(tuple(hop[1] for hop in item.trail)), objectName="muted")
            if item.state == "empty":
                Qt.CQLabel("Double-click a row or a reference to inspect an object.", objectName="muted pad",
                           wordWrap=True, alignment=TOP)
            if item.state == "loading":
                Qt.CQLabel("Reading…", objectName="muted pad")
            if item.state == "error":
                Qt.CQLabel(item.message, objectName="error pad", wordWrap=True)
            if handle_error and linked_tab == env.tab_id and linked_record == item.uuid:
                Qt.CQLabel(handle_error, objectName="error pad", wordWrap=True)
            with Qt.CQScrollArea(widgetResizable=True, objectName="surface", horizontalScrollBarPolicy=NO_BAR):
                with Qt.CQWidget(objectName="surface"):
                    with Qt.CQVBoxLayout(contentsMargins=NO_MARGIN, spacing=0):
                        for field in keyed(item.fields, key=lambda field: field.name):
                            field_row(field, follow, open_handle, kept)
                        Qt.CQLabel("", sizePolicy=GROW_V)
