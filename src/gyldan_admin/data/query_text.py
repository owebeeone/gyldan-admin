"""Compile the query editor's inputs into an existing Core selection.

Filter grammar, one or more clauses joined by ``and``:

    status = open            equality, typed by the property definition
    status != returned       negated equality
    title ~ dark             substring
    due_day < 100            <, <=, >, >= on numbers and strings
    note exists              the property has a value
    borrower = <uuid>        reference target
    copy.book.title = Dune   a path through single references

Values are typed from the concept's property definitions, so ``active = true``
binds a boolean and ``due_day = 96`` binds a number.

A path names single reference properties, each hop resolved through its
target concept, and ends on a property of the last concept. The clause holds
when the path reaches a record that passes the test, so ``copy.book.title !=
Dune`` keeps loans whose copy's book has another title, and drops loans whose
path reaches no book.
"""

from __future__ import annotations

import re

from gyldan_core import PropertyType as T
from gyldan_core import PropertyValue as V
from gyldan_core import graph
from gyldan_core.query import Bound, Condition, Test

from .model import ConceptInfo, PropInfo, QuerySpec, SchemaView

_NAME = r"[A-Za-z_]\w*"
_CLAUSE = re.compile(
    rf"^\s*(?P<path>{_NAME}(?:\.{_NAME})*)\s*(?P<op>==|!=|<=|>=|=|~|<|>|\bexists\b)\s*(?P<value>.*?)\s*$"
)
_SINGLE_SHAPES = ("", "single")


class QueryError(ValueError):
    pass


def _prop(concept: ConceptInfo, name: str, *, listed: bool = False) -> PropInfo:
    prop = concept.prop(name)
    if prop is None:
        known = f" (has: {', '.join(item.name for item in concept.properties) or 'none'})" if listed else ""
        raise QueryError(f"{concept.name} has no property '{name}'{known}")
    return prop


def _typed(prop: PropInfo, path: str, text: str) -> V:
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1]
    try:
        if prop.type == "number":
            return V(int(text), T.NUMBER) if re.fullmatch(r"[-+]?\d+", text) else V(float(text), T.NUMBER)
        if prop.type == "bigint":
            return V(int(text), T.BIGINT)
    except ValueError:
        raise QueryError(f"'{text}' is not a {prop.type} for {path}") from None
    if prop.type == "boolean":
        if text.lower() not in ("true", "false"):
            raise QueryError(f"{path} is boolean: use true or false")
        return V(text.lower() == "true", T.BOOLEAN)
    if prop.type == "reference":
        return V(text, T.CONCEPT_INSTANCE)
    return V(text, T.STRING)


def _walk(schema: SchemaView, concept: ConceptInfo, hops: list[str]) -> ConceptInfo:
    """The concept reached by following ``hops``, each a single reference."""
    for hop in hops:
        prop = _prop(concept, hop)
        if prop.type != "reference":
            raise QueryError(f"'{hop}' on {concept.name} is a {prop.type}, not a reference: "
                             "a path passes only through references")
        if prop.shape not in _SINGLE_SHAPES:
            raise QueryError(f"'{hop}' on {concept.name} is a {prop.shape} of references: "
                             "a path follows only a single reference")
        if not prop.target:
            raise QueryError(f"'{hop}' on {concept.name} names no target concept to follow")
        target = schema.concept(prop.target)
        if target is None:
            raise QueryError(f"'{hop}' on {concept.name}: target concept '{prop.target}' is not in the schema")
        concept = target
    return concept


def _test(prop: PropInfo, path: str, op: str, value: str) -> Condition:
    name = prop.name
    if op == "exists":
        return Condition.leaf(name, Test.exists())
    typed = _typed(prop, path, value)
    if op == "=":
        return Condition.leaf(name, Test.equals(typed))
    if op == "!=":
        return ~Condition.leaf(name, Test.equals(typed))
    if op == "~":
        return Condition.leaf(name, Test.substring(typed))
    if op in ("<", "<="):
        return Condition.leaf(name, Test.in_range(None, Bound(typed, op == "<=")))
    return Condition.leaf(name, Test.in_range(Bound(typed, op == ">="), None))


def compile_match(schema: SchemaView, concept: ConceptInfo, text: str) -> graph.Scan | graph.Where:
    """The records of ``concept`` that pass every clause of ``text``.

    Clauses on the concept's own properties filter the scan; each path clause
    wraps it in a ``Where``.
    """
    clauses = [part for part in re.split(r"\s+and\s+", text.strip(), flags=re.IGNORECASE) if part.strip()]
    own: list[Condition] = []
    paths: list[graph.Exists] = []
    for clause in clauses:
        match = _CLAUSE.match(clause)
        if match is None:
            raise QueryError(f"cannot read '{clause}': expected  property operator value")
        path, op, value = match["path"], match["op"], match["value"]
        if op == "==":
            raise QueryError(f"'{clause}': use = for equality, not ==")
        if op != "exists" and value == "":
            raise QueryError(f"'{clause}' needs a value")
        *hops, name = path.split(".")
        reached = _walk(schema, concept, hops)
        condition = _test(_prop(reached, name, listed=not hops), path, op, value)
        if not hops:
            own.append(condition)
            continue
        steps = tuple(graph.Step(hop) for hop in hops[:-1]) + (graph.Step(hops[-1], where=condition),)
        paths.append(graph.Exists(steps))
    where = None
    for condition in own:
        where = condition if where is None else where & condition
    result: graph.Scan | graph.Where = graph.Scan(concept.name, where)
    for exists in paths:
        result = graph.Where(result, exists)
    return result


def compile_spec(schema: SchemaView, spec: QuerySpec) -> graph.Selection:
    concept = schema.concept(spec.concept)
    if concept is None:
        raise QueryError(f"choose a concept (unknown: '{spec.concept}')" if spec.concept else "choose a concept")
    source = compile_match(schema, concept, spec.filter)
    rules = [graph.Rule("match", source)]
    if spec.follow:
        prop = concept.prop(spec.follow)
        if prop is None or prop.type != "reference":
            raise QueryError(f"'{spec.follow}' is not a reference property of {concept.name}")
        rules.append(graph.Rule(spec.follow, graph.Follow(source, (graph.Step(spec.follow),))))
    return graph.Selection(tuple(rules))


def scan_all(concept_name: str) -> graph.Selection:
    return graph.Selection((graph.Rule("all", graph.Scan(concept_name)),))
