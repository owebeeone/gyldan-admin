"""Composition root: creates the application, loads plugins and opens the desk."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def default_state_file() -> Path:
    return Path.home() / ".gyldan-admin" / "desktop.json"


def build(state_file: Path | None, catalog: str | None):
    """Create the desktop window. The QApplication must already exist."""
    from . import runtime as rt

    rt.loop()  # the Qt thread's asyncio loop, before any tap is registered
    from . import chrome, plugins  # noqa: F401 - importing plugins registers them
    from .data import service
    from .data.grips import CATALOG, TARGET
    from .plugin_api import ToolLink
    from .shell.desktop import Desktop

    service.start()
    desktop = Desktop(state_file, chrome)
    document = desktop.load()
    session = desktop.register_session("gyldan", lambda: _session(rt.ui_ctx().get(CATALOG), rt.ui_ctx().get(TARGET)))
    desktop.restore(document, (ToolLink("catalog"),))
    session = session or {}
    if catalog:
        service.catalog_tap.open(catalog)
    elif session.get("path"):
        service.catalog_tap.open(session["path"], session.get("database_id", ""), session.get("handle", "main"))
    desktop._watches = [rt.ui_ctx().watch(TARGET, lambda _target: desktop._changed())]
    return desktop


def _session(catalog, target) -> dict:
    stored = {"path": catalog.path}
    if target is not None:
        stored.update(database_id=target.database_id, handle=target.handle)
    return stored


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gyldan-admin", description="Gyldan Workbench")
    parser.add_argument("catalog", nargs="?", help="catalog directory to open")
    parser.add_argument("--state", type=Path, default=None, help="desktop layout file (default: ~/.gyldan-admin/desktop.json)")
    parser.add_argument("--no-state", action="store_true", help="do not read or write a layout file")
    args = parser.parse_args(argv)

    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    app.setApplicationName("Gyldan Workbench")

    from . import runtime as rt

    state_file = None if args.no_state else (args.state or default_state_file())
    desktop = build(state_file, args.catalog)
    desktop.show()
    try:
        return app.exec()
    finally:
        rt.shutdown()


if __name__ == "__main__":
    sys.exit(main())
