"""The Workbench window manager.

The shell owns windows, tabs, docking areas, focus and layout. A plugin owns
its taps, sources, commands and rendering. The desktop document (the open tabs,
their params, area sizes and theme) is the only persisted artifact and holds
serializable references only; taps, contexts and widgets are rebuilt from it.

Each tab is one PyRolyze root mounted in a native tab widget, with a grip
context that lives exactly as long as the tab record.
"""

from __future__ import annotations

import json
import traceback
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from grip_core import MultiAtomValueTap
from PySide6.QtCore import QEvent, QMimeData, QPoint, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QDrag, QMouseEvent
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QMainWindow, QSplitter, QStackedWidget, QTabBar, QTabWidget,
    QToolButton, QVBoxLayout, QWidget,
)

from .. import runtime as rt
from ..plugin_api import (
    DESKTOP_CLOSE_TAB, DESKTOP_NOTICE, DESKTOP_OPEN_TOOL, DESKTOP_PICK_DIRECTORY, DESKTOP_SET_TAB_PARAMS,
    DESKTOP_SET_THEME, DESKTOP_STATUS, DESKTOP_TABS, DESKTOP_THEME, PLUGIN_REGISTRY, ROLES, TabEnv, TabRecord,
    ToolDef, ToolLink, all_tools,
)
from . import theme

DOCUMENT_VERSION = 1
TAB_MIME = "application/x-gyldan-admin-tab"


class _AreaBar(QTabBar):
    """A tab bar that reorders tabs natively and hands a tab pulled off it to a drag."""

    def __init__(self, desktop: "Desktop") -> None:
        super().__init__()
        self._desktop = desktop
        self._held = ""

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        self._held = ""
        if event.button() == Qt.MouseButton.LeftButton:
            index = self.tabAt(event.position().toPoint())
            if index >= 0:
                self._held = str(self.parent().widget(index).property("tabId") or "")
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        pulled_off = not self.rect().adjusted(-30, -18, 30, 18).contains(event.position().toPoint())
        if self._held and event.buttons() & Qt.MouseButton.LeftButton and pulled_off:
            held, self._held = self._held, ""
            # End Qt's own in-bar move before the drag takes the mouse.
            super().mouseReleaseEvent(QMouseEvent(
                QEvent.Type.MouseButtonRelease, event.position(), event.globalPosition(),
                Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
            self._desktop.drag_tab(self, held)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        self._held = ""
        super().mouseReleaseEvent(event)


class _Area(QTabWidget):
    """One docking area. It accepts a tab dragged from any area."""

    def __init__(self, desktop: "Desktop", role: str) -> None:
        super().__init__()
        self._desktop = desktop
        self.role = role
        self.setTabBar(_AreaBar(desktop))
        self.setAcceptDrops(True)

    def _mark(self, on: bool) -> None:
        if bool(self.property("dropTarget")) != on:
            self.setProperty("dropTarget", on)
            self.style().unpolish(self)
            self.style().polish(self)

    def _index_at(self, point: QPoint) -> int:
        bar = self.tabBar()
        inside = bar.mapFrom(self, point)
        if not bar.rect().adjusted(0, -8, self.width(), 8).contains(inside):
            return self.count()
        index = bar.tabAt(inside)
        if index < 0:
            return self.count()
        return index + 1 if inside.x() > bar.tabRect(index).center().x() else index

    def dragEnterEvent(self, event: Any) -> None:  # noqa: N802 - Qt override
        if event.mimeData().hasFormat(TAB_MIME):
            self._mark(True)
            event.acceptProposedAction()

    def dragMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt override
        if event.mimeData().hasFormat(TAB_MIME):
            event.acceptProposedAction()

    def dragLeaveEvent(self, event: Any) -> None:  # noqa: N802 - Qt override
        self._mark(False)

    def dropEvent(self, event: Any) -> None:  # noqa: N802 - Qt override
        self._mark(False)
        if event.mimeData().hasFormat(TAB_MIME):
            tab_id = bytes(event.mimeData().data(TAB_MIME)).decode()
            self._desktop.move_tab(tab_id, self.role, self._index_at(event.position().toPoint()))
            event.acceptProposedAction()


@dataclass
class _Tab:
    record: TabRecord
    tool: ToolDef | None
    context: Any
    taps: list[Any] = field(default_factory=list)
    root: rt.QtRoot | None = None
    widget: QWidget | None = None


def _on_ui(fn):
    """Intents may be called from any thread; the desktop only runs on Qt's."""

    def call(*args: Any) -> None:
        if rt.on_ui_thread():
            fn(*args)
        else:
            rt.ui_post(lambda: fn(*args))

    return call


class Desktop(QMainWindow):
    def __init__(self, state_file: Path | None, chrome: Any) -> None:
        super().__init__()
        self._state_file = state_file
        self._tabs: dict[str, _Tab] = {}
        self._restoring = False
        self._dragging = False
        self._extras: dict[str, Any] = {}  # plugin-owned document sections (session state)
        self._session_readers: dict[str, Any] = {}
        self._theme = "dark"
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self._save)

        self._tap = MultiAtomValueTap({
            DESKTOP_TABS: (),
            DESKTOP_STATUS: "",
            DESKTOP_THEME: self._theme,
            DESKTOP_OPEN_TOOL: _on_ui(self.open_tool),
            DESKTOP_CLOSE_TAB: _on_ui(self.close_tab),
            DESKTOP_SET_TAB_PARAMS: _on_ui(self.set_tab_params),
            DESKTOP_NOTICE: _on_ui(self.notice),
            DESKTOP_PICK_DIRECTORY: _on_ui(self.pick_directory),
            DESKTOP_SET_THEME: _on_ui(self.set_theme),
        })
        rt.home.register_tap(self._tap)

        self.setWindowTitle("Gyldan Workbench")
        self.resize(1480, 900)
        self._areas: dict[str, _Area] = {role: self._make_area(role) for role in ROLES}
        self._chrome = [
            rt.mount_root(chrome.header, rt.ui_ctx()),
            rt.mount_root(chrome.rail, rt.ui_ctx()),
            rt.mount_root(chrome.status, rt.ui_ctx()),
            rt.mount_root(chrome.welcome, rt.ui_ctx()),
        ]
        header, rail, status, welcome = (root.widget for root in self._chrome)

        self._stage_stack = QStackedWidget()
        self._stage_stack.addWidget(welcome)
        self._stage_stack.addWidget(self._areas["stage"])
        self._middle = QSplitter(Qt.Orientation.Vertical)
        self._middle.addWidget(self._stage_stack)
        self._middle.addWidget(self._areas["pulse"])
        self._middle.setStretchFactor(0, 3)
        self._middle.setStretchFactor(1, 1)
        self._columns = QSplitter(Qt.Orientation.Horizontal)
        self._columns.addWidget(self._areas["explorer"])
        self._columns.addWidget(self._middle)
        self._columns.addWidget(self._areas["detail"])
        self._columns.setStretchFactor(1, 1)
        self._areas["explorer"].setMinimumWidth(300)
        self._areas["detail"].setMinimumWidth(380)
        self._stage_stack.setMinimumWidth(420)
        self._areas["pulse"].setMinimumHeight(170)
        self._sizes = {"columns": [330, 760, 400], "middle": [620, 250]}
        for splitter in (self._columns, self._middle):
            splitter.setChildrenCollapsible(False)
            splitter.splitterMoved.connect(self._remember_sizes)

        body = QWidget()
        row = QHBoxLayout(body)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(rail)
        work = QWidget()
        work_layout = QVBoxLayout(work)
        work_layout.setContentsMargins(8, 8, 8, 8)
        work_layout.addWidget(self._columns)
        row.addWidget(work, 1)
        central = QWidget()
        column = QVBoxLayout(central)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(header)
        column.addWidget(body, 1)
        column.addWidget(status)
        self.setCentralWidget(central)
        self._apply_theme()
        self._sync_areas()

    # ---- areas ----------------------------------------------------------

    def _make_area(self, role: str) -> _Area:
        area = _Area(self, role)
        area.setDocumentMode(False)
        area.setTabsClosable(False)  # each tab carries its own themed close button
        area.setMovable(True)
        area.setElideMode(Qt.TextElideMode.ElideRight)
        area.tabCloseRequested.connect(lambda index, a=area: self.close_tab(a.widget(index).property("tabId")))
        area.currentChanged.connect(lambda *_: self._changed())
        return area

    def _sync_areas(self) -> None:
        for role, area in self._areas.items():
            shown = area.count() > 0 or self._dragging  # an empty area is a drop zone during a drag
            if role == "stage":
                self._stage_stack.setCurrentIndex(1 if shown else 0)
            else:
                area.setVisible(shown)
        if not self._restoring:
            self._apply_sizes()

    def _apply_sizes(self) -> None:
        """Give each visible area its remembered share; hidden areas take none."""
        columns = [size if widget.isVisibleTo(self._columns) or widget is self._middle else 0
                   for size, widget in zip(self._sizes["columns"], (self._areas["explorer"], self._middle, self._areas["detail"]))]
        middle = [self._sizes["middle"][0], self._sizes["middle"][1] if self._areas["pulse"].isVisibleTo(self._middle) else 0]
        self._columns.setSizes(columns)
        self._middle.setSizes(middle)

    def _remember_sizes(self, *_args: Any) -> None:
        for key, splitter in (("columns", self._columns), ("middle", self._middle)):
            for index, size in enumerate(splitter.sizes()):
                if size > 0:
                    self._sizes[key][index] = size
        self._changed()

    # ---- intents --------------------------------------------------------

    def tools(self) -> dict[str, ToolDef]:
        return all_tools(rt.ui_ctx().get(PLUGIN_REGISTRY))

    def open_tool(self, link: ToolLink) -> None:
        """Open ``link``, reusing a tab where the tool's policy allows it."""
        tool = self.tools().get(link.tool_id)
        if tool is None:
            self.notice(f"No plugin provides the tool '{link.tool_id}'.")
            return
        beside = link.transient.get("beside")
        origin = self._tabs.get(beside) if beside is not None else None
        if beside is not None and origin is None:
            return
        params = dict(link.params)
        watch_area = None
        if link.tool_id == "instances" and origin is None:
            for tab in self._tabs.values():
                if (tab.record.tool_id == "ontology"
                        and self._areas[tab.record.area].currentWidget() is tab.widget):
                    watch_area = "stage" if tab.record.area == "detail" else "detail"
                    break
        existing = [] if origin else [tab for tab in self._tabs.values() if tab.record.tool_id == link.tool_id]
        chosen: _Tab | None = None
        if tool.reuse == "single" and existing:
            chosen = existing[0]
        elif tool.reuse == "match":
            chosen = next((tab for tab in existing if dict(tab.record.params) == params), None)
        elif tool.reuse == "preview":
            chosen = next((tab for tab in existing if not tab.record.params.get("keep")), None)
        if chosen is not None:
            if dict(chosen.record.params) != params or link.transient:
                if tool.retarget is not None:
                    tool.retarget(chosen.taps, params, dict(link.transient))
                self.set_tab_params(chosen.record.id, params)
            if watch_area and chosen.record.area != watch_area:
                self.move_tab(chosen.record.id, watch_area)
            self._focus(chosen)
            return
        area = watch_area or (tool.role if tool.role in ROLES else "stage")
        if origin is not None:
            area = origin.record.area
        record = TabRecord(uuid.uuid4().hex[:10], link.tool_id, area, params)
        self._focus(self._mount(record, dict(link.transient)))
        self._changed()

    def close_tab(self, tab_id: str) -> None:
        tab = self._tabs.pop(tab_id, None)
        if tab is None:
            return
        area = self._areas[tab.record.area]
        if tab.widget is not None:
            index = area.indexOf(tab.widget)
            if index >= 0:
                area.removeTab(index)
        self._dispose(tab)
        self._sync_areas()
        self._changed()

    def drag_tab(self, bar: QTabBar, tab_id: str) -> None:
        """Carry a tab pulled off its bar until it is dropped on an area."""
        tab = self._tabs.get(tab_id)
        if tab is None or tab.widget is None:
            return
        drag = QDrag(bar)
        data = QMimeData()
        data.setData(TAB_MIME, tab_id.encode())
        drag.setMimeData(data)
        index = self._areas[tab.record.area].indexOf(tab.widget)
        if index >= 0:
            drag.setPixmap(bar.grab(bar.tabRect(index)))
        self._dragging = True
        self._sync_areas()
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            self._dragging = False
            for area in self._areas.values():
                area._mark(False)
            self._sync_areas()

    def move_tab(self, tab_id: str, role: str, index: int | None = None) -> None:
        """Move a tab to ``role`` at ``index`` (the end if omitted). Its context and taps stay."""
        tab = self._tabs.get(tab_id)
        if tab is None or tab.widget is None or role not in self._areas:
            return
        source, dest = self._areas[tab.record.area], self._areas[role]
        old = source.indexOf(tab.widget)
        index = dest.count() if index is None else max(0, min(index, dest.count()))
        if source is dest:
            if index > old:
                index -= 1
            if index != old:
                source.tabBar().moveTab(old, index)
        else:
            if old >= 0:
                source.removeTab(old)
            tab.record = replace(tab.record, area=role)
            self._place(tab, index)
        dest.setCurrentWidget(tab.widget)
        self._sync_areas()
        self._changed()

    def set_tab_params(self, tab_id: str, params: dict) -> None:
        """Merge ``params`` into the tab record: the persisted per-tab inputs."""
        tab = self._tabs.get(tab_id)
        if tab is None:
            return
        merged = {**tab.record.params, **params}
        if merged == dict(tab.record.params):
            return
        tab.record = replace(tab.record, params=merged)
        if tab.widget is not None:
            area = self._areas[tab.record.area]
            index = area.indexOf(tab.widget)
            if index >= 0:
                area.setTabText(index, self._title(tab))
        self._changed()

    def notice(self, text: str) -> None:
        self._tap.set(DESKTOP_STATUS, text)

    def pick_directory(self, on_chosen: Any) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose a Gyldan catalog directory")
        if chosen:
            on_chosen(chosen)

    def set_theme(self, name: str) -> None:
        self._theme = name if name in theme.PALETTES else "dark"
        self._tap.set(DESKTOP_THEME, self._theme)
        self._apply_theme()
        self._changed()

    def _apply_theme(self) -> None:
        QApplication.instance().setStyleSheet(theme.style_sheet(self._theme))

    # ---- tab lifecycle --------------------------------------------------

    def _title(self, tab: _Tab) -> str:
        tool = tab.tool
        if tool is None:
            return f"⚠ {tab.record.tool_id}"
        text = tool.title(tab.record.params) if tool.title is not None else tool.label
        return f"{tool.glyph}  {text}"

    def _mount(self, record: TabRecord, transient: dict) -> _Tab:
        tool = self.tools().get(record.tool_id)
        context = rt.main.get_or_create_child_context(f"tab:{record.id}")
        tab = _Tab(record, tool, context)
        self._tabs[record.id] = tab
        if tool is None:
            # A stored layout survives a missing plugin.
            widget: QWidget = QLabel(f"No installed plugin provides the tool “{record.tool_id}”.")
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
        else:
            try:
                if tool.tab_taps is not None:
                    for tap in tool.tab_taps(record.id, dict(record.params), transient):
                        context.register_tap(tap)
                        tab.taps.append(tap)
                env = TabEnv(record.id, record.tool_id, rt.UiCtx(context))
                tab.root = rt.mount_root(tool.view, env)
                widget = tab.root.widget
            except Exception as error:
                traceback.print_exc()
                widget = QLabel(f"{tool.label} failed to open: {error}")
                widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
        widget.setProperty("tabId", record.id)
        tab.widget = widget
        self._place(tab)
        self._sync_areas()
        return tab

    def _place(self, tab: _Tab, index: int | None = None) -> None:
        """Put the tab's widget in its record's area, with its close button."""
        record, area = tab.record, self._areas[tab.record.area]
        index = area.insertTab(area.count() if index is None else index, tab.widget, self._title(tab))
        close = QToolButton()
        close.setText("×")
        close.setObjectName("tab-close")
        close.setToolTip("Close this tab")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(lambda _checked=False, tab_id=record.id: self.close_tab(tab_id))
        area.tabBar().setTabButton(index, QTabBar.ButtonPosition.RightSide, close)

    def _focus(self, tab: _Tab) -> None:
        if tab.widget is not None:
            self._areas[tab.record.area].setCurrentWidget(tab.widget)

    def _dispose(self, tab: _Tab) -> None:
        """Teardown is structural: the tab record is gone, so its context's taps go."""
        if tab.root is not None:
            tab.root.close()
        for tap in tab.taps:
            try:
                tab.context.unregister_tap(tap)
            except Exception:
                traceback.print_exc()
        if tab.widget is not None:
            tab.widget.deleteLater()

    # ---- the desktop document -------------------------------------------

    def register_session(self, key: str, read: Any) -> Any:
        """Let a plugin keep a section in the desktop document. Returns its stored value."""
        self._session_readers[key] = read
        return self._extras.get(key)

    def _records(self) -> tuple[TabRecord, ...]:
        ordered: list[TabRecord] = []
        for area in self._areas.values():
            for index in range(area.count()):
                tab = self._tabs.get(area.widget(index).property("tabId"))
                if tab is not None:
                    ordered.append(tab.record)
        return tuple(ordered)

    def _changed(self) -> None:
        if self._restoring:
            return
        self._tap.set(DESKTOP_TABS, self._records())
        self._save_timer.start()

    def document(self) -> dict:
        for key, read in self._session_readers.items():
            try:
                self._extras[key] = read()
            except Exception:
                traceback.print_exc()
        return {
            "version": DOCUMENT_VERSION,
            "theme": self._theme,
            "tabs": [
                {"id": r.id, "tool": r.tool_id, "area": r.area, "params": dict(r.params)} for r in self._records()
            ],
            "active": {role: area.currentIndex() for role, area in self._areas.items()},
            "sizes": self._sizes,
            "geometry": [self.width(), self.height()],
            "session": self._extras,
        }

    def _save(self) -> None:
        if self._state_file is None:
            return
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            self._state_file.write_text(json.dumps(self.document(), indent=2), encoding="utf-8")
        except (OSError, TypeError, ValueError):
            traceback.print_exc()

    def load(self) -> dict:
        """Read the stored document. A missing or unreadable file is an empty desk."""
        if self._state_file is None or not self._state_file.is_file():
            return {}
        try:
            document = json.loads(self._state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(document, dict) or document.get("version") != DOCUMENT_VERSION:
            return {}
        self._extras = dict(document.get("session") or {})
        return document

    def restore(self, document: dict, defaults: tuple[ToolLink, ...]) -> None:
        self._restoring = True
        try:
            self._theme = document.get("theme", "dark") if document.get("theme") in theme.PALETTES else "dark"
            self._tap.set(DESKTOP_THEME, self._theme)
            self._apply_theme()
            for item in document.get("tabs") or ():
                if isinstance(item, dict) and item.get("area") in ROLES and item.get("tool"):
                    self._mount(TabRecord(str(item.get("id") or uuid.uuid4().hex[:10]), str(item["tool"]),
                                          item["area"], dict(item.get("params") or {})), {})
            if not document.get("tabs"):
                for link in defaults:
                    tool = self.tools().get(link.tool_id)
                    if tool is not None:
                        self._mount(TabRecord(uuid.uuid4().hex[:10], link.tool_id, tool.role, dict(link.params)), {})
            for role, index in (document.get("active") or {}).items():
                area = self._areas.get(role)
                if area is not None and isinstance(index, int) and 0 <= index < area.count():
                    area.setCurrentIndex(index)
            sizes = document.get("sizes") or {}
            if len(sizes.get("columns") or ()) == 3 and all(isinstance(size, int) for size in sizes["columns"]):
                self._sizes["columns"] = list(sizes["columns"])
            if len(sizes.get("middle") or ()) == 2 and all(isinstance(size, int) for size in sizes["middle"]):
                self._sizes["middle"] = list(sizes["middle"])
            geometry = document.get("geometry") or ()
            if len(geometry) == 2:
                self.resize(int(geometry[0]), int(geometry[1]))
        finally:
            self._restoring = False
        self._sync_areas()
        QTimer.singleShot(0, self._apply_sizes)
        self._tap.set(DESKTOP_TABS, self._records())

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._save_timer.stop()
        self._save()
        for tab in list(self._tabs.values()):
            self._dispose(tab)
        self._tabs.clear()
        for root in self._chrome:
            root.close()
        super().closeEvent(event)
