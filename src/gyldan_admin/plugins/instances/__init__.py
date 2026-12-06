"""Instances plugin: a live table of one concept's instances."""

from __future__ import annotations

from ...data import service
from ...data.taps import instances_taps
from ...plugin_api import AdminPlugin, ToolDef, add_entry
from ...runtime import define_grip
from ...widgets.table import bind_rows_table
from .ui import instances_view

INSTANCES_PLUGIN = define_grip("Instances.Plugin", value_type=object)

add_entry(INSTANCES_PLUGIN, AdminPlugin(
    name="Instances",
    description="Watch every instance of a concept as a live query.",
    tools={
        "instances": ToolDef(
            label="Instances", glyph="☰", role="stage", view=instances_view, launcher=False,
            description="Live table of one concept's instances",
            title=lambda params: str(params.get("concept") or "Instances"),
            tab_taps=lambda tab_id, params, transient: instances_taps(service.sessions, str(params.get("concept", ""))),
            native=bind_rows_table, reuse="match",
        ),
    },
))
