"""Catalog plugin: the catalog, handle and concept browser."""

from __future__ import annotations

from ...plugin_api import AdminPlugin, ToolDef, add_entry
from ...runtime import define_grip
from ...qt6.catalog import catalog_view

CATALOG_PLUGIN = define_grip("Catalog.Plugin", value_type=object)

add_entry(CATALOG_PLUGIN, AdminPlugin(
    name="Catalog",
    description="Browse a catalog directory, its databases, handles and concepts.",
    tools={
        "catalog": ToolDef(
            label="Catalog", glyph="▤", role="explorer", view=catalog_view, reuse="single",
            description="Catalog, handle and concept browser",
        ),
    },
))
