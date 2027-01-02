"""The only module that talks to Gyldan.

Taps await the live query in ``deliveries`` on the application's asyncio loop
and run the blocking calls here through ``asyncio.to_thread``. A live query owns
its read-only session and change handle; one-shot reads share one read-only
session per database. Results are converted to the plain values in ``model``
before they leave.
"""

from __future__ import annotations

import asyncio
import threading
import traceback
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from contextlib import aclosing
from typing import Any

import gyldan_shared as shared
from gyldan_core import DatabaseRefused, graph
from gyldan_core.builtins import ROOT_CONCEPT_ID
from gyldan_core.errors import NotAcceptable, NotThere

from .model import (
    ABSENT, Cell, ConceptInfo, DbInfo, Entry, Field, HandleInfo, Inspection, PropInfo, Row, Target,
    cell_of, short, version_text,
)

BUILTIN_CONCEPTS = frozenset({"concept", "property"})
POLL_SECONDS = 1.0
DELETE_WAIT_SECONDS = 5.0


def resolve_handle(session, handle: str, path: tuple[str, ...] = ()):
    """Open a child directly, or follow its known path through the tree."""
    main = session.get_handle("main")
    if handle == "main" or handle == main.get_id():
        return main
    route = path if path and path[-1] == handle else (handle,)
    try:
        selected = main
        for child in route:
            selected = selected.child_by_id(child)
        return selected
    except NotThere:
        pass  # A restored nested selection may have no path, or its old path may be stale.
    except NotAcceptable as error:
        raise LookupError(f"handle {short(handle)} is not in this database") from error
    for item in read_handles(session):
        if item.id == handle and item.path != route:
            selected = main
            for child in item.path:
                selected = selected.child_by_id(child)
            return selected
    raise LookupError(f"handle {short(handle)} is not in this database")


@dataclass(frozen=True)
class Snapshot:
    """A whole result, shaped like the first delivery of ``graph.watch_selection``."""

    to_version: Any
    added: dict
    from_version: Any = None
    updated: dict = field(default_factory=dict)
    removed: tuple = ()


def explain(error: BaseException) -> str:
    """A short operator-facing reason, keeping the provider's own code visible."""
    if isinstance(error, DatabaseRefused):
        reason = getattr(error, "reason", "") or str(error)
        hints = {
            "journal_upgrade_required": "journal upgrade required: run gyldan-journal-upgrade",
            "rebuilding": "recovery required: a writable open must rebuild this database first",
            "not_trusted": "not trusted for read-only open: open it writable once to recover",
            "busy": "busy: another process holds the database",
            "handle_deleted": "this handle was deleted",
            "handle_has_children": str(error),
        }
        return f"refused · {hints.get(reason, reason)}"
    text = str(error).strip("'\"") or type(error).__name__
    return f"{type(error).__name__}: {text}"


class Sessions:
    """The read-only session shared by one-shot reads, one per database."""

    def __init__(self) -> None:
        self._sessions: dict[tuple[str, str], Any] = {}
        self._lock = threading.Lock()

    def _session(self, target: Target):
        key = (target.path, target.database_id)
        with self._lock:
            session = self._sessions.get(key)
            if session is None or session.is_closed():
                session = shared.Catalog(target.path).open(database_id=target.database_id, read_only=True)
                self._sessions[key] = session
        return session

    def reader(self, target: Target):
        """The live read-only handle shared by one-shot reads on ``target``."""
        return resolve_handle(self._session(target), target.handle, target.handle_path)

    def handles(self, target: Target) -> tuple[HandleInfo, ...]:
        return read_handles(self._session(target))

    def delete_handle(self, target: Target, identity: str) -> bool:
        """Permanently delete a handle. False means files remain while it is in use. Blocking.

        This is the only write the tool makes. It opens its own writable
        session and closes it again.
        """
        with shared.Catalog(target.path).open(database_id=target.database_id) as session:
            if not hasattr(session, "delete_handle"):
                raise RuntimeError("Update Gyldan to delete handles.")
            return session.delete_handle(identity, wait=DELETE_WAIT_SECONDS).state.value == "deleted"

    def release(self, target: Target | None) -> None:
        """Close the shared session of ``target``'s database. Blocking."""
        if target is None:
            return
        with self._lock:
            session = self._sessions.pop((target.path, target.database_id), None)
        if session is not None:
            session.close()

    def close(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            try:
                session.close()
            except Exception:
                traceback.print_exc()


async def deliveries(target: Target, selection: graph.Selection, params: dict | None = None):
    """Run ``selection`` as a committed live query and yield ``(delta, reader)``.

    The first delivery is the whole result (even an empty one); later ones are
    the non-empty deltas of ``graph.watch_selection``. The stream owns its
    read-only session and change handle and closes them when it is closed.

    Change handles in gyldan 0.0.0a13 open only on ``main``. A child handle is
    followed by polling its committed version and yielding a fresh snapshot
    each time it advances.
    """
    catalog = shared.Catalog(target.path)
    database = await asyncio.to_thread(catalog.open, database_id=target.database_id, read_only=True)
    try:
        reader = await asyncio.to_thread(resolve_handle, database, target.handle, target.handle_path)
        if target.handle == "main":
            async with catalog.open_changes(target.database_id, handle="main", interval=0.5) as changes,                     aclosing(graph.watch_selection(changes, reader, selection, params)) as deltas:
                async for delta in deltas:
                    yield delta, reader
        else:
            seen = None
            while True:
                snapshot = await asyncio.to_thread(_changed_snapshot, reader, selection, params, seen)
                if snapshot is not None:
                    seen = snapshot.to_version
                    yield snapshot, reader
                await asyncio.sleep(POLL_SECONDS)
    finally:
        await asyncio.to_thread(database.close)


def _changed_snapshot(reader, selection, params, seen) -> Snapshot | None:
    view = reader.snapshot(committed=True)
    if view.get_version() == seen:
        return None
    found = graph.evaluate(view, selection, params)
    return Snapshot(found.version, dict(found.records))


# ---- conversions from provider objects to display values ---------------


def list_databases(path: str) -> tuple[DbInfo, ...]:
    found = []
    for info in shared.Catalog(path).databases():
        problems = tuple(
            problem.reason + (f" ({', '.join(problem.files)})" if problem.files else "")
            for problem in info.problems
        )
        found.append(DbInfo(info.name or "(unnamed)", info.database_id, info.root_journal or "", problems))
    return tuple(sorted(found, key=lambda item: item.name.casefold()))


def _text(record, name: str) -> str:
    value = record.get_property_or(name)
    return "" if value is None or value.value is None else str(value.value)


def read_schema(view) -> tuple[ConceptInfo, ...]:
    """Concepts and their property definitions in one fixed view."""
    records = list(view.instances_of(ROOT_CONCEPT_ID))
    names = {record.get_instance_id(): _text(record, "name") for record in records}
    concepts = []
    for record in records:
        properties = []
        for prop_name, definition in sorted(record.get_property_definitions().items()):
            required = definition.get_property_or("required")
            properties.append(PropInfo(
                name=prop_name,
                type=_text(definition, "property_type").replace("concept_instance", "reference"),
                required=bool(required.value) if required is not None else False,
                shape=_text(definition, "shape"),
                target=names.get(_text(definition, "target_concept"), ""),
            ))
        name = names[record.get_instance_id()]
        concepts.append(ConceptInfo(record.get_instance_id(), name, tuple(properties), name in BUILTIN_CONCEPTS))
    concepts.sort(key=lambda item: (item.builtin, item.name.casefold()))
    return tuple(concepts)


def read_handles(session) -> tuple[HandleInfo, ...]:
    """Keep ownership paths distinct from other parent links in the graph."""
    if not hasattr(session, "handle_relationships"):
        raise RuntimeError("Update Gyldan to enable lightweight handle discovery.")
    relationships = session.handle_relationships()
    parents_of = dict(relationships)
    children = defaultdict(list)
    counts = Counter()
    for identity, parents in relationships:
        if parents:
            children[parents[0]].append(identity)
            counts.update(parents)

    root = relationships[0][0]
    handles: dict[str, HandleInfo] = {}
    # Prefer depth-first display order. Visit any other parents first so a
    # multi-parent node's depth includes every link, even across branches.
    stack = [root]
    visiting: set[str] = set()
    while stack:
        identity = stack.pop()
        if identity in handles:
            continue
        parents = parents_of[identity]
        missing = [p for p in parents if p not in handles]
        if missing:
            if identity in visiting:
                raise ValueError("Cycle in handle relationships")
            visiting.add(identity)
            stack.append(identity)
            stack.extend(reversed(missing))
            continue
        visiting.discard(identity)
        path = (*handles[parents[0]].path, identity) if parents else ()
        handles[identity] = HandleInfo(
            id=identity, label="main" if identity == root else short(identity),
            key="main" if identity == root else identity,
            depth=1 + max((handles[p].depth for p in parents), default=-1),
            parents=parents, children=counts[identity], path=path,
        )
        stack.extend(reversed(children[identity]))
    return tuple(handles.values())


def row_of(uuid: str, record, concept_names: dict[str, str], stamp: int = 0) -> Row:
    cells = {name: cell_of(value) for name, value in record.values.items()}
    return Row(uuid, concept_names.get(record.concept, short(record.concept)), cells, tuple(record.rules), stamp)


def label_refs(view, rows: dict[str, Row], uuids) -> None:
    """Show each reference in the given rows by its target's label, read in ``view``."""
    labels: dict[str, str] = {}
    for uuid in uuids:
        row = rows.get(uuid)
        if row is None:
            continue
        for name, cell in row.cells.items():
            if cell.kind != "ref":
                continue
            if cell.ref not in labels:
                try:
                    labels[cell.ref] = _label(view.get_instance(cell.ref))
                except Exception:
                    labels[cell.ref] = f"▲ {short(cell.ref)}"  # unresolved in this view
            row.cells[name] = replace(cell, text=labels[cell.ref])


def concept_names(view) -> dict[str, str]:
    return {record.get_instance_id(): _text(record, "name") for record in view.instances_of(ROOT_CONCEPT_ID)}


def _label(record) -> str:
    for name in ("name", "title", "label", "barcode"):
        try:
            value = record.get_property_or(name)
        except Exception:
            continue
        if value is not None and isinstance(value.value, str) and value.value:
            return value.value
    return short(record.get_instance_id())


def _inspect_entry(view, key: str, cell: Cell, names: dict[str, str]) -> Entry:
    if cell.kind != "ref":
        return Entry(key, cell)
    try:
        record = view.get_instance(cell.ref)
    except Exception:
        return Entry(key, cell, resolved=False)
    name = names.get(record.get_concept_id())
    label = _label(record)
    return Entry(key, cell, ref_label=f"{name} · {label}" if name else label)


def inspect(view, uuid: str, trail: tuple[tuple[str, str], ...], pinned: bool) -> Inspection:
    """Read one object, its schema and its reference labels through ``view``."""
    raw_version = view.get_version()
    record = view.get_instance(uuid)
    concept = view.get_instance(record.get_concept_id())
    names = None
    fields = []
    for prop_name, definition in sorted(concept.get_property_definitions().items()):
        type_name = _text(definition, "property_type").replace("concept_instance", "reference")
        shape = _text(definition, "shape")
        required = definition.get_property_or("required")
        target_id = _text(definition, "target_concept")
        target = ""
        if target_id:
            if names is None:
                names = concept_names(view)
            target = names.get(target_id, short(target_id))
        entries: tuple[Entry, ...] = ()
        cell = ABSENT
        if shape:
            keys = record.get_property_keys(prop_name)
            if keys and type_name == "reference" and names is None:
                names = concept_names(view)
            entry_type = _text(definition, "element_type" if shape == "list" else "value_type") or type_name
            entries = tuple(
                _inspect_entry(view, str(key.value), cell_of(record.get_keyed_property(prop_name, key), entry_type),
                               names or {})
                for key in keys
            )
        else:
            cell = cell_of(record.get_property_or(prop_name), type_name)
        ref_label, resolved = "", True
        if cell.kind == "ref":
            try:
                ref_label = _label(view.get_instance(cell.ref))
            except Exception:
                resolved = False
        fields.append(Field(
            name=prop_name, type=type_name, cell=cell,
            required=bool(required.value) if required is not None else False,
            target=target, ref_label=ref_label, resolved=resolved, entries=entries, keyed=bool(shape),
        ))
    return Inspection(
        state="ready", uuid=uuid, label=_label(record), concept=_text(concept, "name"),
        version=version_text(raw_version), fields=tuple(fields), trail=trail, pinned=pinned, raw_version=raw_version,
    )


async def count_views(target):
    """Yield committed snapshots on the same version boundaries as the row tools."""
    catalog = shared.Catalog(target.path)
    database = await asyncio.to_thread(catalog.open, database_id=target.database_id, read_only=True)
    try:
        reader = await asyncio.to_thread(resolve_handle, database, target.handle, target.handle_path)
        if target.handle == "main":
            async with catalog.open_changes(target.database_id, handle="main", interval=0.5) as changes:
                yield await asyncio.to_thread(reader.snapshot, committed=True)
                async for _ in changes:
                    yield await asyncio.to_thread(reader.snapshot, committed=True)
        else:
            while True:
                yield await asyncio.to_thread(reader.snapshot, committed=True)
                await asyncio.sleep(POLL_SECONDS)
    finally:
        await asyncio.to_thread(database.close)


def count_records(view, name):
    """Watch's concept scan, without collecting record bodies."""
    selection = graph.Selection((graph.Rule("rows", graph.Scan(name), graph.Detail.REF),))
    return len(graph.evaluate(view, selection).records)
