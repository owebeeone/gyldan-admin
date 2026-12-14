"""Exercise the real Gryth entry point in fresh processes (one GRIP graph per app)."""

import json
import os
import signal
import subprocess
import sys
from importlib.util import find_spec

import pytest


def test_domain_imports_without_a_desktop():
    script = """
import sys
from gyldan_admin.data import service
assert not {"PySide6", "pyrolyze", "grip_pyrolyze", "gryth"} & sys.modules.keys()
service.rt.shutdown()
"""
    subprocess.run([sys.executable, "-c", script], check=True, timeout=10)


@pytest.mark.skipif(find_spec("gryth_pyrolyze") is None, reason="install the gryth extra")
def test_gryth_desktop(tmp_path):
    from gyldan_admin.data.sample import create_sample

    catalog = tmp_path / "sample library"
    create_sample(catalog)
    state = tmp_path / "gryth.json"
    for args in ([str(catalog)], []):
        result = subprocess.run(
            [sys.executable, __file__, "--state", str(state), *args],
            capture_output=True, text=True, timeout=40,
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        )
        assert result.returncode == 128 + signal.SIGINT, result.stderr
        assert "Traceback" not in result.stderr, result.stderr
        data = json.loads(state.read_text(encoding="utf8"))
        assert data["gyldan"]["path"] == str(catalog)
        assert data["gyldan"]["database_id"]
        assert data["window_size"] == [750, 690]
        assert "geometry" not in data
        assert data["appearance"]["theme"] == "nord"
        assert all("version" not in row["params"] for row in data["tabs"])


def run():
    import threading
    import time
    import traceback

    from gryth import ToolLink
    from gryth_pyrolyze.appearance import THEMES
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QTableView, QTabWidget

    from gyldan_admin import gryth_main
    from gyldan_admin.data.grips import (
        CONSOLE, HANDLES, INSPECTION, INSPECTION_CMD, ROWS, ROWS_CMD, SCHEMA, TARGET,
    )

    app = QApplication([])
    build = gryth_main.build
    failure = []

    def wait(check):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            app.processEvents()
            if value := check():
                return value
            time.sleep(0.02)
        raise AssertionError(f"condition timed out at line {check.__code__.co_firstlineno}")

    def check(desk, restoring):
        def tabs(name):
            return [t for t in desk.sessions.values() if t.tool_id == "gyldan." + name and not t.retired]

        def button(text):
            return next((w for w in app.allWidgets() if isinstance(w, QPushButton)
                         and w.isVisible() and w.text() == text), None)

        wait(lambda: desk.read(SCHEMA).state == "live")
        assert desk.read(TARGET).name == "library"
        assert not desk.permissions and not desk.edit("doc", "content")
        assert not desk.navigation.allow_debug
        main = wait(lambda: next((w for w in app.topLevelWidgets()
                                  if w.isVisible() and w.findChild(QTabWidget, "main")), None))
        if restoring:
            wait(lambda: (main.width(), main.height()) == (750, 690))
            assert tabs("inspector")[0].params["keep"]
            assert tabs("query")[0].params["filter"] == "status = lost"
            assert desk.appearance.get().theme == "nord"
            assert tabs("console")[0].read(CONSOLE).find("6 * 7") == -1
            assert not desk.errors
            return

        deliveries = []
        retarget = desk.retarget

        def record(tab_id, changes, **options):
            deliveries.append((tab_id, threading.get_ident()))
            return retarget(tab_id, changes, **options)

        desk.retarget = record
        wait(lambda: next((w for w in app.allWidgets() if isinstance(w, QPushButton)
                           and w.toolTip() == "Open a live table of Loan instances"), None)).click()
        table, = tabs("instances")
        wait(lambda: table.read(ROWS).state == "live")
        assert len(table.read(ROWS).rows) == 7
        desk.open(ToolLink("gyldan.instances", {"concept": "Loan"}))
        assert tabs("instances") == [table]
        view = wait(lambda: next((w for w in app.allWidgets() if isinstance(w, QTableView)
                                  and w.model() and w.model().rowCount() == 7), None))
        row = next(i for i, item in enumerate(table.read(ROWS).rows) if item.cells["borrower"].kind == "ref")
        view.doubleClicked.emit(view.model().index(row, 0))
        inspector, = tabs("inspector")
        wait(lambda: inspector.read(INSPECTION).state == "ready")
        assert inspector.read(INSPECTION).version == table.read(ROWS).version
        wait(lambda: inspector.params.get("label"))
        assert (inspector.id, threading.get_ident()) in deliveries
        pinned = inspector.read(INSPECTION)
        borrower = next(f.cell.ref for f in pinned.fields if f.name == "borrower")
        inspector.read(INSPECTION_CMD).follow(borrower)
        wait(lambda: inspector.params["uuid"] == borrower)
        inspector.read(INSPECTION_CMD).back()
        wait(lambda: inspector.params["uuid"] == pinned.uuid)
        wait(lambda: button("Keep")).click()
        wait(lambda: inspector.params.get("keep"))
        view.doubleClicked.emit(view.model().index((row + 1) % 7, 0))
        assert len(tabs("inspector")) == 2
        desk.close(table.id)
        wait(lambda: table.released)
        wait(lambda: button("Query")).click()
        query, = tabs("query")
        query.read(ROWS_CMD).set_concept("Loan")
        query.read(ROWS_CMD).set_filter("status = lost")
        query.read(ROWS_CMD).run("once")
        wait(lambda: query.read(ROWS).state == "once")
        desk.open(ToolLink("gyldan.query"))
        assert len(tabs("query")) == 2
        closing = tabs("query")[-1]
        deliver = closing.ui_guard(lambda changes: desk.retarget(closing.id, changes))
        worker = threading.Thread(target=deliver, args=({"filter": "late edit"},))
        worker.start()
        worker.join(timeout=2)
        assert not worker.is_alive()
        desk.close(closing.id)
        wait(lambda: closing.released)
        assert all(tab_id != closing.id for tab_id, _ in deliveries)
        desk.open(ToolLink("gyldan.handles"))
        wait(lambda: tabs("handles")[0].read(HANDLES).state == "live")
        wait(lambda: button("Console")).click()
        field = wait(lambda: next((w for w in app.allWidgets() if isinstance(w, QLineEdit)
                                   and w.objectName() == "console-input"), None))
        field.setText("6 * 7")
        field.returnPressed.emit()
        console, = tabs("console")
        wait(lambda: console.read(CONSOLE).rstrip().endswith("42"))
        main_window = field.window()
        field.setText("draft")
        pane = main_window.findChild(QTabWidget, "main")
        bar = pane.tabBar()
        wait(lambda: pane.currentWidget().isAncestorOf(field))
        QTest.qWait(150)
        start = bar.tabRect(pane.currentIndex()).center()
        outside = bar.mapFromGlobal(main_window.frameGeometry().topRight() + QPoint(35, 100))
        QTest.mousePress(bar, Qt.LeftButton, pos=start)
        QTest.mouseMove(bar, outside)
        QTest.mouseRelease(bar, Qt.LeftButton, pos=outside)
        floating = wait(lambda: next(iter(desk.workbench.snapshot.floating), None))
        moved = wait(lambda: next((w for w in app.allWidgets() if isinstance(w, QLineEdit)
                                   and w.objectName() == "console-input" and w.isVisible()
                                   and w.window() is not main_window), None))
        assert moved.text() == "draft"
        assert console.read(CONSOLE).rstrip().endswith("42")
        child = moved.window()

        def grips(window):
            return [w for w in window.findChildren(QLabel)
                    if w.window() is window and w.accessibleName() == "Drag to dock" and w.isVisible()]

        header, = wait(lambda: grips(child))
        assert not grips(main_window)
        caption, = desk.host.captions.values()
        assert caption.floating.tab.id == console.id and caption.window() is child
        assert not any(v.mount.tab is console for v in desk.host.views.values())
        assert "Drag to dock" in header.text()
        assert floating.tab.id == console.id
        desk.open(ToolLink("gyldan.instances", {"concept": "Loan"}))
        wait(lambda: button("Settings")).click()
        grid = wait(lambda: next((w for w in app.allWidgets() if isinstance(w, QTableView)
                                  and w.isVisible() and w.model() and w.model().rowCount() == 7), None))
        observed = set()
        for key in ("light", "dark", "solar", "nord"):
            theme = THEMES[key]
            wait(lambda: button(theme.label)).click()
            wait(lambda: desk.appearance.get().theme == key)
            wait(lambda: moved.palette().base().color().name() == theme.canvas)
            wait(lambda: grid.palette().base().color().name() == theme.window)
            wait(lambda: grid.model().index(0, 0).data(Qt.ForegroundRole).color().name() == theme.accent)
            wait(lambda: theme.accent in header.styleSheet())
            assert grips(child) == [header]
            assert moved.text() == "draft"
            observed.add((moved.palette().base().color().name(), grid.palette().base().color().name()))
        assert len(observed) == 4
        assert header.visibleRegion().boundingRect() == header.rect()
        if app.platformName() == "windows":
            assert child.windowFlags() & Qt.ExpandedClientAreaHint
            assert header.mapTo(child, header.rect().bottomRight()).y() < 32
            assert header.mapTo(child, header.rect().bottomRight()).x() < child.width() - 140
            main_window.raise_()
            child.move(pane.mapToGlobal(pane.rect().center() - QPoint(145, 115)))
            child.raise_()
        else:
            child.move(pane.mapToGlobal(QPoint(pane.width() - 25, 10)))
        QTest.qWait(100)
        dest = header.mapFromGlobal(pane.mapToGlobal(pane.rect().center()))
        QTest.mousePress(header, Qt.LeftButton, pos=header.rect().center())
        QTest.mouseMove(header, dest)
        QTest.qWait(100)
        QTest.mouseRelease(header, Qt.LeftButton, pos=dest)
        wait(lambda: not desk.workbench.snapshot.floating)
        restored = wait(lambda: next((w for w in main_window.findChildren(QLineEdit)
                                      if w.objectName() == "console-input" and w.isVisible()
                                      and w.window() is main_window), None))
        assert restored.text() == "draft"
        wait(lambda: not desk.host.captions)
        assert all(thread == threading.get_ident() for _, thread in deliveries)
        assert not grips(main_window)
        assert console.read(CONSOLE).rstrip().endswith("42")
        desk.workbench.move(console.id, region="side")
        assert console is tabs("console")[0]
        if desk.store:
            # Fit within the offscreen Qt provider's 800 x 800 screen.
            main.resize(750, 690)
            wait(lambda: desk.window_size == (750, 690))
        assert desk.appearance.get().theme == "nord"
        assert not desk.errors, desk.errors

    def start(state, catalog):
        desk = build(state, catalog)

        def exercise():
            try:
                check(desk, not catalog)
            except Exception:
                traceback.print_exc()
                failure.append(True)
            finally:
                signal.raise_signal(signal.SIGINT)

        QTimer.singleShot(100, exercise)
        return desk

    gryth_main.build = start
    result = gryth_main.main(sys.argv[1:])
    return 1 if failure else result


if __name__ == "__main__":
    sys.exit(run())
