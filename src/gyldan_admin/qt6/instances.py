#@pyrolyze
"""Instances: every instance of one concept, watched live."""

from __future__ import annotations

from pyrolyze.api import pyrolyze

from gyldan_admin.widgets.rows_ui import rows_panel


@pyrolyze
def instances_view(env) -> None:
    rows_panel(env.ctx, "", env.appearance)
