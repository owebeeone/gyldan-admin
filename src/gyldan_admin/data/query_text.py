"""Compile the query editor's inputs into an existing Core selection.

Filter grammar, one or more clauses joined by ``and``:

    status = open            equality, typed by the property definition
    status != returned       negated equality
    title ~ dark             substring
    due_day < 100            <, <=, >, >= on numbers and strings
    note exists              the property has a value
    borrower = <uuid>        reference target

Values are typed from the concept's property definitions, so ``active = true``
binds a boolean and ``due_day = 96`` binds a number.
"""

from __future__ import annotations

import re

from gyldan_core import PropertyType as T
from gyldan_core import PropertyValue as V
from gyldan_core import graph
from gyldan_core.query import Bound, Condition, Test

from .model import ConceptInfo, QuerySpec, SchemaView

_CLAUSE = re.compile(r"^\s*(?P<prop>[A-Za-z_][\w.]*)\s*(?P<op>!=|<=|>=|=|~|<|>|\bexists\b)\s*(?P<value>.*?)\s*$")


class QueryError(ValueError):
    pass


def _typed(concept: ConceptInfo, prop_name: str, text: str) -> V:
    prop = concept.prop(prop_name)
    if prop is None:
        known = ", ".join(item.name for item in concept.properties) or "none"
        raise QueryError(f"{concept.name} has no property '{prop_name}' (has: {known})")
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1]
    try:
        if prop.type == "number":
            return V(int(text), T.NUMBER) if re.fullmatch(r"[-+]?\d+", text) else V(float(text), T.NUMBER)
        if prop.type == "bigint":
            return V(int(text), T.BIGINT)
    except ValueError:
        raise QueryError(f"'{text}' is not a {prop.type} for {prop_name}") from None
    if prop.type == "boolean":
        if text.lower() not in ("true", "false"):
            raise QueryError(f"{prop_name} is boolean: use true or false")
        return V(text.lower() == "true", T.BOOLEAN)
    if prop.type == "reference":
        return V(text, T.CONCEPT_INSTANCE)
    return V(text, T.STRING)


def compile_filter(concept: ConceptInfo, text: str) -> Condition | None:
    clauses = [part for part in re.split(r"\s+and\s+", text.strip(), flags=re.IGNORECASE) if part.strip()]
    conditions = []
    for clause in clauses:
        match = _CLAUSE.match(clause)
        if match is None:
            raise QueryError(f"cannot read '{clause}': expected  property operator value")
        prop_name, op, value = match["prop"], match["op"], match["value"]
        if op == "exists":
            if concept.prop(prop_name) is None:
                raise QueryError(f"{concept.name} has no property '{prop_name}'")
            conditions.append(Condition.leaf(prop_name, Test.exists()))
            continue
        if value == "":
            raise QueryError(f"'{clause}' needs a value")
        typed = _typed(concept, prop_name, value)
        if op == "=":
            condition = Condition.leaf(prop_name, Test.equals(typed))
        elif op == "!=":
            condition = ~Condition.leaf(prop_name, Test.equals(typed))
        elif op == "~":
            condition = Condition.leaf(prop_name, Test.substring(typed))
        elif op in ("<", "<="):
            condition = Condition.leaf(prop_name, Test.in_range(None, Bound(typed, op == "<=")))
        else:
            condition = Condition.leaf(prop_name, Test.in_range(Bound(typed, op == ">="), None))
        conditions.append(condition)
    if not conditions:
        return None
    result = conditions[0]
    for condition in conditions[1:]:
        result = result & condition
    return result


def compile_spec(schema: SchemaView, spec: QuerySpec) -> graph.Selection:
    concept = schema.concept(spec.concept)
    if concept is None:
        raise QueryError(f"choose a concept (unknown: '{spec.concept}')" if spec.concept else "choose a concept")
    source = graph.Scan(concept.name, compile_filter(concept, spec.filter))
    rules = [graph.Rule("match", source)]
    if spec.follow:
        prop = concept.prop(spec.follow)
        if prop is None or prop.type != "reference":
            raise QueryError(f"'{spec.follow}' is not a reference property of {concept.name}")
        rules.append(graph.Rule(spec.follow, graph.Follow(source, (graph.Step(spec.follow),))))
    return graph.Selection(tuple(rules))


def scan_all(concept_name: str) -> graph.Selection:
    return graph.Selection((graph.Rule("all", graph.Scan(concept_name)),))
