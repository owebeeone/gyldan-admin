"""Console plugin: a Python REPL over a read-only session on the target."""

from __future__ import annotations

from ...data import service
from ...data.taps import ConsoleTap
from ...plugin_api import AdminPlugin, ToolDef, add_entry
from ...runtime import define_grip
from ...qt6.console import console_view

CONSOLE_PLUGIN = define_grip("Console.Plugin", value_type=object)

add_entry(CONSOLE_PLUGIN, AdminPlugin(
    name="Console",
    description="A Python REPL bound to the selected database through a read-only session.",
    tools={
        "console": ToolDef(
            label="Console", glyph="❯", role="pulse", view=console_view, reuse="single",
            description="Python console on the selected database",
            tab_taps=lambda tab_id, params, transient: [ConsoleTap(service.sessions)],
        ),
    },
))
