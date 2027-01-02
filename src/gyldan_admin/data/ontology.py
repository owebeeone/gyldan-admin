"""A one-hop projection of Admin's committed schema. No catalog access here."""

from dataclasses import dataclass, replace

from grip_core import create_atom_value_tap as atom
from pyrolyze_graph import Graph, Node

from ..graph import define_grip
from .model import ConceptInfo, PropInfo, SchemaView


@dataclass(frozen=True)
class Selection:
    name: str = ""
    query: str = ""
    trail: tuple[str, ...] = ()
    direction: str = "Both"
    layout: str = "Left to right"


SELECTION = define_grip("Ontology.Selection", Selection())
CHANGE = define_grip("Ontology.Change", value_type=object)


selection = atom(SELECTION, initial=Selection())
change_selection = atom(CHANGE, initial=selection.set)
COUNTS = define_grip("Ontology.Counts", (None, {}, ""))


def select_link(params):
    name = params.get("concept")
    if name:
        current = selection.get()
        follow(selection.set, current, current.name, name)


def taps(params):
    from .taps import CountTap
    select_link(params)
    return [CountTap()]


def follow(change, state, current, name):
    if change and name and name != current:
        change(Selection(name, trail=(*state.trail[-49:], current) if current else (), layout=state.layout))


def search(change, state, text):
    if change and text != state.query:
        change(replace(state, query=text))


@dataclass(frozen=True)
class Edge:
    source: str
    field: PropInfo

    @property
    def label(self):
        return self.field.name + ("" if self.field.required else " ?")


@dataclass(frozen=True)
class Neighborhood:
    focus: ConceptInfo
    incoming: tuple[Edge, ...]
    outgoing: tuple[Edge, ...]
    matches: tuple[str, ...]
    total: int
    references: int

    def visible(self, direction):
        names = [self.focus.name]
        if direction != "Outgoing":
            names.extend(e.source for e in self.incoming)
        if direction != "Incoming":
            names.extend(e.field.target for e in self.outgoing)
        return tuple(dict.fromkeys(names))

    def diagram(self, palette, direction):
        # Each field gets its own endpoint, even for parallel or recursive links.
        nodes = []
        targets = {}
        if direction != "Outgoing":
            for i, edge in enumerate(self.incoming):
                key = f"in-{i}"
                nodes.append(Node(key, f"{edge.source} · {edge.label}"))
                targets[key] = edge.source
        nodes.append(Node("focus", self.focus.name, tuple(targets)))
        if direction != "Incoming":
            for i, edge in enumerate(self.outgoing):
                key = f"out-{i}"
                targets[key] = edge.field.target
                nodes.append(Node(key, f"{edge.label} · {edge.field.target}", ("focus",)))
        return Graph(tuple(nodes), selected="focus", palette=palette, animate=False), targets


def project(schema: SchemaView, state: Selection) -> Neighborhood | None:
    if schema.state != "live" or not schema.concepts:
        return None
    concepts = schema.concepts
    edges = tuple(Edge(c.name, p) for c in concepts for p in c.properties if p.target)
    focus = schema.concept(state.name)
    if focus is None:
        focus = next((c for c in concepts if not c.builtin and any(p.target for p in c.properties)), concepts[0])
    term = state.query.strip().casefold()
    matches = tuple(c.name for c in concepts if term in c.name.casefold()
                    or any(term in p.name.casefold() for p in c.properties))
    return Neighborhood(focus, tuple(e for e in edges if e.field.target == focus.name),
                        tuple(e for e in edges if e.source == focus.name), matches, len(concepts), len(edges))
