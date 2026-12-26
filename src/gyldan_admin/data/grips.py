"""Grips the Gyldan data taps provide. Tools resolve these; they never import taps.

Scope notes: CATALOG, TARGET and SCHEMA are workspace-wide and provided at the
root. ROWS, QUERY, INSPECTION and CONSOLE are per tab: each tab's context holds
its own tap, so two tabs never share rows or a pinned view. HANDLES is per tab
too: the hierarchy loads on open and catalog refresh.
"""

from __future__ import annotations


from ..graph import define_grip
from .model import CatalogRequest, CatalogView, HandlesView, Inspection, QuerySpec, RowSet, SchemaView

CATALOG = define_grip("Gyldan.Catalog", CatalogView())
CATALOG_REQUEST = define_grip("Gyldan.Catalog.Request", CatalogRequest())
CATALOG_CMD = define_grip("Gyldan.Catalog.Cmd", value_type=object)  # open, refresh, select, select_handle, delete_handle
HANDLE_LINK_ERROR = define_grip("Gyldan.HandleLink.Error", (None, "", ""))  # tab ID, record ID, message
HANDLE_DELETION = define_grip("Gyldan.Handles.Deletion", (None, ""))  # handle ID, progress or outcome
TARGET = define_grip("Gyldan.Target", value_type=object)  # model.Target | None
SCHEMA = define_grip("Gyldan.Schema", SchemaView())

HANDLE_REQUEST = define_grip("Gyldan.Handles.Request", (None, 0))  # database target, refresh serial
HANDLES = define_grip("Gyldan.Handles", HandlesView())

ROWS = define_grip("Gyldan.Rows", RowSet())
ROWS_CMD = define_grip("Gyldan.Rows.Cmd", value_type=object)  # watch, run_once, stop

QUERY = define_grip("Gyldan.Query", QuerySpec())
QUERY_ERROR = define_grip("Gyldan.Query.Error", "")

INSPECTION = define_grip("Gyldan.Inspection", Inspection())
INSPECTION_CMD = define_grip("Gyldan.Inspection.Cmd", value_type=object)  # open, follow, back, latest

CONSOLE = define_grip("Gyldan.Console", "")
CONSOLE_BUSY = define_grip("Gyldan.Console.Busy", False)
CONSOLE_CMD = define_grip("Gyldan.Console.Cmd", value_type=object)  # submit, clear

