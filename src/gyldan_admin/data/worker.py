"""The only module that talks to Gyldan.

Blocking provider calls and watches run here, off the UI thread. A watch owns
its read-only session and change handle; one-shot reads share one read-only
session per target. Results are converted to the plain values in ``model``
before they leave.
"""

from __future__ import annotations

import asyncio
import threading
import traceback
from dataclasses import dataclass, field, replace
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import aclosing
from typing import Any

import gyldan_shared as shared
from gyldan_core import DatabaseRefused, graph
from gyldan_core.builtins import ROOT_CONCEPT_ID

from .model import (
    ABSENT, ConceptInfo, DbInfo, Entry, Field, HandleInfo, Inspection, PropInfo, Row, Target,
    cell_of, short, version_text,
)

BUILTIN_CONCEPTS = frozenset({"concept", "property"})
POLL_SECONDS = 1.0


def resolve_handle(session, handle: str):
    """``main`` by name, or a descendant by UUID.

    gyldan 0.0.0a13 resolves only ``main`` through ``get_handle``; a child is
    reached by walking the handle iterator from it.
    """
    main = session.get_handle("main")
    if handle == "main":
        return main
    for item in main.iterator():
        if item.get_id() == handle:
            return item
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
        }
        return f"refused · {hints.get(reason, reason)}"
    text = str(error).strip("'\"") or type(error).__name__
    return f"{type(error).__name__}: {text}"


class Watch:
    """A running live query. ``stop`` is safe from any thread and idempotent."""

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._task: asyncio.Task | None = None
        self._stopped = False

    @property
    def stopped(self) -> bool:
        return self._stopped

    def stop(self) -> None:
        self._stopped = True
        task = self._task
        if task is not None:
            self._loop.call_soon_threadsafe(task.cancel)


class Worker:
    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="gyldan-admin-read")
        self._sessions: dict[tuple[str, str], Any] = {}
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="gyldan-admin-watch", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    # ---- one-shot reads -------------------------------------------------

    def call(self, fn: Callable[..., Any], *args: Any) -> Future:
        return self._pool.submit(fn, *args)

    def reader(self, target: Target):
        """The live read-only handle shared by one-shot reads on ``target``."""
        key = (target.path, target.database_id)
        with self._lock:
            session = self._sessions.get(key)
            if session is None or session.is_closed():
                session = shared.Catalog(target.path).open(database_id=target.database_id, read_only=True)
                self._sessions[key] = session
        return resolve_handle(session, target.handle)

    def root(self, target: Target):
        """The live read-only ``main`` handle of the target's database."""
        return self.reader(replace(target, handle="main"))

    def release(self, target: Target | None) -> None:
        if target is None:
            return
        with self._lock:
            session = self._sessions.pop((target.path, target.database_id), None)
        if session is not None:
            self._pool.submit(session.close)

    # ---- watches --------------------------------------------------------

    def watch(self, target: Target, selection: graph.Selection, params: dict | None,
              on_delta: Callable[[Any, Any], None], on_error: Callable[[BaseException], None]) -> Watch:
        """Run ``selection`` as a committed live query.

        ``on_delta(delta, reader)`` runs on a worker thread for the first
        snapshot (even an empty one) and for every later non-empty delta.

        Change handles in gyldan 0.0.0a13 open only on ``main``. A child handle
        is followed by polling its committed version and delivering a fresh
        snapshot each time it advances.
        """
        watch = Watch(self._loop)

        def start() -> None:
            if not watch.stopped:
                watch._task = self._loop.create_task(self._watch(watch, target, selection, params, on_delta, on_error))

        self._loop.call_soon_threadsafe(start)
        return watch

    async def _watch(self, watch: Watch, target: Target, selection, params, on_delta, on_error) -> None:
        database = None
        try:
            catalog = shared.Catalog(target.path)
            database = await asyncio.to_thread(catalog.open, database_id=target.database_id, read_only=True)
            reader = await asyncio.to_thread(resolve_handle, database, target.handle)
            if target.handle != "main":
                await self._poll(watch, reader, selection, params, on_delta)
                return
            async with catalog.open_changes(target.database_id, handle=target.handle, interval=0.5) as changes, \
                    aclosing(graph.watch_selection(changes, reader, selection, params)) as deliveries:
                async for delta in deliveries:
                    if watch.stopped:
                        break
                    await asyncio.to_thread(on_delta, delta, reader)
        except asyncio.CancelledError:
            pass
        except Exception as error:  # report to the tap; the worker keeps running
            if not watch.stopped:
                try:
                    on_error(error)
                except Exception:
                    traceback.print_exc()
        finally:
            if database is not None:
                await asyncio.to_thread(database.close)

    async def _poll(self, watch: Watch, reader, selection, params, on_delta) -> None:
        def changed(seen):
            view = reader.snapshot(committed=True)
            if view.get_version() == seen:
                return None
            found = graph.evaluate(view, selection, params)
            return Snapshot(found.version, dict(found.records))

        seen = None
        while not watch.stopped:
            snapshot = await asyncio.to_thread(changed, seen)
            if snapshot is not None:
                seen = snapshot.to_version
                await asyncio.to_thread(on_delta, snapshot, reader)
            await asyncio.sleep(POLL_SECONDS)

    def every(self, seconds: float, fn: Callable[[], None], on_error: Callable[[BaseException], None]) -> Watch:
        """Call ``fn`` on a worker thread now and every ``seconds`` until stopped or it raises."""
        watch = Watch(self._loop)

        async def run() -> None:
            try:
                while not watch.stopped:
                    await asyncio.to_thread(fn)
                    await asyncio.sleep(seconds)
            except asyncio.CancelledError:
                pass
            except Exception as error:
                if not watch.stopped:
                    try:
                        on_error(error)
                    except Exception:
                        traceback.print_exc()

        def start() -> None:
            if not watch.stopped:
                watch._task = self._loop.create_task(run())

        self._loop.call_soon_threadsafe(start)
        return watch

    def close(self) -> None:
        """Stop every watch, wait for their sessions to close, then close the rest."""
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()

        async def drain() -> None:
            tasks = [task for task in asyncio.all_tasks(self._loop) if task is not asyncio.current_task()]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        try:
            asyncio.run_coroutine_threadsafe(drain(), self._loop).result(timeout=5)
        except Exception:
            pass
        self._pool.shutdown(wait=False, cancel_futures=True)
        for session in sessions:
            try:
                session.close()
            except Exception:
                pass
        self._loop.call_soon_threadsafe(self._loop.stop)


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


def read_handles(root) -> tuple[HandleInfo, ...]:
    """Every handle reachable from ``root``, parents before children, at its committed version."""
    found = [(handle.get_id(), tuple(handle.get_parent_ids()), handle.snapshot(committed=True).get_version())
             for handle in root.iterator()]
    root_id = root.get_id()
    depth: dict[str, int] = {}
    handles = []
    for identity, parents, version in found:
        depth[identity] = 1 + max((depth.get(parent, 0) for parent in parents), default=-1)
        handles.append(HandleInfo(
            id=identity, label="main" if identity == root_id else short(identity),
            key="main" if identity == root_id else identity, depth=depth[identity], parents=parents,
            children=sum(1 for _id, others, _version in found if identity in others),
            version=version_text(version), change=version.layers[0].change_number,
        ))
    return tuple(handles)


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


def inspect(view, uuid: str, trail: tuple[tuple[str, str], ...], pinned: bool) -> Inspection:
    """Read one object, its schema and its reference labels through ``view``."""
    version = version_text(view.get_version())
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
            entries = tuple(
                Entry(str(key.value), cell_of(record.get_keyed_property(prop_name, key))) for key in keys
            )
        else:
            cell = cell_of(record.get_property_or(prop_name))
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
        version=version, fields=tuple(fields), trail=trail, pinned=pinned,
    )
