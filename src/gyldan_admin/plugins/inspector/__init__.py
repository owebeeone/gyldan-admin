"""Inspector plugin: object inspection through one fixed Core view."""

from __future__ import annotations

from ...data import service
from ...data.taps import InspectionTap
from ...plugin_api import AdminPlugin, ToolDef, add_entry, update_params
from ...runtime import define_grip
from ...qt6.inspector import inspector_view

INSPECTOR_PLUGIN = define_grip("Inspector.Plugin", value_type=object)


def _retarget(taps, params, transient) -> None:
    for tap in taps:
        tap.open(str(params.get("uuid", "")), transient.get("version"))


add_entry(INSPECTOR_PLUGIN, AdminPlugin(
    name="Inspector",
    description="Inspect an object, its typed values and its references at one pinned version.",
    tools={
        "inspector": ToolDef(
            label="Inspector", glyph="◎", role="detail", view=inspector_view, reuse="preview",
            description="Object inspector pinned to one committed version",
            title=lambda params: (
                f"{params.get('label') or str(params.get('uuid', ''))[:8] or 'Inspector'}"
                f"{'  · kept' if params.get('keep') else ''}"
            ),
            tab_taps=lambda tab_id, params, transient: [
                InspectionTap(service.sessions, update_params(tab_id), params, transient.get("version"))
            ],
            retarget=_retarget,
        ),
    },
))
