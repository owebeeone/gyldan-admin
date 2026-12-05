"""Starts the Gyldan worker and registers the root data taps."""

from __future__ import annotations

from .. import runtime as rt
from . import taps
from .worker import Worker

worker = Worker()
catalog_tap = taps.CatalogTap(worker)
schema_tap = taps.SchemaTap(worker)
rt.home.register_tap(catalog_tap)
rt.home.register_tap(schema_tap)
rt.at_shutdown(worker.close)
