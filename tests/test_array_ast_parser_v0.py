"""Acceptance tests for the Array v0 AST/parser/semantic stage."""

import pytest

from zen.ast.nodes import (
    ArrayLiteralExpr, CallExpr, IdentifierExpr, IndexAssignExpr, IndexExpr,
)
from zen.ast.source_span import SourceSpan
from zen.ast.fingerprint import fingerprint_ast
from zen.ast.traversal import iter_child_nodes
from zen.ast.validation import validate_ast
from zen.parser import ParseError, parse
from zen.semantic.analyzer import SemanticAnalyzer


def expression(source):
    return parse(source).statements[0].expression


def test_array_literal_empty_and_heterogeneous():
    empty = expression("[]")
    mixed = expression('[10, "Zen", true, null]')
    assert isinstance(empty, ArrayLiteralExpr)
    assert empty.elements == ()
    assert isinstance(mixed, ArrayLiteralExpr)
    assert len(mixed.elements) == 4
    assert validate_ast(parse('let x = [10, "Zen", true, null]')).is_valid


def test_nested_array_and_newlines():
    expr = expression("[\n [1, 2],\n [3, 4]\n]")
    assert isinstance(expr, ArrayLiteralExpr)
    assert len(expr.elements) == 2
    assert all(isinstance(item, ArrayLiteralExpr) for item in expr.elements)


def test_index_read_and_chained_index():
    expr = expression("matrix[1][0]")
    assert isinstance(expr, IndexExpr)
    assert isinstance(expr.object, IndexExpr)
    assert validate_ast(parse("let x = matrix[1][0]")).is_valid


def test_index_assignment():
    expr = expression("items[1] = 50")
    assert isinstance(expr, IndexAssignExpr)
    assert isinstance(expr.object, IdentifierExpr)


def test_index_assignment_is_right_associative():
    expr = expression("items[0] = other[0] = 7")
    assert isinstance(expr, IndexAssignExpr)
    assert isinstance(expr.value, IndexAssignExpr)


def test_call_and_index_postfix_can_interleave():
    expr = expression("factory()[0](x)[1]")
    assert isinstance(expr, IndexExpr)
    assert isinstance(expr.object, CallExpr)
    assert isinstance(expr.object.callee, IndexExpr)


def test_newlines_inside_index_are_whitespace():
    expr = expression("items[\n 1 + 0\n]")
    assert isinstance(expr, IndexExpr)


@pytest.mark.parametrize("source", [
    "[1,]", "[1 2]", "items[]", "items[1, 2]",
    "(items[0]) = 3", "(items) = 3", "[1] = 2",
])
def test_invalid_array_or_assignment_syntax(source):
    with pytest.raises(ParseError):
        parse(source)


def test_array_and_index_ast_traversal_order():
    expr = expression("[left, right[0]]")
    children = tuple(iter_child_nodes(expr))
    assert len(children) == 2
    assert isinstance(children[1], IndexExpr)
    assert tuple(iter_child_nodes(children[1]))[0].name == "right"


def test_fingerprint_is_deterministic_for_array_ast():
    first = fingerprint_ast(parse("let a = [1, 2]\na[0] = 3"))
    second = fingerprint_ast(parse("let a = [1, 2]\na[0] = 3"))
    assert first == second


def test_semantic_analysis_visits_array_elements_and_index_parts():
    program = parse("let a = [missing]\na[unknown] = rhs")
    diagnostics = SemanticAnalyzer().analyze(program)
    names = {d.symbol for d in diagnostics}
    assert {"missing", "unknown", "rhs"}.issubset(names)


def test_semantic_analysis_accepts_declared_array_binding():
    program = parse("let a = [1, 2]\nlet x = a[0]\na[1] = x")
    assert SemanticAnalyzer().analyze(program) == []


def test_invalid_assignment_target_points_to_assignment_operator():
    source = "(items) = 3"

    with pytest.raises(ParseError) as context:
        parse(source)

    error = context.value
    assert error.message == "Invalid assignment target"
    assert error.line == 1
    assert error.column == 9
    assert error.span == SourceSpan(1, 9, 1, 10)
