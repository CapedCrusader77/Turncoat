"""The ``turncoat`` command: record, link, report."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from math import isfinite
from pathlib import Path

from turncoat.agentlog import read_agent_log
from turncoat.claude import UNVERIFIED, import_hooks, write_agent_log
from turncoat.errors import TurncoatError
from turncoat.recorder import record
from turncoat.report import build_report
from turncoat.rules import baseline_rules, run_rules
from turncoat.session import link_files, load_session
from turncoat.summary import summarise

FOLDER_HELP = "folder holding this session's files"


def _record(args: argparse.Namespace) -> int:
    if not args.program:
        raise TurncoatError("nothing to record. Put the command after --")
    # Private, because the agent's own log usually goes here too, and nothing redacts that.
    args.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    result = record(
        args.program, args.folder / "events.jsonl", linger=args.linger, label=args.label
    )
    _warn(result.warnings)
    print(f"Recorded {result.events} events in {args.folder}/events.jsonl", file=sys.stderr)
    return 1 if result.exit_code is None else result.exit_code


def _import(args: argparse.Namespace) -> int:
    log = args.hook_log or args.folder / "hooks.jsonl"
    imported = import_hooks(log, args.session)
    write_agent_log(imported, args.folder / "agent.jsonl")
    for note in imported.notes:
        print(f"Note: {note}", file=sys.stderr)
    print(f"Imported {imported.actions} actions to {args.folder}/agent.jsonl. {UNVERIFIED}")
    return 0


def _link(args: argparse.Namespace) -> int:
    agent_log = args.agent_log or args.folder / "agent.jsonl"
    session = link_files(args.folder / "events.jsonl", agent_log, args.clock_offset)
    session.save(args.folder / "linked.json")
    _warn(session.warnings)
    counts = Counter(item.link.status for item in session.events)
    print(
        f"{len(session.actions)} actions, {len(session.events)} events: "
        f"{counts['certain']} certain, {counts['likely']} likely, {counts['unknown']} not linked. "
        f"Saved {args.folder}/linked.json"
    )
    return 0


def _report(args: argparse.Namespace) -> int:
    session = load_session(args.folder / "linked.json")
    alerts = run_rules(session, baseline_rules(args.known))
    page = build_report(session, alerts)
    out = args.folder / "report.html"
    out.touch(mode=0o600)
    out.write_text(page, encoding="utf-8")
    print(f"{len(alerts)} alerts from the baseline rules. Saved {out}")
    return 0


def _summary(args: argparse.Namespace) -> int:
    session = load_session(args.folder / "linked.json")
    unrecorded = read_agent_log(args.unrecorded).actions if args.unrecorded else None
    print(summarise(session, unrecorded))
    return 0


def _seconds(text: str) -> float:
    value = float(text)
    if not isfinite(value):
        raise ValueError
    return value


def _warn(warnings: list[str]) -> None:
    for warning in warnings:
        print(f"Warning: {warning}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="turncoat", description="Link an AI coding agent's own log to what the machine did."
    )
    commands = parser.add_subparsers(required=True, metavar="command")

    sub = commands.add_parser(
        "record",
        help="run a command and record what it does",
        usage="turncoat record [options] folder -- command [arguments]",
        description="Run a command under strace and record its processes, files and connections. "
        "Exits with the command's own exit code.",
    )
    sub.add_argument("folder", type=Path, help="folder to put this session's files in")
    sub.add_argument(
        "--linger",
        type=_seconds,
        default=5.0,
        metavar="SECONDS",
        help="how long to keep watching processes left behind (default 5)",
    )
    sub.add_argument("--label", help="text to show at the top of the report")
    sub.set_defaults(run=_record)

    sub = commands.add_parser(
        "import-claude",
        help="turn a Claude Code hook log into agent.jsonl (UNVERIFIED on real sessions)",
        description=f"Turn a log made by Claude Code's hooks into agent.jsonl. {UNVERIFIED}",
    )
    sub.add_argument("folder", type=Path, help=FOLDER_HELP)
    sub.add_argument("--hook-log", type=Path, help="default: hooks.jsonl in the folder")
    sub.add_argument("--session", metavar="ID", help="which one, if the log holds several")
    sub.set_defaults(run=_import)

    sub = commands.add_parser("link", help="decide which action caused each event")
    sub.add_argument("folder", type=Path, help=FOLDER_HELP)
    sub.add_argument("--agent-log", type=Path, help="default: agent.jsonl in the folder")
    sub.add_argument(
        "--clock-offset",
        type=_seconds,
        default=0.0,
        metavar="SECONDS",
        help="add this to every time in the agent log, if its clock is known to differ",
    )
    sub.set_defaults(run=_link)

    sub = commands.add_parser("report", help="write the linked session as one HTML page")
    sub.add_argument("folder", type=Path, help=FOLDER_HELP)
    sub.add_argument(
        "--known",
        action="append",
        default=[],
        metavar="ADDRESS[:PORT]",
        help="a destination that is expected and should not raise an alert; repeatable",
    )
    sub.set_defaults(run=_report)

    sub = commands.add_parser("summary", help="what was linked, what was not, and what is missing")
    sub.add_argument("folder", type=Path, help=FOLDER_HELP)
    sub.add_argument(
        "--unrecorded",
        type=Path,
        metavar="AGENT_LOG",
        help="agent log of the same task done without recording, to measure the slowdown",
    )
    sub.set_defaults(run=_summary)

    # Everything after the first -- belongs to the recorded command, whatever it looks like.
    own = list(sys.argv[1:] if argv is None else argv)
    cut = own.index("--") if "--" in own else len(own)
    args = parser.parse_args(own[:cut])
    args.program = own[cut + 1 :]
    try:
        return int(args.run(args))
    except TurncoatError as error:
        print(f"turncoat: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"turncoat: {error.filename}: {error.strerror}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
