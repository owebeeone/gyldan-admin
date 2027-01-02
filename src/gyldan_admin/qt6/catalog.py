#@pyrolyze
"""Catalog: choose a catalog, a database and a handle, then browse its concepts."""

from __future__ import annotations

from functools import partial

from grip_pyrolyze import use_grip
from pyrolyze.api import keyed, pyrolyze, use_state
from pyrolyze.motion import Motion
from PySide6.QtCore import QMargins
from PySide6.QtWidgets import QSizePolicy
from PySide6.QtCore import Qt as QtCore
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt

from gyldan_admin.data.grips import CATALOG, CATALOG_CMD, SCHEMA, TARGET
from gyldan_admin.data.ontology import CHANGE, SELECTION, follow
from gyldan_admin.qt6.native import install_catalog_actions, reveal_concept
from gyldan_admin.view_contract import DESKTOP_OPEN_TOOL, DESKTOP_PICK_DIRECTORY, ToolLink
from gyldan_admin.widgets.fmt import GROW_H, GROW_V, call, launch, plural

NO_MARGIN = QMargins(0, 0, 0, 0)
ACTION_ROW = QSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
NO_BAR = QtCore.ScrollBarPolicy.ScrollBarAlwaysOff


def _typed(drafts, set_edit, path: str, text: str) -> None:
    drafts["path"] = (path, text)
    set_edit(drafts["path"])


def _pick(pick, cmd) -> None:
    if callable(pick) and cmd is not None:
        pick(cmd.open)


@pyrolyze
def concept_properties(concept) -> None:
    with Qt.CQWidget(objectName="card"):
        with Qt.CQVBoxLayout(contentsMargins=QMargins(10, 8, 10, 8), spacing=3):
            Qt.CQLabel(f"{concept.name} properties", objectName="section", on_mount=reveal_concept)
            if len(concept.properties) == 0:
                Qt.CQLabel("No properties defined.", objectName="faint")
            for prop in keyed(concept.properties, key=lambda prop: prop.name):
                with Qt.CQWidget():
                    with Qt.CQHBoxLayout(contentsMargins=NO_MARGIN, spacing=8):
                        Qt.CQLabel(prop.name, objectName="key")
                        Qt.CQLabel("", sizePolicy=GROW_H)
                        Qt.CQLabel(prop.summary, objectName="muted mono")


@pyrolyze
def catalog_view(env) -> None:
    ctx = env.ctx
    catalog = use_grip(CATALOG, ctx)
    cmd = use_grip(CATALOG_CMD, ctx)
    target = use_grip(TARGET, ctx)
    schema = use_grip(SCHEMA, ctx)
    open_tool = use_grip(DESKTOP_OPEN_TOOL, ctx)
    pick = use_grip(DESKTOP_PICK_DIRECTORY, ctx)
    # The typed path, tagged with the catalog path it was typed over: when
    # another path is opened, the field shows that path again.
    edit, set_edit = use_state(env.drafts.get("path", (catalog.path, catalog.path)))
    draft = edit[1] if edit[0] == catalog.path else catalog.path
    selection = use_grip(SELECTION, ctx)
    change = use_grip(CHANGE, ctx)
    selected = selection.name
    shown = schema.concept(selected)
    user_concepts = tuple(concept for concept in schema.concepts if not concept.builtin)
    builtin_concepts = tuple(concept for concept in schema.concepts if concept.builtin)
    with Qt.CQScrollArea(widgetResizable=True, objectName="surface", horizontalScrollBarPolicy=NO_BAR):
        with Qt.CQWidget(objectName="surface"):
            with Qt.CQVBoxLayout(motion=Motion.OFF, contentsMargins=QMargins(12, 10, 12, 12), spacing=6):
                Qt.CQLabel("CATALOG", objectName="section")
                Qt.CQLineEdit(text=draft, placeholderText="Catalog directory", objectName="mono",
                              on_textChanged=partial(_typed, env.drafts, set_edit, catalog.path),
                              toolTip="A directory holding Gyldan databases")
                with Qt.CQWidget(objectName="catalogActions", sizePolicy=ACTION_ROW, on_mount=install_catalog_actions):
                    with Qt.CQHBoxLayout(motion=Motion.OFF, contentsMargins=NO_MARGIN, spacing=6):
                        Qt.CQPushButton("Open", objectName="primary", on_clicked=partial(call, cmd, "open", draft))
                        Qt.CQPushButton("Browse…", on_clicked=partial(_pick, pick, cmd))
                        Qt.CQPushButton("Refresh", objectName="ghost", on_clicked=partial(call, cmd, "refresh"),
                                        toolTip="List the directory again")
                if catalog.state == "loading":
                    Qt.CQLabel("Reading the catalog…", objectName="muted")
                if catalog.message != "":
                    Qt.CQLabel(catalog.message, objectName="error" if catalog.state == "error" else "muted",
                               wordWrap=True)

                Qt.CQLabel("DATABASES", objectName="section")
                if len(catalog.databases) == 0 and catalog.state == "ready":
                    Qt.CQLabel("None found.", objectName="faint")
                for database in keyed(catalog.databases, key=lambda database: database.database_id):
                    Qt.CQPushButton(
                        f"{database.name}\n{database.database_id[:8]} · {database.root_journal}",
                        objectName="item", checkable=True,
                        checked=target is not None and target.database_id == database.database_id,
                        toolTip=database.database_id,
                        on_clicked=partial(call, cmd, "select", database.database_id),
                    )
                    for problem in keyed(database.problems, key=lambda problem: problem):
                        Qt.CQLabel(f"▲ {problem}", objectName="warn", wordWrap=True)

                if schema.state == "error":
                    Qt.CQLabel(schema.message, objectName="error", wordWrap=True)
                if target is not None:
                    Qt.CQLabel("HANDLE", objectName="section")
                    with Qt.CQWidget():
                        with Qt.CQHBoxLayout(contentsMargins=NO_MARGIN, spacing=4):
                            Qt.CQLabel("main" if target.handle == "main" else target.handle[:8],
                                       objectName="mono", toolTip=schema.handle_id, sizePolicy=GROW_H)
                            Qt.CQPushButton(
                                "Handles ▸", objectName="ghost", toolTip="Browse this database's handles",
                                on_clicked=partial(launch, open_tool, ToolLink("handles")),
                            )

                    Qt.CQPushButton(
                        "Ontology ▸", objectName="ghost", toolTip="Map references on this handle",
                        on_clicked=partial(launch, open_tool, ToolLink("ontology", {"concept": shown.name} if shown else {})),
                    )

                Qt.CQLabel(
                    f"CONCEPTS · live {schema.version}" if schema.state == "live" else "CONCEPTS",
                    objectName="section",
                )
                if schema.state == "opening":
                    Qt.CQLabel("Opening…", objectName="muted")
                if schema.state == "live" and len(user_concepts) == 0:
                    Qt.CQLabel("This handle defines no concepts yet.", objectName="faint")
                for concept in keyed(user_concepts, key=lambda concept: concept.id):
                    with Qt.CQWidget():
                        with Qt.CQHBoxLayout(contentsMargins=NO_MARGIN, spacing=4):
                            Qt.CQPushButton(
                                f"{concept.name}   ·   {plural(len(concept.properties), 'property').replace('propertys', 'properties')}",
                                objectName="item", checkable=True, checked=selected == concept.name,
                                sizePolicy=GROW_H, toolTip="Show this concept's property definitions",
                                on_clicked=partial(follow, change, selection, selected, concept.name),
                            )
                            Qt.CQPushButton(
                                "Watch ▸", objectName="ghost", toolTip=f"Open a live table of {concept.name} instances",
                                on_clicked=partial(launch, open_tool, ToolLink("instances", {"concept": concept.name})),
                            )
                    if shown is not None and shown.id == concept.id:
                        concept_properties(concept)
                if len(builtin_concepts) > 0:
                    Qt.CQLabel("BUILT-IN", objectName="section")
                for concept in keyed(builtin_concepts, key=lambda concept: concept.id):
                    with Qt.CQWidget():
                        with Qt.CQHBoxLayout(contentsMargins=NO_MARGIN, spacing=4):
                            Qt.CQPushButton(
                                concept.name, objectName="item", checkable=True, checked=selected == concept.name,
                                sizePolicy=GROW_H,
                                on_clicked=partial(follow, change, selection, selected, concept.name),
                            )
                            Qt.CQPushButton(
                                "Watch ▸", objectName="ghost",
                                on_clicked=partial(launch, open_tool, ToolLink("instances", {"concept": concept.name})),
                            )
                    if shown is not None and shown.id == concept.id:
                        concept_properties(concept)
                Qt.CQLabel("", sizePolicy=GROW_V)
