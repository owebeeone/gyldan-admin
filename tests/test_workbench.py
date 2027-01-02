"""End-to-end checks of the desktop against a real Shared catalog.

One desktop is built for the module: the grip runtime and its asyncio loop are
process-wide, as they are in the application.
"""

import json
import sys
import time

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QPushButton, QTableView

import gyldan_admin  # noqa: F401 - installs the compiler import hook
from gyldan_admin.data import sample


def pump(app, condition, timeout=15.0, message="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if condition():
            return
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {message}")


@pytest.fixture(scope="module")
def bench(tmp_path_factory):
    app = QApplication.instance() or QApplication(sys.argv[:1])
    root = tmp_path_factory.mktemp("bench")
    catalog = root / "catalog"
    sample.create_sample(catalog)
    from gyldan_admin import main, runtime as rt
    from gyldan_admin.data.grips import SCHEMA

    state = root / "desktop.json"
    desktop = main.build(state, str(catalog))
    desktop.show()
    pump(app, lambda: rt.ui_ctx().get(SCHEMA).state == "live", message="live schema")
    yield app, desktop, catalog, state
    desktop.close()
    rt.shutdown()


def type_line(app, field, text):
    """Edit a line as typing does: the edit re-renders before the next key arrives."""
    field.setText(text)
    app.processEvents()


def settle(app, turns=10):
    """Let posted re-renders run."""
    for _ in range(turns):
        app.processEvents()
        time.sleep(0.01)


def tabs(desktop, tool_id):
    return [tab for tab in desktop._tabs.values() if tab.record.tool_id == tool_id]


def rows_of(tab):
    from gyldan_admin.data.grips import ROWS
    from gyldan_admin.runtime import UiCtx

    return UiCtx(tab.context).get(ROWS)


def commit(catalog, change):
    import gyldan_shared as shared

    info = shared.Catalog(catalog).databases()[0]
    session = shared.Catalog(catalog).open(database_id=info.database_id)
    try:
        handle = session.get_handle("main")
        with handle.transaction():
            change(handle)
    finally:
        session.close()


def test_schema_lists_the_sample_concepts(bench):
    from gyldan_admin import runtime as rt
    from gyldan_admin.data.grips import SCHEMA, TARGET

    schema = rt.ui_ctx().get(SCHEMA)
    assert {"Book", "Borrower", "Copy", "Loan"} <= {concept.name for concept in schema.concepts}
    loan = schema.concept("Loan")
    assert loan.prop("borrower").target == "Borrower" and loan.prop("status").required
    assert schema.concept("Borrower").prop("contacts").shape == "map"
    assert rt.ui_ctx().get(TARGET).name == "library"


def test_instances_follow_external_commits_and_stop(bench):
    from gyldan_core import PropertyType as T
    from gyldan_core import PropertyValue as V

    from gyldan_admin.plugin_api import ToolLink

    app, desktop, catalog, _state = bench
    desktop.open_tool(ToolLink("instances", {"concept": "Loan"}))
    desktop.open_tool(ToolLink("instances", {"concept": "Loan"}))
    (tab,) = tabs(desktop, "instances")  # an equal link reuses the tab
    pump(app, lambda: rows_of(tab).state == "live", message="live loans")
    first = rows_of(tab)
    assert len(first.rows) == 7 and first.last_change.startswith("snapshot")
    assert any(row.cells["borrower"].kind == "empty-ref" for row in first.rows)
    assert any("returned_day" not in row.cells for row in first.rows)  # absent: no value stored
    target = next(row for row in first.rows if row.cells["status"].text == "open")
    assert target.cells["borrower"].kind == "ref" and " " in target.cells["borrower"].text  # shown by label

    commit(catalog, lambda handle: handle.get_instance(target.uuid).set_property("status", V("returned", T.STRING)))
    pump(app, lambda: rows_of(tab).deltas > first.deltas, message="the update delta")
    updated = rows_of(tab)
    assert updated.version != first.version and updated.touched == {target.uuid}
    assert next(row for row in updated.rows if row.uuid == target.uuid).cells["status"].text == "returned"
    model = tab.widget.findChild(QTableView, "rows-table").model()
    assert model.rowCount() == 7

    tab.taps[0].stop()
    pump(app, lambda: rows_of(tab).state == "stopped", message="stopped")
    commit(catalog, lambda handle: handle.get_instance(target.uuid).set_property("status", V("open", T.STRING)))
    time.sleep(1.0)
    app.processEvents()
    assert rows_of(tab).version == updated.version  # late frames from a retired subscription are dropped
    tab.taps[0].resume()
    pump(app, lambda: rows_of(tab).state == "live" and rows_of(tab).version != updated.version, message="resume")


def test_inspector_stays_pinned_and_follows_references(bench):
    from gyldan_core import PropertyType as T
    from gyldan_core import PropertyValue as V

    from gyldan_admin.data.grips import INSPECTION
    from gyldan_admin.plugin_api import ToolLink
    from gyldan_admin.runtime import UiCtx

    app, desktop, catalog, _state = bench
    (table_tab,) = tabs(desktop, "instances")
    shown = rows_of(table_tab)
    row = next(item for item in shown.rows if item.cells["borrower"].kind == "ref")
    desktop.open_tool(ToolLink("inspector", {"uuid": row.uuid}, {"version": shown.raw_version}))
    (tab,) = tabs(desktop, "inspector")
    inspection = lambda: UiCtx(tab.context).get(INSPECTION)  # noqa: E731
    pump(app, lambda: inspection().state == "ready", message="inspection")
    pinned = inspection()
    assert pinned.concept == "Loan" and pinned.version == shown.version
    before = next(field for field in pinned.fields if field.name == "status").cell.text

    commit(catalog, lambda handle: handle.get_instance(row.uuid).set_property("status", V("lost", T.STRING)))
    pump(app, lambda: rows_of(table_tab).version != shown.version, message="table advance")
    borrower = next(field for field in inspection().fields if field.name == "borrower")
    tab.taps[0].follow(borrower.cell.ref)
    pump(app, lambda: inspection().concept == "Borrower", message="reference hop")
    hop = inspection()
    assert hop.version == pinned.version and hop.trail == ((row.uuid, pinned.label),)
    contacts = next(field for field in hop.fields if field.name == "contacts")
    assert contacts.keyed and {entry.key for entry in contacts.entries} == {"email", "phone"}
    tab.taps[0].back()
    pump(app, lambda: inspection().uuid == row.uuid, message="back")
    assert next(field for field in inspection().fields if field.name == "status").cell.text == before

    tab.taps[0].latest()
    pump(app, lambda: inspection().state == "ready" and inspection().version != pinned.version, message="latest")
    assert next(field for field in inspection().fields if field.name == "status").cell.text == "lost"

    # A kept inspection is evidence: the next object opens beside it.
    desktop.set_tab_params(tab.record.id, {"keep": True})
    desktop.open_tool(ToolLink("inspector", {"uuid": borrower.cell.ref}))
    assert len(tabs(desktop, "inspector")) == 2


def test_inspector_follows_a_folder_entry_at_the_same_version_and_respects_keep(bench):
    from uuid import uuid4

    import gyldan_shared as shared

    from gyldan_admin import runtime as rt
    from gyldan_admin.data.grips import CATALOG_CMD, HANDLE_LINK_ERROR, INSPECTION, SCHEMA, TARGET
    from gyldan_admin.plugin_api import ToolLink
    from gyldan_admin.runtime import UiCtx

    app, desktop, catalog, _state = bench
    folder = bucket = ""
    missing_handle = str(uuid4())
    with shared.Catalog(catalog).open(name="library", read_only=True) as database:
        root = database.get_handle()
        root_id = root.get_id()
        handle_id = next(handle.get_id() for handle in root.iterator() if root_id in handle.get_parent_ids())

    def add_folder(handle):
        nonlocal folder, bucket
        handle.install_folders()
        handle.define_concept("Bucket", {"handle_id": "handle", "missing_handle": "handle"},
                              extends=("FolderEntry",))
        folder = handle.create_record("Folder", {"name": "Local"})
        bucket = handle.create_record("Bucket", {"name": "Local sample", "handle_id": handle_id,
                                                 "missing_handle": missing_handle})
        handle.add_to_folder(folder, bucket)

    commit(catalog, add_folder)
    desktop.open_tool(ToolLink("inspector", {"uuid": folder}))
    tab = next(tab for tab in tabs(desktop, "inspector") if tab.record.params["uuid"] == folder)
    ctx = UiCtx(tab.context)
    pump(app, lambda: ctx.get(INSPECTION).state == "ready", message="folder inspection")
    version = ctx.get(INSPECTION).version
    link = "→ Bucket · Local sample"
    pump(app, lambda: any(button.text() == link for button in tab.widget.findChildren(QPushButton)),
         message="folder entry link")
    next(button for button in tab.widget.findChildren(QPushButton) if button.text() == link).click()
    pump(app, lambda: ctx.get(INSPECTION).uuid == bucket and ctx.get(INSPECTION).state == "ready",
         message="bucket inspection")
    assert ctx.get(INSPECTION).version == version
    back = next(button for button in tab.widget.findChildren(QPushButton) if button.text() == "◂ Back")
    pump(app, back.isEnabled, message="Back enabled")
    back.click()
    pump(app, lambda: ctx.get(INSPECTION).uuid == folder and ctx.get(INSPECTION).state == "ready",
         message="back to folder")
    assert ctx.get(INSPECTION).version == version

    next(button for button in tab.widget.findChildren(QPushButton) if button.text() == "Keep").click()
    pump(app, lambda: tab.record.params.get("keep"), message="folder kept")
    desktop.move_tab(tab.record.id, "stage")
    commit(catalog, lambda handle: handle.set(bucket, "name", "New sample name"))
    existing = {inspector.record.id for inspector in tabs(desktop, "inspector")}
    entry = next(button for button in tab.widget.findChildren(QPushButton) if button.text() == link)
    entry.click()
    pump(app, lambda: any(inspector.record.id not in existing for inspector in tabs(desktop, "inspector")),
         message="separate Inspector for Bucket")
    child = next(inspector for inspector in tabs(desktop, "inspector") if inspector.record.id not in existing)
    child_ctx = UiCtx(child.context)
    pump(app, lambda: child_ctx.get(INSPECTION).state == "ready", message="Bucket preview ready")
    inspected = child_ctx.get(INSPECTION)
    assert (inspected.uuid, inspected.version, inspected.label) == (bucket, version, "Local sample")
    assert ctx.get(INSPECTION).uuid == folder and ctx.get(INSPECTION).version == version
    assert child.record.area == tab.record.area == "stage"
    catalog_ctx = rt.ui_ctx()

    def handle_button(identity):
        return next((button for button in child.widget.findChildren(QPushButton)
                     if button.accessibleName() == f"Use handle {identity}"), None)

    pump(app, lambda: handle_button(missing_handle) is not None, message="handle links rendered")
    handle_button(missing_handle).click()
    pump(app, lambda: catalog_ctx.get(HANDLE_LINK_ERROR)[0] == child.record.id, message="missing handle reported")
    assert catalog_ctx.get(TARGET).handle == "main"
    try:
        handle_button(handle_id).click()
        pump(app, lambda: catalog_ctx.get(SCHEMA).handle_id == handle_id, message="linked handle selected")
    finally:
        catalog_ctx.get(CATALOG_CMD).select_handle("main")
    pump(app, lambda: catalog_ctx.get(SCHEMA).handle_id == root_id, message="schema back on main")
    desktop.close_tab(child.record.id)
    desktop.move_tab(tab.record.id, "detail")
    desktop.set_tab_params(tab.record.id, {"keep": False})


def test_query_reports_errors_then_runs_once_and_live(bench):
    from gyldan_admin.data.grips import QUERY_ERROR
    from gyldan_admin.plugin_api import ToolLink
    from gyldan_admin.runtime import UiCtx

    app, desktop, _catalog, _state = bench
    desktop.open_tool(ToolLink("query", {"concept": "Loan", "filter": "colour = red"}))
    tab = tabs(desktop, "query")[-1]
    tap = tab.taps[0]
    app.processEvents()
    tap.run("once")
    assert "no property 'colour'" in UiCtx(tab.context).get(QUERY_ERROR)
    field = next(item for item in tab.widget.findChildren(QLineEdit) if item.text() == "colour = red")
    field.setText("due_day >= 0")  # typing reaches the tap through on_textChanged
    assert desktop._tabs[tab.record.id].record.params["filter"] == "due_day >= 0"
    tap.set_follow("copy")
    tap.run("once")
    pump(app, lambda: rows_of(tab).state == "once", message="run once")
    once = rows_of(tab)
    assert {row.concept for row in once.rows} == {"Loan", "Copy"}
    next(button for button in tab.widget.findChildren(QPushButton) if button.text() == "Watch").click()
    pump(app, lambda: rows_of(tab).state == "live", message="watch")
    assert len(rows_of(tab).rows) == len(once.rows)


def test_query_path_filter_follows_the_referenced_record(bench):
    from gyldan_core import PropertyType as T
    from gyldan_core import PropertyValue as V

    from gyldan_admin.plugin_api import ToolLink

    app, desktop, catalog, _state = bench
    desktop.open_tool(ToolLink("query", {"concept": "Loan", "filter": "copy.book.title = Dune"}))
    tab = tabs(desktop, "query")[-1]
    try:
        tab.taps[0].run("watch")
        pump(app, lambda: rows_of(tab).state == "live", message="live path query")
        first = rows_of(tab)
        assert first.rows and {row.concept for row in first.rows} == {"Loan"}

        def rename(title, to):
            def change(handle):
                book = handle.get_concept("Book").get_instance_id()
                for record in handle.instances_of(book):
                    if record.get_property_or("title").value == title:
                        record.set_property("title", V(to, T.STRING))
            commit(catalog, change)

        rename("Dune", "Dune Messiah")  # the path's last record changes: the loans leave
        pump(app, lambda: rows_of(tab).deltas > first.deltas and not rows_of(tab).rows, message="loans leave")
        rename("Dune Messiah", "Dune")
        pump(app, lambda: len(rows_of(tab).rows) == len(first.rows), message="loans return")
    finally:
        desktop.close_tab(tab.record.id)


def test_query_filter_takes_typed_keys(bench):
    """Each keystroke re-renders the query bar; the declared filter must keep the typed text."""
    from PySide6.QtTest import QTest

    from gyldan_admin.data.grips import QUERY
    from gyldan_admin.plugin_api import ToolLink
    from gyldan_admin.runtime import UiCtx

    app, desktop, _catalog, _state = bench
    desktop.open_tool(ToolLink("query", {"concept": "Loan", "filter": "", "follow": "borrower"}))
    tab = tabs(desktop, "query")[-1]
    field = tab.widget.findChild(QLineEdit, "mono")
    try:
        for key in "status":
            QTest.keyClick(field, key)
            settle(app)
        assert field.text() == "status"
        assert UiCtx(tab.context).get(QUERY).filter == "status"
    finally:
        desktop.close_tab(tab.record.id)


def test_catalog_directory_takes_typed_keys(bench):
    """Each keystroke re-renders the catalog view; the declared path must keep the typed text."""
    from PySide6.QtTest import QTest

    app, desktop, _catalog, _state = bench
    (tab,) = tabs(desktop, "catalog")
    field = next(item for item in tab.widget.findChildren(QLineEdit) if item.placeholderText() == "Catalog directory")
    original = field.text()
    field.setCursorPosition(len(original))
    try:
        for key in "xyz":
            QTest.keyClick(field, key)
            settle(app)
        assert field.text() == original + "xyz"
    finally:
        for _ in "xyz":
            QTest.keyClick(field, Qt.Key.Key_Backspace)
            settle(app)


def test_console_evaluates_against_the_target(bench):
    from gyldan_admin.data.grips import CONSOLE
    from gyldan_admin.plugin_api import ToolLink
    from gyldan_admin.runtime import UiCtx

    app, desktop, _catalog, _state = bench
    desktop.open_tool(ToolLink("console"))
    (tab,) = tabs(desktop, "console")
    field = tab.widget.findChild(QLineEdit, "console-input")
    type_line(app, field, "len(rows('Borrower'))")
    field.returnPressed.emit()
    pump(app, lambda: UiCtx(tab.context).get(CONSOLE).rstrip().endswith("\n8"), message="console result")


def test_console_view_works_with_no_native_hook(bench):
    """Mounted as a plain root: Enter and Run submit and clear the line, Up
    recalls history, and the output shows the transcript and follows its end."""
    from gyldan_admin import runtime as rt
    from gyldan_admin.data.grips import CONSOLE
    from gyldan_admin.plugin_api import TabEnv, ToolLink
    from gyldan_admin.runtime import UiCtx

    app, desktop, _catalog, _state = bench
    desktop.open_tool(ToolLink("console"))
    (tab,) = tabs(desktop, "console")
    ctx = UiCtx(tab.context)
    root = rt.mount_root(tab.tool.view, TabEnv(tab.record.id, tab.record.tool_id, ctx))
    try:
        root.widget.resize(480, 240)
        root.widget.show()
        field = root.widget.findChild(QLineEdit, "console-input")
        output = root.widget.findChild(QPlainTextEdit, "console-output")
        run = root.widget.findChild(QPushButton, "console-run")
        type_line(app, field, "40 + 2")
        field.returnPressed.emit()
        pump(app, lambda: ctx.get(CONSOLE).rstrip().endswith("\n42"), message="Enter result")
        pump(app, lambda: field.text() == "", timeout=2.0, message="input cleared after Enter")
        QApplication.sendEvent(field, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.NoModifier))
        pump(app, lambda: field.text() == "40 + 2", timeout=2.0, message="Up recalls the last line")
        type_line(app, field, "print('line\\n' * 60)")
        run.click()
        pump(app, lambda: ctx.get(CONSOLE).count("line\n") >= 60, message="Run result")
        pump(app, lambda: field.text() == "", timeout=2.0, message="input cleared after Run")
        pump(app, lambda: output.toPlainText() == ctx.get(CONSOLE), message="transcript shown")
        bar = output.verticalScrollBar()
        pump(app, lambda: bar.maximum() > 0 and bar.value() == bar.maximum(), timeout=2.0,
             message="output follows its end")
    finally:
        root.close()


def test_console_input_keeps_the_cursor_and_undo_while_typing(bench):
    """Typing re-renders the view, which must not rewrite the line under the cursor."""
    from PySide6.QtTest import QTest

    from gyldan_admin.plugin_api import ToolLink

    app, desktop, _catalog, _state = bench
    desktop.open_tool(ToolLink("console"))
    (tab,) = tabs(desktop, "console")
    field = tab.widget.findChild(QLineEdit, "console-input")
    try:
        QTest.keyClicks(field, "hello")
        settle(app)
        field.setCursorPosition(2)
        QTest.keyClick(field, "X")
        settle(app)
        assert field.text() == "heXllo"
        assert field.cursorPosition() == 3
        assert field.isUndoAvailable()
    finally:
        field.clear()


def test_console_clears_an_edit_submitted_in_the_same_turn(bench):
    from gyldan_admin.data.grips import CONSOLE
    from gyldan_admin.plugin_api import ToolLink
    from gyldan_admin.runtime import UiCtx

    app, desktop, _catalog, _state = bench
    desktop.open_tool(ToolLink("console"))
    (tab,) = tabs(desktop, "console")
    field = tab.widget.findChild(QLineEdit, "console-input")
    field.setText("3 * 3")
    field.returnPressed.emit()
    try:
        pump(app, lambda: UiCtx(tab.context).get(CONSOLE).rstrip().endswith("\n9"), message="console result")
        pump(app, lambda: field.text() == "", timeout=2.0, message="input cleared")
    finally:
        field.clear()


def test_rows_table_settings_are_declared(bench):
    from PySide6.QtWidgets import QAbstractItemView

    from gyldan_admin import runtime as rt
    from gyldan_admin.widgets.rows_ui import rows_panel

    root = rt.mount_root(rows_panel, rt.ui_ctx(), "declared")
    try:
        view = root.widget.findChild(QTableView, "rows-table")
        assert view.selectionBehavior() == QAbstractItemView.SelectionBehavior.SelectRows
        assert view.selectionMode() == QAbstractItemView.SelectionMode.SingleSelection
        assert view.editTriggers() == QAbstractItemView.EditTrigger.NoEditTriggers
        assert not view.showGrid() and not view.wordWrap()
    finally:
        root.close()


def test_rows_table_wires_its_model_and_double_click_in_the_view(bench):
    """Mounted with no native hook: on_mount attaches the model, a double-click
    opens the inspector through the tab's DESKTOP_OPEN_TOOL, and on_unmount
    releases the watches when the root closes."""
    from grip_core import create_atom_value_tap

    from gyldan_admin import runtime as rt
    from gyldan_admin.data.grips import ROWS
    from gyldan_admin.data.model import Cell, Row, RowSet
    from gyldan_admin.plugin_api import DESKTOP_OPEN_TOOL, ToolLink
    from gyldan_admin.widgets.rows_ui import rows_panel
    from gyldan_admin.widgets.table import RowsModel

    app = bench[0]
    opened: list = []
    rowset = RowSet(state="once", columns=("name", "threads"), raw_version=7,
                    rows=(Row("u-1", "Loan", {"name": Cell("first", "string"), "threads": Cell("123", "number")}),
                          Row("u-2", "Loan", {"name": Cell("second", "string"), "threads": Cell("8", "number")})))
    context = rt.main.get_or_create_child_context("test:rows-panel")
    taps = [create_atom_value_tap(ROWS, initial=rowset), create_atom_value_tap(DESKTOP_OPEN_TOOL, initial=opened.append)]
    for tap in taps:
        context.register_tap(tap)
    ctx = rt.UiCtx(context)
    root = rt.mount_root(rows_panel, ctx, "wired")
    try:
        view = root.widget.findChild(QTableView, "rows-table")
        model = view.model()
        assert isinstance(model, RowsModel)
        pump(app, lambda: model.rowCount() == 2, message="rows in the model")
        root.widget.resize(1200, 400)
        root.widget.show()
        pump(app, lambda: view.columnWidth(2) > 400, message="name absorbs spare width")
        count_width, name_width = view.columnWidth(3), view.columnWidth(2)
        assert view.sizeHintForColumn(3) <= count_width < 180
        root.widget.resize(690, 400)
        pump(app, lambda: view.columnWidth(2) < name_width, message="name shrinks")
        assert view.columnWidth(3) == count_width
        assert view.columnViewportPosition(3) + count_width <= view.viewport().width()
        from PySide6.QtTest import QTest
        from PySide6.QtCore import QPoint

        header = view.horizontalHeader()
        def click(column):
            x = header.sectionViewportPosition(column) + header.sectionSize(column) // 2
            QTest.mouseClick(header.viewport(), Qt.LeftButton, pos=QPoint(x, header.height() // 2))
            app.processEvents()

        assert view.isColumnHidden(1)
        view.setCurrentIndex(model.index(1, 0))
        click(3)
        assert model.row(0).uuid == "u-2"  # 8 precedes 123
        assert view.currentIndex().row() == 0
        click(3)
        assert model.row(0).uuid == "u-1"
        assert view.currentIndex().row() == 1
        view.doubleClicked.emit(model.index(1, 0))
        pump(app, lambda: opened, message="inspector opened")
        assert opened == [ToolLink("inspector", {"uuid": "u-2"}, {"version": 7})]
        mixed = RowSet(state="live", columns=("name", "threads"), raw_version=8, rows=(
            Row("u-1", "Loan", {"name": Cell("Zebra", "ref", ref="a"), "threads": Cell("3", "number", sort=3)}, stamp=1),
            Row("u-2", "Book", {"name": Cell("Apple", "ref", ref="z"), "threads": Cell("9", "number", sort=9)}, stamp=1),
            Row("u-3", "Book", {}),
        ))
        taps[0].set(mixed)
        pump(app, lambda: not view.isColumnHidden(1), message="mixed results show concept")
        assert [model.row(i).uuid for i in range(3)] == ["u-2", "u-1", "u-3"]
        click(0)
        assert model.row(0).uuid == "u-1"
        click(1)
        assert model.row(0).concept == "Book"
        click(2)
        assert model.row(0).uuid == "u-2"
        view.doubleClicked.emit(model.index(0, 2))
        pump(app, lambda: len(opened) == 2, message="sorted reference opened")
        assert opened[-1] == ToolLink("inspector", {"uuid": "z"}, {"version": 8})
        assert ctx.drip(ROWS).has_subscribers()
    finally:
        root.close()
        assert not ctx.drip(ROWS).has_subscribers()
        for tap in taps:
            context.unregister_tap(tap)


def test_closing_tabs_retires_their_watches_and_the_document_restores(bench):
    import asyncio

    from gyldan_admin import runtime as rt

    app, desktop, _catalog, state = bench

    def watches():
        return len(asyncio.all_tasks(rt.grok.get_async_loop()))

    pump(app, lambda: watches() == 3, message="schema, instances and query watches")
    for tab in tabs(desktop, "query") + tabs(desktop, "instances"):
        desktop.close_tab(tab.record.id)
    pump(app, lambda: watches() == 1, message="only the schema watch left")

    desktop._save()
    document = json.loads(state.read_text(encoding="utf-8"))
    assert [item["tool"] for item in document["tabs"]] == ["catalog", "inspector", "inspector", "console"]
    assert document["session"]["gyldan"]["database_id"]
    assert any(item["params"].get("keep") for item in document["tabs"])


def test_a_missing_plugin_leaves_a_placeholder_tab(bench):
    from gyldan_admin.plugin_api import TabRecord

    _app, desktop, _catalog, _state = bench
    tab = desktop._mount(TabRecord("ghost", "retired-tool", "stage", {}), {})
    assert tab.tool is None and "retired-tool" in tab.widget.text()
    desktop.close_tab("ghost")


def test_tabs_move_between_areas(bench):
    from PySide6.QtCore import QMimeData, QPointF, Qt
    from PySide6.QtGui import QDropEvent

    from gyldan_admin.plugin_api import ToolLink
    from gyldan_admin.shell.desktop import TAB_MIME

    app, desktop, _catalog, _state = bench
    desktop.open_tool(ToolLink("console"))
    tab = tabs(desktop, "console")[0]
    context, widget = tab.context, tab.widget
    assert tab.record.area == "pulse"

    desktop.move_tab(tab.record.id, "detail", 0)
    assert tab.record.area == "detail"
    assert desktop._areas["detail"].widget(0) is widget
    assert desktop._areas["pulse"].indexOf(widget) == -1
    assert tab.context is context  # the tab keeps its context and taps
    assert {"tool": "console", "area": "detail"}.items() <= next(
        item for item in desktop.document()["tabs"] if item["id"] == tab.record.id).items()

    # A drop on another area carries the tab id and lands it there.
    data = QMimeData()
    data.setData(TAB_MIME, tab.record.id.encode())
    area = desktop._areas["pulse"]
    drop = QDropEvent(QPointF(20, 60), Qt.DropAction.MoveAction, data, Qt.MouseButton.LeftButton,
                      Qt.KeyboardModifier.NoModifier)
    area.dropEvent(drop)
    assert tab.record.area == "pulse" and area.indexOf(widget) >= 0
    pump(app, lambda: area.isVisible(), message="pulse area shown again")
    desktop.close_tab(tab.record.id)


def test_handles_tool_lists_the_tree_and_a_child_target_follows_commits(bench):
    from types import SimpleNamespace
    from unittest.mock import Mock

    import gyldan_shared as shared

    from gyldan_admin import runtime as rt
    from gyldan_admin.data.grips import CATALOG_CMD, HANDLES, SCHEMA
    from gyldan_admin.data.worker import resolve_handle
    from gyldan_admin.plugin_api import ToolLink
    from gyldan_admin.runtime import UiCtx

    app, desktop, catalog, _state = bench
    desktop.open_tool(ToolLink("handles"))
    tool = tabs(desktop, "handles")[0]
    view = lambda: UiCtx(tool.context).get(HANDLES)  # noqa: E731
    pump(app, lambda: view().state == "live", message="live handles")
    handles = view().handles
    assert [handle.depth for handle in handles] == [0, 1, 2, 1]
    main, branch, nested, _overlay = handles
    assert main.key == "main" and main.children == 2 and not main.parents
    assert branch.parents == (main.id,) and nested.parents == (branch.id,)
    assert branch.path == (branch.id,) and nested.path == (branch.id, nested.id)

    with shared.Catalog(catalog).open(name="library", read_only=True) as database:
        root = Mock(wraps=database.get_handle("main"))
        root.iterator.side_effect = AssertionError("opening a known handle must not enumerate the tree")
        lookup_only = SimpleNamespace(get_handle=lambda _name: root)
        assert resolve_handle(lookup_only, branch.id).get_id() == branch.id
        assert resolve_handle(lookup_only, nested.id, nested.path).get_id() == nested.id
        assert resolve_handle(database, nested.id).get_id() == nested.id  # restored without the route

    cmd = rt.ui_ctx().get(CATALOG_CMD)
    cmd.select_handle(nested.key, nested.path)
    pump(app, lambda: rt.ui_ctx().get(SCHEMA).handle_id == nested.id, message="schema on the nested branch")
    cmd.select_handle(branch.key)
    try:
        pump(app, lambda: rt.ui_ctx().get(SCHEMA).handle_id == branch.id, message="schema on the branch")
        desktop.open_tool(ToolLink("instances", {"concept": "Loan"}))
        table = tabs(desktop, "instances")[-1]
        notes = lambda: {row.cells["note"].text for row in rows_of(table).rows if "note" in row.cells}  # noqa: E731
        pump(app, lambda: rows_of(table).state == "live" and "what-if: waive the fine" in notes(),
             message="branch rows")

        info = shared.Catalog(catalog).databases()[0]
        session = shared.Catalog(catalog).open(database_id=info.database_id)
        try:
            writer = next(item for item in session.get_handle("main").iterator() if item.get_id() == branch.id)
            with writer.transaction():
                for record in writer.instances_of(writer.get_concept("Loan").get_instance_id()):
                    record.set_property("note", sample._string("branch commit"))
        finally:
            session.close()
        pump(app, lambda: notes() == {"branch commit"}, message="polled branch rows")
        pump(app, lambda: rt.ui_ctx().get(SCHEMA).change == 2, message="active branch version")
        assert view().handles is handles  # changing selection and data did not reread the hierarchy
        cmd.refresh()
        pump(app, lambda: view().state == "live" and view().handles is not handles,
             message="explicit handle refresh")
        assert view().handles == handles
        desktop.close_tab(table.record.id)
    finally:
        cmd.select_handle("main")
    pump(app, lambda: rt.ui_ctx().get(SCHEMA).handle_id == main.id, message="schema back on main")
    desktop.close_tab(tool.record.id)


def test_deleting_the_handle_on_screen_returns_every_tool_to_main(bench):
    from PySide6.QtWidgets import QPushButton
    from gyldan_core import HandleEnum
    import gyldan_shared as shared

    from gyldan_admin import runtime as rt
    from gyldan_admin.data.grips import CATALOG_CMD, HANDLE_DELETION, HANDLES, SCHEMA, TARGET
    from gyldan_admin.plugin_api import ToolLink
    from gyldan_admin.runtime import UiCtx

    app, desktop, catalog, _state = bench
    info = shared.Catalog(catalog).databases()[0]
    with shared.Catalog(catalog).open(database_id=info.database_id) as session:
        parent = session.get_handle("main").create_handle(HandleEnum.OVERLAY)
        doomed = parent.create_handle(HandleEnum.OVERLAY).get_id()
        parent = parent.get_id()

    cmd = rt.ui_ctx().get(CATALOG_CMD)
    desktop.open_tool(ToolLink("handles"))
    tool = tabs(desktop, "handles")[0]
    cmd.refresh_handles()
    known = lambda: {handle.id for handle in UiCtx(tool.context).get(HANDLES).handles}  # noqa: E731
    pump(app, lambda: {parent, doomed} <= known(), message="new handles")

    def button(name):
        return next((item for item in app.allWidgets() if isinstance(item, QPushButton)
                     and item.objectName() == name and item.isVisibleTo(item.window())), None)

    def shown(name):
        pump(app, lambda: button(name) is not None, message=name)
        return button(name)

    try:
        assert button("deleteHandle") is None  # main has no delete action
        cmd.select_handle(parent)
        assert not shown("deleteHandle").isEnabled()  # it still has a child
        cmd.delete_handle(parent)  # the session refuses it too
        pump(app, lambda: doomed in rt.ui_ctx().get(HANDLE_DELETION)[1], message="refusal naming the child")
        pump(app, lambda: parent in known(), message="the refused handle is still listed")

        for identity in (doomed, parent):
            path = (parent, doomed) if identity == doomed else (parent,)
            cmd.select_handle(identity, path)
            pump(app, lambda: rt.ui_ctx().get(SCHEMA).handle_id == identity, message="schema on the child")
            pump(app, lambda: button("deleteHandle") is not None and button("deleteHandle").isEnabled(),
                 message="enabled delete action")
            button("deleteHandle").click()
            shown("cancelDelete").click()
            shown("deleteHandle").click()
            assert identity in known()  # asking and cancelling delete nothing
            shown("confirmDelete").click()
            pump(app, lambda: rt.ui_ctx().get(HANDLE_DELETION) == (identity, f"Deleted {identity[:8]}."),
                 message="deletion outcome")
            pump(app, lambda: known() and identity not in known(), message="refreshed handles")
            assert rt.ui_ctx().get(TARGET).handle == "main"
        pump(app, lambda: rt.ui_ctx().get(SCHEMA).state == "live", message="schema back on main")
        compact = {parent.replace("-", ""), doomed.replace("-", "")}
        assert not [path for path in (catalog / ".gyldan").iterdir() if path.suffix != ".lock"
                    and any(name in path.name.replace("-", "") for name in compact)]
    finally:
        cmd.select_handle("main")
        desktop.close_tab(tool.record.id)


def test_a_grip_published_from_worker_threads_renders_on_the_qt_thread(bench):
    import threading

    from grip_core import create_atom_value_tap
    from PySide6.QtWidgets import QLabel

    from gyldan_admin import runtime as rt
    from probe_views import grip_probe

    app = bench[0]
    grip = rt.define_grip("Test.WorkerCounter", 0)
    tap = create_atom_value_tap(grip, initial=0)
    context = rt.main.get_or_create_child_context("test:worker-counter")
    context.register_tap(tap)
    ctx = rt.UiCtx(context)
    notified: set[int] = set()
    stop = ctx.drip(grip).subscribe_priority(lambda _value: notified.add(threading.get_ident()))
    renders: list = []
    root = rt.mount_root(grip_probe, ctx, grip, renders)
    count = 300

    def publish() -> None:
        for value in range(1, count + 1):
            tap.set(value)

    try:
        workers = [threading.Thread(target=publish) for _ in range(3)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        label = root.widget if isinstance(root.widget, QLabel) else root.widget.findChild(QLabel, "probe")
        pump(app, lambda: label.text() == str(count), message="the last published value")
        qt_thread = threading.get_ident()
        assert notified - {qt_thread}  # GRIP did notify from the workers
        assert {thread for thread, _value in renders} == {qt_thread}
    finally:
        stop()
        root.close()
        context.unregister_tap(tap)


def test_shutdown_drops_posts_still_queued(bench, monkeypatch):
    from gyldan_admin import runtime as rt

    app = bench[0]
    ran: list[str] = []
    rt.ui_post(lambda: ran.append("before"))
    settle(app, 3)
    rt.ui_post(lambda: ran.append("after"))
    monkeypatch.setattr(rt, "_delivering", False)  # what shutdown() sets
    settle(app, 3)
    assert ran == ["before"]


def test_ontology(bench):
    from gyldan_admin.plugin_api import ToolLink
    app, desktop, _, _ = bench
    desktop.open_tool(ToolLink("ontology", {"concept": "Loan"}))
    (tab,) = tabs(desktop, "ontology")
    def button(text):
        return next((b for b in tab.widget.findChildren(QPushButton) if b.text() == text), None)

    settle(app)
    from gyldan_admin.data.ontology import COUNTS, SELECTION
    from gyldan_admin.runtime import UiCtx
    from PySide6.QtWidgets import QLabel
    ctx = UiCtx(tab.context)
    catalog = tabs(desktop, "catalog")[0]
    def catalog_button(name):
        return next(b for b in catalog.widget.findChildren(QPushButton)
                    if b.text().startswith(name + "   ·"))
    pump(app, lambda: isinstance(ctx.get(COUNTS)[1].get("Loan"), int), message="loan count")
    assert catalog_button("Loan").isChecked()
    catalog_button("Copy").click()
    pump(app, lambda: ctx.get(SELECTION).name == "Copy")
    settle(app)
    assert button("book ?  →  Book")
    button("Loan  →  copy ?").click()
    pump(app, lambda: catalog_button("Loan").isChecked())
    assert any(w.text() == "Loan properties" for w in catalog.widget.findChildren(QLabel))
    assert button("borrower ?  →  Borrower")
    from pyrolyze_graph.qt6 import Canvas
    scene = tab.widget.findChild(Canvas).scene
    for layout in ("Top down", "Left to right", "Float"):
        button(layout).click()
        settle(app)
        assert scene.orientation == layout
    assert scene.graph.layout == "force"
    button("borrower ?  →  Borrower").click()
    settle(app)
    assert button("Loan  →  borrower ?")
    assert catalog_button("Borrower").isChecked()
    button("‹ Back").click()
    settle(app)
    assert button("borrower ?  →  Borrower")
    button("Watch ▸").click()
    settle(app)
    live = next(t for t in tabs(desktop, "instances") if t.record.params.get("concept") == "Loan")
    pump(app, lambda: rows_of(live).state == "live")
    assert live.record.area == "detail"
    assert tab.widget.isVisible()
    from PySide6.QtTest import QTest
    from PySide6.QtCore import QPoint
    canvas = tab.widget.findChild(Canvas)
    key = next(k for k, name in scene.names.items() if name == "Borrower")
    point = QPoint(*map(round, scene.screen(key)))
    QTest.mouseClick(canvas, Qt.LeftButton, pos=point)
    settle(app)
    assert catalog_button("Borrower").isChecked()
    QTest.mouseDClick(canvas, Qt.LeftButton, pos=point)
    settle(app)
    other = next(t for t in tabs(desktop, "instances") if t.record.params.get("concept") == "Borrower")
    assert other.record.area == live.record.area and tab.widget.isVisible()
    desktop.close_tab(other.record.id)
    desktop.close_tab(live.record.id)
    desktop.close_tab(tab.record.id)
