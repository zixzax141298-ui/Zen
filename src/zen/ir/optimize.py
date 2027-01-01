"""NC-2 IR optimization passes.

Conservative, semantics-preserving transforms on the NC-0 IR subset:

1. Constant folding of pure literal expressions
2. Boolean short-circuit simplification when the left operand is a bool literal
3. Branch folding for ``if`` / ``while`` with literal conditions
4. Dead pure expression-statement elimination (non-result positions only)

These passes do not claim production optimizer quality.
"""

from __future__ import annotations

from dataclasses import dataclass

from zen.ir.nodes import (
    IrAssign,
    IrBinary,
    IrBlock,
    IrCall,
    IrExpr,
    IrExprStmt,
    IrFunction,
    IrIf,
    IrLiteral,
    IrModule,
    IrName,
    IrReturn,
    IrStmt,
    IrUnary,
    IrVarDecl,
    IrWhile,
)


@dataclass(frozen=True, slots=True)
class OptimizeStats:
    """Counts of local rewrites applied in one optimize_module run."""

    constant_folds: int = 0
    branch_folds: int = 0
    dead_stmts_removed: int = 0


def optimize_module(module: IrModule) -> tuple[IrModule, OptimizeStats]:
    """Run NC-2 optimization passes and return the rewritten module + stats."""
    if not isinstance(module, IrModule):
        raise TypeError("optimize_module expects an IrModule")

    stats = _Stats()
    functions = tuple(_opt_function(fn, stats) for fn in module.functions)
    body = _opt_stmt_list(module.body, stats, preserve_tail_value=True)
    optimized = IrModule(functions=functions, body=body)
    return optimized, OptimizeStats(
        constant_folds=stats.constant_folds,
        branch_folds=stats.branch_folds,
        dead_stmts_removed=stats.dead_stmts_removed,
    )


class _Stats:
    __slots__ = ("branch_folds", "constant_folds", "dead_stmts_removed")

    def __init__(self) -> None:
        self.constant_folds = 0
        self.branch_folds = 0
        self.dead_stmts_removed = 0


def _opt_function(fn: IrFunction, stats: _Stats) -> IrFunction:
    return IrFunction(
        name=fn.name,
        parameters=fn.parameters,
        body=_opt_stmt_list(fn.body, stats, preserve_tail_value=False),
    )


def _opt_stmt_list(
    stmts: tuple[IrStmt, ...],
    stats: _Stats,
    *,
    preserve_tail_value: bool,
) -> tuple[IrStmt, ...]:
    rewritten = [_opt_stmt(s, stats) for s in stmts]
    kept: list[IrStmt] = []
    last_index = len(rewritten) - 1
    for i, stmt in enumerate(rewritten):
        is_tail = preserve_tail_value and i == last_index
        if (
            not is_tail
            and isinstance(stmt, IrExprStmt)
            and _is_pure_expr(stmt.expression)
        ):
            stats.dead_stmts_removed += 1
            continue
        kept.append(stmt)
    return tuple(kept)


def _opt_stmt(stmt: IrStmt, stats: _Stats) -> IrStmt:
    if isinstance(stmt, IrVarDecl):
        init = _opt_expr(stmt.initializer, stats) if stmt.initializer else None
        return IrVarDecl(name=stmt.name, initializer=init, is_const=stmt.is_const)
    if isinstance(stmt, IrExprStmt):
        return IrExprStmt(expression=_opt_expr(stmt.expression, stats))
    if isinstance(stmt, IrBlock):
        return IrBlock(
            statements=_opt_stmt_list(stmt.statements, stats, preserve_tail_value=False)
        )
    if isinstance(stmt, IrIf):
        cond = _opt_expr(stmt.condition, stats)
        then_b = IrBlock(
            statements=_opt_stmt_list(
                stmt.then_branch.statements, stats, preserve_tail_value=False
            )
        )
        else_b = None
        if stmt.else_branch is not None:
            else_b = IrBlock(
                statements=_opt_stmt_list(
                    stmt.else_branch.statements, stats, preserve_tail_value=False
                )
            )
        if isinstance(cond, IrLiteral) and type(cond.value) is bool:
            stats.branch_folds += 1
            if cond.value is True:
                return then_b
            if else_b is not None:
                return else_b
            return IrBlock(statements=())
        return IrIf(condition=cond, then_branch=then_b, else_branch=else_b)
    if isinstance(stmt, IrWhile):
        cond = _opt_expr(stmt.condition, stats)
        body = IrBlock(
            statements=_opt_stmt_list(
                stmt.body.statements, stats, preserve_tail_value=False
            )
        )
        if isinstance(cond, IrLiteral) and cond.value is False:
            stats.branch_folds += 1
            return IrBlock(statements=())
        return IrWhile(condition=cond, body=body)
    if isinstance(stmt, IrReturn):
        value = _opt_expr(stmt.value, stats) if stmt.value is not None else None
        return IrReturn(value=value)
    return stmt


def _opt_expr(expr: IrExpr, stats: _Stats) -> IrExpr:
    if isinstance(expr, IrLiteral):
        return expr
    if isinstance(expr, IrName):
        return expr
    if isinstance(expr, IrUnary):
        operand = _opt_expr(expr.operand, stats)
        folded = _fold_unary(expr.operator, operand)
        if folded is not None:
            stats.constant_folds += 1
            return folded
        return IrUnary(operator=expr.operator, operand=operand)
    if isinstance(expr, IrBinary):
        left = _opt_expr(expr.left, stats)
        if (
            expr.operator == "&&"
            and isinstance(left, IrLiteral)
            and type(left.value) is bool
        ):
            stats.constant_folds += 1
            if left.value is False:
                return IrLiteral(value=False)
            right = _opt_expr(expr.right, stats)
            return right
        if (
            expr.operator == "||"
            and isinstance(left, IrLiteral)
            and type(left.value) is bool
        ):
            stats.constant_folds += 1
            if left.value is True:
                return IrLiteral(value=True)
            right = _opt_expr(expr.right, stats)
            return right
        right = _opt_expr(expr.right, stats)
        folded = _fold_binary(expr.operator, left, right)
        if folded is not None:
            stats.constant_folds += 1
            return folded
        return IrBinary(left=left, operator=expr.operator, right=right)
    if isinstance(expr, IrAssign):
        return IrAssign(name=expr.name, value=_opt_expr(expr.value, stats))
    if isinstance(expr, IrCall):
        args = tuple(_opt_expr(a, stats) for a in expr.arguments)
        return IrCall(callee=expr.callee, arguments=args)
    return expr


def _is_pure_expr(expr: IrExpr) -> bool:
    if isinstance(expr, IrLiteral):
        return True
    if isinstance(expr, IrName):
        return True
    if isinstance(expr, IrUnary):
        return _is_pure_expr(expr.operand)
    if isinstance(expr, IrBinary):
        return _is_pure_expr(expr.left) and _is_pure_expr(expr.right)
    return False


def _fold_unary(op: str, operand: IrExpr) -> IrLiteral | None:
    if not isinstance(operand, IrLiteral):
        return None
    v = operand.value
    if op == "!" and type(v) is bool:
        return IrLiteral(value=not v)
    if op == "-":
        if type(v) is int:
            return IrLiteral(value=-v)
        if type(v) is float:
            return IrLiteral(value=-v)
    return None


def _fold_binary(op: str, left: IrExpr, right: IrExpr) -> IrLiteral | None:
    if not isinstance(left, IrLiteral) or not isinstance(right, IrLiteral):
        return None
    lv, rv = left.value, right.value

    if op in ("&&", "||"):
        if type(lv) is bool and type(rv) is bool:
            if op == "&&":
                return IrLiteral(value=lv and rv)
            return IrLiteral(value=lv or rv)
        return None

    if op in ("==", "!="):
        if type(lv) is not type(rv):
            eq = False
        else:
            eq = lv == rv
        return IrLiteral(value=eq if op == "==" else not eq)

    if op in ("+", "-", "*", "/", "%", "<", "<=", ">", ">="):
        if not isinstance(lv, (int, float)) or not isinstance(rv, (int, float)):
            return None
        if op == "+":
            return IrLiteral(value=lv + rv)
        if op == "-":
            return IrLiteral(value=lv - rv)
        if op == "*":
            return IrLiteral(value=lv * rv)
        if op == "/":
            if rv == 0:
                return None
            return IrLiteral(value=lv / rv)
        if op == "%":
            if type(lv) is not int or type(rv) is not int or rv == 0:
                return None
            return IrLiteral(value=lv % rv)
        if op == "<":
            return IrLiteral(value=lv < rv)
        if op == "<=":
            return IrLiteral(value=lv <= rv)
        if op == ">":
            return IrLiteral(value=lv > rv)
        if op == ">=":
            return IrLiteral(value=lv >= rv)
    return None
