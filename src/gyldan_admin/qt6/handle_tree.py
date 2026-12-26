#@pyrolyze
"""Gryth handle picker and read-only metadata for the active target."""

from functools import partial

from grip_pyrolyze import use_grip
from pyrolyze.api import keyed, pyrolyze, use_state
from pyrolyze_graph import Graph, Node, Palette
from pyrolyze_graph.qt6_view import GraphView
from pyrolyze_qt6.motion import reduced_motion
from pyrolyze.motion import Motion
from PySide6.QtCore import QMargins
from PySide6.QtCore import Qt as Core
from PySide6.QtWidgets import QApplication, QSizePolicy
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt

from gyldan_admin.data.grips import CATALOG_CMD, HANDLES, SCHEMA, TARGET
from gyldan_admin.qt6.handle_delete import delete_action, deletion_status
from gyldan_admin.widgets.fmt import call

ROW = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
HINT = QSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
HINT.setHeightForWidth(True)
VALUE = QSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
VALUE.setHeightForWidth(True)


def tree_rows(handles):
    """Show a shared child once, under its deepest parent. Details list all parents."""
    children = {None: []}
    depths = {}
    for handle in handles:
        parent = max((p for p in handle.parents if p in depths), key=depths.get, default=None)
        depths[handle.id] = handle.depth
        children.setdefault(parent, []).append(handle)

    def visit(parent, prefix):
        siblings = children.get(parent, ())
        for index, handle in enumerate(siblings):
            last = index == len(siblings) - 1
            branch = "" if parent is None else ("└─ " if last else "├─ ")
            yield handle, prefix + branch
            yield from visit(handle.id, prefix + ("" if parent is None else "   " if last else "│  "))

    return tuple(visit(None, ""))


def align_top(layout):
    layout.setAlignment(Core.AlignTop)


def copy_id(identity):
    QApplication.clipboard().setText(identity)


@pyrolyze
def identity_row(identity):
    with Qt.CQWidget(objectName="identityRow"):
        with Qt.CQHBoxLayout(contentsMargins=QMargins(0, 0, 0, 0), spacing=4):
            Qt.CQLabel(identity[:8] + "…", objectName="handleValue", toolTip=identity,
                       textInteractionFlags=Core.TextSelectableByMouse)
            Qt.CQPushButton("Copy ID", objectName="copyHandle", accessibleName="Copy full ID " + identity,
                            cursor=Core.PointingHandCursor, toolTip=identity, on_clicked=partial(copy_id, identity))


@pyrolyze
def details(handle, ctx):
    schema = use_grip(SCHEMA, ctx)
    with Qt.CQWidget(objectName="handleDetails"):
        with Qt.CQVBoxLayout(motion=Motion.OFF, contentsMargins=QMargins(12, 12, 12, 14), spacing=3):
            Qt.CQLabel("ACTIVE HANDLE", objectName="handleCaption")
            if handle.key == "main":
                Qt.CQLabel(handle.label, objectName="handleName")
            identity_row(handle.id)
            Qt.CQLabel("Parents", objectName="handleKey")
            if not handle.parents:
                Qt.CQLabel("None (root)", objectName="handleValue")
            for parent in keyed(handle.parents, key=lambda identity: identity):
                identity_row(parent)
            if schema.state == "live" and schema.handle_id == handle.id:
                Qt.CQLabel("Committed version", objectName="handleKey")
                Qt.CQLabel(schema.version, objectName="handleValue", wordWrap=True, minimumWidth=0,
                           sizePolicy=VALUE, textInteractionFlags=Core.TextSelectableByMouse)
                Qt.CQLabel("Own changes   " + str(schema.change), objectName="handleKey")
            Qt.CQLabel("Children   " + str(handle.children), objectName="handleKey")


def handle_graph(handles, selected, appearance, mode):
    theme = appearance.palette
    palette = Palette(theme.canvas, theme.panel, theme.text, theme.muted, theme.accent,
                      theme.selection or theme.window)
    nodes = tuple(Node(h.id, h.label, h.parents) for h in handles)
    return Graph(nodes, selected.id if selected else None, mode, palette,
                 appearance.effective_speed(reduced_motion()) != "off",
                 12 * appearance.zoom * appearance.font_scale / 10)


def choose_handle(handles, cmd, identity):
    handle = next((h for h in handles if h.id == identity), None)
    if handle:
        call(cmd, "select_handle", handle.key, handle.path)


@pyrolyze
def handles_view(env):
    mode, set_mode = use_state("hierarchy")
    appearance = use_grip(env.appearance, env.ctx)
    handles = use_grip(HANDLES, env.ctx)
    target = use_grip(TARGET, env.ctx)
    cmd = use_grip(CATALOG_CMD, env.ctx)
    current = "" if target is None else target.handle
    rows = tree_rows(handles.handles)
    selected = next((h for h in handles.handles if h.key == current), None)
    with Qt.CQScrollArea(widgetResizable=True, objectName="surface"):
        with Qt.CQWidget(objectName="handleTree"):
            with Qt.CQVBoxLayout(motion=Motion.OFF, contentsMargins=QMargins(12, 14, 12, 12), spacing=5, on_mount=align_top):
                Qt.CQLabel("Handles  ·  " + str(len(rows)), objectName="handleHeading", sizePolicy=ROW)
                if target is None:
                    Qt.CQLabel("Select a database in Catalog.", objectName="muted", wordWrap=True)
                if handles.state == "opening":
                    Qt.CQLabel("Reading handles…", objectName="muted")
                if handles.state == "error":
                    Qt.CQLabel(handles.message, objectName="error", wordWrap=True)
                if rows:
                    Qt.CQLabel("Choose a handle for all tools.", objectName="handleHint", wordWrap=True, sizePolicy=HINT)
                    with Qt.CQWidget(objectName="treeSpacer"):
                        with Qt.CQHBoxLayout(contentsMargins=QMargins(0, 0, 0, 0), spacing=4):
                            Qt.CQPushButton("Map", checkable=True, checked=mode == "hierarchy", autoExclusive=True,
                                            toolTip="Parent and child levels", on_clicked=lambda: set_mode("hierarchy"))
                            Qt.CQPushButton("Force", checkable=True, checked=mode == "force", autoExclusive=True,
                                            toolTip="Spring layout", on_clicked=lambda: set_mode("force"))
                            Qt.CQPushButton("Tree", checkable=True, checked=mode == "tree", autoExclusive=True,
                                            toolTip="Keyboard-accessible list", on_clicked=lambda: set_mode("tree"))
                if rows and mode != "tree":
                    with Qt.CQWidget(minimumHeight=245, maximumHeight=245):
                        with Qt.CQVBoxLayout(motion=Motion.OFF, contentsMargins=QMargins(0, 0, 0, 0)):
                            GraphView(handle_graph(handles.handles, selected, appearance, mode),
                                      partial(choose_handle, handles.handles, cmd))
                if mode == "tree":
                    for entry in keyed(rows, key=lambda row: row[0].id):
                        handle = entry[0]
                        active = current == handle.key
                        Qt.CQPushButton(
                            entry[1] + ("●  " if active else "○  ") + handle.label,
                            objectName="item", checkable=True, autoExclusive=True, checked=active,
                            cursor=Core.PointingHandCursor, sizePolicy=ROW, minimumHeight=36,
                            accessibleName=handle.label, accessibleDescription="Use this handle for all tools",
                            toolTip=handle.id,
                            on_clicked=partial(call, cmd, "select_handle", handle.key, handle.path),
                        )
                Qt.CQWidget(objectName="treeSpacer", minimumHeight=6, maximumHeight=6)
                if selected is not None:
                    details(selected, env.ctx)
                    delete_action(selected, env.ctx)
                deletion_status(env.ctx)
                if handles.state == "live":
                    Qt.CQPushButton("Refresh handles", on_clicked=partial(call, cmd, "refresh_handles"))
