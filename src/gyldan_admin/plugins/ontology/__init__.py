"""Explore references on the selected handle."""

from ...data.ontology import select_link, taps
from ...plugin_api import AdminPlugin, ToolDef, add_entry
from ...qt6.ontology import ontology_view
from ...runtime import define_grip


def retarget(bindings, params, transient):
    select_link(params)


add_entry(define_grip("Ontology.Plugin", value_type=object), AdminPlugin(
    name="Ontology",
    tools={"ontology": ToolDef(
        label="Ontology", glyph="◇", role="stage", view=ontology_view, reuse="single",
        description="Explore the active handle’s concepts and references",
        tab_taps=lambda tab_id, params, transient: taps(params), retarget=retarget,
    )},
))
