"""NC-2 IR optimization pass tests."""

from __future__ import annotations

from zen.ir import (
    IrExprStmt,
    IrIf,
    IrLiteral,
    IrWhile,
    lower_program,
    optimize_module,
)
from zen.parser import parse
from zen.semantic import SemanticAnalyzer


def _lower(src: str):
    prog = parse(src)
    SemanticAnalyzer().analyze_strict(prog)
    return lower_program(prog)


def test_constant_fold_arithmetic():
    module = _lower("1 + 2 * 3")
    optimized, stats = optimize_module(module)
    assert stats.constant_folds >= 1
    assert len(optimized.body) == 1
    stmt = optimized.body[0]
    assert isinstance(stmt, IrExprStmt)
    assert isinstance(stmt.expression, IrLiteral)
    assert stmt.expression.value == 7


def test_constant_fold_unary():
    module = _lower("!false")
    optimized, stats = optimize_module(module)
    assert stats.constant_folds >= 1
    stmt = optimized.body[0]
    assert isinstance(stmt, IrExprStmt)
    assert isinstance(stmt.expression, IrLiteral)
    assert stmt.expression.value is True


def test_short_circuit_fold_and_false():
    module = _lower("false && true")
    optimized, stats = optimize_module(module)
    assert stats.constant_folds >= 1
    stmt = optimized.body[0]
    assert isinstance(stmt, IrExprStmt)
    assert isinstance(stmt.expression, IrLiteral)
    assert stmt.expression.value is False


def test_branch_fold_if_true():
    src = "let x = 0\nif (true) {\n  x = 1\n} else {\n  x = 2\n}\nx"
    module = _lower(src)
    optimized, stats = optimize_module(module)
    assert stats.branch_folds >= 1
    assert not any(isinstance(s, IrIf) for s in optimized.body)


def test_while_false_removed():
    src = "while (false) {\n  1\n}\n0"
    module = _lower(src)
    optimized, stats = optimize_module(module)
    assert stats.branch_folds >= 1
    assert not any(isinstance(s, IrWhile) for s in optimized.body)


def test_dead_pure_expr_stmt_removed_but_tail_kept():
    module = _lower("1 + 2\n3 + 4")
    optimized, stats = optimize_module(module)
    assert stats.dead_stmts_removed >= 1 or stats.constant_folds >= 1
    assert len(optimized.body) >= 1
    tail = optimized.body[-1]
    assert isinstance(tail, IrExprStmt)
    assert isinstance(tail.expression, IrLiteral)
    assert tail.expression.value == 7


def test_optimize_preserves_div_by_zero_as_runtime():
    module = _lower("1 / 0")
    optimized, _stats = optimize_module(module)
    stmt = optimized.body[0]
    assert isinstance(stmt, IrExprStmt)
    assert not (
        isinstance(stmt.expression, IrLiteral)
        and isinstance(stmt.expression.value, (int, float))
    )


def test_compile_pipeline_reports_optimize_stats():
    from zen.compiler import compile_source

    result = compile_source("1 + 2 * 3")
    assert result.optimize_stats is not None
    assert result.optimize_stats.constant_folds >= 1
