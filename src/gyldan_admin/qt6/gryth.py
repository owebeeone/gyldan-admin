#@pyrolyze
"""Qt adapter for the Gryth shell and the shared Workbench panels."""

from importlib.metadata import version

from grip_pyrolyze import use_grip
from pyrolyze.api import ComponentRef, pyrolyze, use_memo
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt
from PySide6.QtCore import QMargins, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel

from gyldan_admin import runtime as rt
from gyldan_admin.data.grips import CATALOG, SCHEMA, TARGET
from gyldan_admin.qt6.catalog import catalog_view
from gyldan_admin.qt6.console import console_view
from gyldan_admin.qt6.handle_tree import handles_view
from gyldan_admin.qt6.inspector import inspector_view
from gyldan_admin.qt6.instances import instances_view
from gyldan_admin.qt6.query import query_view
from gyldan_admin.qt6.appearance import panel_sheet
from gyldan_admin.view_contract import TabEnv
from gyldan_admin.widgets.fmt import GROW_V, schema_chip


@pyrolyze
def welcome_view(env):
    catalog = use_grip(CATALOG, env.ctx)
    target = use_grip(TARGET, env.ctx)
    with Qt.CQWidget(objectName="surface"):
        with Qt.CQVBoxLayout(contentsMargins=QMargins(28, 28, 28, 28), spacing=12):
            Qt.CQLabel(target.name if target else "Open a catalog", objectName="hero")
            Qt.CQLabel(catalog.path, objectName="mono muted", wordWrap=True)
            Qt.CQLabel(
                "Choose Watch beside a concept in Catalog to see its instances. "
                "Double-click a row to inspect it at the displayed version."
                if target else "Choose Browse… in Catalog or enter a catalog directory and click Open.",
                objectName="muted", wordWrap=True,
            )
            Qt.CQLabel("", sizePolicy=GROW_V)


backend = "qt6"
PANELS = {
    "welcome": welcome_view,
    "catalog": catalog_view,
    "handles": handles_view,
    "instances": instances_view,
    "query": query_view,
    "inspector": inspector_view,
    "console": console_view,
}


def environment(tab):
    return TabEnv(tab.id, tab.tool_id.removeprefix("gyldan."), rt.ui_ctx(tab.context),
                  appearance=tab.keys.APPEARANCE, drafts=tab.desk.drafts[tab.id])


@pyrolyze
def panel(tab):
    env = use_memo(lambda: environment(tab), deps=(tab,))
    body: ComponentRef[[object]] = PANELS[env.tool_id]
    appearance = use_grip(tab.keys.APPEARANCE, env.ctx)
    with Qt.CQWidget(styleSheet=panel_sheet(appearance), objectName="surface"):
        with Qt.CQVBoxLayout(contentsMargins=QMargins(0, 0, 0, 0), spacing=0):
            body(env)


views = dict.fromkeys(PANELS, panel)


def pick_directory(chosen):
    path = QFileDialog.getExistingDirectory(QApplication.activeWindow(), "Choose a Gyldan catalog directory")
    if path:
        chosen(path)


def install_status(desk, root):
    bar = root.windows[0].statusBar()
    target_label = QLabel()
    counts = QLabel()
    bar.addWidget(target_label, 1)
    bar.addPermanentWidget(counts)
    bar.addPermanentWidget(QLabel(f"GRIP {version('grip-pyrolyze')} · Gyldan {version('gyldan')}"))
    timer = QTimer(bar)
    timer.setSingleShot(True)
    timer.timeout.connect(desk.save)
    context = rt.ui_ctx(desk.main)

    def refresh(_=None):
        catalog, target, schema = desk.read(CATALOG), desk.read(TARGET), desk.read(SCHEMA)
        chip, _, tip = schema_chip(schema)
        name = f"{target.name} › {target.handle}" if target else "No database"
        target_label.setText(f"  {chip}  ·  read-only  ·  {name}")
        target_label.setToolTip(catalog.path + "\n" + tip)
        n = len(desk.windows.get())
        counts.setText(f"{len(schema.concepts)} concepts  ·  {n} tab{'s' if n != 1 else ''}   ")
        palette = desk.appearance.get().palette
        bar.setStyleSheet(f"background: {palette.panel}; color: {palette.text}; padding: 2px")
        if desk.errors:
            bar.showMessage("Gryth · " + " · ".join(desk.errors[-1]), 5000)

    for grip in (SCHEMA, TARGET, CATALOG, desk.keys.WINDOWS, desk.keys.APPEARANCE):
        desk.stack.callback(context.watch(grip, refresh))
    for grip in (TARGET, CATALOG):
        desk.stack.callback(context.watch(grip, lambda _: timer.start(400)))
    refresh()
