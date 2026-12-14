"""Separate Gryth launcher. The original Workbench keeps its own state file."""

import argparse
import asyncio
import signal
import sys
from importlib.util import find_spec
from pathlib import Path


def build(state_file, catalog):
    from .gryth_desktop import Workbench
    from .qt6 import gryth

    desk = Workbench(state_file, gryth)
    desk.start(catalog)
    return desk


def main(argv=None):
    parser = argparse.ArgumentParser(prog="gyldan-admin-gryth", description="Gyldan Gryth")
    parser.add_argument("catalog", nargs="?", help="catalog directory to open")
    parser.add_argument("--state", type=Path, default=Path.home() / ".gyldan-admin" / "gryth.json")
    parser.add_argument("--no-state", action="store_true", help="skip reading and writing the desktop")
    args = parser.parse_args(argv)

    if find_spec("gryth_pyrolyze") is None:
        parser.error("Gryth is missing. Install gyldan-admin[gryth] with the development wheels in README.md.")

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from . import runtime as rt

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Gyldan Gryth")
    desk = build(None if args.no_state else args.state, args.catalog)
    timer = QTimer(app)
    previous = {}
    interrupted = None

    def record(signum, _frame):
        nonlocal interrupted
        interrupted = interrupted or signum

    def poll():
        if interrupted is not None:
            app.exit(128 + interrupted)

    try:
        root = desk.mount()
        try:
            desk.adapter.install_status(desk, root)
            for sig in (signal.SIGINT, signal.SIGBREAK if sys.platform == "win32" else signal.SIGQUIT):
                previous[sig] = signal.signal(sig, record)
            timer.timeout.connect(poll)
            timer.start(100)
            result = desk.host.module.run(root, desk.host, None)
            desk.save()
            return result
        finally:
            timer.stop()
            desk.host.close()
            root.close()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        try:
            asyncio.run(desk.shutdown())
        finally:
            rt.shutdown()


if __name__ == "__main__":
    sys.exit(main())
