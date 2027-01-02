#@pyrolyze
"""Qt adapter for the Gryth shell and the shared Workbench panels."""

from importlib.metadata import version

from grip_pyrolyze import use_grip
from gryth import Keys
from gryth_pyrolyze import TAB
from pyrolyze.api import ComponentRef, pyrolyze, use_effect, use_memo, use_state
from pyrolyze_qt6.extensions.desktop import WallpaperLayer
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt
from PySide6.QtCore import QMargins, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog

from gyldan_admin import graph, runtime as rt
from gyldan_admin.data.grips import CATALOG, SCHEMA, TARGET
from gyldan_admin.qt6.catalog import catalog_view
from gyldan_admin.qt6.console import console_view
from gyldan_admin.qt6.handle_tree import handles_view
from gyldan_admin.qt6.inspector import inspector_view
from gyldan_admin.qt6.instances import instances_view
from gyldan_admin.qt6.ontology import ontology_view
from gyldan_admin.qt6.query import query_view
from gyldan_admin.qt6.appearance import panel_sheet
from gyldan_admin.view_contract import TabEnv
from gyldan_admin.widgets.fmt import GROW_H, GROW_V, schema_chip


@pyrolyze
def welcome_view():
    tab = use_grip(TAB)
    catalog = use_grip(CATALOG)
    target = use_grip(TARGET)
    appearance = use_grip(tab.keys.APPEARANCE)
    backdrop = tab.desk.host.backdrop
    with Qt.CQWidget(
        objectName="gyldan-welcome", styleSheet=panel_sheet(appearance),
        on_mount=lambda w: backdrop.attach(w, WallpaperLayer(w)), on_unmount=backdrop.detach,
    ):
        with Qt.CQVBoxLayout(contentsMargins=QMargins(28, 28, 28, 28), spacing=12):
            with Qt.CQWidget(objectName="card", styleSheet="QLabel { background: transparent; }"):
                with Qt.CQVBoxLayout(contentsMargins=QMargins(16, 16, 16, 16), spacing=10):
                    Qt.CQLabel(target.name if target else "Open a catalog", objectName="hero")
                    Qt.CQLabel(catalog.path, objectName="mono muted", wordWrap=True)
                    Qt.CQLabel(
                        "Choose Watch beside a concept in Catalog to see its instances. "
                        "Double-click a row to inspect it at the displayed version."
                        if target else "Choose Browse… in Catalog or enter a catalog directory and click Open.",
                        objectName="muted", wordWrap=True,
                    )
            Qt.CQWidget(sizePolicy=GROW_V, styleSheet="background: transparent;")


backend = "qt6"
PANELS = {
    "catalog": catalog_view,
    "handles": handles_view,
    "ontology": ontology_view,
    "instances": instances_view,
    "query": query_view,
    "inspector": inspector_view,
    "console": console_view,
}


def environment(tab):
    return TabEnv(tab.id, tab.tool_id.removeprefix("gyldan."), rt.ui_ctx(tab.context),
                  appearance=tab.keys.APPEARANCE, drafts=tab.desk.drafts[tab.id])


@pyrolyze
def panel():
    tab = use_grip(TAB)
    env = use_memo(lambda: environment(tab), deps=(tab,))
    body: ComponentRef[[object]] = PANELS[env.tool_id]
    appearance = use_grip(tab.keys.APPEARANCE)
    with Qt.CQWidget(styleSheet=panel_sheet(appearance), objectName="surface"):
        with Qt.CQVBoxLayout(contentsMargins=QMargins(0, 0, 0, 0), spacing=0):
            body(env)


views = {**dict.fromkeys(PANELS, panel), "welcome": welcome_view}


def pick_directory(chosen):
    path = QFileDialog.getExistingDirectory(QApplication.activeWindow(), "Choose a Gyldan catalog directory")
    if path:
        chosen(path)


def schedule_saves(desk):
    timer = QTimer()
    desk.stack.callback(timer.stop)
    timer.setSingleShot(True)
    timer.timeout.connect(desk.save)
    context = rt.ui_ctx(desk.main)
    for grip in (TARGET, CATALOG):
        desk.stack.callback(context.watch(grip, lambda _: timer.start(400)))


def expire_notice(notice, dismiss):
    if notice is None:
        return None
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(lambda: dismiss(notice))
    timer.start(5000)
    return timer.stop


STATUS = Keys(graph.registry)


@pyrolyze
def status_view():
    catalog = use_grip(CATALOG)
    target = use_grip(TARGET)
    schema = use_grip(SCHEMA)
    windows = use_grip(STATUS.WINDOWS)
    appearance = use_grip(STATUS.APPEARANCE)
    notice = use_grip(STATUS.key("STATUS_NOTICE"))
    dismissed, dismiss = use_state(None)
    use_effect(lambda: expire_notice(notice, dismiss), deps=(notice,))
    versions = use_memo(lambda: f"GRIP {version('grip-pyrolyze')} · Gyldan {version('gyldan')}", deps=())
    chip, _, tip = schema_chip(schema)
    name = f"{target.name} › {target.handle}" if target else "No database"
    message = "Gryth · " + " · ".join(notice[1:]) if notice and notice != dismissed else f"{chip}  ·  read-only  ·  {name}"
    n = len(windows)
    palette = appearance.palette
    with Qt.CQWidget(objectName="gyldan-status", styleSheet=f"QWidget {{background: {palette.panel}; color: {palette.text};}}"):
        with Qt.CQHBoxLayout(contentsMargins=QMargins(8, 4, 8, 4), spacing=18):
            Qt.CQLabel(message, sizePolicy=GROW_H, toolTip=catalog.path + "\n" + tip)
            Qt.CQLabel(f"{len(schema.concepts)} concepts  ·  {n} tab{'s' if n != 1 else ''}")
            Qt.CQLabel(versions)
