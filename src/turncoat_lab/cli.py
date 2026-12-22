"""Commands for developing Turncoat. Users want ``turncoat`` instead."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from turncoat.events import read_recording
from turncoat.linker import Link
from turncoat.session import LinkedEvent, Session, link_files
from turncoat_lab.runner import Run, fresh_folder, run_scenario
from turncoat_lab.score import score, show
from turncoat_lab.slowdown import show_slowdown, slowdown


def load_set(folder: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """A test set's scenario and its answers."""
    return (
        json.loads((folder / "scenario.json").read_text()),
        json.loads((folder / "answers.json").read_text()),
    )


def measure(test_set: Path, run_folder: Path) -> tuple[dict[str, Any], Run]:
    """Record a test set, link it, and only then open the answers."""
    scenario = json.loads((test_set / "scenario.json").read_text())
    run = run_scenario(scenario, fresh_folder(run_folder))
    session = link_files(run.events, run.agent_log)
    session.save(run.folder / "linked.json")
    _, answers = load_set(test_set)
    result = score(session, answers, run.truth, run.ports).to_json()
    return result | {"actions": len(session.actions), "warnings": session.warnings}, run


def _measure(args: argparse.Namespace) -> int:
    if _exists(args.save):
        return 2
    result, _ = measure(args.set, args.run)
    print(show(result))
    for warning in result["warnings"]:
        print(f"Warning: {warning}")
    if args.mistakes:
        for text, count in Counter(result["mistakes"]).most_common():
            print(f"{count:>4} x {text}")
    _save(args.save, result)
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
    print(f"{result.lineage_checks} parents agreed with the answers. The linker was not run.")
    return 1 if missing else 0


def _slowdown(args: argparse.Namespace) -> int:
    if _exists(args.save):
        return 2
    result = slowdown(args.rounds)
    print(show_slowdown(result))
    _save(args.save, result)
    return 0


def _exists(path: Path | None) -> bool:
    if path and path.exists():
        print(f"{path} exists. Results are never overwritten.", file=sys.stderr)
        return True
    return False


def _save(path: Path | None, result: dict[str, Any]) -> None:
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"SIMULATED": True} | result, indent=1) + "\n")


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
    sub = commands.add_parser("slowdown", help="time workloads with and without recording")
    sub.add_argument("--rounds", type=int, default=10)
    sub.add_argument("--save", type=Path, help="save the numbers here; never overwrites")
    sub.set_defaults(run_command=_slowdown)
    args = parser.parse_args()
    return int(args.run_command(args))
