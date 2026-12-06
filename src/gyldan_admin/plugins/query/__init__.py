"""Query plugin: a selection editor with run-once and live watch."""

from __future__ import annotations

from ...data import service
from ...data.taps import query_taps
from ...plugin_api import AdminPlugin, ToolDef, add_entry
from ...runtime import define_grip
from ...widgets.table import bind_rows_table
from .ui import query_view

QUERY_PLUGIN = define_grip("Query.Plugin", value_type=object)


def _title(params) -> str:
    concept = str(params.get("concept") or "")
    text = str(params.get("filter") or "")
    return f"{concept}: {text}" if concept and text else (concept or "Query")


add_entry(QUERY_PLUGIN, AdminPlugin(
    name="Query",
    description="Build a selection, run it once on a fixed view or watch it live.",
    tools={
        "query": ToolDef(
            label="Query", glyph="⌕", role="stage", view=query_view, reuse="new", title=_title,
            description="Query editor with run-once and live watch",
            tab_taps=lambda tab_id, params, transient: query_taps(service.sessions, tab_id, params),
            native=bind_rows_table,
        ),
    },
))
