"""Taps that turn Gyldan reads and live queries into grip values.

Live data comes through GRIP's async taps, running on GRIP's engine loop
(``graph.grok.get_async_loop()``), an asyncio loop on GRIP's own thread:

- ``AsyncStreamMultiTap`` for anything that keeps delivering: the schema, a
  selection's rows. The tap starts a stream for a request
  key, shares it between consumers, and cancels it when the key changes or the
  last consumer goes. Cancelling closes the stream's session and change handle.
- ``AsyncTap`` for one answer per request: the catalog inventory, handles and an
  inspection. The tap drops a result that a newer request has overtaken.

Blocking Gyldan calls run in ``asyncio.to_thread``. The small ``StateTap``s
hold what the operator chose (the target, a query draft, the console text) and
carry the command objects that tool views call.

``CatalogTap``, ``CatalogListTap`` and ``SchemaTap`` are root taps. The others
are per tab: a tool's ``tab_taps`` creates them, the shell registers them on
the tab's context, and unregistering them retires their streams and views.
"""

from __future__ import annotations

import asyncio
import code
import contextlib
import io
import threading
from collections.abc import Callable, Mapping
from contextlib import aclosing
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any
from uuid import UUID

from grip_core import AsyncStreamMultiTap, AsyncTap, BaseTap
from gyldan_core import graph

from .. import graph as rt
from . import worker as gw
from .grips import (
    CATALOG, CATALOG_CMD, CATALOG_REQUEST, CONSOLE, CONSOLE_BUSY, CONSOLE_CMD, HANDLES,
    HANDLE_DELETION, HANDLE_LINK_ERROR, HANDLE_REQUEST, INSPECTION,
    INSPECTION_CMD, QUERY, QUERY_ERROR, ROWS, ROWS_CMD, SCHEMA, TARGET,
)
from .model import (
    LABEL_FIELDS, CatalogRequest, CatalogView, HandlesView, Inspection, QuerySpec, Row, RowSet, SchemaView,
    Target, short, version_text,
)
from .query_text import QueryError, compile_spec, scan_all


def _target_key(target: Target | None) -> str | None:
    return None if target is None else f"{target.path}|{target.database_id}|{target.handle}"


class StateTap(BaseTap):
    """A tap that holds its current values and publishes them to every consumer."""

    def __init__(self, values: Mapping[Any, Any], *, home_params: tuple[Any, ...] = ()) -> None:
        super().__init__(provides=tuple(values), home_param_grips=home_params)
        self._values = dict(values)
        self._state_lock = threading.RLock()

    def value(self, grip: Any) -> Any:
        with self._state_lock:
            return self._values[grip]

    def put(self, updates: Mapping[Any, Any]) -> None:
        with self._state_lock:
            self._values.update(updates)
        self.publish(dict(updates))

    def produce(self, *, dest_context: Any = None) -> None:
        with self._state_lock:
            values = dict(self._values)
        self.publish(values, dest_context)


# ---- catalog ------------------------------------------------------------


class CatalogTap(StateTap):
    """The operator's choices: which directory to list and which target to read."""

    def __init__(self, sessions: gw.Sessions) -> None:
        super().__init__({CATALOG_REQUEST: CatalogRequest(), CATALOG_CMD: self, TARGET: None,
                          HANDLE_LINK_ERROR: HANDLE_LINK_ERROR.default, HANDLE_REQUEST: HANDLE_REQUEST.default,
                          HANDLE_DELETION: HANDLE_DELETION.default})
        self._sessions = sessions
        self._listing = CatalogView()
        self._wanted = ("", "main")
        self._handle_request = 0
        self._deleting = False

    def open(self, path: str, database_id: str = "", handle: str = "main") -> None:
        """List ``path``. Select ``database_id`` if given, else a lone database."""
        path = str(Path(path.strip().strip('"')).expanduser()) if path.strip() else ""
        self._wanted = (database_id, handle)
        if not path:
            self._set_target(None)
        self.put({CATALOG_REQUEST: CatalogRequest(path, self.value(CATALOG_REQUEST).serial + 1)})

    def refresh(self) -> None:
        target = self.value(TARGET)
        path = self.value(CATALOG_REQUEST).path
        if path:
            self.open(path, target.database_id if target else "", target.handle if target else "main")

    def select(self, database_id: str, handle: str = "main") -> None:
        for database in self._listing.databases:
            if database.database_id == database_id:
                self._set_target(Target(self._listing.path, database.database_id, database.name, handle))
                return

    def select_handle(self, handle: str, path: tuple[str, ...] = ()) -> None:
        target = self.value(TARGET)
        if target is not None and target.handle != handle:
            self._set_target(replace(target, handle=handle, handle_path=path))

    def follow_handle(self, handle_id: str, tab_id: str | int, record_id: str) -> None:
        """Check a handle link against the current database before changing target."""
        source = self.value(TARGET)
        if source is None:
            return
        self._handle_request += 1
        request = self._handle_request
        self.put({HANDLE_LINK_ERROR: HANDLE_LINK_ERROR.default})
        try:
            identity = str(UUID(handle_id))
        except ValueError:
            self.put({HANDLE_LINK_ERROR: (tab_id, record_id, "Invalid handle ID.")})
            return
        destination = replace(source, handle=identity, handle_path=())

        def resolve_key() -> str:
            selected = self._sessions.reader(destination)
            return identity if selected.get_parent_ids() else "main"

        async def resolve() -> None:
            try:
                key = await asyncio.to_thread(resolve_key)
            except Exception as error:
                if request == self._handle_request and self.value(TARGET) is source:
                    self.put({HANDLE_LINK_ERROR: (tab_id, record_id, gw.explain(error))})
            else:
                if request == self._handle_request and self.value(TARGET) is source:
                    self.select_handle(key)

        asyncio.run_coroutine_threadsafe(resolve(), rt.grok.get_async_loop())

    def delete_handle(self, identity: str) -> None:
        """Permanently delete a child handle. Tools reading it move to main first."""
        target = self.value(TARGET)
        if target is None or self._deleting:
            return
        self._deleting = True
        name = short(identity)
        self.put({HANDLE_DELETION: (identity, f"Deleting {name}…")})
        if target.handle == identity or identity in target.handle_path:
            self.select_handle("main")

        async def delete() -> None:
            try:
                finished = await asyncio.to_thread(self._sessions.delete_handle, target, identity)
            except Exception as error:
                message = f"Could not delete {name}. {gw.explain(error)}"
            else:
                message = f"Deleted {name}." if finished else (
                    f"Deleted {name}. Its files go when the last session using it closes.")
            self._deleting = False
            self.put({HANDLE_DELETION: (identity, message)})
            current = self.value(TARGET)
            if current is not None and (current.path, current.database_id) == (target.path, target.database_id):
                self.refresh_handles()

        asyncio.run_coroutine_threadsafe(delete(), rt.grok.get_async_loop())

    def listed(self, request: CatalogRequest, view: CatalogView) -> None:
        """The inventory for ``request`` arrived: keep or choose the target."""
        if request != self.value(CATALOG_REQUEST):
            return
        self._listing = view
        database_id, handle = self._wanted
        current = self.value(TARGET)
        wanted = database_id or (current.database_id if current and current.path == view.path else "")
        chosen = next((item for item in view.databases if item.database_id == wanted), None)
        if chosen is None and len(view.databases) == 1:
            chosen, handle = view.databases[0], "main"
        self._set_target(Target(view.path, chosen.database_id, chosen.name, handle) if chosen else None,
                         refresh=True)

    def refresh_handles(self) -> None:
        self._set_target(self.value(TARGET), refresh=True)

    def _set_target(self, target: Target | None, *, refresh: bool = False) -> None:
        previous = self.value(TARGET)
        changed = (previous is None) != (target is None) or (
            previous is not None and target is not None and
            (previous.path, previous.database_id) != (target.path, target.database_id)
        )
        updates = {}
        if target != previous:
            updates.update({TARGET: target, HANDLE_LINK_ERROR: HANDLE_LINK_ERROR.default})
        if changed:
            updates[HANDLE_DELETION] = HANDLE_DELETION.default
        if changed or refresh:
            updates[HANDLE_REQUEST] = (target, self.value(HANDLE_REQUEST)[1] + 1)
        if updates:
            self.put(updates)
        if changed and previous is not None:
            asyncio.run_coroutine_threadsafe(asyncio.to_thread(self._sessions.release, previous),
                                             rt.grok.get_async_loop())


class CatalogListTap(AsyncTap):
    """The inventory of the requested catalog directory."""

    def __init__(self, control: CatalogTap) -> None:
        super().__init__(provides=(CATALOG,), home_param_grips=(CATALOG_REQUEST,), fetcher=self._fetch)
        self._control = control

    async def _fetch(self, params: Any) -> dict:
        request: CatalogRequest = params.home_params[CATALOG_REQUEST]
        if not request.path:
            view = CatalogView()
        else:
            self.publish({CATALOG: CatalogView(request.path, "loading")})
            try:
                databases = await asyncio.to_thread(self._list, request.path)
            except Exception as error:
                view = CatalogView(request.path, "error", gw.explain(error))
            else:
                message = "" if databases else "No Gyldan databases found in this directory."
                view = CatalogView(request.path, "ready", message, databases)
        self._control.listed(request, view)
        return {CATALOG: view}

    @staticmethod
    def _list(path: str):
        if not Path(path).is_dir():
            raise NotADirectoryError(f"{path} is not a directory")
        return gw.list_databases(path)


# ---- streams ------------------------------------------------------------


class _StreamTap(AsyncStreamMultiTap):
    """One grip fed by an async generator of its values, restarted when the key changes."""

    def __init__(self, grip: Any, *, home_params: tuple[Any, ...] = (TARGET,)) -> None:
        super().__init__(
            provides=(grip,), home_param_grips=home_params, request_key_of=self._request_key,
            subscribe=self._subscribe, map_event=self._map, get_reset_updates=self._reset_updates,
            cleanup_delay_ms=0,
        )
        self._grip = grip

    def _request_key(self, params: Any) -> str | None:
        return _target_key(params.home_params[TARGET])

    def _subscribe(self, params: Any, cancel: asyncio.Event) -> Any:
        return self._values(params.home_params[TARGET])

    def _values(self, target: Target) -> Any:
        raise NotImplementedError

    def _map(self, params: Any, event: Any) -> dict:
        return {self._grip: event}

    def _reset_updates(self, params: Any) -> dict:
        return {self._grip: self._grip.default}


_SCHEMA_SELECTION = graph.Selection((
    graph.Rule("concepts", graph.Scan("concept"), graph.Detail.REF),
    graph.Rule("properties", graph.Scan("property"), graph.Detail.REF),
))


class SchemaTap(_StreamTap):
    """A live query over the target's concepts and property definitions."""

    def __init__(self) -> None:
        super().__init__(SCHEMA)

    async def _values(self, target: Target):
        yield SchemaView(state="opening")
        try:
            async with aclosing(gw.deliveries(target, _SCHEMA_SELECTION)) as feed:
                async for delta, reader in feed:
                    yield await asyncio.to_thread(self._read, delta, reader)
        except Exception as error:
            yield SchemaView(state="error", message=gw.explain(error))

    @staticmethod
    def _read(delta: Any, reader: Any) -> SchemaView:
        return SchemaView(
            state="live", version=version_text(delta.to_version),
            concepts=gw.read_schema(reader.at(delta.to_version)), handle_id=reader.get_id(),
            change=delta.to_version.layers[0].change_number,
        )


class HandlesTap(AsyncTap):
    """Read relationships on open and explicit refresh, independent of selection."""

    def __init__(self, sessions: gw.Sessions) -> None:
        super().__init__(provides=(HANDLES,), home_param_grips=(HANDLE_REQUEST,),
                         fetcher=self._fetch, cleanup_delay_ms=0)
        self._sessions = sessions

    async def _fetch(self, params: Any) -> dict:
        target, _serial = params.home_params[HANDLE_REQUEST]
        if target is None:
            return {HANDLES: HandlesView()}
        self.publish({HANDLES: HandlesView(state="opening")})
        try:
            handles = await asyncio.to_thread(self._sessions.handles, target)
        except Exception as error:
            return {HANDLES: HandlesView(state="error", message=gw.explain(error))}
        return {HANDLES: HandlesView(state="live", handles=handles)}


def _columns(rows: Mapping[str, Row]) -> tuple[str, ...]:
    names: set[str] = set()
    for row in rows.values():
        names.update(row.cells)
    lead = [name for name in LABEL_FIELDS if name in names]
    return tuple(lead + sorted(names.difference(lead)))


def _ordered(rows: Mapping[str, Row]) -> tuple[Row, ...]:
    return tuple(sorted(rows.values(), key=lambda row: (row.concept, row.label.casefold(), row.uuid)))


class _Fold:
    """Applies a live query's deliveries to its rows by UUID. Runs on a worker thread."""

    def __init__(self, title: str) -> None:
        self._title = title
        self._rows: dict[str, Row] = {}
        self._names: dict[str, str] | None = None
        self._version: Any = None
        self._count = 0

    def apply(self, delta: Any, reader: Any) -> RowSet | None:
        """The rows after ``delta``, or None when its base is not the applied version."""
        snapshot = delta.from_version is None
        if not snapshot and delta.from_version != self._version:
            return None
        rows = {} if snapshot else dict(self._rows)
        self._count += 1
        view = reader.at(delta.to_version)
        for uuid in delta.removed:
            rows.pop(uuid, None)
        changed = {**delta.added, **delta.updated}
        for uuid, record in changed.items():
            if self._names is None or record.concept not in self._names:
                self._names = gw.concept_names(view)
            rows[uuid] = gw.row_of(uuid, record, self._names, self._count)
        gw.label_refs(view, rows, changed)
        self._rows, self._version = rows, delta.to_version
        change = f"snapshot · {len(rows)} rows" if snapshot else (
            f"+{len(delta.added)}  ~{len(delta.updated)}  −{len(delta.removed)}")
        return RowSet(
            state="live", title=self._title, columns=_columns(rows), rows=_ordered(rows),
            version=version_text(delta.to_version), raw_version=delta.to_version, deltas=self._count,
            last_change=change,
            touched=frozenset() if snapshot else frozenset(delta.added) | frozenset(delta.updated),
        )


class RowsTap(_StreamTap):
    """One selection shown as rows: run once on a fixed view, or watched live.

    The request key is the target plus a run number, so a new run, a resume or
    another target starts a new stream and retires the old one. Stopping has no
    key: the stream is cancelled and the last applied rows stay, marked stopped.
    """

    def __init__(self, sessions: gw.Sessions) -> None:
        super().__init__(ROWS)
        self._sessions = sessions
        self._plan: tuple[graph.Selection, str, str] | None = None
        self._run = 0
        self._stopped = False
        self._last = RowSet()

    # ---- intents --------------------------------------------------------

    def show(self, selection: graph.Selection, title: str, mode: str = "watch") -> None:
        """Start a new subscription (``watch``) or a single evaluation (``once``)."""
        self._plan = (selection, title, mode)
        self._restart()

    def stop(self) -> None:
        """Retire the subscription. The last applied rows stay, marked stopped."""
        if self._last.state in ("live", "loading"):
            self._stopped = True
            self.produce()

    def resume(self) -> None:
        if self._plan is not None:
            self._restart()

    def _restart(self) -> None:
        self._run += 1
        self._stopped = False
        self.produce()

    # ---- stream ---------------------------------------------------------

    def _request_key(self, params: Any) -> str | None:
        key = _target_key(params.home_params[TARGET])
        if key is None or self._plan is None or self._stopped:
            return None
        return f"{key}|{self._run}"

    def _reset_updates(self, params: Any) -> dict:
        if self._stopped:
            self._last = replace(self._last, state="stopped", touched=frozenset())
        elif self._plan is not None and params.home_params[TARGET] is None:
            self._last = RowSet(state="idle", message="No database selected.", title=self._plan[1])
        else:
            self._last = RowSet()
        return {ROWS: self._last}

    def _map(self, params: Any, event: RowSet) -> dict:
        self._last = event
        return {ROWS: event}

    def _subscribe(self, params: Any, cancel: asyncio.Event) -> Any:
        return self._values(params.home_params[TARGET], *self._plan)

    async def _values(self, target: Target, selection: graph.Selection, title: str, mode: str):
        yield RowSet(state="loading", title=title)
        try:
            if mode != "watch":
                yield await asyncio.to_thread(self._evaluate, target, selection, title)
                return
            while True:  # a gap or an ancestry mismatch starts again from a fresh snapshot
                fold = _Fold(title)
                async with aclosing(gw.deliveries(target, selection)) as feed:
                    async for delta, reader in feed:
                        rows = await asyncio.to_thread(fold.apply, delta, reader)
                        if rows is None:
                            break
                        yield rows
        except Exception as error:
            yield RowSet(state="error", message=gw.explain(error), title=title)

    def _evaluate(self, target: Target, selection: graph.Selection, title: str) -> RowSet:
        view = self._sessions.reader(target).snapshot(committed=True)
        found = graph.evaluate(view, selection)
        names = gw.concept_names(view)
        rows = {uuid: gw.row_of(uuid, record, names) for uuid, record in found.records.items()}
        gw.label_refs(view, rows, tuple(rows))
        return RowSet(
            state="once", title=title, columns=_columns(rows), rows=_ordered(rows),
            version=version_text(found.version), raw_version=found.version,
            last_change=f"evaluated once · {len(rows)} rows",
        )


class RowsControl(StateTap):
    """The commands of a results tab: show, stop, resume."""

    def __init__(self, rows: RowsTap, extra: Mapping[Any, Any] | None = None,
                 *, home_params: tuple[Any, ...] = ()) -> None:
        super().__init__({ROWS_CMD: self, **(extra or {})}, home_params=home_params)
        self._rows = rows

    def show(self, selection: graph.Selection, title: str, mode: str = "watch") -> None:
        self._rows.show(selection, title, mode)

    def stop(self) -> None:
        self._rows.stop()

    def resume(self) -> None:
        self._rows.resume()


def instances_taps(sessions: gw.Sessions, concept: str) -> list[Any]:
    """Every instance of one concept, watched live."""
    rows = RowsTap(sessions)
    if concept:
        rows.show(scan_all(concept), concept, "watch")
    return [RowsControl(rows), rows]


class QueryControl(RowsControl):
    """The query editor's draft and its commands."""

    def __init__(self, rows: RowsTap, update: Callable[[dict], None], params: Mapping[str, Any]) -> None:
        spec = QuerySpec(str(params.get("concept", "")), str(params.get("filter", "")), str(params.get("follow", "")))
        super().__init__(rows, {QUERY: spec, QUERY_ERROR: ""}, home_params=(SCHEMA,))
        self._update_params = update

    def _edit(self, **changes: str) -> None:
        spec = replace(self.value(QUERY), **changes)
        if spec != self.value(QUERY):
            self.put({QUERY: spec, QUERY_ERROR: ""})
            self._update_params(asdict(spec))

    def set_concept(self, name: str) -> None:
        if name != self.value(QUERY).concept:
            self._edit(concept=name, follow="")

    def set_filter(self, text: str) -> None:
        self._edit(filter=text)

    def set_follow(self, name: str) -> None:
        self._edit(follow="" if name.startswith("(") else name)

    def run(self, mode: str) -> None:
        """Compile the draft and start it. Any change needs a new run."""
        spec = self.value(QUERY)
        try:
            selection = compile_spec(self.get_home_param_value(SCHEMA), spec)
        except QueryError as error:
            self.put({QUERY_ERROR: str(error)})
            return
        self.put({QUERY_ERROR: ""})
        self.show(selection, spec.title, mode)

    def produce_on_home_params(self, grip: Any) -> None:
        pass  # the schema is read when a query is compiled; it changes nothing published


def query_taps(sessions: gw.Sessions, update: Callable[[dict], None], params: Mapping[str, Any]) -> list[Any]:
    rows = RowsTap(sessions)
    return [QueryControl(rows, update, params), rows]


# ---- inspection ---------------------------------------------------------


class InspectionTap(AsyncTap):
    """One object and its reference hops, all read through a single fixed view.

    Each command is a new request. Opening captures a fixed view; a hop reads
    through the one already held. A result that a newer request has overtaken
    is dropped.
    """

    def __init__(self, sessions: gw.Sessions, update: Callable[[dict], None], params: Mapping[str, Any],
                 version: Any = None, *, prepare_result: Callable = lambda fn: fn) -> None:
        super().__init__(
            provides=(INSPECTION, INSPECTION_CMD), home_param_grips=(TARGET,),
            request_key_of=self._request_key, fetcher=self._fetch,
        )
        self._sessions = sessions
        self._update_params = update
        self._prepare_result = prepare_result
        self._deliver = prepare_result(update)
        self._view: Any = None
        self._view_target: Target | None = None
        self._pending = (str(params.get("uuid", "")), version)
        self._hop: tuple[str, tuple] | None = None
        self._serial = 0
        self._current = Inspection()

    def open(self, uuid: str, version: Any = None) -> None:
        """Inspect ``uuid`` at ``version``, or at a newly captured committed version."""
        self._pending, self._hop = (uuid, version), None
        self._update_params({"uuid": uuid})
        self._request(Inspection(state="loading", uuid=uuid))

    def follow(self, uuid: str) -> None:
        """Hop to a reference target in the same fixed view."""
        current = self._current
        if self._view is not None and current.uuid:
            self._hop = (uuid, current.trail + ((current.uuid, current.label),))
            self._request()

    def back(self) -> None:
        current = self._current
        if current.trail and self._view is not None:
            self._hop = (current.trail[-1][0], current.trail[:-1])
            self._request()

    def latest(self) -> None:
        """Re-read the same object at a newly captured committed version."""
        if self._current.uuid:
            self.open(self._current.uuid)

    def _request(self, showing: Inspection | None = None) -> None:
        self._serial += 1
        # Capture the destination when starting the request. A later hop
        # may replace it while this read is still running.
        self._deliver = self._prepare_result(self._update_params)
        if showing is not None:
            self.publish({INSPECTION: showing})
        self.produce()

    def _request_key(self, params: Any) -> str:
        return f"{_target_key(params.home_params[TARGET])}|{self._serial}"

    async def _fetch(self, params: Any) -> dict:
        target: Target | None = params.home_params[TARGET]
        serial, hop, deliver = self._serial, self._hop, self._deliver
        uuid, version = self._pending
        if not uuid or target is None:
            self._view = self._view_target = None  # dropping the fixed view releases it
            result = Inspection()
        elif hop is not None and self._view is not None and self._view_target == target:
            result = await asyncio.to_thread(self._read, self._view, *hop)
        else:
            try:
                view = await asyncio.to_thread(self._capture, target, version)
            except Exception as error:
                view, result = None, Inspection(state="error", message=gw.explain(error), uuid=uuid)
            else:
                result = await asyncio.to_thread(self._read, view, uuid, ())
            if serial == self._serial:
                self._view, self._view_target, self._hop = view, target, None
        if serial != self._serial:
            return {}
        self._current = result
        if result.state == "ready":
            deliver({"uuid": result.uuid, "label": result.label})
        return {INSPECTION: result, INSPECTION_CMD: self}

    def _capture(self, target: Target, version: Any) -> Any:
        reader = self._sessions.reader(target)
        return reader.at(version) if version is not None else reader.snapshot(committed=True)

    @staticmethod
    def _read(view: Any, uuid: str, trail: tuple) -> Inspection:
        try:
            return gw.inspect(view, uuid, trail, True)
        except Exception as error:
            return Inspection(state="error", message=gw.explain(error), uuid=uuid, trail=trail,
                              version=version_text(view.get_version()))

    def on_detach(self) -> None:
        self._view = self._view_target = None
        super().on_detach()


# ---- console ------------------------------------------------------------

_BANNER = (
    "Gyldan console · read-only. Names: handle (live reader), view() (fixed committed view),\n"
    "target, graph, Condition, Test, V, T, rows(concept), get(uuid).\n"
)


@dataclass
class InputHistory:
    """Lines submitted to a console, recalled with up and down as in a terminal."""

    lines: list[str] = field(default_factory=list)
    at: int = 0

    def add(self, line: str) -> None:
        if line and (not self.lines or self.lines[-1] != line):
            self.lines.append(line)
        self.at = len(self.lines)

    def step(self, delta: int) -> str:
        """Move ``delta`` lines back (negative) or forward and return the line there."""
        self.at = max(0, min(len(self.lines), self.at + delta))
        return self.lines[self.at] if self.at < len(self.lines) else ""


class ConsoleTap(StateTap):
    """A Python REPL bound to the workspace target through a read-only session.

    The transcript is a log of commands, not a query, so it is held state. Every
    change to it runs on GRIP's engine loop, one at a time: each line runs in a
    worker thread and the loop appends what it printed.
    """

    def __init__(self, sessions: gw.Sessions) -> None:
        super().__init__({CONSOLE: _BANNER, CONSOLE_BUSY: False, CONSOLE_CMD: self}, home_params=(TARGET,))
        self._sessions = sessions
        self._interpreter = code.InteractiveInterpreter({})
        self._run_lock = threading.Lock()
        self.history = InputHistory()

    def on_attach(self, home_context: Any) -> None:
        super().on_attach(home_context)
        self._note_target()

    def produce_on_home_params(self, grip: Any) -> None:
        if grip is TARGET:
            rt.grok.get_async_loop().call_soon_threadsafe(self._note_target)

    def _note_target(self) -> None:
        target = self.get_home_param_value(TARGET)
        note = f"# target: {target.title}\n" if target else "# no database selected\n"
        self.put({CONSOLE: self.value(CONSOLE) + note})

    def submit(self, source: str) -> None:
        self.history.add(source)
        source = source.rstrip()
        if not source:
            return
        asyncio.run_coroutine_threadsafe(self._run(source), rt.grok.get_async_loop())

    def clear(self) -> None:
        rt.grok.get_async_loop().call_soon_threadsafe(self.put, {CONSOLE: _BANNER})

    async def _run(self, source: str) -> None:
        self.put({CONSOLE: self.value(CONSOLE) + f">>> {source}\n", CONSOLE_BUSY: True})
        text = await asyncio.to_thread(self._execute, source, self.get_home_param_value(TARGET))
        self.put({CONSOLE: (self.value(CONSOLE) + text)[-60000:], CONSOLE_BUSY: False})

    def _namespace(self, target: Target | None) -> dict[str, Any]:
        from gyldan_core import PropertyType, PropertyValue
        from gyldan_core.query import Condition, Test

        names: dict[str, Any] = self._interpreter.locals
        names.update(target=target, graph=graph, Condition=Condition, Test=Test, V=PropertyValue, T=PropertyType)
        names.pop("handle", None)
        if target is not None:
            handle = self._sessions.reader(target)
            names["handle"] = handle
            names["view"] = lambda: handle.snapshot(committed=True)
            names["get"] = lambda uuid: handle.record(uuid)
            names["rows"] = lambda concept: [
                {"id": uuid, **{k: v.value for k, v in record.values.items()}}
                for uuid, record in graph.evaluate(handle.snapshot(committed=True), scan_all(concept)).records.items()
            ]
        return names

    def _execute(self, source: str, target: Target | None) -> str:
        output = io.StringIO()
        with self._run_lock:
            try:
                self._namespace(target)
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    try:
                        compiled = compile(source, "<console>", "eval")
                    except SyntaxError:
                        self._interpreter.runsource(source, "<console>", "exec")
                    else:
                        value = eval(compiled, self._interpreter.locals)  # noqa: S307 - an operator console
                        if value is not None:
                            print(repr(value))
            except Exception as error:
                output.write(f"{gw.explain(error)}\n")
        text = output.getvalue()
        return text if not text or text.endswith("\n") else text + "\n"


class CountTap(_StreamTap):
    """Only the current handle version is cached. Queries stay off the UI thread."""

    def __init__(self):
        from .ontology import COUNTS, SELECTION
        super().__init__(COUNTS, home_params=(TARGET, SCHEMA, SELECTION))
        self._cache_key = None
        self._counts = {}

    def _request(self, params):
        from .ontology import SELECTION, project
        target = params.home_params[TARGET]
        schema = params.home_params[SCHEMA]
        state = params.home_params[SELECTION]
        view = project(schema, state)
        if target is not None and view is not None:
            return target, schema.handle_id, view.visible(state.direction)
        return None

    def _request_key(self, params):
        request = self._request(params)
        return repr(request) if request else None

    def _subscribe(self, params, cancel):
        return self._values(*self._request(params))

    async def _values(self, target, handle_id, names):
        scope = (target, handle_id)
        yield scope, {}, ""
        try:
            async with aclosing(gw.count_views(target)) as snapshots:
                last = None
                async for snapshot in snapshots:
                    if snapshot.get_id() != handle_id:
                        return
                    key = (scope, snapshot.get_version())
                    if key == last:
                        continue
                    last = key
                    if self._cache_key != key:
                        self._cache_key, self._counts = key, {}
                    cache = self._counts
                    counts = {n: cache[n] for n in names if n in cache}
                    yield scope, dict(counts), ""
                    for name in names:
                        if name in cache:
                            continue
                        # The snapshot's owning session must outlive the worker
                        # even when the tab closes halfway through a scan.
                        job = asyncio.create_task(asyncio.to_thread(gw.count_records, snapshot, name))
                        try:
                            counts[name] = cache[name] = await asyncio.shield(job)
                        except asyncio.CancelledError:
                            await asyncio.gather(job, return_exceptions=True)
                            raise
                        except Exception as error:
                            counts[name] = gw.explain(error)
                        yield scope, dict(counts), ""
        except Exception as error:
            yield scope, {}, gw.explain(error)
