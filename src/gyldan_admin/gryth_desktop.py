"""Gyldan tools, routing and session state for the Gryth desktop."""

from dataclasses import replace
from functools import partial

from grip_core import create_atom_value_tap as atom
from gryth import LinkField, Plugin, Tool, ToolLink
from gryth_pyrolyze import Desktop, Navigation
from gryth_pyrolyze.components import settings_plugin
from pyrolyze.desktop import PanelItem
from pyrolyze.magic_tabs import Applied, Rejected

from . import graph
from .data import service, taps
from .data.grips import CATALOG, CATALOG_REQUEST, INSPECTION_CMD, SCHEMA, TARGET
from .view_contract import (
    DESKTOP_OPEN_TOOL, DESKTOP_PICK_DIRECTORY, DESKTOP_SET_TAB_PARAMS,
    DESKTOP_TABS, TabRecord,
)


def navigation(desk):
    yield PanelItem("tools", "heading", "Tools")
    for name, tool in desk.tools.items():
        if name.startswith("gyldan.") and name not in ("gyldan.instances", "gyldan.welcome"):
            yield PanelItem(name, "button", tool.label, partial(desk.open, ToolLink(name)))
    yield from desk.host.actions()
    yield PanelItem("workspace", "heading", "Workspace")
    yield from desk.host.windows()


def title(tab):
    p = tab.params
    if tab.tool_id == "gyldan.inspector":
        label = p.get("label") or p.get("uuid", "")[:8] or "Inspector"
        return label + (" · kept" if p.get("keep") else "")
    if tab.tool_id in ("gyldan.query", "gyldan.instances"):
        return ": ".join(filter(None, (p.get("concept"), p.get("filter")))) or tab.tool.label
    return tab.title


class Workbench(Desktop):
    """Gryth owns the layout and bindings. Only local workspace edits are writable."""

    def __init__(self, store, adapter):
        super().__init__(
            graph.grok, backend=adapter.backend, store=store,
            navigation=Navigation(brand="Gyldan Gryth", content=navigation),
            roles={"explorer": "side", "detail": "side", "pulse": "main"},
            can_access=lambda _: False,
        )
        self.adapter = adapter
        self.session = {}
        self.pinned_version = None
        self.drafts = {}
        self.tabs = atom(DESKTOP_TABS, initial=())
        self.update_appearance(theme="dark")
        self.add(settings_plugin)
        self.add(self.panels)
        self.setup = self.defaults

    @staticmethod
    def defaults(desk):
        desk.open(ToolLink("gyldan.welcome"))
        desk.open(ToolLink("gyldan.catalog"))

    def panels(self, keys):
        def fields(*names):
            return tuple(LinkField(name, keys.key("gyldan." + name),
                                   lambda value: isinstance(value, str)) for name in names)

        def panel(name, role, factory=lambda seed: (), params=()):
            def create(seed):
                # A new native presentation may replace the old one on detach.
                # Keep unsent edits only for the lifetime of this binding.
                self.drafts[seed.id] = {}
                seed.cleanup(self.drafts.pop, seed.id)
                return factory(seed)

            return Tool(name.capitalize(), {self.backend: self.adapter.views[name]},
                        role=role, tab_taps=create, link_fields=params)

        sessions = service.sessions
        return Plugin(
            keys.plugin("gyldan.admin"),
            root_taps=lambda _: (
                self.tabs,
                atom(DESKTOP_OPEN_TOOL, initial=self.open_panel),
                atom(DESKTOP_PICK_DIRECTORY, initial=self.adapter.pick_directory),
                atom(DESKTOP_SET_TAB_PARAMS, initial=self.retarget),
            ),
            tools={
                "gyldan.welcome": panel("welcome", "stage"),
                "gyldan.catalog": panel("catalog", "explorer"),
                "gyldan.handles": panel("handles", "explorer", lambda _: [taps.HandlesTap(sessions)]),
                "gyldan.query": panel(
                    "query", "stage",
                    lambda seed: taps.query_taps(sessions, seed.guard(partial(self.retarget, seed.id)), seed.params),
                    fields("concept", "filter", "follow"),
                ),
                "gyldan.instances": panel("instances", "stage", lambda seed: taps.instances_taps(
                    sessions, seed.params["concept"]), (
                        LinkField("concept", keys.key("gyldan.concept"),
                                  lambda v: isinstance(v, str) and bool(v), required=True),
                    )),
                "gyldan.inspector": panel("inspector", "detail", lambda seed: [
                    taps.InspectionTap(sessions, partial(self.retarget, seed.id), seed.params,
                                       self.pinned_version, prepare_result=seed.ui_guard)
                ], (*fields("uuid", "label"), LinkField("keep", keys.key("gyldan.keep"),
                                                        lambda v: isinstance(v, bool)))),
                "gyldan.console": panel("console", "pulse", lambda _: [taps.ConsoleTap(sessions)]),
            },
        )

    def publish_tabs(self):
        self.tabs.set(tuple(TabRecord(t.id, t.tool_id, "", t.params)
                            for t in self.sessions.values() if not t.retired))

    def bind(self, request):
        binding = super().bind(request)
        tab = binding.context
        tab.title = title(tab)
        self.publish_tabs()
        return replace(binding, title=tab.title)

    def retarget(self, id, changes, **options):
        if not super().retarget(id, changes, **options):
            return False
        tab = self.sessions[id]
        tab.title = title(tab)
        self.publish_tabs()
        return True

    def open_panel(self, link):
        return self.open(ToolLink("gyldan." + link.tool_id, link.params),
                         pinned_version=link.transient.get("version"))

    def open(self, link, *, pinned_version=None, **options):
        if self.stopping or self.resetting:
            return Rejected("desktop closing")
        # The native tools menu can invoke any registered tool without
        # arguments. Instances needs a concept chosen in Catalog.
        if link == ToolLink("gyldan.instances"):
            link = ToolLink("gyldan.catalog")
        try:
            link = self.checked(link)
        except (TypeError, ValueError):
            return Rejected("invalid tool link")
        for tab in self.sessions.values():
            if tab.retired or tab.tool_id != link.tool_id:
                continue
            if link.tool_id == "gyldan.query":
                break
            if link.tool_id == "gyldan.instances" and tab.params != link.params:
                continue
            if link.tool_id == "gyldan.inspector":
                if tab.params.get("keep"):
                    continue
                if link.params or pinned_version is not None:
                    cmd = tab.read(INSPECTION_CMD)
                    if cmd is None:
                        continue
                    cmd.open(link.params.get("uuid", ""), pinned_version)
            self.reveal(tab.id)
            return Applied(tab.id)
        # Gryth binds synchronously. Never put a Core version in a JSON link.
        self.pinned_version = pinned_version
        try:
            return super().open(link, **options)
        finally:
            self.pinned_version = None

    def snapshot(self):
        data = super().snapshot()
        path = service.catalog_tap.value(CATALOG_REQUEST).path
        target = service.catalog_tap.value(TARGET)
        session = {"path": path}
        if target is not None and target.path == path:
            session.update(database_id=target.database_id, handle=target.handle)
        elif self.session.get("path") == path and self.read(CATALOG).state == "loading":
            session = self.session
        data["gyldan"] = session
        return data

    def restore(self, data):
        session = data.get("gyldan", {})
        if not isinstance(session, dict) or not all(
            isinstance(session.get(key, ""), str) for key in ("path", "database_id", "handle")
        ):
            raise ValueError("invalid Gyldan session")
        super().restore(data)
        self.session = session

    def read(self, grip):
        return self.grok.query(grip, self.main).get()

    def start(self, catalog):
        service.start()
        if not self.load() or not self.sessions:
            self.setup(self)
        if catalog:
            service.catalog_tap.open(catalog)
        elif self.session.get("path"):
            service.catalog_tap.open(self.session["path"], self.session.get("database_id", ""),
                                     self.session.get("handle", "main"))
        # Keep schema monitoring alive even when Catalog is closed.
        schema = self.main.get_or_create_consumer(SCHEMA)
        self.stack.callback(schema.subscribe_priority(lambda _: None))
        windows = self.main.get_or_create_consumer(self.keys.WINDOWS)
        self.stack.callback(windows.subscribe_priority(lambda _: self.publish_tabs()))
