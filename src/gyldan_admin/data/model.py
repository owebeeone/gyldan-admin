"""Plain, immutable display data published through grips.

Nothing here holds a Gyldan session, handle or cursor: taps convert provider
objects into these values on the worker thread, and the UI only reads them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from gyldan_core import PropertyType, PropertyValue

LABEL_FIELDS = ("name", "title", "label", "barcode", "id")


@dataclass(frozen=True)
class DbInfo:
    name: str
    database_id: str
    root_journal: str
    problems: tuple[str, ...] = ()


@dataclass(frozen=True)
class CatalogRequest:
    """Which directory to list. ``serial`` makes a refresh a new request."""

    path: str = ""
    serial: int = 0


@dataclass(frozen=True)
class CatalogView:
    path: str = ""
    state: str = "empty"  # empty | loading | ready | error
    message: str = ""
    databases: tuple[DbInfo, ...] = ()


@dataclass(frozen=True)
class Target:
    """The catalog, database and handle every read in a workspace addresses."""

    path: str
    database_id: str
    name: str
    handle: str = "main"
    handle_path: tuple[str, ...] = field(default=(), compare=False, repr=False)

    @property
    def title(self) -> str:
        return f"{self.name} · {self.handle if len(self.handle) < 20 else short(self.handle)}"


@dataclass(frozen=True)
class PropInfo:
    name: str
    type: str
    required: bool = False
    shape: str = ""
    target: str = ""  # target concept name for references

    @property
    def summary(self) -> str:
        text = self.type
        if self.target:
            text = f"→ {self.target}"
        if self.shape:
            text = f"{self.shape} of {text}"
        return text + (" · required" if self.required else "")


@dataclass(frozen=True)
class ConceptInfo:
    id: str
    name: str
    properties: tuple[PropInfo, ...] = ()
    builtin: bool = False

    def prop(self, name: str) -> PropInfo | None:
        for prop in self.properties:
            if prop.name == name:
                return prop
        return None


@dataclass(frozen=True)
class HandleInfo:
    """One handle of a database as the committed view shows it."""

    id: str
    label: str
    key: str = "main"  # what Target.handle holds for it: "main" or the UUID
    depth: int = 0
    parents: tuple[str, ...] = ()
    children: int = 0
    version: str = ""
    change: int = 0  # the handle's own committed change number
    path: tuple[str, ...] = ()  # IDs along one route from main, excluding main

    @property
    def facts(self) -> tuple[tuple[str, str], ...]:
        return (
            ("uuid", self.id),
            ("parents", ", ".join(self.parents) if self.parents else "none · root handle"),
            ("children", str(self.children)),
            ("committed", self.version),
            ("own changes", str(self.change)),
        )


@dataclass(frozen=True)
class HandlesView:
    """The handles of the target's database, in parent-before-child order."""

    state: str = "closed"  # closed | opening | live | error
    message: str = ""
    handles: tuple[HandleInfo, ...] = ()


@dataclass(frozen=True)
class SchemaView:
    """Live schema and connection state for the current target."""

    state: str = "closed"  # closed | opening | live | error
    message: str = ""
    version: str = ""
    concepts: tuple[ConceptInfo, ...] = ()
    handle_id: str = ""

    def concept(self, name: str) -> ConceptInfo | None:
        for concept in self.concepts:
            if concept.name == name:
                return concept
        return None

    def concept_by_id(self, identity: str) -> ConceptInfo | None:
        for concept in self.concepts:
            if concept.id == identity:
                return concept
        return None


@dataclass(frozen=True)
class Cell:
    """One displayed value. ``kind`` keeps null, absent and references apart."""

    text: str
    kind: str  # string | handle | number | bigint | boolean | bytes | null | absent | ref | empty-ref | unknown
    ref: str = ""
    sort: Any = None


ABSENT = Cell("", "absent", sort=())


@dataclass(frozen=True)
class Row:
    uuid: str
    concept: str
    cells: dict[str, Cell] = field(default_factory=dict, compare=False)
    rules: tuple[str, ...] = ()
    stamp: int = 0  # bumped each time a delta touches the row

    @property
    def label(self) -> str:
        for name in LABEL_FIELDS:
            cell = self.cells.get(name)
            if cell is not None and cell.kind == "string" and cell.text:
                return cell.text
        return short(self.uuid)


@dataclass(frozen=True)
class RowSet:
    """Rows of a selection at one committed version, plus how they got there."""

    state: str = "idle"  # idle | loading | live | stopped | once | error
    message: str = ""
    title: str = ""
    columns: tuple[str, ...] = ()
    rows: tuple[Row, ...] = ()
    version: str = ""
    raw_version: Any = None
    deltas: int = 0
    last_change: str = ""  # human summary of the last applied delta
    touched: frozenset[str] = frozenset()  # uuids changed by the last delta


@dataclass(frozen=True)
class Entry:
    key: str
    cell: Cell
    ref_label: str = ""
    resolved: bool = True


@dataclass(frozen=True)
class Field:
    name: str
    type: str
    cell: Cell
    required: bool = False
    target: str = ""
    ref_label: str = ""
    resolved: bool = True
    entries: tuple[Entry, ...] = ()
    keyed: bool = False


@dataclass(frozen=True)
class Inspection:
    """One object read through a single fixed view."""

    state: str = "empty"  # empty | loading | ready | error
    message: str = ""
    uuid: str = ""
    label: str = ""
    concept: str = ""
    version: str = ""
    fields: tuple[Field, ...] = ()
    trail: tuple[tuple[str, str], ...] = ()  # (uuid, label) hops that led here
    pinned: bool = True
    raw_version: Any = None


@dataclass(frozen=True)
class QuerySpec:
    concept: str = ""
    filter: str = ""
    follow: str = ""  # optional outgoing reference property to follow

    @property
    def title(self) -> str:
        text = self.concept or "query"
        if self.filter:
            text += f" where {self.filter}"
        if self.follow:
            text += f" → {self.follow}"
        return text


def short(uuid: str) -> str:
    return uuid[:8] if len(uuid) >= 8 else uuid


def version_text(version: Any) -> str:
    """A compact, complete rendering of an ordered Version."""
    layers = getattr(version, "layers", None)
    if not layers:
        return "" if version is None else str(version)
    if len(layers) == 1:
        return f"#{layers[0].change_number}"
    return " / ".join(f"{short(layer.handle_uuid)}#{layer.change_number}" for layer in layers)


def cell_of(value: PropertyValue | None, declared_type: str = "") -> Cell:
    if value is None:
        return ABSENT
    kind = value.property_type
    raw = value.value
    if kind is PropertyType.NULL:
        return Cell("null", "null", sort=())
    if kind is PropertyType.CONCEPT_INSTANCE:
        if raw is None:
            return Cell("(no target)", "empty-ref", sort=())
        return Cell(short(str(raw)), "ref", ref=str(raw), sort=str(raw))
    if kind is PropertyType.BOOLEAN:
        return Cell("true" if raw else "false", "boolean", sort=bool(raw))
    if kind is PropertyType.BYTES:
        data = bytes(raw or b"")
        head = data[:16].hex(" ")
        return Cell(f"{len(data)} bytes  {head}{'…' if len(data) > 16 else ''}", "bytes", sort=len(data))
    if kind is PropertyType.NUMBER:
        return Cell(repr(raw), "number", sort=raw)
    if kind is PropertyType.BIGINT:
        return Cell(str(raw), "bigint", sort=raw)
    if kind is PropertyType.STRING:
        if declared_type == "handle":
            return Cell(str(raw), "handle", ref=str(raw), sort=str(raw).casefold())
        return Cell(str(raw), "string", sort=str(raw).casefold())
    return Cell(repr(raw), "unknown", sort=repr(raw))
