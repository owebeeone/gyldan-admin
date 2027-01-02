"""Registers the root data taps and keeps the shared read sessions."""

from __future__ import annotations

from .. import graph as rt
from . import ontology, taps
from .grips import CATALOG
from .worker import Sessions

sessions = Sessions()
catalog_tap = taps.CatalogTap(sessions)
rt.home.register_tap(ontology.selection)
rt.home.register_tap(ontology.change_selection)
rt.home.register_tap(catalog_tap)
rt.home.register_tap(taps.CatalogListTap(catalog_tap))
rt.home.register_tap(taps.SchemaTap())
rt.at_shutdown(sessions.close)


def start() -> None:
    """Keep the inventory wanted for the whole session, whichever tabs are open.

    An async tap only works for a consumer, and the target is chosen from the
    inventory, so the workspace itself consumes it.
    """
    rt.at_shutdown(rt.main.get_or_create_consumer(CATALOG).subscribe_priority(lambda _: None))
