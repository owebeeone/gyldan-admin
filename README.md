# gyldan-admin

Gyldan Workbench: a local administration and diagnostic tool for Gyldan
databases. This is the read-only desktop prototype from the Workbench design
(`dev-docs/GYLDAN_WORKBENCH_DESIGN.md` in `gyldan-wz`), built with PyRolyze on
Qt 6 and GRIP taps that run Gyldan live queries.

![Workbench](docs/workbench-dark.png)

## Run it

Use Python 3.14. The original desktop can be installed from PyPI dependencies.

```sh
uv venv --python 3.14 .venv
uv pip install --python .venv -e .
.venv/Scripts/gyldan-admin-sample sample-data             # create a small library catalog
.venv/Scripts/gyldan-admin sample-data                    # open the Workbench on it
.venv/Scripts/gyldan-admin-sample sample-data --simulate  # in another terminal: keep committing
```

From Git Bash in MinTTY, launch through `winpty` so Ctrl+C reaches Workbench
and closes it cleanly.

```bash
winpty ./.venv/Scripts/gyldan-admin.exe ./sample-data
```

With the simulator running, open **Loan → Watch** in the Catalog panel and the
table follows each commit. Double-click a row or a reference to inspect it at
the version the table showed.

`gyldan-admin` keeps its layout in `~/.gyldan-admin/desktop.json`. Use
`--state FILE` for another file or `--no-state` for none. On ReFS the sample is
created with best-effort directory durability and says so.

Tests: `uv pip install --python .venv pytest` then `.venv/Scripts/python -m pytest tests`.

## Compare with Gryth

In Handles, Map shows parents above children, Force lets connected nodes settle
around one another, and Tree provides keyboard-accessible buttons. All three
select the same database handle. Scroll over the graph to zoom and press Home
to fit. The active handle details include every parent and full-ID copy actions.
Settings opens in the right-hand column, alongside Inspector. Console opens
beneath the centre pane. Empty detail and console panes collapse automatically.
Gyldan Dark is the default for new sessions.

The original `gyldan-admin` and the separate `gyldan-admin-gryth` command
accept the same positional catalog directory. Use the folder containing the
journals. The selected catalog opens at startup. A lone database is selected
automatically. With several databases, choose one in **Catalog**.

Install the optional desktop with `python -m pip install "gyldan-admin[gryth]==0.1.0rc1"` on Python 3.14. To run tests from a checkout, use a separate environment.
The distribution is `pyrolyze-gryth[qt6]`. It provides the `gryth` and
`gryth_pyrolyze` imports. No example plugins or demo launcher are needed.
The extra requires `pyrolyze-gryth` 0.1.4, which provides the reactive navigation and status outlets.

```sh
uv venv --python 3.14 scratch/host-venv
uv pip install --python scratch/host-venv -e ".[gryth]" pytest
scratch/host-venv/Scripts/gyldan-admin-gryth sample-data
scratch/host-venv/Scripts/python -m pytest tests
```

Run the original command from the first environment in a separate terminal.
Both desktops browse with read-only sessions. Deleting a handle opens a
writable session for that one operation. The Python console runs trusted local
code with the user's normal Python privileges.

The **Gyldan Gryth** window starts with Welcome and Catalog. Choose **Watch** next to a
concept to open Instances. Use the sidebar for Query, Handles, Inspector,
Console and Settings. **Float** opens a separate window. Drag its **Drag to dock** handle
onto a pane and release when the drop marker appears. **Dock** also returns
the active floating tab. The bottom strip shows the current target, schema health, counts and
versions. Hover over the target for the catalog path.

Gryth saves its window size, layout, theme, catalog, database, handle, query drafts and
inspector references in `~/.gyldan-admin/gryth.json`. A positional path
overrides the saved catalog. Use `--no-state` for an in-memory session or
`--state FILE` for a separate layout. Give each desktop its own file. The
original desktop continues to use `desktop.json`. Fixed Core views, running
subscriptions and console text stay in memory. Restored objects open on a
fresh committed view.

## What it does

| Tool | Area | What it shows |
| --- | --- | --- |
| Catalog | explorer | Catalog directory, databases with discovery problems, and the concepts and property definitions of the selected handle, watched live. |
| Handles | explorer | Shows parent and child links. Select a handle to see its committed version and use it across tools. Choose **Refresh handles** in the tree to pick up structural changes. **Delete handle…** permanently deletes the selected child after a confirmation. It needs a GyldanDB with handle deletion, and is disabled while the handle has children. |
| Instances | stage | Every instance of a concept as a live query. Rows update in place by UUID; the header shows the committed version of the applied rows. |
| Query | stage | A concept, a typed filter and an optional reference step compiled to a Core `Selection`. A filter clause can test a property reached through single references, such as `copy.book.title = Dune`. **Run once** evaluates on one fixed view; **Watch** subscribes. |
| Inspector | detail | One object with typed values and navigable references, including references in keyed entries. **Keep** opens followed objects in a separate tab in the same pane. Object links use the pinned version. A typed handle link switches the workspace to that handle after checking that it exists in the current database. |
| Console | pulse | A Python REPL with a read-only handle on the target. |

Drag a tab within its bar to reorder it, or pull it off the bar and drop it on
another area to move it there. Empty areas appear as drop zones during the
drag. The layout is saved with the tab's new area.

The sample has three child handles: a branch with its own commit, a handle
under that branch, and an overlay. `gyldan-admin-sample DIR --handles` adds
them to a sample created before they existed.

Data is read-only. Deleting a handle is the only change the tool makes. The transaction editor (Preview, Commit, Rollback)
is the design's second prototype and is not built.

## Architecture

Both desktops use the same toolkit-independent GRIP graph in `graph.py`,
the same data services and the same panel inputs in `view_contract.py`.
The data modules import neither Qt nor PyRolyze. Query and inspection taps
report changes through injected callbacks.

`gryth_main.py` starts the Qt event loop. `gryth_desktop.py` registers the
Gyldan plugin and Gryth Settings on a Gryth Desktop. It supplies navigation,
tool roles, validated links, tab reuse and the catalog fields in the Gryth
snapshot. Gryth owns the Magic Tabs layout, tab contexts, tap cleanup and floating
window headers. Each Gyldan panel renders only its contents. Gryth saves
and restores the main window size when a state file is enabled. Inspections
capture `seed.ui_guard` at request time so worker results are delivered on
the UI thread only to a still-live binding on the same route.
Gyldan sessions remain read-only independently of local appearance and
layout edits. The debug menu and remote image hosts are disabled.

Panels, tables and detached views subscribe to Gryth’s `APPEARANCE` grip.
The Qt adapter uses the shared palette and `tab_colors()` for interaction
states. Gryth currently has no semantic error, warning or success colors.
Status labels keep the text and symbols for those distinctions. The original
desktop uses its own dark and light style sheets.

`qt6/gryth.py` supplies Qt panels, the folder picker, UI dispatch and the
native status bar. An AppKit port would supply its own views and native
adapter and launch its own event loop. Only Qt 6 is currently implemented.

### Original desktop

```
gyldan_admin/
  runtime.py      Qt dispatch and the UI context for the shared graph
  qt6/            shared PyRolyze panels and native Qt helpers
  plugin_api.py   ToolDef, AdminPlugin, the plugin registry grip, shell intent grips
  shell/          the window manager: areas, tabs, per-tab contexts, the desktop document, themes
  chrome.py       header, tool rail, status strip, welcome page (composition-level surfaces)
  data/           the only code that talks to Gyldan: Gyldan calls, display model, grips, taps, sample
  widgets/        the native results table and the shared results panel
  plugins/        catalog, handles, query, instances, inspector, console
  main.py         composition root
```

- **A plugin is one grip in a registry map.** Its module calls `add_entry` with
  an `AdminPlugin` of `ToolDef`s. The shell never imports a plugin: the rail,
  docking and tab titles come from that data. `plugins/__init__.py` is the
  explicit list of what ships.
- **A tab is a context.** Opening a tool creates a grip context for the tab and
  registers the taps from `ToolDef.tab_taps` on it. The context lives as long
  as the tab record. Closing the tab unregisters the taps, which stops their
  watches and drops their sessions and fixed views.
- **Plugins talk through grips only.** Shell intents (`DESKTOP_OPEN_TOOL`,
  `DESKTOP_SET_TAB_PARAMS`, …) and data commands (`ROWS_CMD`, `INSPECTION_CMD`,
  …) are function or handle values published as grips. Tool views resolve
  grips and never import a tap.
- **The desktop document is the only persisted state.** It holds serializable
  references: tabs with their params, area sizes, theme, and the catalog and
  target. Taps, contexts and widgets are rebuilt from it. A tab whose plugin is
  missing restores as a placeholder.
- **Data comes through GRIP's async taps.** They run on GRIP's engine loop, an
  asyncio loop on GRIP's own thread, so tap coroutines publish off the Qt
  thread and the change reaches the views through the flush poster of each
  PyRolyze root. Blocking Gyldan calls go through `asyncio.to_thread`.
  - `AsyncStreamMultiTap` streams updates for `RowsTap` and
    `SchemaTap`. Each is an async generator of values keyed by
    a request key. `RowsTap` awaits `graph.watch_selection` with its own
    read-only session and change handle, applies each delta to its rows by
    UUID, and yields an immutable `RowSet`. A delta whose base is not the
    applied version starts again from a fresh snapshot. A new key (another
    target, a new run) or the last consumer leaving cancels the stream, which
    closes its session.
  - `AsyncTap` carries one answer per request for `CatalogListTap` (the
    inventory), `HandlesTap` (the hierarchy) and `InspectionTap` (an object
    through one fixed view). A result
    overtaken by a newer request is dropped.
  - Small state taps hold what the operator chose (the target, a query draft,
    the console transcript) and carry the command objects that views call.
    Stop, resume, follow and back are method calls on those, which bump the
    request key of the async tap behind them.
- **Rendering.** Each tool view is its own PyRolyze root mounted in a native
  tab widget. Large tables are one native item model on a declared
  `CQTableView`, not rows of widgets.

### Adding an original desktop plugin

```python
# gyldan_admin/plugins/mytool/__init__.py
MYTOOL_PLUGIN = define_grip("MyTool.Plugin", value_type=object)
add_entry(MYTOOL_PLUGIN, AdminPlugin(name="My tool", tools={
    "mytool": ToolDef(
        label="My tool", glyph="✦", role="stage", view=mytool_view,      # @pyrolyze component(env)
        tab_taps=lambda tab_id, params, transient: [MyTap(...)],         # per-tab state
    ),
}))
```

Then import it in `gyldan_admin/plugins/__init__.py`.

## Original desktop implementation notes

The original desktop used `pyrolyze 0.1.0`, `pyrolyze-qt6 0.1.1`,
`grip-pyrolyze 0.1.0rc3` and `grip-core-py 0.1.0rc2`. The standalone
Workbench has since been tested with `pyrolyze 0.1.3`, `pyrolyze-qt6 0.1.2`,
`grip-pyrolyze 0.1.1` and `grip-core-py 0.1.0`.

- The frame is native Qt and each pane is a separate PyRolyze root. Splitters
  and tab widgets take declared children, but the shell moves tabs
  natively by drag, and a declared tab order replaces a native move at the
  next update. `CQTabBar` declares `tabMoved` but `CQTabWidget` does
  not reach its tab bar's, pulling a tab off the bar needs drag events, and a
  splitter's sizes reset when a declared child is added.
- Enter, **Run**, the input line's `text` and the transcript in the console
  are declared. pyrolyze-qt6 skips writing a USER property the widget
  already holds, so typing keeps the cursor and undo history.
- Tools have no native hook. What has no declarative form is wired from the
  declared widget's `on_mount` and released in its `on_unmount`; the row
  double-click is a declared `on_doubleClicked`. The native pieces left:
  - the console's Up/Down history, an event filter on the input line, until
    PyRolyze declares key events (events plan slice 6);
  - following the console output, which scrolls the text edit's own scroll
    bar a turn after each `setPlainText`; no planned slice covers it;
  - the rows table's item model, fed by `UiCtx.watch` on `ROWS` and
    `DESKTOP_THEME`, and its header settings, which live on header objects
    the view owns; the item model is native by design and no planned slice
    covers the header settings;
  - the shell frame: tab reordering, dragging a tab to another area and
    splitter sizes (see above), where dragging waits on slice 6.
- Components read grips through `runtime.UiCtx`. A change delivered off the
  Qt thread reaches PyRolyze directly, and PyRolyze posts it through the
  root's flush poster. `UiCtx.watch`, for native code outside any root,
  posts each change to the Qt thread itself.
- An async tap does nothing until its grip has a consumer, so the workspace
  keeps one on the catalog inventory.
- Per-child stretch passed through `mount(Qt.mounts.widget(stretch=N))` was
  dropped at `pyrolyze-qt6 0.1.0rc1` and has not been re-tested. Views use the shared size policies in `widgets/fmt.py` instead.
- `use_grip` needs an explicit context, and components are imported by
  absolute path.

## Dependencies on Gyldan

The Handles view uses `database.handle_relationships()`, and deleting a child
handle uses the handle deletion API. The pinned `gyldan==0.1.0rc1` provides
both.

Admin reads the hierarchy when opening a database in Handles or refreshing
the catalog or tree. Selecting a handle follows its ownership path with
`child_by_id()`. Only the active handle shows its version, supplied by the
schema stream. Child tables still poll the selected handle for changes.

## Explore an ontology

Open a database in Catalog and choose **Ontology** beneath the active handle.
Expanding a concept in Catalog first starts the diagram there. Search by concept
or property name. Select a concept to see one hop of incoming references on
the left and outgoing references on the right. Use **Top down** for tiers or
**Float** for a spring layout. Each reference field has its own node.
A question mark marks an optional property. Scroll over the graph to zoom,
drag a node to move it, or press Home with the graph focused to fit.

Click a neighbour or a reference in the list to follow it. **Back** returns
to the previous concept. **Watch** opens the selected concept's live table.
The diagram follows Admin's existing schema subscription and includes built-in
concepts. It describes declared reference targets, even when no records exist.
It cannot infer relationships encoded in text or display application code
that was never stored in Gyldan.

Catalog and Ontology share the selected concept. Selecting a neighbour reveals
its fields in Catalog. Select a Catalog concept to refocus the diagram.
Visible nodes show a count from a read-only committed scan. Amber with an
ellipsis means pending, dark with zero means empty, green means populated,
and an exclamation mark indicates a failed count. Counts are shared between
repeated nodes and cached for the current handle version while the tool is open.

In the Gryth desktop, drag a tab into a pane's body and release over **Left**
or **Right** to split it. Dropping on the tab strip joins tabs. The original
Workbench desktop has fixed docking areas.

Double-click any graph box to watch that concept. With Ontology visible, Watch
opens a table in the pane immediately to its right. Gryth splits the ontology
pane if necessary. Additional tables share the right pane and revisiting a
concept reuses its table. The original desktop uses its fixed detail area.
