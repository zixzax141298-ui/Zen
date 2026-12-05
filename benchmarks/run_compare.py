#!/usr/bin/env python3
"""NC-2 formal comparative micro-benchmark harness.

Measures:
  - tree-walk interpreter
  - NC-1 compiled binary (host C toolchain)

This is a development measurement tool, not a product performance claim.
Always record host, compiler version, and commit SHA when citing numbers.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

from zen.compiler import compile_source_to_binary, run_compiled_binary
from zen.parser import parse
from zen.runtime import interpret
from zen.semantic import SemanticAnalyzer

SUITE: dict[str, str] = {
    "arith_dense": "1 + 2 * 3 - 4 / 2",
    "loop_sum_1k": (
        "let i = 0\nlet sum = 0\n"
        "while (i < 1000) {\n  sum = sum + i\n  i = i + 1\n}\nsum"
    ),
    "loop_sum_5k": (
        "let i = 0\nlet sum = 0\n"
        "while (i < 5000) {\n  sum = sum + i\n  i = i + 1\n}\nsum"
    ),
    "call_loop": (
        "fn add(a, b) {\n  return a + b\n}\n"
        "let i = 0\nlet sum = 0\n"
        "while (i < 500) {\n  sum = add(sum, i)\n  i = i + 1\n}\nsum"
    ),
    "branch_chain": (
        "let x = 0\n"
        "if (true) { x = 1 } else { x = 2 }\n"
        "if (false) { x = 3 } else { x = x + 1 }\n"
        "x"
    ),
}


def _interp_time(src: str, repeats: int) -> float:
    prog = parse(src)
    SemanticAnalyzer().analyze_strict(prog)
    t0 = time.perf_counter()
    for _ in range(repeats):
        interpret(prog)
    return time.perf_counter() - t0


def _binary_time(src: str, repeats: int) -> float | None:
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if cc is None:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "bench"
        compile_source_to_binary(src, binary)
        t0 = time.perf_counter()
        for _ in range(repeats):
            completed = run_compiled_binary(binary)
            if completed.returncode != 0:
                raise SystemExit(f"binary failed: {completed.stderr}")
        return time.perf_counter() - t0


def _compiler_version() -> str:
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        return "none"
    try:
        out = subprocess.run(
            [cc, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        line = (out.stdout or out.stderr or "").splitlines()
        return line[0] if line else cc
    except (OSError, subprocess.TimeoutExpired):
        return cc


def main() -> None:
    repeats = 30
    print("Zen NC-2 comparative micro-benchmarks")
    print(f"host={platform.platform()}")
    print(f"python={platform.python_version()}")
    print(f"cc={_compiler_version()}")
    print(f"repeats={repeats}")
    print()
    print(f"{'name':<14} {'interp_s':>12} {'binary_s':>12} {'ratio':>10}")
    for name, src in SUITE.items():
        ti = _interp_time(src, repeats)
        tb = _binary_time(src, repeats)
        if tb is None:
            print(f"{name:<14} {ti:12.6f} {'n/a':>12} {'n/a':>10}")
        else:
            ratio = ti / tb if tb > 0 else float("inf")
            print(f"{name:<14} {ti:12.6f} {tb:12.6f} {ratio:10.2f}x")
    print()
    print(
        "Note: ratios are host-specific development measurements, "
        "not production performance claims."
    )


if __name__ == "__main__":
    main()
