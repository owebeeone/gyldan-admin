import pytest
from gyldan_core import graph

from gyldan_admin.data.model import ConceptInfo, PropInfo, QuerySpec, SchemaView
from gyldan_admin.data.query_text import QueryError, compile_match, compile_spec

BOOK = ConceptInfo("id-book", "Book", (PropInfo("title", "string", True), PropInfo("year", "number")))
COPY = ConceptInfo("id-copy", "Copy", (
    PropInfo("barcode", "string", True), PropInfo("book", "reference", target="Book"),
    PropInfo("shelves", "reference", shape="list", target="Book"),
))
LOAN = ConceptInfo("id-loan", "Loan", (
    PropInfo("status", "string", True), PropInfo("due_day", "number"), PropInfo("active", "boolean"),
    PropInfo("borrower", "reference", target="Borrower"), PropInfo("copy", "reference", target="Copy"),
    PropInfo("lost", "reference"),
))
SCHEMA = SchemaView(state="live", concepts=(LOAN, COPY, BOOK))


def test_empty_filter_scans_the_concept():
    assert compile_match(SCHEMA, LOAN, "   ") == graph.Scan("Loan")


@pytest.mark.parametrize("text", [
    "status = open", "status != returned", "status ~ over", "due_day < 100", "due_day >= 92.5",
    "active = true", "status exists", "status = open and due_day > 90 AND active = false",
    "status = 'two words'",
])
def test_plain_filters_stay_in_the_scan(text):
    match = compile_match(SCHEMA, LOAN, text)
    assert isinstance(match, graph.Scan) and match.where is not None


@pytest.mark.parametrize("text, fragment", [
    ("colour = red", "no property 'colour'"), ("due_day = soon", "not a number"),
    ("active = maybe", "true or false"), ("status", "cannot read"), ("status =", "needs a value"),
    ("status == open", "use = "),
])
def test_filter_errors_name_the_problem(text, fragment):
    with pytest.raises(QueryError, match=fragment):
        compile_match(SCHEMA, LOAN, text)


def test_a_path_filters_by_the_record_it_reaches():
    match = compile_match(SCHEMA, LOAN, 'copy.book.title = "Dune"')
    assert isinstance(match, graph.Where) and match.source == graph.Scan("Loan")
    exists = match.predicate
    assert isinstance(exists, graph.Exists) and not exists.negate
    assert [step.property for step in exists.steps] == ["copy", "book"]
    assert exists.steps[0].where is None and exists.steps[1].where is not None


def test_a_path_value_is_typed_by_the_property_it_ends_on():
    with pytest.raises(QueryError, match="not a number for copy.book.year"):
        compile_match(SCHEMA, LOAN, "copy.book.year = soon")
    assert isinstance(compile_match(SCHEMA, LOAN, "copy.book.year >= 1970"), graph.Where)


def test_plain_and_path_clauses_combine():
    match = compile_match(SCHEMA, LOAN, "status = open and copy.barcode ~ LIB and copy.book.title != Dune")
    assert isinstance(match, graph.Where) and isinstance(match.source, graph.Where)
    assert isinstance(match.source.source, graph.Scan) and match.source.source.where is not None


@pytest.mark.parametrize("text, fragment", [
    ("copy.colour = red", "Copy has no property 'colour'"),
    ("colour.title = red", "Loan has no property 'colour'"),
    ("status.title = red", "'status' on Loan is a string, not a reference"),
    ("copy.shelves.title = red", "'shelves' on Copy is a list of references"),
    ("lost.title = red", "'lost' on Loan names no target concept"),
    ("borrower.name = Ada", "target concept 'Borrower' is not in the schema"),
])
def test_path_errors_name_the_hop(text, fragment):
    with pytest.raises(QueryError, match=fragment):
        compile_match(SCHEMA, LOAN, text)


def test_spec_needs_a_known_concept_and_a_reference_step():
    with pytest.raises(QueryError, match="choose a concept"):
        compile_spec(SCHEMA, QuerySpec())
    with pytest.raises(QueryError, match="not a reference"):
        compile_spec(SCHEMA, QuerySpec("Loan", "", "status"))
    selection = compile_spec(SCHEMA, QuerySpec("Loan", "status = open", "borrower"))
    assert [rule.name for rule in selection.rules] == ["match", "borrower"]


def test_follow_starts_from_the_filtered_records():
    selection = compile_spec(SCHEMA, QuerySpec("Loan", "copy.book.title = Dune", "copy"))
    match, follow = (rule.set for rule in selection.rules)
    assert isinstance(match, graph.Where) and follow.source == match


def test_paths_run_against_a_shared_catalog(tmp_path):
    import gyldan_shared as shared

    from gyldan_admin.data import sample
    from gyldan_admin.data.worker import read_schema

    sample.create_sample(tmp_path / "catalog")
    catalog = shared.Catalog(tmp_path / "catalog")
    session = catalog.open(database_id=catalog.databases()[0].database_id)
    try:
        view = session.get_handle("main").snapshot(committed=True)
        schema = SchemaView(state="live", concepts=read_schema(view))

        def loans(text):
            found = graph.evaluate(view, compile_spec(schema, QuerySpec("Loan", text)))
            return {uuid for uuid, record in found.records.items()}

        every = loans("")
        dune = loans("copy.book.title = Dune")
        assert dune and dune < every
        assert loans("copy.book.title != Dune") == every - dune
        assert loans("copy.book.title = Dune and status = returned") <= dune
        assert loans("copy.book.title = Nothing") == set()
    finally:
        session.close()
