"""Break one module on purpose, one small fault at a time, and see whether the tests notice."""

from __future__ import annotations

import ast
import copy
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

Change = Callable[[Any], None]

SWAPS: dict[type[ast.AST], type[ast.AST]] = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
    ast.And: ast.Or,
    ast.Or: ast.And,
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
}


def faults(tree: ast.Module) -> Iterator[tuple[str, ast.Module]]:
    """Every faulty version of a module, with a description."""
    for index, node in enumerate(ast.walk(tree)):
        for name, change in _changes(node):
            broken = copy.deepcopy(tree)
            twin = next(n for i, n in enumerate(ast.walk(broken)) if i == index)
            change(twin)
            line = getattr(node, "lineno", 0)
            yield f"line {line}: {name}: {ast.unparse(node)[:90]!r}", broken


def _changes(node: ast.AST) -> Iterator[tuple[str, Change]]:
    if isinstance(node, ast.Compare) and type(node.ops[0]) in SWAPS:
        yield "swap comparison", lambda n: n.ops.__setitem__(0, SWAPS[type(n.ops[0])]())
    if isinstance(node, (ast.BoolOp, ast.BinOp)) and type(node.op) in SWAPS and not _is_text(node):
        yield "swap operator", lambda n: setattr(n, "op", SWAPS[type(n.op)]())
    if isinstance(node, (ast.If, ast.IfExp, ast.While)):
        yield "condition always true", lambda n: setattr(n, "test", ast.Constant(True))
        yield "condition always false", lambda n: setattr(n, "test", ast.Constant(False))
    if isinstance(node, ast.Constant) and isinstance(node.value, (bool, int, float)):
        value = node.value
        other = (not value) if isinstance(value, bool) else value * 2 + 1
        yield f"change constant to {other}", _setter(other)
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and "|" in node.value:
        for shorter, gone in _without_one_alternative(node.value):
            yield f"drop {gone!r}", _setter(shorter)
    for field in ("body", "orelse"):
        statements = getattr(node, field, None)
        for position, item in enumerate(statements if isinstance(statements, list) else []):
            if isinstance(item, (ast.Assign, ast.AugAssign, ast.Expr, ast.Continue, ast.Delete)):
                if isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant):
                    continue  # a docstring
                yield f"delete {ast.unparse(item)[:70]!r}", _deleter(field, position)


def _setter(value: object) -> Change:
    return lambda n: setattr(n, "value", value)


def _deleter(field: str, position: int) -> Change:
    return lambda n: getattr(n, field).__setitem__(position, ast.Pass())


def _is_text(node: ast.BoolOp | ast.BinOp) -> bool:
    return isinstance(node, ast.BinOp) and any(
        isinstance(side, (ast.JoinedStr, ast.Constant)) for side in (node.left, node.right)
    )


def _without_one_alternative(pattern: str) -> Iterator[tuple[str, str]]:
    parts = re.split(r"(?<!\\)\|", pattern)
    for index, part in enumerate(parts):
        yield "|".join(parts[:index] + parts[index + 1 :]), part


HANGS = "it hangs"

# A fault can make a loop endless and fill the memory. The first limit is for that. Limiting
# addresses instead (--as) makes healthy programs with many threads hang. It does count every
# thread's stack, and machines differ in how large those are, so that is fixed too. The last limit
# stops a loop even if this program is gone by then.
LIMITS = ["prlimit", f"--data={1_500_000_000}", f"--stack={8 << 20}", "--cpu=60"]


def _run(command: list[str], environment: dict[str, str], seconds: float) -> str:
    """What the tests say. Empty if they pass. Leaves nothing running."""
    with subprocess.Popen(
        [*LIMITS, *command],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        errors="replace",
        start_new_session=True,
    ) as process:
        try:
            said, _ = process.communicate(timeout=seconds)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            return HANGS
    return "" if process.returncode == 0 else said[-2500:] or "it ended without a word"


def break_module(module: str, tests: list[str], workers: int) -> tuple[int, list[str], list[str]]:
    """How many faults were tried, those no test noticed, and those that made the tests hang."""
    source = Path(__file__).parent.parent
    original = (source / "turncoat" / f"{module}.py").read_text(encoding="utf-8")
    tried = [(name, ast.unparse(broken)) for name, broken in faults(ast.parse(original))]

    def notice(text: str) -> str:
        """What the tests say about this version of the module. Empty if they are happy."""
        with tempfile.TemporaryDirectory() as folder:
            shutil.copytree(source / "turncoat", Path(folder, "turncoat"))
            Path(folder, "turncoat", f"{module}.py").write_text(text, encoding="utf-8")
            command = [sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider"]
            command += ["--hypothesis-seed=0", *tests]
            environment = os.environ | {"PYTHONPATH": folder, "PYTHONDONTWRITEBYTECODE": "1"}
            return _run(command, environment, 60)

    # Without this, tests that fail for some other reason would seem to notice every fault.
    if complaint := notice(ast.unparse(ast.parse(original))):
        raise SystemExit(f"The tests fail before anything is broken:\n{complaint}")

    with ThreadPoolExecutor(workers) as pool:
        said = list(pool.map(notice, [text for _, text in tried]))
    unnoticed = [name for (name, _), words in zip(tried, said, strict=True) if not words]
    hung = [name for (name, _), words in zip(tried, said, strict=True) if words == HANGS]
    return len(tried), unnoticed, hung
