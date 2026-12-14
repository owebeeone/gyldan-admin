#@pyrolyze
"""Query: build a Core selection, run it once on a fixed view or watch it live."""

from __future__ import annotations

from functools import partial

from grip_pyrolyze import use_grip
from pyrolyze.api import pyrolyze
from PySide6.QtCore import QMargins
from pyrolyze_qt6.generated_library import PySide6UiLibrary as Qt

from gyldan_admin.data.grips import QUERY, QUERY_ERROR, ROWS_CMD, SCHEMA
from gyldan_admin.widgets.fmt import GROW_H, call
from gyldan_admin.widgets.rows_ui import rows_panel

NO_STEP = "(no step)"
CHOOSE = "(choose a concept)"


def _concept_names(schema) -> list[str]:
    return [CHOOSE] + [concept.name for concept in schema.concepts if not concept.builtin]


def _follow_names(schema, concept_name: str) -> list[str]:
    concept = schema.concept(concept_name)
    names = [prop.name for prop in concept.properties if prop.type == "reference"] if concept else []
    return [NO_STEP] + names


def _set_concept(cmd, name: str) -> None:
    if cmd is not None and name != CHOOSE:
        cmd.set_concept(name)


def _hint(schema, concept_name: str) -> str:
    concept = schema.concept(concept_name)
    if concept is None:
        return ("Choose a concept, then filter with clauses such as  status = open and due_day < 100"
                "  or follow references:  copy.book.title = Dune")
    return "Properties:  " + "   ".join(
        f"{prop.name} (→ {prop.target})" if prop.type == "reference" and prop.target else f"{prop.name} ({prop.type})"
        for prop in concept.properties
    )


@pyrolyze
def query_view(env) -> None:
    ctx = env.ctx
    spec = use_grip(QUERY, ctx)
    error = use_grip(QUERY_ERROR, ctx)
    schema = use_grip(SCHEMA, ctx)
    cmd = use_grip(ROWS_CMD, ctx)
    ready = schema.concept(spec.concept) is not None
    with Qt.CQWidget(objectName="surface"):
        with Qt.CQVBoxLayout(contentsMargins=QMargins(0, 0, 0, 0), spacing=0):
            with Qt.CQWidget(objectName="bar"):
                with Qt.CQVBoxLayout(contentsMargins=QMargins(14, 10, 14, 10), spacing=8):
                    with Qt.CQWidget():
                        with Qt.CQHBoxLayout(contentsMargins=QMargins(0, 0, 0, 0), spacing=8):
                            Qt.CQLabel("from", objectName="muted")
                            Qt.CQComboBox(
                                items=_concept_names(schema), currentText=spec.concept if ready else CHOOSE,
                                minimumWidth=150, on_currentTextChanged=partial(_set_concept, cmd),
                                toolTip="The concept to scan",
                            )
                            Qt.CQLabel("where", objectName="muted")
                            Qt.CQLineEdit(
                                text=spec.filter, objectName="mono",
                                placeholderText="status = open and due_day < 100", sizePolicy=GROW_H,
                                on_textChanged=partial(call, cmd, "set_filter"),
                                toolTip="Clauses joined by 'and'. Operators: =  !=  ~  <  <=  >  >=  exists",
                            )
                            Qt.CQLabel("then follow", objectName="muted")
                            Qt.CQComboBox(
                                items=_follow_names(schema, spec.concept),
                                currentText=spec.follow if spec.follow else NO_STEP, minimumWidth=120,
                                on_currentTextChanged=partial(call, cmd, "set_follow"),
                                toolTip="Optionally include the objects one reference step away",
                            )
                    with Qt.CQWidget():
                        with Qt.CQHBoxLayout(contentsMargins=QMargins(0, 0, 0, 0), spacing=8):
                            Qt.CQPushButton("Watch", objectName="primary", enabled=ready,
                                            toolTip="Start a live subscription to this selection",
                                            on_clicked=partial(call, cmd, "run", "watch"))
                            Qt.CQPushButton("Run once", enabled=ready,
                                            toolTip="Evaluate on one fixed committed view",
                                            on_clicked=partial(call, cmd, "run", "once"))
                            Qt.CQLabel(error if error else _hint(schema, spec.concept),
                                       objectName="error" if error else "faint", sizePolicy=GROW_H)
            rows_panel(ctx, "", env.appearance)
