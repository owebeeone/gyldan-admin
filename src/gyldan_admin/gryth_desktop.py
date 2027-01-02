"""Gyldan tools, routing and session state for the Gryth desktop."""

from dataclasses import replace
from functools import lru_cache, partial
from importlib.resources import files

from grip_core import create_atom_value_tap as atom
from gryth import Keys, LinkField, Plugin, Tool, ToolLink
from gryth_pyrolyze import AccessPolicy, Desktop, Navigation
from gryth_pyrolyze.storage import SessionStore
from gryth_pyrolyze.components import settings_plugin
from pyrolyze.desktop import PanelItem
from pyrolyze.magic_tabs import Applied, PaneGroup, Rejected, pane_bounds

from . import graph
from .data import ontology, service, taps
from .data.grips import CATALOG, CATALOG_REQUEST, INSPECTION_CMD, SCHEMA, TARGET
from .view_contract import (
    DESKTOP_OPEN_TOOL, DESKTOP_PICK_DIRECTORY, DESKTOP_SET_TAB_PARAMS,
    DESKTOP_TABS, TabRecord,
)


# The admin graph never authorizes Gryth document edits. Workspace
# settings remain writable independently of the remote Gyldan service.
_access = atom(Keys(graph.registry).ACCESS, initial=AccessPolicy(can_access=lambda _: False))
graph.home.register_tap(_access)
graph.at_shutdown(lambda: graph.home.unregister_tap(_access))


@lru_cache(maxsize=2)
def theme_wallpaper(scheme):
    from PIL import Image

    asset = files("gyldan_admin").joinpath("assets", f"gyldan-{scheme}.png")
    with asset.open("rb") as stream, Image.open(stream) as image:
        return image.convert("RGB")


def navigation(pick_directory, open_tool, settings):
    yield PanelItem("open", "button", "Open Catalog…",
                    partial(pick_directory, service.catalog_tap.open))
    for name, label in (
        ("catalog", "Catalog"), ("handles", "Handles"), ("ontology", "Ontology"), ("query", "New Query"),
        ("inspector", "Inspector"), ("console", "Console"),
    ):
        key = "gyldan." + name
        yield PanelItem(key, "button", label, partial(open_tool, ToolLink(key)))
    yield PanelItem("settings", "button", "Settings", settings)


def title(tab, p):
    if tab.tool_id == "gyldan.inspector":
        label = p.get("label") or p.get("uuid", "")[:8] or "Inspector"
        return label + (" · kept" if p.get("keep") else "")
    if tab.tool_id in ("gyldan.query", "gyldan.instances"):
        concept = p.get("concept")
        if not concept:
            return tab.tool.label
        return f"{concept}: {p['filter']}" if p.get("filter") else concept
    return tab.title


def right_neighbor(layout, source):
    """Nearest right pane with a shared vertical span, preferring the longest overlap."""
    bounds = pane_bounds(layout, (0, 0, 10000, 10000), gap=0)
    x, y, width, height = bounds[source]
    candidates = []
    for region, (left, top, _, h) in bounds.items():
        overlap = min(y + height, top + h) - max(y, top)
        if left >= x + width and overlap > 0:
            candidates.append((left, -overlap, top, region))
    return min(candidates)[-1] if candidates else None


def with_console(node):
    if isinstance(node, str):
        return PaneGroup(("main", "pulse"), vertical=True, weights=(620, 250)) if node == "main" else node
    return replace(node, children=tuple(with_console(child) for child in node.children))


def with_inspector(layout):
    # Preserve manual splits. Only the centre gives up space in the standard layout.
    if (isinstance(layout, PaneGroup) and not layout.vertical
            and len(layout.children) == 2 and layout.children[0] == "side"):
        return PaneGroup((*layout.children, "detail"), weights=(330, 760, 400))
    return PaneGroup((layout, "detail"), weights=(1090, 400))


class Workbench(Desktop):
    """Gryth owns the layout and bindings. Only local workspace edits are writable."""

    def __init__(self, store, adapter):
        super().__init__(graph.grok, backend=adapter.backend)
        self.configure_layout(PaneGroup(("side", "main"), weights=(330, 1160)))
        if store:
            SessionStore(self, store)
        self.configure_navigation(Navigation("Gyldan", menu_only=True))
        self.pane("side", roles=("explorer",))
        self.pane("main", roles=("stage",))
        self.pane("detail", roles=("detail", "crew"), expand=with_inspector)
        self.pane("pulse", roles=("pulse",), expand=with_console)
        self.set_default_theme("gyldan")
        self.adapter = adapter
        self.session = {}
        self.pinned_version = None
        self.drafts = {}
        self.tabs = atom(DESKTOP_TABS, initial=())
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
            navigation=keys.key("gyldan.navigation"),
            status_views={self.backend: self.adapter.status_view},
            theme_wallpaper=theme_wallpaper,
            root_taps=lambda _: (
                atom(keys.key("gyldan.navigation"), initial=tuple(navigation(
                    self.adapter.pick_directory, self.open, self.settings))),
                self.tabs,
                atom(DESKTOP_OPEN_TOOL, initial=self.open_panel),
                atom(DESKTOP_PICK_DIRECTORY, initial=self.adapter.pick_directory),
                atom(DESKTOP_SET_TAB_PARAMS, initial=self.retarget),
            ),
            tools={
                "gyldan.welcome": panel("welcome", "stage"),
                "gyldan.catalog": panel("catalog", "explorer"),
                "gyldan.handles": panel("handles", "explorer", lambda _: [taps.HandlesTap(sessions)]),
                "gyldan.ontology": panel("ontology", "stage", lambda seed: ontology.taps(seed.params),
                                          fields("concept")),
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
        params = tab.context.get_grip_consumer_context().get_or_create_consumer(self.keys.PARAMS)

        def changed(values):
            if values is None or tab.retired or tab.released:
                return
            label = title(tab, values)
            tab.atoms[self.keys.TITLE].set(label)
            self.publish_tabs()

        tab.stack.callback(params.subscribe_priority(changed))
        changed(tab.params)
        return replace(binding, title=title(tab, tab.params))

    def open_panel(self, link):
        return self.open(ToolLink("gyldan." + link.tool_id, link.params),
                         pinned_version=link.transient.get("version"), beside=link.transient.get("beside"))

    def watch_beside_ontology(self, link, source):
        board = self.workbench
        right = right_neighbor(board.presentation.docking_layout, source.id)
        existing = next((t for t in self.sessions.values() if not t.retired
                         and t.tool_id == link.tool_id and t.params == link.params), None)
        if right:
            if existing is None:
                return super().open(link, region=right)
            pane = next(r for r in board.presentation.regions if r.id == right)
            if any(tab.id == existing.id for tab in pane.tabs):
                self.reveal(existing.id)
                return Applied(existing.id)
            return board.move(existing.id, region=right)

        # Split only the ontology's pane, preserving custom splits elsewhere.
        result = Applied(existing.id) if existing else super().open(link, region=source.id)
        if not isinstance(result, Applied):
            return result
        placement = board.split(result.tab_id, region=source.id, edge="right")
        if isinstance(placement, Rejected):
            if existing is None:
                self.close(result.tab_id)
            self.reveal(source.selected)
            return placement
        self.reveal(source.selected)
        self.reveal(result.tab_id)
        return result

    def open(self, link, *, pinned_version=None, beside=None, **options):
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
        if link.tool_id == "gyldan.instances" and beside is None and not options:
            for pane in self.workbench.presentation.regions:
                current = self.sessions.get(pane.selected)
                if current and current.tool_id == "gyldan.ontology":
                    return self.watch_beside_ontology(link, pane)
        region = None
        if beside is not None:
            if not self.live(beside):
                return Rejected("missing source")
            arrangement = self.workbench.presentation
            region = next((pane.id for pane in arrangement.regions if any(tab.id == beside for tab in pane.tabs)), None)
            if region is None:
                region = next((host.home for host in arrangement.floating if host.tab.id == beside), None)
        for tab in self.sessions.values() if beside is None else ():
            if tab.retired or tab.tool_id != link.tool_id:
                continue
            if link.tool_id == "gyldan.query":
                break
            if link.tool_id == "gyldan.instances" and tab.params != link.params:
                continue
            if link.tool_id == "gyldan.ontology" and link.params.get("concept"):
                ontology.select_link(link.params)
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
            if region is not None:
                options["region"] = region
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
        data["gyldan_layout"] = 1
        data["gyldan"] = session
        return data

    def restore(self, data):
        session = data.get("gyldan", {})
        if not isinstance(session, dict) or not all(
            isinstance(session.get(key, ""), str) for key in ("path", "database_id", "handle")
        ):
            raise ValueError("invalid Gyldan session")
        if ("gyldan_layout" not in data and isinstance(data["layout"], dict)
                and data["layout"].get("children") == ["main", "side"]):
            # Migrate the old two-pane default without disturbing customised splits.
            targets = {key: self.roles[tool.role] for key, tool in self.tools.items()
                       if tool.role in self.roles}
            data = dict(data, layout={"children": ["side", "main"], "vertical": False,
                                      "weights": [330, 1160]},
                        tabs=[dict(row, region=targets.get(row["tool"], row["region"]))
                              for row in data["tabs"]])
        super().restore(data)
        self.session = session

    def read(self, grip):
        return self.grok.query(grip, self.main).get()

    def sync_welcome(self):
        # Match the original stage placeholder without stealing focus from another pane.
        if self.stopping or self.resetting:
            return
        state = self.workbench.presentation
        stage = next((r for r in state.regions if r.id == "main"), None)
        if stage is None:
            return
        if len(stage.tabs) > 1:
            for tab in stage.tabs:
                if self.sessions[tab.id].tool_id == "gyldan.welcome":
                    self.close(tab.id)
        elif not stage.tabs and not any(t.tool_id == "gyldan.welcome" and not t.retired
                                        for t in self.sessions.values()):
            self.open(ToolLink("gyldan.welcome"))
            if state.active is not None:
                self.workbench.select(state.active)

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
        def windows_changed(_):
            self.publish_tabs()
            self.delivery.post(self.sync_welcome)

        self.stack.callback(windows.subscribe_priority(windows_changed))
