"""Commands for developing Turncoat. Users want ``turncoat`` instead."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from turncoat.errors import TurncoatError
from turncoat.events import read_recording
from turncoat.linker import Link
from turncoat.session import LinkedEvent, Session
from turncoat_lab.break_it import break_module
from turncoat_lab.degrade import degrade, show_degraded
from turncoat_lab.measure import load_set, measure
from turncoat_lab.random_sessions import run_random
from turncoat_lab.repeat import repeat, show_repeats
from turncoat_lab.runner import fresh_folder, run_scenario
from turncoat_lab.score import score, show
from turncoat_lab.slowdown import show_slowdown, slowdown


def _measure(args: argparse.Namespace) -> int:
    if _exists(args.save):
        return 2
    result = measure(args.set, args.run)
    _save(args.save, result)
    print(show(result))
    for warning in result["warnings"]:
        print(f"Warning: {warning}")
    if args.mistakes:
        for text, count in Counter(result["mistakes"]).most_common():
            print(f"{count:>4} x {text}")
    return 0


def _check(args: argparse.Namespace) -> int:
    """Debug an answer key without learning anything about the linker."""
    scenario, answers = load_set(args.set)
    run = run_scenario(scenario, fresh_folder(args.run))
    recording = read_recording(run.events)
    blank = Link(None, "unknown", "not-linked", "the linker was not run")
    session = Session([], [LinkedEvent(e, blank) for e in recording.events], recording.header)
    result = score(session, answers, run.truth, run.ports)
    missing = [text for text in result.mistakes if "never recorded" in text]
    print("\n".join(missing) or "Every declared effect was recorded.")
    print(f"{result.assumed_background} events are background only because the key is silent.")
    print(f"{result.lineage_checks} parents agreed with the answers. The linker was not run.")
    return 1 if missing else 0


def _slowdown(args: argparse.Namespace) -> int:
    if _exists(args.save):
        return 2
    result = slowdown(args.rounds)
    _save(args.save, result)
    print(show_slowdown(result))
    return 0


def _repeat(args: argparse.Namespace) -> int:
    if _exists(args.save):
        return 2
    result = repeat(args.set, args.times, busy=args.busy, run_folder=args.run)
    _save(args.save, result)
    print(show_repeats(result))
    return 0


def _degrade(args: argparse.Namespace) -> int:
    if _exists(args.save):
        return 2
    result = degrade(args.set, args.recordings, args.run)
    _save(args.save, result)
    print(show_degraded(result))
    return 0


def _break(args: argparse.Namespace) -> int:
    tried, survivors, hung = break_module(args.module, args.tests, args.workers)
    print("\n".join(survivors + [f"Only noticed because the tests hung: {name}" for name in hung]))
    print(f"{args.module}: {tried} faults tried, {len(survivors)} not noticed, {len(hung)} hung")
    return 0


def _random(args: argparse.Namespace) -> int:
    if _exists(args.save):
        return 2
    result = run_random(args.sessions, args.actions, args.seed, args.run)
    _save(args.save, result)
    for text in result.pop("wrong"):
        print(text)
    for name, value in result.items():
        print(f"{name.replace('_', ' '):<42}{value}")
    return 0


def _exists(path: Path | None) -> bool:
    if path and path.exists():
        print(f"{path} exists. Results are never overwritten.", file=sys.stderr)
        return True
    return False


def _save(path: Path | None, result: dict[str, Any]) -> None:
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"SIMULATED": True} | result, indent=1) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(prog="turncoat-lab", description=__doc__)
    commands = parser.add_subparsers(required=True)
    sub = commands.add_parser("measure", help="run a test set and score the links")
    sub.add_argument("set", type=Path)
    sub.add_argument("--run", type=Path, default=Path("runs/measure"), help="where to put the run")
    sub.add_argument("--save", type=Path, help="save the numbers here; never overwrites")
    sub.add_argument("--mistakes", action="store_true", help="list every wrong or missing link")
    sub.set_defaults(run_command=_measure)
    sub = commands.add_parser("check-answers", help="test an answer key without linking")
    sub.add_argument("set", type=Path)
    sub.add_argument("--run", type=Path, default=Path("runs/check"), help="where to put the run")
    sub.set_defaults(run_command=_check)
    sub = commands.add_parser("repeat", help="measure a test set many times and show the spread")
    sub.add_argument("set", type=Path)
    sub.add_argument("--times", type=int, default=10)
    sub.add_argument("--busy", action="store_true", help="keep the processors and disk busy")
    sub.add_argument("--run", type=Path, default=Path("runs/repeat"), help="where to put each run")
    sub.add_argument("--save", type=Path, help="save the numbers here; never overwrites")
    sub.set_defaults(run_command=_repeat)
    sub = commands.add_parser("degrade", help="link the same recordings with worse agent logs")
    sub.add_argument("set", type=Path)
    sub.add_argument("--recordings", type=int, default=5)
    sub.add_argument("--run", type=Path, default=Path("runs/degrade"), help="where to put them")
    sub.add_argument("--save", type=Path, help="save the numbers here; never overwrites")
    sub.set_defaults(run_command=_degrade)
    sub = commands.add_parser("random", help="run random sessions with known answers")
    sub.add_argument("--sessions", type=int, default=10)
    sub.add_argument("--actions", type=int, default=25)
    sub.add_argument("--seed", type=int, default=0, help="seed of the first session")
    sub.add_argument("--run", type=Path, default=Path("runs/random"), help="where to put them")
    sub.add_argument("--save", type=Path, help="save the numbers here; never overwrites")
    sub.set_defaults(run_command=_random)
    sub = commands.add_parser("break", help="make small faults and see if the tests notice")
    sub.add_argument("module", help="linker, strace or redact")
    sub.add_argument("tests", nargs="+", help="test files that should notice")
    sub.add_argument("--workers", type=int, default=4)
    sub.set_defaults(run_command=_break)
    sub = commands.add_parser("slowdown", help="time workloads with and without recording")
    sub.add_argument("--rounds", type=int, default=10)
    sub.add_argument("--save", type=Path, help="save the numbers here; never overwrites")
    sub.set_defaults(run_command=_slowdown)
    args = parser.parse_args()
    try:
        return int(args.run_command(args))
    except TurncoatError as error:
        print(f"turncoat-lab: {error}", file=sys.stderr)
        return 2
