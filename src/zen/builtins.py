"""Reserved built-in function names for Grammar v0.2 Array operations.

Shared by the semantic analyzer, the interpreter, and IR lowering so the
three components cannot disagree about which names are reserved.

Semantics (Owner decision, value semantics):
- length(a)    -> Integer; a must be an Array.
- append(a, x) -> new Array with x added at the end; x must match the element type.
- remove(a, i) -> new Array without element i; i must be an in-bounds Integer.
Arrays are never changed in place by these functions.
"""

BUILTIN_ARITY: dict[str, int] = {
    "length": 1,
    "append": 2,
    "remove": 2,
}

BUILTIN_NAMES = frozenset(BUILTIN_ARITY)
