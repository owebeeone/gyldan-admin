#@pyrolyze
"""Live ontology shared by both Gyldan Admin shells."""

from dataclasses import replace
from functools import partial

from grip_pyrolyze import use_grip
from pyrolyze.api import keyed, pyrolyze, use_memo, use_effect
from pyrolyze.motion import Motion
from pyrolyze_graph import Palette
from gyldan_admin.qt6.ontology_scene import OntologyMount
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt
from PySide6.QtCore import QMargins, Qt as Core

from gyldan_admin.data.grips import SCHEMA, TARGET
from gyldan_admin.data.ontology import CHANGE, COUNTS, SELECTION, Selection, follow, project, search
from gyldan_admin.shell.theme import palette
from gyldan_admin.view_contract import DESKTOP_OPEN_TOOL, ToolLink
from gyldan_admin.widgets.fmt import GROW_V2, GROW, GROW_H, GROW_V, launch

ZERO = QMargins(0, 0, 0, 0)
PAD = QMargins(10, 10, 10, 10)
PLAIN = Core.TextFormat.PlainText


def colors(appearance):
    if isinstance(appearance, str):
        p = palette(appearance)
        return Palette(p.bg, p.panel, p.text, p.muted, p.accent, p.select)
    p = appearance.palette
    return Palette(p.canvas, p.panel, p.text, p.muted, p.accent, p.selection or p.window)


def watch_concept(open_tool, name):
    launch(open_tool, ToolLink("instances", {"concept": name}))


def click_node(go, targets, key):
    if key in targets:
        go(targets[key])


@pyrolyze
def links(title, edges, incoming, go):
    Qt.CQLabel(f"{title}  ·  {len(edges)}", objectName="section")
    for edge in keyed(edges, key=lambda e: (e.source, e.field.name)):
        other = edge.source if incoming else edge.field.target
        label = f"{other}  →  {edge.label}" if incoming else f"{edge.label}  →  {other}"
        Qt.CQPushButton(label, objectName="item", toolTip=edge.field.summary,
                        on_clicked=partial(go, other))


@pyrolyze
def browser(view, state, change, go):
    with Qt.CQWidget(minimumWidth=170, maximumWidth=240):
        with Qt.CQVBoxLayout(contentsMargins=ZERO, spacing=6):
            Qt.CQLineEdit(text=state.query, placeholderText="Find concept or field",
                          on_textChanged=partial(search, change, state))
            Qt.CQLabel(f"CONCEPTS  ·  {len(view.matches)} / {view.total}", objectName="section")
            with Qt.CQScrollArea(widgetResizable=True, objectName="surface"):
                with Qt.CQWidget(objectName="surface"):
                    with Qt.CQVBoxLayout(contentsMargins=ZERO, spacing=2, motion=Motion.OFF):
                        if not view.matches:
                            Qt.CQLabel("No matching concepts", objectName="muted")
                        for name in keyed(view.matches, key=lambda n: n):
                            Qt.CQPushButton(name, objectName="item", checkable=True,
                                            checked=name == view.focus.name, on_clicked=partial(go, name))
                        Qt.CQLabel("", sizePolicy=GROW_V)


@pyrolyze
def canvas(graph, select, layout, counts, names, watch):
    owner = use_memo(OntologyMount, deps=())
    use_effect(lambda: owner.show(graph, select, layout, counts, names, watch),
               deps=(graph, select, layout, counts, names, watch))
    Qt.CQWidget(on_mount=owner.mount, on_unmount=owner.unmount)


def presentation(view, state, theme, counts, failure):
    focus = view.focus
    scene, targets = view.diagram(colors(theme), state.direction)
    names = {"focus": focus.name, **targets}
    values = {key: counts.get(name, failure or None) for key, name in names.items()}
    errors = [v for v in values.values() if isinstance(v, str)]
    scene = replace(scene, nodes=tuple(replace(n, label=n.label + " " * 9) for n in scene.nodes))
    if state.layout == "Float":
        scene = replace(scene, layout="force", animate=True)
    return scene, targets, values, errors, names


@pyrolyze
def diagram(view, state, change, go, theme, open_tool, counts, failure):
    focus = view.focus
    scene, targets, values, errors, names = presentation(view, state, theme, counts, failure)
    with Qt.CQWidget(sizePolicy=GROW):
        with Qt.CQVBoxLayout(contentsMargins=ZERO, spacing=6):
            with Qt.CQWidget(objectName="card"):
                with Qt.CQHBoxLayout(contentsMargins=PAD, spacing=6):
                    if state.trail:
                        Qt.CQPushButton("‹ Back", on_clicked=partial(
                            launch, change, Selection(state.trail[-1], trail=state.trail[:-1], layout=state.layout)))
                    Qt.CQLabel(focus.name, objectName="hero", textFormat=PLAIN, sizePolicy=GROW_H)
                    Qt.CQPushButton("Watch ▸", objectName="primary", on_clicked=partial(
                        watch_concept, open_tool, focus.name))
            with Qt.CQWidget():
                with Qt.CQHBoxLayout(contentsMargins=ZERO, spacing=4):
                    for mode in keyed(("Both", "Incoming", "Outgoing"), key=lambda m: m):
                        Qt.CQPushButton(mode, checkable=True, checked=state.direction == mode,
                                        on_clicked=partial(launch, change, replace(state, direction=mode)))
                    Qt.CQLabel("  ? optional", objectName="muted", sizePolicy=GROW_H)
            with Qt.CQWidget():
                with Qt.CQHBoxLayout(contentsMargins=ZERO, spacing=4):
                    for layout in keyed(("Left to right", "Top down", "Float"), key=lambda m: m):
                        Qt.CQPushButton(layout, checkable=True, checked=state.layout == layout,
                                        on_clicked=partial(launch, change, replace(state, layout=layout)))
                    Qt.CQLabel("Scroll to zoom · Home to fit", objectName="muted", sizePolicy=GROW_H)
            with Qt.CQWidget(minimumHeight=280, sizePolicy=GROW_V2):
                with Qt.CQVBoxLayout(contentsMargins=ZERO):
                    canvas(scene, partial(click_node, go, targets), state.layout, values, names,
                           partial(watch_concept, open_tool))
            if errors:
                Qt.CQLabel("! Count unavailable · " + errors[0], objectName="error", wordWrap=True, textFormat=PLAIN)
            else:
                Qt.CQLabel("Records   ·   … counting    /    0 empty    /    green populated", objectName="muted")
            with Qt.CQScrollArea(widgetResizable=True, objectName="surface", maximumHeight=170, sizePolicy=GROW):
                with Qt.CQWidget(objectName="surface"):
                    with Qt.CQVBoxLayout(contentsMargins=PAD, spacing=4, motion=Motion.OFF):
                        with Qt.CQWidget():
                            with Qt.CQHBoxLayout(contentsMargins=ZERO, spacing=15):
                                with Qt.CQWidget(sizePolicy=GROW_H):
                                    with Qt.CQVBoxLayout(contentsMargins=ZERO, spacing=4):
                                        Qt.CQLabel(f"PROPERTIES  ·  {len(focus.properties)}", objectName="section")
                                        for prop in keyed(focus.properties, key=lambda p: p.name):
                                            Qt.CQLabel(f"{prop.name}    {prop.summary}", objectName="mono",
                                                       textFormat=PLAIN, wordWrap=True, textInteractionFlags=Core.TextSelectableByMouse)
                                        Qt.CQLabel("", sizePolicy=GROW_V)
                                with Qt.CQWidget(sizePolicy=GROW_H):
                                    with Qt.CQVBoxLayout(contentsMargins=ZERO, spacing=4):
                                        if state.direction != "Outgoing":
                                            links("INCOMING", view.incoming, True, go)
                                        if state.direction != "Incoming":
                                            links("OUTGOING", view.outgoing, False, go)
                                        Qt.CQLabel("", sizePolicy=GROW_V)
                        Qt.CQLabel("", sizePolicy=GROW_V)


@pyrolyze
def ontology_view(env):
    schema = use_grip(SCHEMA, env.ctx)
    target = use_grip(TARGET, env.ctx)
    state = use_grip(SELECTION, env.ctx)
    change = use_grip(CHANGE, env.ctx)
    open_tool = use_grip(DESKTOP_OPEN_TOOL, env.ctx)
    theme = use_grip(env.appearance, env.ctx)
    scope, counts, failure = use_grip(COUNTS, env.ctx)
    if scope != (target, schema.handle_id):
        counts, failure = {}, ""
    view = project(schema, state)
    with Qt.CQWidget(objectName="surface"):
        with Qt.CQVBoxLayout(contentsMargins=PAD, spacing=8):
            if view is None or target is None:
                Qt.CQLabel(schema.message or ("Opening…" if schema.state == "opening" else
                           "Choose a database with concepts in Catalog."), objectName="muted", wordWrap=True)
            else:
                go = partial(follow, change, state, view.focus.name)
                Qt.CQLabel(f"{target.title}   ·   {schema.version}   ·   {view.references} references",
                           textFormat=PLAIN, objectName="muted")
                with Qt.CQWidget(sizePolicy=GROW):
                    with Qt.CQHBoxLayout(contentsMargins=ZERO, spacing=12):
                        browser(view, state, change, go)
                        diagram(view, state, change, go, theme, open_tool, counts, failure)
