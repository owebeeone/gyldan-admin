import pytest

from gyldan_admin.data.model import ConceptInfo, PropInfo, QuerySpec, SchemaView
from gyldan_admin.data.query_text import QueryError, compile_filter, compile_spec

LOAN = ConceptInfo("id-loan", "Loan", (
    PropInfo("status", "string", True), PropInfo("due_day", "number"), PropInfo("active", "boolean"),
    PropInfo("borrower", "reference", target="Borrower"),
))
SCHEMA = SchemaView(state="live", concepts=(LOAN,))


def test_empty_filter_is_no_condition():
    assert compile_filter(LOAN, "   ") is None


@pytest.mark.parametrize("text", [
    "status = open", "status != returned", "status ~ over", "due_day < 100", "due_day >= 92.5",
    "active = true", "status exists", "status = open and due_day > 90 AND active = false",
    "status = 'two words'",
])
def test_filters_compile(text):
    assert compile_filter(LOAN, text) is not None


@pytest.mark.parametrize("text, fragment", [
    ("colour = red", "no property 'colour'"), ("due_day = soon", "not a number"),
    ("active = maybe", "true or false"), ("status", "cannot read"), ("status =", "needs a value"),
])
def test_filter_errors_name_the_problem(text, fragment):
    with pytest.raises(QueryError, match=fragment):
        compile_filter(LOAN, text)


def test_spec_needs_a_known_concept_and_a_reference_step():
    with pytest.raises(QueryError, match="choose a concept"):
        compile_spec(SCHEMA, QuerySpec())
    with pytest.raises(QueryError, match="not a reference"):
        compile_spec(SCHEMA, QuerySpec("Loan", "", "status"))
    selection = compile_spec(SCHEMA, QuerySpec("Loan", "status = open", "borrower"))
    assert [rule.name for rule in selection.rules] == ["match", "borrower"]
