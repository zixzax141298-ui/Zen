"""Semantic analyzer — OQ-01..OQ-09 with symbol-identity definite assignment."""
from __future__ import annotations

from zen.ast.nodes import (
    ArrayLiteralExpr,
    AssignExpr,
    BinaryExpr,
    BlockStmt,
    CallExpr,
    IndexAssignExpr,
    IndexExpr,
    TypeNode,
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
from zen.ast.source_span import SourceSpan

from .diagnostics import (
    ZSS_S001_UNDEFINED,
    ZSS_S002_DUPLICATE,
    ZSS_S003_UNINITIALIZED,
    ZSS_S004_CONST_ASSIGN,
    ZSS_S006_ARITY,
    ZSS_S007_DUP_PARAM,
    ZSS_S008_RETURN_OUTSIDE,
    ZSS_S020_AMBIGUOUS_ARRAY,
    ZSS_S021_ARRAY_ELEMENT,
    ZSS_S022_ARRAY_TYPE,
    ZSS_S023_INDEX_NON_ARRAY,
    ZSS_S024_INDEX_TYPE,
    ZSS_S025_RESERVED_NAME,
    ZSS_S026_BUILTIN_ARG,
    SemanticDiagnostic,
    SemanticError,
    SemanticSeverity,
)
from zen.builtins import BUILTIN_ARITY, BUILTIN_NAMES

from .scope import Scope, Symbol, SymbolKind


class SemanticAnalyzer:
    def _check_reserved_name(self, name: str, span) -> bool:
        """Report ZSS-S025 when *name* is a protected built-in name.

        The message is an explicit English contract: it always states that
        the name is reserved and always includes the symbol, so tooling can
        assert on it. Returns True when the name is reserved.
        """
        if name not in BUILTIN_NAMES:
            return False
        self._error(
            ZSS_S025_RESERVED_NAME,
            f"'{name}' is a reserved built-in name and cannot be used "
            f"as a variable, function, or parameter name",
            span,
            symbol=name,
        )
        return True

    def __init__(self) -> None:
        self.diagnostics: list[SemanticDiagnostic] = []
        self._scope = Scope()
        # Definite assignment tracks Symbol object identity, not bare names.
        self._initialized: set[int] = set()
        self._source_id = None

    def analyze(self, program: Program) -> list[SemanticDiagnostic]:
        self.diagnostics.clear()
        self._scope = Scope()
        for name, arity in BUILTIN_ARITY.items():
            self._scope.define(
                Symbol(
                    name=name,
                    kind=SymbolKind.FUNCTION,
                    span=None,
                    initialized=True,
                    arity=arity,
                )
            )
        self._initialized = set()
        self._source_id = getattr(program, "source_id", None)
        for stmt in program.statements:
            self._statement(stmt)
        self.diagnostics.sort(
            key=lambda d: (
                d.span.start_line if d.span else 0,
                d.span.start_column if d.span else 0,
                d.code,
            )
        )
        return list(self.diagnostics)

    def analyze_strict(self, program: Program) -> None:
        for d in self.analyze(program):
            if d.severity is SemanticSeverity.ERROR:
                raise SemanticError(d.message, d)

    def _statement(self, stmt: Statement) -> None:
        if isinstance(stmt, VarDecl):
            self._var_decl(stmt)
        elif isinstance(stmt, FunctionDecl):
            self._function_decl(stmt)
        elif isinstance(stmt, IfStmt):
            self._if_stmt(stmt)
        elif isinstance(stmt, WhileStmt):
            self._while_stmt(stmt)
        elif isinstance(stmt, ReturnStmt):
            self._return_stmt(stmt)
        elif isinstance(stmt, ExpressionStmt):
            self._expression(stmt.expression)
        elif isinstance(stmt, BlockStmt):
            self._block(stmt)

    def _var_decl(self, node: VarDecl) -> None:
        kind = SymbolKind.CONSTANT if node.is_const else SymbolKind.VARIABLE
        if self._check_reserved_name(node.name, node.span):
            # Reserved name is never bound; still analyze the initializer so
            # its own diagnostics are not hidden behind ZSS-S025.
            if node.initializer is not None:
                self._static_type(node.initializer, None)
            return
        declared = (
            type_key(node.type_annotation)
            if isinstance(node.type_annotation, TypeNode)
            else None
        )
        static_type = declared
        if node.initializer is not None:
            init_type = self._static_type(node.initializer, declared)
            if declared is not None:
                if init_type is not None and init_type != declared:
                    self._error(
                        ZSS_S022_ARRAY_TYPE,
                        f"Initializer of type {init_type} does not match "
                        f"declared type {declared}",
                        node.span,
                        symbol=node.name,
                    )
            elif init_type is not None and _is_array_key(init_type):
                static_type = init_type
            else:
                static_type = None
        symbol = Symbol(
            name=node.name,
            kind=kind,
            span=node.span,
            initialized=node.initializer is not None,
            static_type=static_type,
        )
        existing = self._scope.resolve_local(node.name)
        if existing is not None:
            related = existing.span if isinstance(existing.span, SourceSpan) else None
            self._error(
                ZSS_S002_DUPLICATE,
                f"Duplicate declaration of '{node.name}' in the same scope",
                node.span,
                symbol=node.name,
                related=related,
            )
            return
        self._scope.define(symbol)
        if node.initializer is not None:
            self._initialized.add(id(symbol))

    def _function_decl(self, node: FunctionDecl) -> None:
        reserved = self._check_reserved_name(node.name, node.span)
        symbol = Symbol(
            name=node.name,
            kind=SymbolKind.FUNCTION,
            span=node.span,
            arity=len(node.parameters),
            initialized=True,
        )
        existing = None
        if not reserved:
            # A reserved name is never bound as a user function; the body is
            # still analyzed below so other diagnostics remain visible.
            existing = self._scope.resolve_local(node.name)
            if existing is not None:
                related = (
                    existing.span if isinstance(existing.span, SourceSpan) else None
                )
                self._error(
                    ZSS_S002_DUPLICATE,
                    f"Duplicate declaration of '{node.name}' in the same scope",
                    node.span,
                    symbol=node.name,
                    related=related,
                )
            else:
                self._scope.define(symbol)
                self._initialized.add(id(symbol))

        fn_scope = Scope(parent=self._scope, is_function=True)
        prev_scope = self._scope
        prev_init = set(self._initialized)
        self._scope = fn_scope
        self._initialized = set(prev_init)
        if existing is None and not reserved:
            self._initialized.add(id(symbol))

        seen: set[str] = set()
        for i, param in enumerate(node.parameters):
            pspan = (
                node.parameter_spans[i]
                if i < len(node.parameter_spans)
                else node.span
            )
            self._check_reserved_name(param, pspan)
            if param in seen:
                self._error(
                    ZSS_S007_DUP_PARAM,
                    f"Duplicate parameter name '{param}'",
                    pspan,
                    symbol=param,
                )
            seen.add(param)
            psym = Symbol(
                name=param,
                kind=SymbolKind.PARAMETER,
                span=pspan,
                initialized=True,
            )
            fn_scope.define(psym)
            self._initialized.add(id(psym))

        self._block(node.body)
        self._scope = prev_scope
        self._initialized = prev_init

    def _if_stmt(self, node: IfStmt) -> None:
        self._expression(node.condition)
        saved = set(self._initialized)
        self._block(node.then_branch)
        then_init = set(self._initialized)
        if node.else_branch is not None:
            self._initialized = set(saved)
            if isinstance(node.else_branch, IfStmt):
                self._if_stmt(node.else_branch)
            else:
                self._block(node.else_branch)
            self._initialized = then_init & set(self._initialized)
        else:
            self._initialized = saved

    def _while_stmt(self, node: WhileStmt) -> None:
        self._expression(node.condition)
        saved = set(self._initialized)
        self._block(node.body)
        self._initialized = saved

    def _return_stmt(self, node: ReturnStmt) -> None:
        if not self._scope.in_function():
            self._error(
                ZSS_S008_RETURN_OUTSIDE,
                "'return' is not allowed outside a function",
                node.span,
            )
        if node.value is not None:
            self._expression(node.value)

    def _block(self, node: BlockStmt) -> None:
        prev = self._scope
        self._scope = Scope(parent=self._scope, is_function=False)
        for stmt in node.statements:
            self._statement(stmt)
        self._scope = prev

    def _expression(self, expr: Expression) -> None:
        if isinstance(expr, LiteralExpr):
            return
        if isinstance(expr, IdentifierExpr):
            sym = self._scope.resolve(expr.name)
            if sym is None:
                self._error(
                    ZSS_S001_UNDEFINED,
                    f"Undefined identifier '{expr.name}'",
                    expr.span,
                    symbol=expr.name,
                )
            elif sym.kind is SymbolKind.VARIABLE and id(sym) not in self._initialized:
                self._error(
                    ZSS_S003_UNINITIALIZED,
                    f"Variable '{expr.name}' may be read before initialization",
                    expr.span,
                    symbol=expr.name,
                )
            return
        if isinstance(expr, AssignExpr):
            if isinstance(expr.target, IdentifierExpr):
                name = expr.target.name
                sym = self._scope.resolve(name)
                if sym is None:
                    self._error(
                        ZSS_S001_UNDEFINED,
                        f"Undefined identifier '{name}'",
                        expr.target.span,
                        symbol=name,
                    )
                elif sym.kind is SymbolKind.CONSTANT:
                    related = (
                        sym.span if isinstance(sym.span, SourceSpan) else None
                    )
                    self._error(
                        ZSS_S004_CONST_ASSIGN,
                        f"Cannot assign to constant '{name}'",
                        expr.span,
                        symbol=name,
                        related=related,
                    )
                elif sym.kind is SymbolKind.FUNCTION:
                    self._error(
                        ZSS_S004_CONST_ASSIGN,
                        f"Cannot assign to function '{name}'",
                        expr.span,
                        symbol=name,
                    )
                expected = sym.static_type if sym is not None else None
                value_type = self._static_type(expr.value, expected)
                if (
                    expected is not None
                    and value_type is not None
                    and value_type != expected
                ):
                    self._error(
                        ZSS_S022_ARRAY_TYPE,
                        f"Cannot assign value of type {value_type} to "
                        f"'{name}' of type {expected}",
                        expr.span,
                        symbol=name,
                    )
                if sym is not None and sym.kind is SymbolKind.VARIABLE:
                    self._initialized.add(id(sym))
            else:
                self._expression(expr.value)
            return
        if isinstance(expr, (ArrayLiteralExpr, IndexExpr)):
            self._static_type(expr, None)
            return
        if isinstance(expr, IndexAssignExpr):
            self._index_assign(expr)
            return
        if isinstance(expr, BinaryExpr):
            self._expression(expr.left)
            self._expression(expr.right)
            return
        if isinstance(expr, UnaryExpr):
            self._expression(expr.operand)
            return
        if isinstance(expr, CallExpr) and _is_builtin_call(expr):
            self._static_type(expr, None)
            return
        if isinstance(expr, CallExpr):
            callee = expr.callee
            # Resolve the callee expression first. This preserves undefined-name
            # and definite-initialization diagnostics for dynamic function values.
            self._expression(callee)
            if isinstance(callee, IdentifierExpr):
                sym = self._scope.resolve(callee.name)
                if (
                    sym is not None
                    and sym.kind is SymbolKind.FUNCTION
                    and sym.arity is not None
                    and len(expr.arguments) != sym.arity
                ):
                    self._error(
                        ZSS_S006_ARITY,
                        f"Function '{callee.name}' expects {sym.arity} "
                        f"argument(s) but got {len(expr.arguments)}",
                        expr.span,
                        symbol=callee.name,
                    )
            for arg in expr.arguments:
                self._expression(arg)
            return
        if isinstance(expr, GroupingExpr):
            self._expression(expr.expression)

    def _static_type(self, expr: Expression, expected: str | None) -> str | None:
        """Walk ``expr`` (emitting diagnostics) and return its static type key.

        Returns None when the type is not statically known; such values are
        checked at runtime. ``expected`` is the contextual Array type, used to
        type empty literals and check elements.
        """

        if isinstance(expr, LiteralExpr):
            value = expr.value
            if type(value) is bool:
                return "Boolean"
            if type(value) is int:
                return "Integer"
            if type(value) is float:
                return "Float"
            if type(value) is str:
                return "String"
            return None
        if isinstance(expr, GroupingExpr):
            return self._static_type(expr.expression, expected)
        if isinstance(expr, CallExpr) and _is_builtin_call(expr):
            return self._builtin_call(expr)
        if isinstance(expr, IdentifierExpr):
            self._expression(expr)
            sym = self._scope.resolve(expr.name)
            return sym.static_type if sym is not None else None
        if isinstance(expr, IndexExpr):
            target_type = self._static_type(expr.target, None)
            index_type = self._static_type(expr.index, None)
            if index_type is not None and index_type != "Integer":
                self._error(
                    ZSS_S024_INDEX_TYPE,
                    f"Array index must be Integer, got {index_type}",
                    expr.index.span,
                )
            if target_type is None:
                return None
            if not _is_array_key(target_type):
                self._error(
                    ZSS_S023_INDEX_NON_ARRAY,
                    f"Cannot index value of type {target_type}",
                    expr.span,
                )
                return None
            return _element_key(target_type)
        if isinstance(expr, ArrayLiteralExpr):
            element_expected = (
                _element_key(expected) if expected and _is_array_key(expected) else None
            )
            if not expr.elements:
                if element_expected is None:
                    self._error(
                        ZSS_S020_AMBIGUOUS_ARRAY,
                        "Empty array literal requires an Array<T> type annotation",
                        expr.span,
                    )
                    return None
                return f"Array<{element_expected}>"
            keys = [self._static_type(e, element_expected) for e in expr.elements]
            if element_expected is not None:
                for key in keys:
                    if key is not None and key != element_expected:
                        self._error(
                            ZSS_S021_ARRAY_ELEMENT,
                            f"Array element of type {key} does not match "
                            f"Array<{element_expected}>",
                            expr.span,
                        )
                        break
                return f"Array<{element_expected}>"
            known = {key for key in keys if key is not None}
            if len(known) > 1:
                self._error(
                    ZSS_S021_ARRAY_ELEMENT,
                    "Array literal elements must share one type",
                    expr.span,
                )
                return None
            if len(known) == 1 and None not in keys:
                return f"Array<{known.pop()}>"
            return None
        self._expression(expr)
        return None

    def _index_assign(self, expr: IndexAssignExpr) -> None:
        # Walking the target checks the root (defined, initialized) and each index.
        element_type = self._static_type(expr.target, None)
        root = expr.target
        while isinstance(root, IndexExpr):
            root = root.target
        sym = self._scope.resolve(root.name) if isinstance(root, IdentifierExpr) else None
        if sym is not None and sym.kind is SymbolKind.CONSTANT:
            self._error(
                ZSS_S004_CONST_ASSIGN,
                f"Cannot assign to constant '{root.name}'",
                expr.span,
                symbol=root.name,
            )
        value_type = self._static_type(expr.value, element_type)
        if element_type is not None and value_type is not None and value_type != element_type:
            self._error(
                ZSS_S022_ARRAY_TYPE,
                f"Cannot store value of type {value_type} in an element of type {element_type}",
                expr.span,
            )

    def _builtin_call(self, expr: CallExpr) -> str | None:
        name = expr.callee.name
        arity = BUILTIN_ARITY[name]
        args = expr.arguments
        if len(args) != arity:
            self._error(
                ZSS_S006_ARITY,
                f"Function '{name}' expects {arity} argument(s) but got {len(args)}",
                expr.span,
                symbol=name,
            )
            for arg in args:
                self._static_type(arg, None)
            return None
        if name == "length":
            array_type = self._static_type(args[0], None)
            if array_type is not None and not _is_array_key(array_type):
                self._error(
                    ZSS_S026_BUILTIN_ARG,
                    f"length() expects an Array, got {array_type}",
                    args[0].span,
                )
            return "Integer"
        array_type = self._static_type(args[0], None)
        if array_type is not None and not _is_array_key(array_type):
            self._error(
                ZSS_S026_BUILTIN_ARG,
                f"{name}() expects an Array as first argument, got {array_type}",
                args[0].span,
            )
            self._static_type(args[1], None)
            return None
        if name == "append":
            element = _element_key(array_type) if array_type is not None else None
            value_type = self._static_type(args[1], element)
            if element is not None and value_type is not None and value_type != element:
                self._error(
                    ZSS_S026_BUILTIN_ARG,
                    f"append() value of type {value_type} does not match element type {element}",
                    args[1].span,
                )
            return array_type
        # remove
        index_type = self._static_type(args[1], None)
        if index_type is not None and index_type != "Integer":
            self._error(
                ZSS_S024_INDEX_TYPE,
                f"remove() index must be Integer, got {index_type}",
                args[1].span,
            )
        return array_type

    def _error(
        self,
        code: str,
        message: str,
        span: object | None,
        *,
        symbol: str | None = None,
        related: SourceSpan | None = None,
    ) -> None:
        s = span if isinstance(span, SourceSpan) else None
        self.diagnostics.append(
            SemanticDiagnostic(
                code=code,
                message=message,
                severity=SemanticSeverity.ERROR,
                span=s,
                symbol=symbol,
                related_span=related,
                source_id=self._source_id,
            )
        )


def _is_builtin_call(expr: CallExpr) -> bool:
    return isinstance(expr.callee, IdentifierExpr) and expr.callee.name in BUILTIN_NAMES


def type_key(node: TypeNode) -> str:
    """Canonical text key for a static type, e.g. ``Array<Array<Integer>>``."""

    if node.name == "Array":
        return f"Array<{type_key(node.element)}>"
    return node.name


def _is_array_key(key: str) -> bool:
    return key.startswith("Array<") and key.endswith(">")


def _element_key(key: str) -> str:
    """Return the element type key of ``Array<T>``; fail closed if malformed."""
    if not _is_array_key(key) or len(key) <= len("Array<>"):
        raise ValueError(f"malformed array type key: {key!r}")
    return key[len("Array<"):-1]


def analyze(program: Program) -> list[SemanticDiagnostic]:
    return SemanticAnalyzer().analyze(program)
