"""Tree-walk interpreter for Zen v0.1 — OQ-07 evaluation contract."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from zen.limits import MAX_CALL_DEPTH, MAX_RUNTIME_STEPS, MAX_INTEGER_BITS

from zen.builtins import BUILTIN_ARITY
from zen.ast.nodes import (
    ArrayLiteralExpr,
    IndexAssignExpr,
    IndexExpr,
    TypeNode,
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


class ZenRuntimeError(Exception):
    """Language-level runtime error (not a raw Python exception leak)."""

    def __init__(self, message: str, line: int | None = None) -> None:
        self.line = line
        super().__init__(
            message if line is None else f"{message} (line {line})"
        )


RuntimeError = ZenRuntimeError


class MutationJournal:
    """Records environment mutations while a transaction is active."""

    def __init__(self) -> None:
        self._entries: list[
            tuple[Environment, str, bool, Any, bool]
        ] | None = None

    def begin(self) -> None:
        if self._entries is not None:
            raise ZenRuntimeError(
                "A mutation transaction is already active"
            )
        self._entries = []

    def record(self, env: Environment, name: str) -> None:
        if self._entries is None:
            return

        existed = name in env.values
        previous_value = env.values.get(name)
        was_constant = name in env.constants

        self._entries.append(
            (env, name, existed, previous_value, was_constant)
        )

    def commit(self) -> None:
        if self._entries is None:
            raise ZenRuntimeError(
                "No mutation transaction is active"
            )
        self._entries = None

    def rollback(self) -> None:
        if self._entries is None:
            raise ZenRuntimeError(
                "No mutation transaction is active"
            )

        entries = self._entries
        self._entries = None

        for env, name, existed, previous_value, was_constant in reversed(entries):
            if existed:
                env.values[name] = previous_value
            else:
                env.values.pop(name, None)

            if was_constant:
                env.constants.add(name)
            else:
                env.constants.discard(name)



class ReturnSignal(Exception):
    def __init__(self, value: Any) -> None:
        self.value = value


@dataclass
class Environment:
    parent: Environment | None = None
    values: dict[str, Any] = field(default_factory=dict)
    constants: set[str] = field(default_factory=set)
    journal: MutationJournal | None = field(
        default=None, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if self.journal is None and self.parent is not None:
            self.journal = self.parent.journal

    def define(self, name: str, value: Any, *, is_const: bool = False) -> None:
        if self.journal is not None:
            self.journal.record(self, name)

        self.values[name] = value
        if is_const:
            self.constants.add(name)

    def assign(self, name: str, value: Any) -> None:
        env: Environment | None = self
        while env is not None:
            if name in env.values:
                if name in env.constants:
                    raise ZenRuntimeError(
                        f"Cannot assign to constant '{name}'"
                    )

                if env.journal is not None:
                    env.journal.record(env, name)

                env.values[name] = value
                return
            env = env.parent

        raise ZenRuntimeError(f"Undefined variable '{name}'")

    def get(self, name: str) -> Any:
        env: Environment | None = self
        while env is not None:
            if name in env.values:
                return env.values[name]
            env = env.parent

        raise ZenRuntimeError(f"Undefined variable '{name}'")


@dataclass
class ZenFunction:
    declaration: FunctionDecl
    closure: Environment

    def arity(self) -> int:
        return len(self.declaration.parameters)


def _is_number(value: Any) -> bool:
    return type(value) in (int, float)


def _is_bool(value: Any) -> bool:
    return type(value) is bool


def _raise_integer_size_error(line: int | None = None) -> None:
    raise ZenRuntimeError(
        f"Integer size limit exceeded (maximum {MAX_INTEGER_BITS} bits)",
        line,
    )


def _check_integer_size(
    value: Any,
    line: int | None = None,
) -> Any:
    if type(value) is int and value.bit_length() > MAX_INTEGER_BITS:
        _raise_integer_size_error(line)
    if type(value) is float and not math.isfinite(value):
        raise ZenRuntimeError("Float result must be finite", line)
    return value


def _checked_arithmetic(
    op: str,
    left: Any,
    right: Any,
    line: int | None = None,
) -> Any:
    """Apply a numeric operator without leaking OverflowError or a non-finite float.

    Integer-size failures and division/modulo by zero keep their existing
    messages. A result that is not a finite float becomes ZenRuntimeError.
    """
    try:
        if op == "*":
            if (
                type(left) is int
                and type(right) is int
                and left != 0
                and right != 0
                and left.bit_length() + right.bit_length() - 1
                > MAX_INTEGER_BITS
            ):
                _raise_integer_size_error(line)
            result = left * right
        elif op == "/":
            if right == 0:
                raise ZenRuntimeError("Division by zero")
            result = left / right
        elif op == "%":
            if right == 0:
                raise ZenRuntimeError("Modulo by zero")
            result = left % right
        elif op == "+":
            result = left + right
        elif op == "-":
            result = left - right
        else:
            raise ZenRuntimeError(f"Unknown binary operator '{op}'")
    except OverflowError:
        raise ZenRuntimeError("Float result must be finite", line) from None
    if type(result) is float and not math.isfinite(result):
        raise ZenRuntimeError("Float result must be finite", line)
    return _check_integer_size(result, line)


class HomogeneousViolation(ZenRuntimeError):
    """An Array element does not match the Array's element type.

    Subclasses ZenRuntimeError so the user-facing message is preserved on every
    construction path without a separate mapping step.
    """


@dataclass(frozen=True, slots=True, eq=False, init=False)
class ArrayValue:
    """Immutable homogeneous Array value (Grammar v0.2).

    ``element_key`` is the canonical element type text (e.g. ``Integer`` or
    ``Array<Integer>``). Construction snapshots the supplied iterable into a
    tuple and validates every element. Array operations create replacement
    values; neither the stored elements nor the attributes are mutable through
    ordinary Python attribute access.
    """

    element_key: str
    items: tuple[Any, ...]

    def __init__(
        self,
        element_key: str,
        items: list[Any] | tuple[Any, ...],
    ) -> None:
        immutable_items = tuple(items)
        for item in immutable_items:
            if _runtime_key(item) != element_key:
                raise HomogeneousViolation("Array elements must share one type")
        object.__setattr__(self, "element_key", element_key)
        object.__setattr__(self, "items", immutable_items)

    @property
    def key(self) -> str:
        return f"Array<{self.element_key}>"


def _type_node_key(node: TypeNode) -> str:
    if node.name == "Array":
        return f"Array<{_type_node_key(node.element)}>"
    return node.name


def _runtime_key(value: Any, line: int | None = None) -> str:
    """Return the Zen type key of a runtime value, or fail closed."""
    if isinstance(value, ArrayValue):
        return value.key
    if type(value) is bool:
        return "Boolean"
    if type(value) is int:
        return "Integer"
    if type(value) is float:
        return "Float"
    if type(value) is str:
        return "String"
    raise ZenRuntimeError(
        "Array elements must be Integer, Float, String, Boolean or Array",
        line,
    )


class BuiltinFunction:
    """A reserved Array built-in (length, append, remove). Arguments are evaluated by the caller."""

    __slots__ = ("name", "arity")

    def __init__(self, name: str) -> None:
        self.name = name
        self.arity = BUILTIN_ARITY[name]


def _describe_value(value: Any) -> str:
    """Human-readable type text for a runtime value in an error message."""
    if value is None:
        return "null"
    if isinstance(value, ZenFunction):
        return "function"
    if isinstance(value, ArrayValue):
        return value.key
    if type(value) is bool:
        return "Boolean"
    if type(value) is int:
        return "Integer"
    if type(value) is float:
        return "Float"
    if type(value) is str:
        return "String"
    return type(value).__name__


def _element_key_of(array_key: str) -> str:
    """Return the element key of ``Array<T>``; fail closed if malformed."""
    if (
        not array_key.startswith("Array<")
        or not array_key.endswith(">")
        or len(array_key) <= len("Array<>")
    ):
        raise ZenRuntimeError(f"Malformed array type key: {array_key!r}")
    return array_key[len("Array<"):-1]


def _is_primitive(value: Any) -> bool:
    return type(value) in (int, float, bool, str) or value is None


def _primitive_equal(left: Any, right: Any) -> bool:
    """OQ-07: same-type primitive equality only; no function/object equality."""
    if not _is_primitive(left) or not _is_primitive(right):
        raise ZenRuntimeError(
            "Equality is only defined for primitive values"
        )
    if type(left) is not type(right):
        return False
    return left == right


class Interpreter:
    def __init__(self) -> None:
        self._mutation_journal = MutationJournal()
        self.globals = Environment(journal=self._mutation_journal)
        self.env = self.globals
        self._runtime_steps = 0
        self._call_depth = 0
        for name in BUILTIN_ARITY:
            self.globals.define(name, BuiltinFunction(name), is_const=True)

    def _check_not_constant(self, name: str, line: int | None) -> None:
        env: Environment | None = self.env
        while env is not None:
            if name in env.values:
                if name in env.constants:
                    raise ZenRuntimeError(f"Cannot assign to constant '{name}'", line)
                return
            env = env.parent

    def _evaluate_index_assign(self, expr: IndexAssignExpr, line: int | None) -> Any:
        chain: list[Expression] = []
        node: Expression = expr.target
        while isinstance(node, IndexExpr):
            chain.append(node.index)
            node = node.target
        chain.reverse()  # root-first
        if not isinstance(node, IdentifierExpr):
            raise ZenRuntimeError("Invalid index assignment target", line)
        name = node.name
        self._check_not_constant(name, line)
        root = self.env.get(name)

        # Left-to-right: each index is evaluated and checked before the next,
        # matching read order (IndexExpr evaluates its target first).
        indices: list[int] = []
        containers: list[ArrayValue] = []
        current: Any = root
        for ix in chain:
            if not isinstance(current, ArrayValue):
                raise ZenRuntimeError("Cannot index a non-array value", line)
            idx = self._evaluate(ix)
            if type(idx) is not int:
                raise ZenRuntimeError("Array index must be an Integer", line)
            if idx < 0 or idx >= len(current.items):
                raise ZenRuntimeError("Array index out of bounds", line)
            indices.append(idx)
            containers.append(current)
            current = current.items[idx]

        target_container = containers[-1]
        value = self._evaluate_expected(expr.value, target_container.element_key)

        # Copy-on-write: rebuild the path from the element up to the root.
        new_child: Any = value
        for depth in reversed(range(len(indices))):
            container = containers[depth]
            items = list(container.items)
            items[indices[depth]] = new_child
            new_child = ArrayValue(container.element_key, items)
        self.env.assign(name, new_child)
        return value

    def _call_builtin(self, fn: BuiltinFunction, arguments: tuple, line: int | None) -> Any:
        if len(arguments) != fn.arity:
            raise ZenRuntimeError(
                f"Expected {fn.arity} arguments but got {len(arguments)}", line
            )
        if fn.name == "length":
            arr = self._evaluate(arguments[0])
            if not isinstance(arr, ArrayValue):
                raise ZenRuntimeError("length() expects an Array", line)
            return len(arr.items)
        arr = self._evaluate(arguments[0])
        if not isinstance(arr, ArrayValue):
            raise ZenRuntimeError(f"{fn.name}() expects an Array", line)
        if fn.name == "append":
            value = self._evaluate_expected(arguments[1], arr.element_key)
            return ArrayValue(arr.element_key, [*arr.items, value])
        # remove
        index = self._evaluate(arguments[1])
        if type(index) is not int:
            raise ZenRuntimeError("remove() index must be an Integer", line)
        if index < 0 or index >= len(arr.items):
            raise ZenRuntimeError("Array index out of bounds", line)
        return ArrayValue(arr.element_key, arr.items[:index] + arr.items[index + 1:])

    def begin_transaction(self) -> None:
        self._mutation_journal.begin()

    def commit_transaction(self) -> None:
        self._mutation_journal.commit()

    def rollback_transaction(self) -> None:
        self._mutation_journal.rollback()

    def _tick(self, line: int | None = None) -> None:
        self._runtime_steps += 1
        if self._runtime_steps > MAX_RUNTIME_STEPS:
            raise ZenRuntimeError("Runtime step limit exceeded", line)

    def interpret(self, program: Program) -> Any:
        self._runtime_steps = 0
        self._call_depth = 0
        result: Any = None
        for stmt in program.statements:
            result = self._execute(stmt)
        return result

    def _execute(self, stmt: Statement) -> Any:
        span = getattr(stmt, "span", None)
        self._tick(span.start_line if span else None)
        if isinstance(stmt, VarDecl):
            value = None
            if stmt.initializer is not None:
                if isinstance(stmt.type_annotation, TypeNode):
                    value = self._evaluate_expected(
                        stmt.initializer,
                        _type_node_key(stmt.type_annotation),
                    )
                else:
                    value = self._evaluate(stmt.initializer)
            self.env.define(stmt.name, value, is_const=stmt.is_const)
            return None
        if isinstance(stmt, FunctionDecl):
            fn = ZenFunction(stmt, self.env)
            self.env.define(stmt.name, fn)
            return None
        if isinstance(stmt, ExpressionStmt):
            return self._evaluate(stmt.expression)
        if isinstance(stmt, BlockStmt):
            return self._execute_block(stmt, Environment(parent=self.env))
        if isinstance(stmt, IfStmt):
            cond = self._evaluate(stmt.condition)
            if not _is_bool(cond):
                line = stmt.condition.span.start_line if stmt.condition.span else None
                raise ZenRuntimeError("if condition must be a Boolean", line)
            if cond is True:
                return self._execute(stmt.then_branch)
            if stmt.else_branch is not None:
                return self._execute(stmt.else_branch)
            return None
        if isinstance(stmt, WhileStmt):
            result = None
            while True:
                cond = self._evaluate(stmt.condition)
                if not _is_bool(cond):
                    line = (
                        stmt.condition.span.start_line
                        if stmt.condition.span
                        else None
                    )
                    raise ZenRuntimeError(
                        "while condition must be a Boolean", line
                    )
                if cond is not True:
                    break
                result = self._execute(stmt.body)
            return result
        if isinstance(stmt, ReturnStmt):
            value = None
            if stmt.value is not None:
                value = self._evaluate(stmt.value)
            raise ReturnSignal(value)
        return None

    def _execute_block(self, block: BlockStmt, env: Environment) -> Any:
        previous = self.env
        self.env = env
        result: Any = None
        try:
            for s in block.statements:
                result = self._execute(s)
        finally:
            self.env = previous
        return result

    def _evaluate(self, expr: Expression) -> Any:
        span = getattr(expr, "span", None)
        self._tick(span.start_line if span else None)
        if isinstance(expr, LiteralExpr):
            return _check_integer_size(
                expr.value, span.start_line if span else None
            )
        if isinstance(expr, IdentifierExpr):
            return _check_integer_size(
                self.env.get(expr.name),
                span.start_line if span else None,
            )
        if isinstance(expr, ArrayLiteralExpr):
            if not expr.elements:
                raise ZenRuntimeError(
                    "Empty array literal requires an Array<T> type context",
                    span.start_line if span else None,
                )
            items = [self._evaluate(e) for e in expr.elements]
            key = _runtime_key(items[0], span.start_line if span else None)
            for item in items:
                if _runtime_key(item, span.start_line if span else None) != key:
                    raise ZenRuntimeError(
                        "Array elements must share one type",
                        span.start_line if span else None,
                    )
            return ArrayValue(key, items)
        if isinstance(expr, IndexExpr):
            target = self._evaluate(expr.target)
            index = self._evaluate(expr.index)
            line = span.start_line if span else None
            if not isinstance(target, ArrayValue):
                raise ZenRuntimeError("Cannot index a non-array value", line)
            if type(index) is not int:
                raise ZenRuntimeError("Array index must be an Integer", line)
            if index < 0 or index >= len(target.items):
                raise ZenRuntimeError("Array index out of bounds", line)
            return target.items[index]
        if isinstance(expr, AssignExpr):
            if isinstance(expr.target, IdentifierExpr):
                name = expr.target.name
                line = span.start_line if span else None
                old = self.env.get(name)
                if isinstance(old, ArrayValue):
                    # Declared Array type is fixed: the new value must be an
                    # Array of the same element type (also types `[]`).
                    value = self._evaluate_expected(expr.value, old.key)
                else:
                    value = _check_integer_size(
                        self._evaluate(expr.value),
                        line,
                    )
                self.env.assign(name, value)
                return value
            value = _check_integer_size(
                self._evaluate(expr.value),
                span.start_line if span else None,
            )
            return value
        if isinstance(expr, GroupingExpr):
            return self._evaluate(expr.expression)
        if isinstance(expr, UnaryExpr):
            operand = self._evaluate(expr.operand)
            if expr.operator == "!":
                if not _is_bool(operand):
                    raise ZenRuntimeError(
                        "Operand of '!' must be a Boolean",
                        expr.span.start_line if expr.span else None,
                    )
                return not operand
            if expr.operator == "-":
                if not _is_number(operand):
                    raise ZenRuntimeError(
                        "Operand of unary '-' must be a number",
                        expr.span.start_line if expr.span else None,
                    )
                return _check_integer_size(
                    -operand, span.start_line if span else None
                )
            raise ZenRuntimeError(f"Unknown unary operator '{expr.operator}'")
        if isinstance(expr, BinaryExpr):
            op = expr.operator
            if op == "&&":
                left = self._evaluate(expr.left)
                if not _is_bool(left):
                    raise ZenRuntimeError(
                        "Operands of '&&' must be Boolean",
                        expr.span.start_line if expr.span else None,
                    )
                if left is False:
                    return False
                right = self._evaluate(expr.right)
                if not _is_bool(right):
                    raise ZenRuntimeError(
                        "Operands of '&&' must be Boolean",
                        expr.span.start_line if expr.span else None,
                    )
                return right
            if op == "||":
                left = self._evaluate(expr.left)
                if not _is_bool(left):
                    raise ZenRuntimeError(
                        "Operands of '||' must be Boolean",
                        expr.span.start_line if expr.span else None,
                    )
                if left is True:
                    return True
                right = self._evaluate(expr.right)
                if not _is_bool(right):
                    raise ZenRuntimeError(
                        "Operands of '||' must be Boolean",
                        expr.span.start_line if expr.span else None,
                    )
                return right
            left = self._evaluate(expr.left)
            right = self._evaluate(expr.right)
            if op == "+":
                if _is_number(left) and _is_number(right):
                    return _checked_arithmetic(
                        "+",
                        left,
                        right,
                        span.start_line if span else None,
                    )
                raise ZenRuntimeError(
                    "Operands of '+' must be numbers"
                )
            if op in ("-", "*", "/", "%"):
                if not _is_number(left) or not _is_number(right):
                    raise ZenRuntimeError(
                        f"Operands of '{op}' must be numbers"
                    )
                return _checked_arithmetic(
                    op,
                    left,
                    right,
                    span.start_line if span else None,
                )
            if op in ("<", "<=", ">", ">="):
                if not _is_number(left) or not _is_number(right):
                    raise ZenRuntimeError(
                        f"Operands of '{op}' must be numbers"
                    )
                if op == "<":
                    return left < right
                if op == "<=":
                    return left <= right
                if op == ">":
                    return left > right
                return left >= right
            if op == "==":
                return _primitive_equal(left, right)
            if op == "!=":
                return not _primitive_equal(left, right)
            raise ZenRuntimeError(f"Unknown binary operator '{op}'")
        if isinstance(expr, IndexAssignExpr):
            return self._evaluate_index_assign(
                expr, span.start_line if span else None
            )
        if isinstance(expr, CallExpr):
            callee = self._evaluate(expr.callee)
            if isinstance(callee, BuiltinFunction):
                return self._call_builtin(
                    callee, expr.arguments, span.start_line if span else None
                )
            args = [self._evaluate(a) for a in expr.arguments]
            if not isinstance(callee, ZenFunction):
                raise ZenRuntimeError("Can only call functions")
            if len(args) != callee.arity():
                raise ZenRuntimeError(
                    f"Expected {callee.arity()} arguments but got {len(args)}"
                )
            return self._call(callee, args)
        raise ZenRuntimeError(
            f"Unsupported expression type: {type(expr).__name__}"
        )

    def _evaluate_expected(self, expr: Expression, key: str) -> Any:
        """Evaluate ``expr`` in a context expecting type ``key`` (v0.2)."""
        span = getattr(expr, "span", None)
        line = span.start_line if span else None
        if isinstance(expr, ArrayLiteralExpr):
            if not key.startswith("Array<"):
                raise ZenRuntimeError(
                    f"Array literal does not match {key}",
                    line,
                )
            element_key = _element_key_of(key)
            self._tick(line)
            items = [self._evaluate_expected(e, element_key) for e in expr.elements]
            return ArrayValue(element_key, items)
        value = self._evaluate(expr)
        if isinstance(value, ArrayValue) and value.key == key:
            return value
        if _describe_value(value) != key:
            raise ZenRuntimeError(
                f"Value of type {_describe_value(value)} does not match {key}",
                line,
            )
        return value

    def _call(self, fn: ZenFunction, args: list[Any]) -> Any:
        if self._call_depth >= MAX_CALL_DEPTH:
            raise ZenRuntimeError("Maximum function call depth exceeded")

        self._call_depth += 1
        try:
            env = Environment(parent=fn.closure)
            for name, value in zip(fn.declaration.parameters, args):
                env.define(name, value)
            try:
                self._execute_block(fn.declaration.body, env)
            except ReturnSignal as ret:
                return ret.value
            return None
        finally:
            self._call_depth -= 1


def interpret(program: Program) -> Any:
    try:
        return Interpreter().interpret(program)
    except ReturnSignal:
        raise ZenRuntimeError("'return' used outside of a function") from None
