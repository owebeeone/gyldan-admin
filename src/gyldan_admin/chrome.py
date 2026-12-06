#@pyrolyze
"""Application chrome: the header, tool rail, status strip and empty-stage page.

These are composition-level surfaces handed to the shell. Like every tool they
read grips only: the rail is generated from the plugin registry, and the header
shows the Gyldan target and the live schema version.
"""

from __future__ import annotations

from functools import partial
from importlib.metadata import version

from grip_pyrolyze import use_grip
from pyrolyze.api import keyed, pyrolyze
from PySide6.QtCore import QMargins
from PySide6.QtCore import Qt as QtCore
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt

from gyldan_admin.data.grips import CATALOG, SCHEMA, TARGET
from gyldan_admin.plugin_api import (
    DESKTOP_OPEN_TOOL, DESKTOP_SET_THEME, DESKTOP_STATUS, DESKTOP_TABS, DESKTOP_THEME, PLUGIN_REGISTRY,
    ToolLink, all_tools,
)
from gyldan_admin.shell.theme import palette
from gyldan_admin.widgets.fmt import GROW_H, GROW_V, GROW_V2, chip_style, launch, schema_chip

CENTER = QtCore.AlignmentFlag.AlignCenter
# The installed releases, so the footer cannot fall behind the pins.
VERSIONS = f"grip-pyrolyze {version('grip-pyrolyze')} · gyldan {version('gyldan')}"


@pyrolyze
def header(ctx) -> None:
    catalog = use_grip(CATALOG, ctx)
    target = use_grip(TARGET, ctx)
    schema = use_grip(SCHEMA, ctx)
    theme = use_grip(DESKTOP_THEME, ctx)
    chip = schema_chip(schema)
    with Qt.CQWidget(objectName="bar", minimumHeight=46, maximumHeight=46):
        with Qt.CQHBoxLayout(contentsMargins=QMargins(16, 0, 16, 0), spacing=10):
            Qt.CQLabel("GYLDAN", objectName="brand")
            Qt.CQLabel("Workbench", objectName="muted")
            Qt.CQLabel("   ", objectName="faint")
            Qt.CQLabel(catalog.path if catalog.path else "No catalog open", objectName="mono muted")
            if target is not None:
                Qt.CQLabel("›", objectName="faint")
                Qt.CQLabel(target.name, objectName="key")
                Qt.CQLabel("›", objectName="faint")
                Qt.CQLabel(target.handle if len(target.handle) < 20 else target.handle[:8], objectName="mono")
            Qt.CQLabel("", sizePolicy=GROW_H)
            Qt.CQLabel("read-only", objectName="chip muted", toolTip="Browsing and watching use read-only sessions.")
            Qt.CQLabel(chip[0], objectName="chip", styleSheet=chip_style(palette(theme), chip[1]), toolTip=chip[2])


@pyrolyze
def rail(ctx) -> None:
    registry = use_grip(PLUGIN_REGISTRY, ctx)
    open_tool = use_grip(DESKTOP_OPEN_TOOL, ctx)
    theme = use_grip(DESKTOP_THEME, ctx)
    set_theme = use_grip(DESKTOP_SET_THEME, ctx)
    tools = tuple((tool_id, tool) for tool_id, tool in all_tools(registry).items() if tool.launcher)
    with Qt.CQWidget(objectName="rail", minimumWidth=74, maximumWidth=74):
        with Qt.CQVBoxLayout(contentsMargins=QMargins(6, 10, 6, 10), spacing=4):
            for item in keyed(tools, key=lambda item: item[0]):
                Qt.CQPushButton(
                    f"{item[1].glyph}\n{item[1].label}", objectName="tool", minimumHeight=54,
                    toolTip=item[1].description or item[1].label,
                    on_clicked=partial(launch, open_tool, ToolLink(item[0])),
                )
            Qt.CQLabel("", sizePolicy=GROW_V)
            Qt.CQPushButton(
                "◐\nTheme", objectName="tool", minimumHeight=54, toolTip="Switch between dark and light",
                on_clicked=partial(launch, set_theme, "light" if theme == "dark" else "dark"),
            )


@pyrolyze
def status(ctx) -> None:
    notice = use_grip(DESKTOP_STATUS, ctx)
    tabs = use_grip(DESKTOP_TABS, ctx)
    schema = use_grip(SCHEMA, ctx)
    with Qt.CQWidget(objectName="strip", minimumHeight=26, maximumHeight=26):
        with Qt.CQHBoxLayout(contentsMargins=QMargins(14, 0, 14, 0), spacing=14):
            Qt.CQLabel(notice if notice else "Ready", objectName="muted", sizePolicy=GROW_H)
            Qt.CQLabel(f"{len(schema.concepts)} concepts" if schema.state == "live" else "", objectName="faint")
            Qt.CQLabel(f"{len(tabs)} tabs", objectName="faint")
            Qt.CQLabel(VERSIONS, objectName="faint")


@pyrolyze
def welcome(ctx) -> None:
    target = use_grip(TARGET, ctx)
    open_tool = use_grip(DESKTOP_OPEN_TOOL, ctx)
    with Qt.CQWidget(objectName="surface"):
        with Qt.CQVBoxLayout(contentsMargins=QMargins(40, 40, 40, 40), spacing=10):
            Qt.CQLabel("", sizePolicy=GROW_V)
            Qt.CQLabel("Gyldan Workbench", objectName="hero", alignment=CENTER)
            Qt.CQLabel(
                "Pick a concept in the Catalog to watch its instances live,\nor open a query."
                if target is not None else
                "Open a catalog directory in the Catalog panel to begin.",
                objectName="muted", alignment=CENTER,
            )
            with Qt.CQWidget():
                with Qt.CQHBoxLayout(spacing=10):
                    Qt.CQLabel("", sizePolicy=GROW_H)
                    Qt.CQPushButton("Open Catalog", objectName="primary",
                                    on_clicked=partial(launch, open_tool, ToolLink("catalog")))
                    Qt.CQPushButton("New Query", on_clicked=partial(launch, open_tool, ToolLink("query")))
                    Qt.CQPushButton("Console", on_clicked=partial(launch, open_tool, ToolLink("console")))
                    Qt.CQLabel("", sizePolicy=GROW_H)
            Qt.CQLabel("", sizePolicy=GROW_V2)
