#@pyrolyze
"""A component for runtime tests: it records the thread and value of each render."""

from __future__ import annotations

import threading

from grip_pyrolyze import use_grip
from pyrolyze.api import pyrolyze
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt


@pyrolyze
def grip_probe(ctx, grip, renders: list) -> None:
    value = use_grip(grip, ctx)
    renders.append((threading.get_ident(), value))
    Qt.CQLabel(str(value), objectName="probe")
