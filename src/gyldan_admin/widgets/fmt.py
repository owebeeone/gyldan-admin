"""Plain formatting helpers shared by tool views. No components live here."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QSizePolicy

from ..data.model import RowSet, SchemaView
from ..shell.theme import Palette

_P = QSizePolicy.Policy


def _policy(horizontal: QSizePolicy.Policy, vertical: QSizePolicy.Policy, stretch: int = 0) -> QSizePolicy:
    policy = QSizePolicy(horizontal, vertical)
    policy.setHorizontalStretch(stretch)
    policy.setVerticalStretch(stretch)
    return policy


# rc1 drops per-child stretch passed through ``mount(Qt.mounts.widget(stretch=N))``,
# so views size children with these shared size policies instead.
GROW_H = _policy(_P.Expanding, _P.Preferred, 1)
GROW_V = _policy(_P.Preferred, _P.Expanding, 1)
GROW_V2 = _policy(_P.Preferred, _P.Expanding, 2)
GROW = _policy(_P.Expanding, _P.Expanding, 1)
FIXED = _policy(_P.Fixed, _P.Fixed)


def launch(handler: Any, *args: Any) -> None:
    """Call an intent or command resolved from a grip; ignore it until it exists."""
    if callable(handler):
        handler(*args)


def call(target: Any, method: str, *args: Any) -> None:
    """Call ``target.method(*args)`` on a command handle resolved from a grip."""
    if target is not None:
        getattr(target, method)(*args)


def chip_style(colors: Palette, tone: str) -> str:
    color = {"ok": colors.ok, "warn": colors.warn, "error": colors.error, "accent": colors.accent}.get(tone, colors.muted)
    return f"color: {color}; border-color: {color};"


def schema_chip(schema: SchemaView) -> tuple[str, str, str]:
    """(text, tone, tooltip) for the header's connection chip."""
    if schema.state == "live":
        return "● live", "ok", f"Connected. The schema is watched live; it last changed at {schema.version}."
    if schema.state == "opening":
        return "◌ opening…", "warn", "Opening the database."
    if schema.state == "error":
        return "▲ refused", "error", schema.message
    return "○ no database", "muted", "No database selected."


def rows_chip(rows: RowSet) -> tuple[str, str]:
    """(text, tone) describing how a row set was produced."""
    if rows.state == "live":
        return f"● live  {rows.version}", "ok"
    if rows.state == "once":
        return f"◆ fixed  {rows.version}", "accent"
    if rows.state == "stopped":
        return f"■ stopped at  {rows.version}", "warn"
    if rows.state == "loading":
        return "◌ loading…", "warn"
    if rows.state == "error":
        return "▲ error", "error"
    return "○ idle", "muted"


def plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"
