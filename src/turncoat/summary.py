"""One screen about a linked session: what was linked, what was not and why, and what is missing."""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Sequence

from turncoat.agentlog import Action
from turncoat.claude import UNVERIFIED
from turncoat.session import LinkedEvent, Session

# How the linker's reasons begin, and what they come down to.
_KINDS_OF_REASON = {
    "No action was running": "no action was running",
    "Running ": "an action was running, but none declared this",
    "This is the recorded program itself": "the agent program itself starting and ending",
    "Where process ": "it is unknown who started the program",
}


def summarise(session: Session, unrecorded: Sequence[Action] | None = None) -> str:
    """Text for a person. ``unrecorded`` is the agent's log of the same task without recording."""
    lines: list[str] = []
    if any(action.tool for action in session.actions):
        lines += [UNVERIFIED, ""]
    hooks = _hook_processes(session.events)
    events = [item for item in session.events if item.event.proc not in hooks]
    lines += _linked(session, events)
    lines += ["", "Not linked, by reason:", *_unlinked(events)]
    lines += ["", "What the agent's log does not say:", *_missing(session.actions)]
    lines += ["", "Slowed down by recording:", *_slowdown(session.actions, unrecorded)]
    if session.warnings:
        lines += ["", "Warnings:", *(f"  {warning}" for warning in session.warnings)]
    return "\n".join(lines)


def _hook_processes(events: Sequence[LinkedEvent]) -> set[str]:
    """Turncoat's own hook, which Claude Code starts around every tool call, and what it starts."""
    found: set[str] = set()
    for item in events:
        event = item.event
        if (event.type == "process_start" and event.parent in found) or (
            event.type == "exec" and "turncoat.claude_hook" in " ".join(event.argv or ())
        ):
            found.add(event.proc)
    return found


def _linked(session: Session, events: Sequence[LinkedEvent]) -> list[str]:
    links = [item.link for item in events]
    counts = Counter(link.status for link in links)
    linked = counts["certain"] + counts["likely"]
    every = session.events
    span = every[-1].event.time - every[0].event.time if every else 0.0
    lines = [
        f"{_many(len(session.actions), 'action')}, {_many(len(every), 'event')} "
        f"in {span:,.1f} seconds.",
    ]
    if own := len(every) - len(events):
        lines.append(f"{own:,} of those come from Turncoat's own hook, and are left out below.")
    lines += [
        f"Linked to an action: {linked:,} of {len(events):,}{_share(linked, len(events))}. "
        f"{counts['certain']:,} certain, {counts['likely']:,} likely.",
        "  This is a share, not a score: what the agent does for itself should stay unlinked.",
    ]
    if repeated := sum(link.repeated for link in links):
        lines.append(f"  Of the likely ones, {repeated:,} are repeated touches, which are weak.")
    if notes := sum(item.triggered_by is not None for item in events):
        lines.append(f"  {_many(notes, 'arrival')} at a server also say which action called it.")
    idle = {a.id for a in session.actions if a.type != "subagent"} - {x.action_id for x in links}
    if idle:
        lines.append(f"  Actions with no event at all: {_some(sorted(idle))}")
    return lines


def _unlinked(events: Sequence[LinkedEvent]) -> list[str]:
    why = Counter(kind_of_reason(item) for item in events if item.link.status == "unknown")
    return [f"  {count:>8,}  {reason}" for reason, count in why.most_common()] or ["  nothing"]


def kind_of_reason(item: LinkedEvent) -> str:
    """The linker's sentence, put in one of a few groups."""
    link = item.link
    if link.rule == "clocks-differ":
        return "the two clocks differ, so nothing was linked"
    if link.rule == "ambiguous":
        several = len(link.candidates) > 1
        return f"several {'actions fit' if several else 'programs fit one action'} equally well"
    return next(
        (kind for start, kind in _KINDS_OF_REASON.items() if link.reason[:40].startswith(start)),
        link.rule,
    )


def _missing(actions: Sequence[Action]) -> list[str]:
    real = [a for a in actions if a.type != "subagent"]
    commands = [a for a in real if a.type == "command"]
    fields: list[tuple[str, Sequence[Action], list[Action]]] = [
        ("when it ended", actions, [a for a in actions if a.end is None]),
        ("whether it worked", actions, [a for a in actions if a.end is not None and not a.status]),
        (
            "what it did: a command, path or host",
            real,
            [a for a in real if not (a.command or a.argv or a.path or a.host)],
        ),
        (
            "how long it took, by the agent's own count",
            real,
            [a for a in real if a.duration is None],
        ),
        (
            "whether it ran in the background",
            commands,
            [a for a in commands if a.background is None],
        ),
        ("its time limit", commands, [a for a in commands if a.time_limit is None]),
    ]
    lines = []
    for what, among, without in fields:
        if without:
            names = "" if len(without) == len(among) else f": {_some([a.id for a in without])}"
            lines.append(f"  {len(without):>4} of {len(among)}  {what}{names}")
    return lines or ["  nothing is missing"]


def _slowdown(actions: Sequence[Action], unrecorded: Sequence[Action] | None) -> list[str]:
    lines = []
    if cut := [a.id for a in actions if a.timed_out]:
        lines.append(
            f"  {_many(len(cut), 'command')} ran out of time: {_some(cut)}. Recording may be why. "
            "Raise the agent's time limits, or record a smaller task."
        )
    close = [
        a.id
        for a in actions
        if not a.timed_out and a.time_limit and a.duration and a.duration > 0.8 * a.time_limit
    ]
    if close:
        lines.append(f"  Close to the time limit: {_some(close)}")
    if unrecorded is None:
        return [
            *lines,
            "  By how much is unknown. One session alone cannot show it. Do the same task once",
            "  without recording, and give its agent log with --unrecorded.",
        ]
    pairs = _same_commands(actions, unrecorded)
    if not pairs:
        return [
            *lines,
            "  By how much is unknown: the two sessions have no finished command in common.",
        ]
    ratios = sorted(with_it / without for with_it, without in pairs)
    total = sum(p[0] for p in pairs) / sum(p[1] for p in pairs)
    lines.append(
        f"  {_many(len(pairs), 'command')} ran in both sessions. With recording they took "
        f"{total:.1f} times as long in total. One by one: {statistics.median(ratios):.1f} times "
        f"in the middle, {ratios[0]:.1f} to {ratios[-1]:.1f}."
    )
    if len(pairs) < 5:
        lines.append("  That is too few to say much.")
    return lines


def _same_commands(one: Sequence[Action], other: Sequence[Action]) -> list[tuple[float, float]]:
    """How long the same command took in each. Repeats are paired in order."""

    def timed(actions: Sequence[Action]) -> dict[str, list[float]]:
        found: dict[str, list[float]] = {}
        for action in actions:
            took = action.duration
            if took is None and action.end is not None:
                took = action.end - action.start
            if action.command and took and not action.background and not action.timed_out:
                found.setdefault(f"{action.status} {action.command}", []).append(took)
        return found

    first, second = timed(one), timed(other)
    return [
        pair
        for name in first
        if name in second
        for pair in zip(first[name], second[name], strict=False)
    ]


def _share(part: int, whole: int) -> str:
    return f" ({100 * part / whole:.1f}%)" if whole else ""


def _many(count: int, one: str) -> str:
    return f"{count:,} {one}{'' if count == 1 else 's'}"


def _some(names: Sequence[str]) -> str:
    return ", ".join(names[:8]) + (f" and {len(names) - 8} more" if len(names) > 8 else "")
