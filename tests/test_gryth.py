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
        assert data["appearance"]["theme"] == "gyldan"
        assert all("version" not in row["params"] for row in data["tabs"])


@pytest.mark.skipif(find_spec("gryth_pyrolyze") is None, reason="install the gryth extra")
def test_catalog_actions_fit_after_resize_and_font_change(tmp_path):
    from gyldan_admin.data.sample import create_sample

    create_sample(tmp_path / "catalog")
    result = subprocess.run(
        [sys.executable, __file__, "--no-state", str(tmp_path / "catalog")],
        capture_output=True, text=True, timeout=20,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
    )
    assert result.returncode == 128 + signal.SIGINT, result.stderr
    assert "Traceback" not in result.stderr, result.stderr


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

        def choose(label):
            labels = []
            def activate():
                menu = app.activePopupWidget()
                if menu:
                    for action in menu.actions():
                        labels.append(action.text())
                        if action.text() == label:
                            menu.setActiveAction(action)
                    QTest.keyClick(menu, Qt.Key_Return if label in labels else Qt.Key_Escape)
            launcher = wait(lambda: button("☰  Gyldan"))
            assert launcher.window().windowTitle() == "Gyldan"
            assert launcher.accessibleName() == "Gyldan menu"
            QTimer.singleShot(60, activate)
            QTest.mouseClick(launcher, Qt.LeftButton)
            assert labels == ["Open Catalog…", "Catalog", "Handles", "Ontology", "New Query",
                              "Inspector", "Console", "Settings"]
            assert not app.activePopupWidget()

        wait(lambda: desk.read(SCHEMA).state == "live")
        assert desk.read(TARGET).name == "library"
        assert not desk.access.permissions and not desk.edit("doc", "content")
        assert not desk.navigation.allow_debug
        main = wait(lambda: next((w for w in app.topLevelWidgets()
                                  if w.isVisible() and w.findChild(QTabWidget, "main")), None))
        def status_visible():
            from PySide6.QtWidgets import QWidget
            bar = main.findChild(QWidget, "gyldan-status")
            if not bar or not bar.isVisible():
                return False
            labels = [w.text() for w in bar.findChildren(QLabel) if w.isVisible()]
            return (any("live" in text and "read-only" in text and "library" in text for text in labels)
                    and any("6 concepts" in text for text in labels)
                    and main.findChild(QTabWidget, "main").mapTo(main, QPoint(0, main.findChild(QTabWidget, "main").height())).y() <= bar.mapTo(main, QPoint()).y())

        wait(status_visible)
        if "--no-state" in sys.argv:
            from PySide6.QtWidgets import QScrollArea

            actions = [wait(lambda text=text: button(text)) for text in ("Open", "Browse…", "Refresh")]
            area = actions[0].parentWidget()
            while not isinstance(area, QScrollArea):
                area = area.parentWidget()
            minimum, maximum = area.minimumWidth(), area.maximumWidth()

            def readable(stacked):
                return (all(b.size().expandedTo(b.sizeHint()) == b.size()
                            and b.visibleRegion().boundingRect() == b.rect() for b in actions)
                        and len({b.y() for b in actions}) == (3 if stacked else 1))

            try:
                area.setFixedWidth(174)
                wait(lambda: readable(True))
                desk.update_appearance(font_scale=13.0)
                wait(lambda: readable(True) and actions[0].font().pixelSize() > 13)
                desk.update_appearance(font_scale=10.0)
            finally:
                area.setMinimumWidth(minimum)
                area.setMaximumWidth(maximum)
            # Gryth sizes the dock as a fraction of the window. Give its
            # parent room before testing the 320 px horizontal layout.
            main.resize(1800, main.height())
            wait(lambda: area.parentWidget().width() >= 320)
            area.setFixedWidth(320)
            wait(lambda: readable(False))
            assert not desk.errors
            return
        if restoring:
            wait(lambda: (main.width(), main.height()) == (750, 690))
            assert tabs("inspector")[0].params["keep"]
            assert tabs("query")[0].params["filter"] == "status = lost"
            assert desk.appearance.get().theme == "gyldan"
            assert tabs("console")[0].read(CONSOLE).find("6 * 7") == -1
            assert not desk.errors
            return

        assert desk.appearance.get().theme == "gyldan"
        assert desk.workbench.presentation.docking_layout.children == ("side", "main")
        assert desk.appearance.get().palette.canvas == "#0e1116"
        from gyldan_admin.gryth_desktop import theme_wallpaper

        def wallpaper_visible(scheme):
            layer = desk.host.backdrop
            return layer.source is theme_wallpaper(scheme) and any(
                widget.objectName() == "gyldan-welcome" and part.label and part.label.isVisible()
                for widget, (part, _) in layer.layers.items()
            )

        wait(lambda: wallpaper_visible("dark"))
        desk.update_appearance(theme="light")
        wait(lambda: wallpaper_visible("light"))
        desk.update_appearance(themed=False)
        wait(lambda: desk.host.backdrop.source is None)
        desk.update_appearance(themed=True, theme="gyldan")
        wait(lambda: wallpaper_visible("dark"))
        choose("Ontology")
        wait(lambda: tabs("ontology") and button("Both"))
        desk.open(ToolLink("gyldan.ontology", {"concept": "Loan"}))
        wait(lambda: button("borrower ?  →  Borrower"))
        source = tabs("ontology")[0].id
        def selected_region(identity):
            return next(r.id for r in desk.workbench.presentation.regions if r.selected == identity)

        desk.open(ToolLink("gyldan.instances", {"concept": "Loan"}))
        loan = tabs("instances")[0]
        right = selected_region(loan.id)
        assert right != selected_region(source)
        assert len(desk.workbench.presentation.regions) == 3
        from pyrolyze_graph.qt6 import Canvas
        canvas = wait(lambda: next((w for w in main.findChildren(Canvas)
                                    if w.isVisible() and "Copy" in w.scene.names.values()), None))
        key = next(k for k, name in canvas.scene.names.items() if name == "Copy")
        point = QPoint(*map(round, canvas.scene.screen(key)))
        QTest.mouseDClick(canvas, Qt.LeftButton, pos=point)
        wait(lambda: len(tabs("instances")) == 2)
        assert tabs("instances")[1].params["concept"] == "Copy"
        assert selected_region(tabs("instances")[1].id) == right
        desk.open(ToolLink("gyldan.instances", {"concept": "Loan"}))
        assert selected_region(loan.id) == right and selected_region(source) == "main"
        assert len(tabs("instances")) == 2
        for table in tabs("instances"):
            desk.close(table.id)
        desk.close(source)
        choose("Settings")
        wait(status_visible)
        settings = wait(lambda: next((t for t in desk.sessions.values() if t.tool_id == "gryth.settings"), None))
        assert next(r for r in desk.workbench.presentation.regions if r.id == "detail").selected == settings.id
        desk.close(settings.id)
        wait(lambda: settings.released)
        assert desk.workbench.presentation.docking_layout.children == ("side", "main")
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
        def badge(label, color):
            return any(w.isVisible() and w.objectName() == "chip" and label in w.text()
                       and f"border-color: {color}" in w.styleSheet() for w in main.findChildren(QLabel))

        wait(lambda: badge("live", "#4cc38a"))
        assert view.horizontalScrollBar().sizeHint().height() == 10
        assert view.verticalScrollBar().sizeHint().width() == 10
        centre = main.findChild(QTabWidget, "main")
        page = wait(lambda: centre.currentWidget() if centre.currentWidget().isAncestorOf(view) else None)
        wait(lambda: view.mapTo(page, QPoint(0, view.height())).y() == page.height())
        assert view.model().index(0, 0).data(Qt.ForegroundRole).color().name() == "#6cb6ff"
        row = next(i for i, item in enumerate(table.read(ROWS).rows) if item.cells["borrower"].kind == "ref")
        before = centre.width()
        view.doubleClicked.emit(view.model().index(row, 0))
        first, = tabs("inspector")
        wait(lambda: centre.width() < before)
        desk.close(first.id)
        wait(lambda: first.released and centre.width() == before)
        assert desk.workbench.presentation.docking_layout.children == ("side", "main")
        view.doubleClicked.emit(view.model().index(row, 0))
        inspector, = tabs("inspector")
        assert desk.workbench.presentation.docking_layout.children == ("side", "main", "detail")
        assert desk.workbench.presentation.docking_layout.weights == (330, 760, 400)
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
        choose("New Query")
        query, = tabs("query")
        def query_title():
            return centre.tabText(centre.currentIndex()).strip()

        wait(lambda: not tabs("welcome") and query_title() == "Query")
        query.read(ROWS_CMD).set_concept("Book")
        wait(lambda: query_title() == "Book")
        query.read(ROWS_CMD).set_concept("Loan")
        wait(lambda: query_title() == "Loan")
        query.read(ROWS_CMD).set_filter("status = lost")
        wait(lambda: query_title() == "Loan: status = lost")
        query.read(ROWS_CMD).run("once")
        wait(lambda: query.read(ROWS).state == "once")
        wait(lambda: badge("fixed", "#e2b04a"))
        query.read(ROWS_CMD).run("watch")
        wait(lambda: badge("live", "#4cc38a"))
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
        from pyrolyze_graph.qt6 import Canvas
        canvas = wait(lambda: main.findChild(Canvas))
        wait(lambda: len(canvas.scene.positions) == 4 and canvas.width() > 10)
        child_id = next(n.id for n in canvas.scene.graph.nodes if n.parents)
        x, y = canvas.scene.screen(child_id)
        QTest.mouseClick(canvas, Qt.LeftButton, pos=QPoint(round(x), round(y)))
        wait(lambda: desk.read(TARGET).handle == child_id and canvas.scene.graph.selected == child_id)
        wait(lambda: button("Force")).click()
        wait(lambda: canvas.scene.graph.layout == "force" and not canvas.scene.remaining)
        root_id = next(n.id for n in canvas.scene.graph.nodes if not n.parents)
        x, y = canvas.scene.screen(root_id)
        QTest.mouseClick(canvas, Qt.LeftButton, pos=QPoint(round(x), round(y)))
        wait(lambda: desk.read(TARGET).handle == "main")
        wait(lambda: button("Tree")).click()
        handle = wait(lambda: next((w for w in main.findChildren(QPushButton)
                                    if w.objectName() == "item" and w.isVisible() and w.isChecked()), None))
        items = [w for w in main.findChildren(QPushButton) if w.objectName() == "item" and w.isVisible()]
        assert len(items) == len(tabs("handles")[0].read(HANDLES).handles)
        QTest.qWait(150)
        original_positions = [w.mapTo(main, QPoint()).y() for w in items]
        child = next(w for w in items if not w.isChecked())
        child.click()
        wait(lambda: desk.read(TARGET).handle == child.toolTip().splitlines()[0])
        wait(lambda: any(w.objectName() == "copyHandle" and w.toolTip() == desk.read(TARGET).handle
                         for w in main.findChildren(QPushButton)))
        QTest.qWait(150)
        positions = [w.mapTo(main, QPoint()).y() for w in items]
        assert positions == original_positions, (original_positions, positions)
        handle.click()
        wait(lambda: desk.read(TARGET).handle == "main")
        handle.setFocus()
        QTest.mouseMove(handle, handle.rect().center())
        def selected_colors():
            image = handle.grab().toImage()
            return {image.pixelColor(x, y).name() for x in range(5, image.width() - 5)
                    for y in range(4, image.height() - 4)}

        # Qt can tint the entire focus rectangle. Check actual contrast there,
        # then verify the precise palette when the focus overlay is gone.
        def luminance(rgb):
            channels = [v / 255 for v in bytes.fromhex(rgb[1:])]
            return sum(k * (c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4)
                       for k, c in zip((.2126, .7152, .0722), channels))

        levels = list(map(luminance, selected_colors()))
        assert (max(levels) + .05) / (min(levels) + .05) >= 4.5
        # Clear both native hover and focus tint before testing exact colors.
        handle.clearFocus()
        QTest.mouseMove(main, QPoint(1, 1))
        wait(lambda: not handle.hasFocus() and handle.isChecked() and {"#243347", "#dde3ee"} <= selected_colors())
        choose("Console")
        field = wait(lambda: next((w for w in app.allWidgets() if isinstance(w, QLineEdit)
                                   and w.objectName() == "console-input"), None))
        field.setText("6 * 7")
        field.returnPressed.emit()
        console, = tabs("console")
        middle = desk.workbench.presentation.docking_layout.children[1]
        assert middle.vertical and middle.children == ("main", "pulse")
        wait(lambda: console.read(CONSOLE).rstrip().endswith("42"))
        main_window = field.window()
        field.setText("draft")
        pane = main_window.findChild(QTabWidget, "pulse")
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
        assert all(r.id != "pulse" for r in desk.workbench.presentation.regions)
        child = moved.window()

        def grips(window):
            return [w for w in window.findChildren(QLabel)
                    if w.window() is window and w.accessibleName() == "Drag to dock" and w.isVisible()]

        header, = wait(lambda: grips(child))
        wait(status_visible)
        assert not grips(main_window)
        caption, = desk.host.captions.values()
        assert caption.floating.tab.id == console.id and caption.window() is child
        assert not any(v.mount.tab is console for v in desk.host.views.values())
        assert "Drag to dock" in header.text()
        assert floating.tab.id == console.id
        desk.open(ToolLink("gyldan.instances", {"concept": "Loan"}))
        choose("Settings")
        grid = wait(lambda: next((w for w in app.allWidgets() if isinstance(w, QTableView)
                                  and w.isVisible() and w.model() and w.model().rowCount() == 7), None))
        observed = set()
        for key in ("light", "dark", "solar", "gyldan"):
            theme = THEMES[key]
            wait(lambda: button(theme.label)).click()
            wait(lambda: desk.appearance.get().theme == key)
            wait(lambda: moved.palette().base().color().name() == theme.canvas)
            wait(lambda: grid.palette().base().color().name() == theme.window)
            wait(lambda: grid.model().index(0, 0).data(Qt.ForegroundRole).color().name() == theme.link)
            wait(lambda: theme.accent in header.styleSheet())
            wait(lambda: {theme.selection or theme.panel, theme.text} <= selected_colors())
            assert grips(child) == [header]
            assert moved.text() == "draft"
            observed.add((moved.palette().base().color().name(), grid.palette().base().color().name()))
        assert len(observed) == 4
        # The empty Console pane has collapsed. Drag back into the centre.
        pane = main_window.findChild(QTabWidget, "main")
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
        assert desk.appearance.get().theme == "gyldan"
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
