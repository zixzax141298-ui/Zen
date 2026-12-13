"""Fixture bersama untuk suite uji Zen — v4.

Fix v4: parse error dikembalikan apa adanya (bukan jatuh ke fn(str) yang
menghasilkan misleading "'str' object has no attribute 'statements'").
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest


@dataclass
class RunResult:
    value: Any = None
    error: BaseException | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def _find_parse():
    candidates = [
        ("zen.parser", "parse"),
        ("zen.ast.parser", "parse"),
        ("zen.parse", "parse"),
        ("zen.parser.parser", "parse"),
        ("zen.frontend.parser", "parse"),
        ("zen.ast", "parse"),
    ]
    for mod_name, fn_name in candidates:
        try:
            mod = __import__(mod_name, fromlist=[fn_name])
            fn = getattr(mod, fn_name)
            if callable(fn):
                return fn
        except Exception:
            continue
    return None


_parse = _find_parse()


def _collect_runners():
    runners = []

    try:
        from zen.runtime.interpreter import Interpreter  # type: ignore
        for meth in ("run", "execute", "interpret", "evaluate", "eval"):
            if hasattr(Interpreter, meth):
                def _make(m=meth):
                    def _run(program):
                        return getattr(Interpreter(), m)(program)
                    return _run
                runners.append(_make())
                break
    except Exception:
        pass

    for mod_name, fn_name in [
        ("zen.runtime.interpreter", "run"),
        ("zen.runtime.interpreter", "execute"),
        ("zen.runtime.interpreter", "interpret"),
        ("zen.runtime", "run"),
        ("zen", "run"),
        ("zen", "run_source"),
    ]:
        try:
            mod = __import__(mod_name, fromlist=[fn_name])
            fn = getattr(mod, fn_name)
            if callable(fn):
                runners.append(fn)
        except Exception:
            continue

    return runners


@pytest.fixture
def run_program():
    runners = _collect_runners()

    def _run(src: str) -> RunResult:
        if not runners:
            pytest.skip("API interpreter tidak terdeteksi")

        # 1) Parse dulu
        if _parse is not None:
            try:
                program = _parse(src)
            except BaseException as exc:
                # Parse error = error yang sah, return langsung
                return RunResult(error=exc)

            # 2) Jalankan dengan AST
            for fn in runners:
                try:
                    return RunResult(value=fn(program))
                except TypeError:
                    continue  # runner ini mungkin butuh str
                except BaseException as exc:
                    return RunResult(error=exc)

            # 3) Fallback: beberapa runner butuh str
            for fn in runners:
                try:
                    return RunResult(value=fn(src))
                except BaseException as exc:
                    return RunResult(error=exc)
        else:
            # Tanpa parse, coba str langsung
            for fn in runners:
                try:
                    return RunResult(value=fn(src))
                except BaseException as exc:
                    return RunResult(error=exc)

        return RunResult(error=RuntimeError("Semua runner gagal"))

    return _run
