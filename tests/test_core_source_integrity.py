"""Source-integrity guard for the core pipeline.

Purpose: fail fast and loudly if a core module is accidentally emptied or
overwritten with placeholder text (a real incident on the array v0.2 branch,
where interpreter.py and analyzer.py were replaced by an 8-byte string).

Scope: this guard detects gross corruption only. It does not prove behavior;
the behavioral test suite does that.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "zen"

# Core pipeline modules and the public names each must still define.
CORE_MODULES = {
    "lexer.py": ("zen.lexer", ()),
    "parser/parser.py": ("zen.parser.parser", ("parse",)),
    "ast/nodes.py": ("zen.ast.nodes", ("Program",)),
    "ast/validation.py": ("zen.ast.validation", ()),
    "semantic/analyzer.py": ("zen.semantic.analyzer", ("SemanticAnalyzer", "analyze")),
    "runtime/interpreter.py": (
        "zen.runtime.interpreter",
        ("Interpreter", "ZenRuntimeError"),
    ),
    "compiler.py": ("zen.compiler", ()),
}

MIN_CORE_BYTES = 2000
MIN_ANY_BYTES = 40  # any non-package module smaller than this is suspect
PLACEHOLDER_MARKERS = ("PLACEHOLDER", "see-file", "TODO: restore")


def integrity_problems(path: Path, *, core: bool) -> list[str]:
    """Return a list of human-readable problems for one Python source file."""
    problems: list[str] = []
    data = path.read_bytes()
    text = data.decode("utf-8", errors="replace")
    minimum = MIN_CORE_BYTES if core else MIN_ANY_BYTES
    if len(data) < minimum:
        problems.append(f"{path.name}: only {len(data)} bytes (minimum {minimum})")
    for marker in PLACEHOLDER_MARKERS:
        if len(data) < 500 and marker in text:
            problems.append(f"{path.name}: contains placeholder marker {marker!r}")
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        problems.append(f"{path.name}: syntax error: {exc.msg} (line {exc.lineno})")
        return problems
    if core and not any(
        isinstance(n, (ast.ClassDef, ast.FunctionDef)) for n in ast.walk(tree)
    ):
        problems.append(f"{path.name}: defines no class or function")
    return problems


@pytest.mark.parametrize("relative", sorted(CORE_MODULES))
def test_core_module_is_intact(relative):
    assert integrity_problems(SRC / relative, core=True) == []


@pytest.mark.parametrize("relative", sorted(CORE_MODULES))
def test_core_module_imports_and_exposes_public_names(relative):
    module_name, names = CORE_MODULES[relative]
    module = importlib.import_module(module_name)
    for name in names:
        assert hasattr(module, name), f"{module_name} lost public name {name!r}"


def test_no_source_module_is_a_stub():
    problems: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        if path.name in ("__init__.py", "__main__.py"):
            continue
        problems.extend(integrity_problems(path, core=False))
    assert problems == []


# --- the checker itself must detect the failures it exists to catch ---


def test_checker_detects_placeholder_overwrite(tmp_path):
    bad = tmp_path / "interpreter.py"
    bad.write_text("see-file\n")
    problems = integrity_problems(bad, core=True)
    assert problems, "an 8-byte placeholder must be reported"


def test_checker_detects_empty_file(tmp_path):
    bad = tmp_path / "analyzer.py"
    bad.write_text("")
    assert integrity_problems(bad, core=True)
    assert integrity_problems(bad, core=False)


def test_checker_detects_syntax_error(tmp_path):
    bad = tmp_path / "broken.py"
    bad.write_text("def f(:\n" + "# padding\n" * 300)
    assert any("syntax error" in p for p in integrity_problems(bad, core=True))


def test_checker_accepts_a_healthy_module(tmp_path):
    good = tmp_path / "ok.py"
    good.write_text("class A:\n    pass\n\n" + "# filler line to reach size\n" * 100)
    assert integrity_problems(good, core=True) == []
