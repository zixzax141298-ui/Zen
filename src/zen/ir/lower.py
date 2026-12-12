"""Lower a validated Zen AST Program into NC-0 IR."""

from __future__ import annotations

from zen.builtins import BUILTIN_NAMES
from zen.ast.nodes import (
    AssignExpr,
    BinaryExpr,
    BlockStmt,
    CallExpr,
    Expression,
    ExpressionStmt,
    FunctionDecl,
    GroupingExpr,
    IdentifierExpr,
    IfStmt,
    LiteralExpr,
    Program,
    ReturnStmt,
    Statement,
    UnaryExpr,
    VarDecl,
    WhileStmt,
)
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


class LowerError(ValueError):
    """Raised when AST cannot be lowered to the NC-0 IR subset."""


def lower_program(program: Program) -> IrModule:
    if not isinstance(program, Program):
        raise TypeError("lower_program expects a Program AST")

    functions: list[IrFunction] = []
    body: list[IrStmt] = []

    for stmt in program.statements:
        if isinstance(stmt, FunctionDecl):
            functions.append(_lower_function(stmt))
        else:
            body.append(_lower_stmt(stmt))

    return IrModule(functions=tuple(functions), body=tuple(body))


def _lower_function(decl: FunctionDecl) -> IrFunction:
    if not isinstance(decl.body, BlockStmt):
        raise LowerError(f"function '{decl.name}' body must be a block")
    return IrFunction(
        name=decl.name,
        parameters=tuple(decl.parameters),
        body=tuple(_lower_stmt(s) for s in decl.body.statements),
    )


def _lower_stmt(stmt: Statement) -> IrStmt:
    if isinstance(stmt, VarDecl):
        if stmt.type_annotation is not None:
            raise LowerError("typed (Array) declarations are not supported in NC-0")
        init = _lower_expr(stmt.initializer) if stmt.initializer is not None else None
        return IrVarDecl(name=stmt.name, initializer=init, is_const=stmt.is_const)
    if isinstance(stmt, ExpressionStmt):
        return IrExprStmt(expression=_lower_expr(stmt.expression))
    if isinstance(stmt, BlockStmt):
        return IrBlock(statements=tuple(_lower_stmt(s) for s in stmt.statements))
    if isinstance(stmt, IfStmt):
        then_b = stmt.then_branch
        else_b = stmt.else_branch
        if not isinstance(then_b, BlockStmt):
            raise LowerError("if then-branch must be a block")
        then_ir = IrBlock(statements=tuple(_lower_stmt(s) for s in then_b.statements))
        else_ir = None
        if else_b is not None:
            if isinstance(else_b, BlockStmt):
                else_ir = IrBlock(
                    statements=tuple(_lower_stmt(s) for s in else_b.statements)
                )
            elif isinstance(else_b, IfStmt):
                # else-if chain: wrap the nested if as a single-statement block
                else_ir = IrBlock(statements=(_lower_stmt(else_b),))
            else:
                raise LowerError("if else-branch must be a block or if")
        return IrIf(
            condition=_lower_expr(stmt.condition),
            then_branch=then_ir,
            else_branch=else_ir,
        )
    if isinstance(stmt, WhileStmt):
        body = stmt.body
        if not isinstance(body, BlockStmt):
            raise LowerError("while body must be a block")
        return IrWhile(
            condition=_lower_expr(stmt.condition),
            body=IrBlock(statements=tuple(_lower_stmt(s) for s in body.statements)),
        )
    if isinstance(stmt, ReturnStmt):
        value = _lower_expr(stmt.value) if stmt.value is not None else None
        return IrReturn(value=value)
    if isinstance(stmt, FunctionDecl):
        raise LowerError("nested function declarations are not supported in NC-0")
    raise LowerError(f"unsupported statement type: {type(stmt).__name__}")


def _lower_expr(expr: Expression) -> IrExpr:
    if isinstance(expr, LiteralExpr):
        return IrLiteral(value=expr.value)
    if isinstance(expr, IdentifierExpr):
        if expr.name in BUILTIN_NAMES:
            raise LowerError(f"built-in '{expr.name}' is not supported in NC-0")
        return IrName(name=expr.name)
    if isinstance(expr, UnaryExpr):
        return IrUnary(operator=expr.operator, operand=_lower_expr(expr.operand))
    if isinstance(expr, BinaryExpr):
        return IrBinary(
            left=_lower_expr(expr.left),
            operator=expr.operator,
            right=_lower_expr(expr.right),
        )
    if isinstance(expr, GroupingExpr):
        return _lower_expr(expr.expression)
    if isinstance(expr, AssignExpr):
        if not isinstance(expr.target, IdentifierExpr):
            raise LowerError("assignment target must be an identifier in NC-0")
        return IrAssign(name=expr.target.name, value=_lower_expr(expr.value))
    if isinstance(expr, CallExpr):
        if not isinstance(expr.callee, IdentifierExpr):
            raise LowerError(
                "NC-0 only supports direct function calls (identifier callee)"
            )
        if expr.callee.name in BUILTIN_NAMES:
            raise LowerError(f"built-in '{expr.callee.name}' is not supported in NC-0")
        return IrCall(
            callee=expr.callee.name,
            arguments=tuple(_lower_expr(a) for a in expr.arguments),
        )
    raise LowerError(f"unsupported expression type: {type(expr).__name__}")
