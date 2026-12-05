"""Taps that turn Gyldan reads and live queries into grip values.

``CatalogTap`` and ``SchemaTap`` are root taps. The others are per-tab taps: a
tool's ``tab_taps`` creates one for each tab, the shell registers it on the
tab's context, and unregistering it (``on_detach``) stops its watch and drops
its sessions and fixed views.
"""

from __future__ import annotations

import code
import contextlib
import io
import threading
from collections.abc import Mapping
from dataclasses import asdict, replace
from functools import partial
from pathlib import Path
from typing import Any

from grip_core import BaseTap
from gyldan_core import graph

from ..plugin_api import DESKTOP_SET_TAB_PARAMS, intent
from . import worker as gw
from .grips import (
    CATALOG, CATALOG_CMD, CONSOLE, CONSOLE_BUSY, CONSOLE_CMD, HANDLES, INSPECTION, INSPECTION_CMD, QUERY,
    QUERY_ERROR, ROWS, ROWS_CMD, SCHEMA, TARGET,
)
from .model import (
    LABEL_FIELDS, CatalogView, HandlesView, Inspection, QuerySpec, Row, RowSet, SchemaView, Target, version_text,
)
from .query_text import QueryError, compile_spec, scan_all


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


class CatalogTap(StateTap):
    """Owns the chosen catalog directory, its inventory and the selected target."""

    def __init__(self, worker: gw.Worker) -> None:
        super().__init__({CATALOG: CatalogView(), CATALOG_CMD: self, TARGET: None})
        self._worker = worker
        self._request = 0

    def open(self, path: str, database_id: str = "", handle: str = "main") -> None:
        """List ``path``. Select ``database_id`` if given, else a lone database."""
        path = str(Path(path.strip().strip('"')).expanduser()) if path.strip() else ""
        with self._state_lock:
            self._request += 1
            request = self._request
        if not path:
            self.put({CATALOG: CatalogView(), TARGET: None})
            return
        self.put({CATALOG: replace(self.value(CATALOG), path=path, state="loading", message="")})
        future = self._worker.call(self._list, path)
        future.add_done_callback(partial(self._listed, request, path, database_id, handle))

    def refresh(self) -> None:
        target = self.value(TARGET)
        path = self.value(CATALOG).path
        if path:
            self.open(path, target.database_id if target else "", target.handle if target else "main")

    def select(self, database_id: str, handle: str = "main") -> None:
        view = self.value(CATALOG)
        for database in view.databases:
            if database.database_id == database_id:
                self.put({TARGET: Target(view.path, database.database_id, database.name, handle)})
                return

    def select_handle(self, handle: str) -> None:
        target = self.value(TARGET)
        if target is not None and target.handle != handle:
            self.put({TARGET: replace(target, handle=handle)})

    @staticmethod
    def _list(path: str):
        if not Path(path).is_dir():
            raise NotADirectoryError(f"{path} is not a directory")
        return gw.list_databases(path)

    def _listed(self, request: int, path: str, database_id: str, handle: str, future) -> None:
        with self._state_lock:
            if request != self._request:
                return
        try:
            databases = future.result()
        except Exception as error:
            self.put({CATALOG: CatalogView(path, "error", gw.explain(error)), TARGET: None})
            return
        message = "" if databases else "No Gyldan databases found in this directory."
        current = self.value(TARGET)
        wanted = database_id or (current.database_id if current and current.path == path else "")
        chosen = next((item for item in databases if item.database_id == wanted), None)
        if chosen is None and len(databases) == 1:
            chosen, handle = databases[0], "main"
        target = Target(path, chosen.database_id, chosen.name, handle) if chosen else None
        self.put({CATALOG: CatalogView(path, "ready", message, databases), TARGET: target})


_SCHEMA_SELECTION = graph.Selection((
    graph.Rule("concepts", graph.Scan("concept"), graph.Detail.REF),
    graph.Rule("properties", graph.Scan("property"), graph.Detail.REF),
))


class _TargetTap(StateTap):
    """Shared plumbing for taps that follow the TARGET home parameter."""

    def __init__(self, worker: gw.Worker, values: Mapping[Any, Any], *, home_params: tuple[Any, ...] = (TARGET,)) -> None:
        super().__init__(values, home_params=home_params)
        self._worker = worker
        self._gen = 0
        self._watch: gw.Watch | None = None

    def target(self) -> Target | None:
        return self.get_home_param_value(TARGET)

    def _next_gen(self) -> int:
        """Retire the current watch and every result still in flight for it."""
        with self._state_lock:
            self._gen += 1
            watch, self._watch = self._watch, None
            gen = self._gen
        if watch is not None:
            watch.stop()
        return gen

    def _current(self, gen: int) -> bool:
        with self._state_lock:
            return gen == self._gen

    def on_attach(self, home_context: Any) -> None:
        super().on_attach(home_context)
        self._retarget()

    def on_detach(self) -> None:
        self._next_gen()
        super().on_detach()

    def produce_on_home_params(self, grip: Any) -> None:
        if grip is TARGET:
            self._retarget()

    def _retarget(self) -> None:
        raise NotImplementedError


class SchemaTap(_TargetTap):
    """A live query over the target's concepts and property definitions."""

    def __init__(self, worker: gw.Worker) -> None:
        super().__init__(worker, {SCHEMA: SchemaView()})
        self._open: Target | None = None

    def _retarget(self) -> None:
        target = self.target()
        gen = self._next_gen()
        previous, self._open = self._open, target
        if previous is not None and (target is None or (previous.path, previous.database_id) != (target.path, target.database_id)):
            self._worker.release(previous)
        if target is None:
            self.put({SCHEMA: SchemaView()})
            return
        self.put({SCHEMA: SchemaView(state="opening")})
        self._watch = self._worker.watch(
            target, _SCHEMA_SELECTION, None, partial(self._delta, gen), partial(self._error, gen))

    def _delta(self, gen: int, delta: Any, reader: Any) -> None:
        if not self._current(gen):
            return
        view = reader.at(delta.to_version)
        schema = SchemaView(
            state="live", version=version_text(delta.to_version),
            concepts=gw.read_schema(view), handle_id=reader.get_id(),
        )
        if self._current(gen):
            self.put({SCHEMA: schema})

    def _error(self, gen: int, error: BaseException) -> None:
        if self._current(gen):
            self.put({SCHEMA: SchemaView(state="error", message=gw.explain(error))})


class HandlesTap(_TargetTap):
    """The handles of the target's database, re-read while a Handles tab is open.

    A commit on a child handle does not wake a change handle on ``main``, so
    this polls the committed versions instead of watching.
    """

    def __init__(self, worker: gw.Worker) -> None:
        super().__init__(worker, {HANDLES: HandlesView()})
        self._database: tuple[str, str] | None = None

    def _retarget(self) -> None:
        target = self.target()
        database = (target.path, target.database_id) if target is not None else None
        if database == self._database and self._watch is not None:
            return  # only the selected handle changed
        gen = self._next_gen()
        self._database = database
        if target is None:
            self.put({HANDLES: HandlesView()})
            return
        self.put({HANDLES: HandlesView(state="opening")})
        self._watch = self._worker.every(gw.POLL_SECONDS, partial(self._read, gen, target), partial(self._error, gen))

    def _read(self, gen: int, target: Target) -> None:
        if not self._current(gen):
            return
        view = HandlesView(state="live", handles=gw.read_handles(self._worker.root(target)))
        if self._current(gen) and view != self.value(HANDLES):
            self.put({HANDLES: view})

    def _error(self, gen: int, error: BaseException) -> None:
        if self._current(gen):
            self.put({HANDLES: HandlesView(state="error", message=gw.explain(error))})


def _columns(rows: Mapping[str, Row]) -> tuple[str, ...]:
    names: set[str] = set()
    for row in rows.values():
        names.update(row.cells)
    lead = [name for name in LABEL_FIELDS if name in names]
    return tuple(lead + sorted(names.difference(lead)))


def _ordered(rows: Mapping[str, Row]) -> tuple[Row, ...]:
    return tuple(sorted(rows.values(), key=lambda row: (row.concept, row.label.casefold(), row.uuid)))


class LiveSelectionTap(_TargetTap):
    """One selection shown as rows: run once on a fixed view, or watched live."""

    def __init__(self, worker: gw.Worker, extra: Mapping[Any, Any] | None = None,
                 *, home_params: tuple[Any, ...] = (TARGET,)) -> None:
        super().__init__(worker, {ROWS: RowSet(), ROWS_CMD: self, **(extra or {})}, home_params=home_params)
        self._plan: tuple[graph.Selection, str, str] | None = None
        self._rows: dict[str, Row] = {}
        self._names: dict[str, str] | None = None

    # ---- intents --------------------------------------------------------

    def show(self, selection: graph.Selection, title: str, mode: str = "watch") -> None:
        """Start a new subscription (``watch``) or a single evaluation (``once``)."""
        self._plan = (selection, title, mode)
        if self._engine is not None:
            self._retarget()

    def stop(self) -> None:
        """Retire the subscription. The last applied rows stay, marked stopped."""
        self._next_gen()
        rows = self.value(ROWS)
        if rows.state in ("live", "loading"):
            self.put({ROWS: replace(rows, state="stopped", touched=frozenset())})

    def resume(self) -> None:
        if self._plan is not None:
            self._retarget()

    # ---- machinery ------------------------------------------------------

    def _retarget(self) -> None:
        gen = self._next_gen()
        plan, target = self._plan, self.target()
        if plan is None:
            return
        selection, title, mode = plan
        if target is None:
            self.put({ROWS: RowSet(state="idle", message="No database selected.", title=title)})
            return
        self._rows, self._names = {}, None
        self.put({ROWS: RowSet(state="loading", title=title)})
        if mode == "watch":
            self._watch = self._worker.watch(target, selection, None, partial(self._delta, gen, title),
                                             partial(self._error, gen, title))
        else:
            self._worker.call(self._evaluate, gen, target, selection, title)

    def _row(self, view_factory: Any, uuid: str, record: Any, stamp: int) -> Row:
        if self._names is None or record.concept not in self._names:
            self._names = gw.concept_names(view_factory())
        return gw.row_of(uuid, record, self._names, stamp)

    def _delta(self, gen: int, title: str, delta: Any, reader: Any) -> None:
        with self._state_lock:
            if gen != self._gen:
                return
            previous = self._values[ROWS]
            snapshot = delta.from_version is None
            if not snapshot and delta.from_version != previous.raw_version:
                restart = True  # a gap or an ancestry mismatch: take a fresh snapshot
            else:
                restart = False
                rows = {} if snapshot else dict(self._rows)
                stamp = previous.deltas + 1
                view = partial(reader.at, delta.to_version)
                for uuid in delta.removed:
                    rows.pop(uuid, None)
                changed = {**delta.added, **delta.updated}
                for uuid, record in changed.items():
                    rows[uuid] = self._row(view, uuid, record, stamp)
                gw.label_refs(view(), rows, changed)
                self._rows = rows
                change = f"snapshot · {len(rows)} rows" if snapshot else (
                    f"+{len(delta.added)}  ~{len(delta.updated)}  −{len(delta.removed)}")
                touched = frozenset() if snapshot else frozenset(delta.added) | frozenset(delta.updated)
                result = RowSet(
                    state="live", title=title, columns=_columns(rows), rows=_ordered(rows),
                    version=version_text(delta.to_version), raw_version=delta.to_version,
                    deltas=stamp, last_change=change, touched=touched,
                )
                self._values[ROWS] = result
        if restart:
            self._retarget()
        else:
            self.publish({ROWS: result})

    def _evaluate(self, gen: int, target: Target, selection: graph.Selection, title: str) -> None:
        try:
            view = self._worker.reader(target).snapshot(committed=True)
            found = graph.evaluate(view, selection)
            names = gw.concept_names(view)
            rows = {uuid: gw.row_of(uuid, record, names) for uuid, record in found.records.items()}
            gw.label_refs(view, rows, tuple(rows))
            result = RowSet(
                state="once", title=title, columns=_columns(rows), rows=_ordered(rows),
                version=version_text(found.version), raw_version=found.version,
                last_change=f"evaluated once · {len(rows)} rows",
            )
        except Exception as error:
            self._error(gen, title, error)
            return
        if self._current(gen):
            self.put({ROWS: result})

    def _error(self, gen: int, title: str, error: BaseException) -> None:
        if self._current(gen):
            self.put({ROWS: RowSet(state="error", message=gw.explain(error), title=title)})


class InstancesTap(LiveSelectionTap):
    """Every instance of one concept, watched live."""

    def __init__(self, worker: gw.Worker, concept: str) -> None:
        super().__init__(worker)
        if concept:
            self.show(scan_all(concept), concept, "watch")


class QueryTap(LiveSelectionTap):
    """The query editor's draft and its results."""

    def __init__(self, worker: gw.Worker, tab_id: str, params: Mapping[str, Any]) -> None:
        spec = QuerySpec(str(params.get("concept", "")), str(params.get("filter", "")), str(params.get("follow", "")))
        super().__init__(worker, {QUERY: spec, QUERY_ERROR: ""}, home_params=(TARGET, SCHEMA))
        self._tab_id = tab_id
        self.initial = spec

    def _edit(self, **changes: str) -> None:
        spec = replace(self.value(QUERY), **changes)
        if spec != self.value(QUERY):
            self.put({QUERY: spec, QUERY_ERROR: ""})
            intent(DESKTOP_SET_TAB_PARAMS)(self._tab_id, asdict(spec))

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


class InspectionTap(_TargetTap):
    """One object and its reference hops, all read through a single fixed view."""

    def __init__(self, worker: gw.Worker, tab_id: str, params: Mapping[str, Any], transient: Mapping[str, Any]) -> None:
        super().__init__(worker, {INSPECTION: Inspection(), INSPECTION_CMD: self})
        self._tab_id = tab_id
        self._view: Any = None
        self._pending = (str(params.get("uuid", "")), transient.get("version"))

    def open(self, uuid: str, version: Any = None) -> None:
        """Inspect ``uuid`` at ``version``, or at a newly captured committed version."""
        self._pending = (uuid, version)
        intent(DESKTOP_SET_TAB_PARAMS)(self._tab_id, {"uuid": uuid})
        if self._engine is not None:
            self._retarget()

    def follow(self, uuid: str) -> None:
        """Hop to a reference target in the same fixed view."""
        current = self.value(INSPECTION)
        if self._view is None or not current.uuid:
            return
        self._load(self._gen, uuid, current.trail + ((current.uuid, current.label),))

    def back(self) -> None:
        current = self.value(INSPECTION)
        if current.trail and self._view is not None:
            self._load(self._gen, current.trail[-1][0], current.trail[:-1])

    def latest(self) -> None:
        """Re-read the same object at a newly captured committed version."""
        current = self.value(INSPECTION)
        if current.uuid:
            self.open(current.uuid)

    def _retarget(self) -> None:
        gen = self._next_gen()
        self._view = None  # dropping the fixed view releases it
        uuid, version = self._pending
        target = self.target()
        if not uuid or target is None:
            self.put({INSPECTION: Inspection()})
            return
        self.put({INSPECTION: Inspection(state="loading", uuid=uuid)})
        self._worker.call(self._capture, gen, target, uuid, version)

    def _capture(self, gen: int, target: Target, uuid: str, version: Any) -> None:
        try:
            reader = self._worker.reader(target)
            view = reader.at(version) if version is not None else reader.snapshot(committed=True)
        except Exception as error:
            if self._current(gen):
                self.put({INSPECTION: Inspection(state="error", message=gw.explain(error), uuid=uuid)})
            return
        if self._current(gen):
            self._view = view
            self._read(gen, view, uuid, ())

    def _load(self, gen: int, uuid: str, trail: tuple) -> None:
        self._worker.call(self._read, gen, self._view, uuid, trail)

    def _read(self, gen: int, view: Any, uuid: str, trail: tuple) -> None:
        try:
            result = gw.inspect(view, uuid, trail, True)
        except Exception as error:
            result = Inspection(state="error", message=gw.explain(error), uuid=uuid, trail=trail,
                                version=version_text(view.get_version()))
        if self._current(gen):
            self.put({INSPECTION: result})
            if result.state == "ready":
                intent(DESKTOP_SET_TAB_PARAMS)(self._tab_id, {"uuid": uuid, "label": result.label})

    def on_detach(self) -> None:
        self._view = None
        super().on_detach()


_BANNER = (
    "Gyldan console · read-only. Names: handle (live reader), view() (fixed committed view),\n"
    "target, graph, Condition, Test, V, T, rows(concept), get(uuid).\n"
)


class ConsoleTap(_TargetTap):
    """A Python REPL bound to the workspace target through a read-only session."""

    def __init__(self, worker: gw.Worker) -> None:
        super().__init__(worker, {CONSOLE: _BANNER, CONSOLE_BUSY: False, CONSOLE_CMD: self})
        self._interpreter = code.InteractiveInterpreter({})
        self._run_lock = threading.Lock()

    def _retarget(self) -> None:
        self._next_gen()
        target = self.target()
        note = f"# target: {target.title}\n" if target else "# no database selected\n"
        self.put({CONSOLE: self.value(CONSOLE) + note})

    def submit(self, source: str) -> None:
        source = source.rstrip()
        if not source:
            return
        self.put({CONSOLE: self.value(CONSOLE) + f">>> {source}\n", CONSOLE_BUSY: True})
        self._worker.call(self._execute, source)

    def clear(self) -> None:
        self.put({CONSOLE: _BANNER})

    def _namespace(self) -> dict[str, Any]:
        from gyldan_core import PropertyType, PropertyValue
        from gyldan_core.query import Condition, Test

        target = self.target()
        names: dict[str, Any] = self._interpreter.locals
        names.update(target=target, graph=graph, Condition=Condition, Test=Test, V=PropertyValue, T=PropertyType)
        names.pop("handle", None)
        if target is not None:
            handle = self._worker.reader(target)
            names["handle"] = handle
            names["view"] = lambda: handle.snapshot(committed=True)
            names["get"] = lambda uuid: handle.record(uuid)
            names["rows"] = lambda concept: [
                {"id": uuid, **{k: v.value for k, v in record.values.items()}}
                for uuid, record in graph.evaluate(handle.snapshot(committed=True), scan_all(concept)).records.items()
            ]
        return names

    def _execute(self, source: str) -> None:
        output = io.StringIO()
        with self._run_lock:
            try:
                self._namespace()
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
        if text and not text.endswith("\n"):
            text += "\n"
        self.put({CONSOLE: (self.value(CONSOLE) + text)[-60000:], CONSOLE_BUSY: False})
