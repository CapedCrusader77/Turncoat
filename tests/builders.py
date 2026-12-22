"""Small helpers for writing recordings by hand."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from turncoat.agentlog import Action
from turncoat.events import Event
from turncoat.linker import Link, link_events


class Tape:
    """Builds events for an agent whose own process is ``1.1``."""

    def __init__(self) -> None:
        self.events: list[Event] = []
        self.warnings: list[str] = []
        self.add(0.0, "exec", "1.1", argv=("agent",))

    def add(self, time: float, kind: str, proc: str, **extra: Any) -> int:
        pid = int(proc.split(".")[0])
        extra.setdefault("tid", pid)
        self.events.append(Event(len(self.events), time, kind, proc, pid, **extra))
        return len(self.events) - 1

    def spawn(self, time: float, proc: str, *argv: str, parent: str = "1.1") -> int:
        """A fork, and an exec if arguments are given. Returns the fork's index."""
        index = self.add(time, "process_start", proc, tid=int(parent.split(".")[0]), parent=parent)
        if argv:
            self.add(time + 0.0001, "exec", proc, argv=argv)
        return index

    def link(self, *actions: Action) -> list[Link]:
        links, self.warnings = link_events(self.events, actions, "/w")
        assert len(links) == len(self.events)
        for link in links:
            assert link.reason
            assert (link.action_id is None) == (link.status == "unknown")
        return links


def command(name: str, start: float, end: float | None, text: str) -> Action:
    return Action(name, "command", start, end, command=text)


def on_path(name: str, kind: str, start: float, end: float | None, path: str) -> Action:
    return Action(name, kind, start, end, path=path)


def shift(action: Action, by: float) -> Action:
    return replace(
        action, start=action.start + by, end=None if action.end is None else action.end + by
    )
