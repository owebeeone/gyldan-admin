"""Handles plugin: the handle tree of the target's database."""

from __future__ import annotations

from ...data import service
from ...data.taps import HandlesTap
from ...plugin_api import AdminPlugin, ToolDef, add_entry
from ...runtime import define_grip
from ...qt6.handles import handles_view

HANDLES_PLUGIN = define_grip("Handles.Plugin", value_type=object)

add_entry(HANDLES_PLUGIN, AdminPlugin(
    name="Handles",
    description="Browse a database's handles and choose the one every tool reads.",
    tools={
        "handles": ToolDef(
            label="Handles", glyph="⑂", role="explorer", view=handles_view, reuse="single",
            description="Handle tree with parents and committed versions",
            tab_taps=lambda tab_id, params, transient: [HandlesTap(service.sessions)],
        ),
    },
))
