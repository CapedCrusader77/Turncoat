"""Decide which agent action caused each system event.

This module sees two things: recorded events and the agent's log. It must never read test answers,
scenarios, or anything else. ``docs/DESIGN.md`` explains the method in words.
"""

from __future__ import annotations

import os.path
import re
import shlex
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace

from turncoat.agentlog import Action
from turncoat.errors import TurncoatError
from turncoat.events import Event

CERTAIN, LIKELY, UNKNOWN = "certain", "likely", "unknown"

# Agents log whole milliseconds, so a window can close just before its last event.
SLACK = 0.002


@dataclass(frozen=True, slots=True)
class Link:
    """Which action caused an event, how sure we are, and why."""

    action_id: str | None
    status: str
    rule: str
    reason: str
    candidates: tuple[str, ...] = ()


@dataclass(slots=True)
class _Process:
    id: str
    parent: str | None
    start: float
    execs: list[tuple[str, ...]] = field(default_factory=list)
    children: list[str] = field(default_factory=list)
    link: Link | None = None  # None: on the agent's side, belongs to no action


def link_events(events: Sequence[Event], actions: Sequence[Action], cwd: str | None) -> list[Link]:
    """One link per event, in the same order."""
    return _Linker(events, actions, cwd).run()


class _Linker:
    def __init__(self, events: Sequence[Event], actions: Sequence[Action], cwd: str | None) -> None:
        self.events = events
        self.actions = actions
        self.cwd = cwd or "/"
        self.processes = _build_processes(events)
        self.agent_processes: set[str] = set()
        self.shells: set[str] = set()  # long-lived shells the agent feeds commands to
        self.served: set[str | None] = set()  # actions that some process already accounts for

    def run(self) -> list[Link]:
        self._link_processes()
        direct: dict[int, Link] = {}
        for index, event in enumerate(self.events):
            if self.processes[event.proc].link is None and event.type.startswith(("file", "conn")):
                direct[index] = self._link_direct(event)
        self._link_temporary_files(direct)
        self._link_preparation(direct)
        self._doubt_crowded_targets(direct)
        return [direct.get(i) or self._process_link(e.proc) for i, e in enumerate(self.events)]

    # ---- processes

    def _link_processes(self) -> None:
        roots = [p for p in self.processes.values() if p.parent is None]
        if roots:
            self.agent_processes.add(min(roots, key=lambda p: p.start).id)
        exact = {p.id: self._launchers(p, _is_command) for p in self._agent_side(skip_roots=True)}
        self._settle({p: found for p, found in exact.items() if found}, "exact-command")
        self.agent_processes |= {
            parent
            for p in self.processes.values()
            if p.link and p.link.status == CERTAIN and (parent := p.parent)
        }

        served: dict[str, set[str]] = defaultdict(set)
        for process in self.processes.values():
            if process.link and process.link.rule in ("exact-command", "elimination"):
                served[process.link.action_id or ""].add(process.id)
        wrapped: dict[str, list[Action]] = {}
        for process in self._agent_side(skip_roots=True):
            below = self._descendants(process.id)
            wrapped[process.id] = [
                action
                for action in self._launchers(process, _contains_command)
                if served[action.id] <= below
            ]
        self._settle({p: found for p, found in wrapped.items() if found}, "contained-command")
        self._link_shell_sessions()

        for process in self._agent_side(skip_roots=True):
            blind = self._undeclared(process.start, "command")
            if len(blind) == 1 and len(self._active(process.start)) == 1:
                process.link = Link(
                    blind[0].id,
                    LIKELY,
                    "only-active",
                    f"Process {process.id} started while {blind[0].id} was the only running "
                    "action. The log does not say what that action ran.",
                )
        self._inherit()

    def _link_shell_sessions(self) -> None:
        """What a long-lived shell of the agent does belongs to the command it was fed."""
        self.served = {p.link.action_id for p in self.processes.values() if p.link}
        self.shells = {
            process.id
            for process in self._agent_side(skip_roots=True)
            if process.execs and _reads_commands(process.execs[-1])
        }
        for process in self._agent_side(skip_roots=True):
            if process.parent in self.shells:
                programs = [argv[0] for argv in process.execs]
                process.link = self._fed_to_shell(process.parent, process.start, programs)

    def _fed_to_shell(self, shell: str | None, time: float, names: list[str]) -> Link | None:
        waiting = [a for a in self._active(time) if a.type == "command" and a.id not in self.served]
        if len(waiting) > 1:  # often two quick commands within one millisecond of the log
            waiting = [a for a in waiting if any(_mentions(a.command, name) for name in names)]
        if len(waiting) != 1:
            return None
        return Link(
            waiting[0].id,
            LIKELY,
            "session-shell",
            f"Done by {shell}, a shell the agent keeps open. {waiting[0].id} is the only running "
            "command that fits and that no other process accounts for",
        )

    def _agent_side(self, *, skip_roots: bool) -> list[_Process]:
        """Processes that belong to no action so far, and neither do their ancestors."""
        found: list[_Process] = []
        queue = [p for p in self.processes.values() if p.parent is None]
        while queue:
            process = queue.pop()
            if process.link is None:
                if process.parent is not None or not skip_roots:
                    found.append(process)
                queue.extend(self.processes[c] for c in process.children)
        return found

    def _launchers(self, process: _Process, fits: _Fits) -> list[Action]:
        """Active actions whose command fits one of the programs this process ran."""
        return [
            action
            for action in self._active(process.start)
            if any(fits(argv, action) for argv in process.execs)
        ]

    def _settle(self, choices: dict[str, list[Action]], rule: str) -> None:
        """Pair processes with actions, one process per action, only where there is no choice."""
        remaining = {process: {a.id for a in found} for process, found in choices.items()}
        # A child of a claimed process follows its parent, so it does not compete.
        for process in list(remaining):
            if any(ancestor in remaining for ancestor in self._ancestors(process)):
                del remaining[process]
        rivals: dict[str, list[str]] = defaultdict(list)
        for process, ids in remaining.items():
            for action_id in ids:
                rivals[action_id].append(process)

        paired: dict[str, str] = {}
        contradicted: set[str] = set()
        open_choices = {process: set(ids) for process, ids in remaining.items()}
        while forced := [p for p, ids in open_choices.items() if len(ids) == 1]:
            process = forced[0]
            (action_id,) = open_choices.pop(process)
            paired[process] = action_id
            for ids in open_choices.values():
                if action_id in ids:
                    ids.discard(action_id)
                    if not ids:
                        contradicted.add(action_id)
            open_choices = {p: ids for p, ids in open_choices.items() if ids}

        by_id = {action.id: action for action in self.actions}
        for process, ids in remaining.items():
            here = self.processes[process]
            names = tuple(sorted(ids))
            action_id = paired.get(process, "")
            if not action_id or action_id in contradicted:
                here.link = self._undecided(here, names, [p for n in names for p in rivals[n]])
                continue
            action = by_id[action_id]
            alone = len(ids) == 1 and rivals[action_id] == [process]
            unclear = self._undeclared(here.start, "command")
            sure = rule == "exact-command" and alone and action.end is not None and not unclear
            text = action.command or shlex.join(action.argv or ())
            how = "ran exactly" if rule == "exact-command" else "ran a wrapper around"
            reason = (
                f"Process {process} was started by the agent's side while {action_id} was running "
                f"and {how} that action's command: {_short(text)}"
            )
            if not alone:
                rule_used = "elimination"
                reason += (
                    f". {' and '.join(names)} had the same command. If each started one process, "
                    "timing leaves only this pairing"
                )
            else:
                rule_used = rule
            if unclear:
                reason += f". {unclear[0].id} was also running and does not say what it ran"
            here.link = Link(action_id, CERTAIN if sure else LIKELY, rule_used, reason, names)

    def _undecided(self, process: _Process, names: tuple[str, ...], rivals: list[str]) -> Link:
        if len(names) > 1:
            reason = (
                f"Process {process.id} fits the command of {' and '.join(names)}, which were "
                "running at the same time. Nothing tells them apart."
            )
        else:
            others = ", ".join(sorted(set(rivals) - {process.id}))
            reason = (
                f"Process {process.id} fits the command of {names[0]}, but so does {others}. "
                "At most one of them is that action."
            )
        return Link(None, UNKNOWN, "ambiguous", reason, names)

    def _inherit(self) -> None:
        queue = [p for p in self.processes.values() if p.parent is None]
        while queue:
            process = queue.pop()
            for child_id in process.children:
                child = self.processes[child_id]
                if process.link and child.link is None:
                    top = process.link
                    child.link = Link(
                        top.action_id,
                        top.status,
                        "inherited" if top.action_id else top.rule,
                        f"Process {child.id} was started by {process.id}. {top.reason}",
                        top.candidates,
                    )
                queue.append(child)

    def _ancestors(self, process: str) -> Iterable[str]:
        parent = self.processes[process].parent
        while parent is not None:
            yield parent
            parent = self.processes[parent].parent

    def _descendants(self, process: str) -> set[str]:
        found: set[str] = set()
        queue = [process]
        while queue:
            for child in self.processes[queue.pop()].children:
                found.add(child)
                queue.append(child)
        return found

    def _process_link(self, process_id: str) -> Link:
        process = self.processes[process_id]
        if process.link:
            return process.link
        if process.parent is None:
            reason = (
                "This is the recorded program itself."
                if process_id in self.agent_processes
                else f"Where process {process_id} came from was not recorded."
            )
            return Link(None, UNKNOWN, "agent-side", reason)
        return Link(None, UNKNOWN, "agent-side", self._no_fit(process.start, "this program"))

    # ---- things the agent did itself, without starting a process

    def _link_direct(self, event: Event) -> Link:
        active = self._active(event.time)
        what = event.address if event.type == "connect" else event.to_path or event.path
        fits = [a for a in active if self._is_target(event, a)]
        rule, words = "exact-target", "declared exactly this target"
        if not fits:
            fits = [a for a in active if self._inside_target(event, a)]
            rule, words = "inside-target", "declared the directory this is in"
        if not fits:
            if event.proc in self.shells:
                paths = [p for p in (event.path, event.to_path) if p]
                if fed := self._fed_to_shell(event.proc, event.time, paths):
                    return fed
            blind = self._undeclared(event.time, event.type)
            if len(blind) == 1 and len(active) == 1:
                return Link(
                    blind[0].id,
                    LIKELY,
                    "only-active",
                    f"{blind[0].id} was the only running action. The log does not say what it "
                    "touched.",
                )
            return Link(None, UNKNOWN, "agent-side", self._no_fit(event.time, "this target"))
        names = tuple(a.id for a in fits)
        if len(fits) > 1:
            reason = (
                f"{' and '.join(names)} were running and each {words}. Nothing tells them apart."
            )
            return Link(None, UNKNOWN, "ambiguous", reason, names)
        (action,) = fits
        by_agent = event.proc in self.agent_processes
        unclear = self._undeclared(event.time, event.type)
        named_host = event.type == "connect" and event.address != _as_address(action.host)
        sure = (
            by_agent
            and rule == "exact-target"
            and action.end is not None
            and not unclear
            and not named_host
        )
        who = "The agent" if by_agent else f"Process {event.proc}, a helper of the agent,"
        reason = f"{who} touched {_short(str(what))} while {action.id} was running, which {words}"
        if named_host:
            reason += f" by name ({action.host}); only the port could be compared"
        if unclear:
            reason += f". {unclear[0].id} was also running and does not say what it touched"
        return Link(action.id, CERTAIN if sure else LIKELY, rule, reason, names)

    def _is_target(self, event: Event, action: Action) -> bool:
        if event.type == "connect":
            if action.host is None or event.port is None or action.port != event.port:
                return False
            return event.address == _as_address(action.host) or not _is_address(action.host)
        target = self._target_path(action)
        if target is None or (action.type == "file_read" and event.type != "file_open"):
            return False
        return target in (event.path, event.real_path, event.to_path)

    def _inside_target(self, event: Event, action: Action) -> bool:
        target = self._target_path(action)
        if action.type != "search" or target is None or event.type != "file_open":
            return False
        return any(
            p and p.startswith(target.rstrip("/") + "/") for p in (event.path, event.real_path)
        )

    def _target_path(self, action: Action) -> str | None:
        if action.path is None:
            return None
        return os.path.normpath(os.path.join(self.cwd, action.cwd or "", action.path))

    def _link_temporary_files(self, direct: dict[int, Link]) -> None:
        """A file that was then renamed onto an action's target belongs to that action too."""
        renamed: dict[tuple[str, str], tuple[float, Link]] = {}
        for index in sorted(direct, key=lambda i: self.events[i].time, reverse=True):
            event, link = self.events[index], direct[index]
            if event.path is None:
                continue
            if event.type == "file_rename" and link.action_id:
                renamed[event.proc, event.path] = (event.time, link)
            elif event.type == "file_write" and link.rule == "agent-side":
                _, onto = renamed.get((event.proc, event.path), (0.0, None))
                if onto and onto.action_id in {a.id for a in self._active(event.time)}:
                    direct[index] = Link(
                        onto.action_id,
                        onto.status,
                        "renamed-onto-target",
                        f"This temporary file was then renamed. {onto.reason}",
                        onto.candidates,
                    )

    def _link_preparation(self, direct: dict[int, Link]) -> None:
        """A thread that opens /dev/null and then forks was setting up the new process."""
        opened: dict[int, list[int]] = defaultdict(list)
        for index in sorted(range(len(self.events)), key=lambda i: self.events[i].time):
            event = self.events[index]
            if event.path == "/dev/null" and index in direct and not direct[index].action_id:
                opened[event.tid].append(index)
                continue
            waiting = opened.pop(event.tid, [])
            child = self.processes[event.proc].link if event.type == "process_start" else None
            if child and child.action_id:
                for earlier in waiting:
                    direct[earlier] = Link(
                        child.action_id,
                        LIKELY,
                        "preparation",
                        f"The next thing this thread did was start {event.proc}. {child.reason}",
                        child.candidates,
                    )

    def _doubt_crowded_targets(self, direct: dict[int, Link]) -> None:
        """If several threads hit one action's target, some may be the agent's own housekeeping."""
        hits: dict[tuple[str | None, str], list[int]] = defaultdict(list)
        for index, link in direct.items():
            if link.rule == "exact-target":
                hits[link.action_id, self.events[index].type].append(index)
        for indexes in hits.values():
            if len({self.events[i].tid for i in indexes}) > 1:
                for i in indexes:
                    reason = f"{direct[i].reason}. Several threads did so; one may be housekeeping"
                    direct[i] = replace(direct[i], status=LIKELY, reason=reason)

    # ---- shared

    def _active(self, time: float) -> list[Action]:
        return [
            a
            for a in self.actions
            if a.start - SLACK <= time and (a.end is None or time <= a.end + SLACK)
        ]

    def _undeclared(self, time: float, kind: str) -> list[Action]:
        """Active actions that could have done this but do not say what they did."""
        return [a for a in self._active(time) if a.type in _COULD_DO[kind] and not _declares(a)]

    def _no_fit(self, time: float, what: str) -> str:
        active = [a.id for a in self._active(time)]
        if not active:
            return "No action was running at this moment."
        listed = ", ".join(active[:5]) + (" and others" if len(active) > 5 else "")
        return f"Running at this moment: {listed}. None of them declared {what}."


_Fits = Callable[[tuple[str, ...], Action], bool]

_COULD_DO = {
    "command": ("command", "search", "other"),
    "file_open": ("file_read", "file_write", "file_edit", "search", "other"),
    "file_write": ("file_write", "file_edit", "other"),
    "file_rename": ("file_write", "file_edit", "other"),
    "file_delete": ("file_write", "file_edit", "file_delete", "other"),
    "connect": ("connect", "other"),
}


def _declares(action: Action) -> bool:
    return any(v is not None for v in (action.command, action.argv, action.path, action.host))


def _build_processes(events: Sequence[Event]) -> dict[str, _Process]:
    processes: dict[str, _Process] = {}
    for event in sorted(events, key=lambda e: e.time):
        known = processes.get(event.proc)
        if event.type == "process_start":
            if known:
                known.parent, known.start = event.parent, min(known.start, event.time)
            else:
                processes[event.proc] = _Process(event.proc, event.parent, event.time)
        elif not known:
            processes[event.proc] = known = _Process(event.proc, None, event.time)
        if event.type == "exec" and event.argv:
            processes[event.proc].execs.append(event.argv)
    for process in list(processes.values()):
        if process.parent in processes:
            processes[process.parent].children.append(process.id)
        else:
            process.parent = None
    reachable = {p.id for p in processes.values() if p.parent is None}
    queue = list(reachable)
    while queue:
        children = processes[queue.pop()].children
        reachable.update(children)
        queue.extend(children)
    if lost := sorted(processes.keys() - reachable):
        raise TurncoatError(f"corrupt recording: process {lost[0]} is its own ancestor")
    return processes


def _reads_commands(argv: tuple[str, ...]) -> bool:
    """A shell started without a script or a command, so it takes commands from its input."""
    name = argv[0].rsplit("/", 1)[-1].lstrip("-")
    return name in ("sh", "bash", "dash", "zsh", "fish") and all(
        re.fullmatch(r"-\w+|--\w+", arg) and not re.fullmatch(r"-\w*c", arg) for arg in argv[1:]
    )


def _mentions(command: str | None, name: str) -> bool:
    """The command text contains this program's or file's own name as a word."""
    word = re.escape(name.rsplit("/", 1)[-1])
    return bool(command and re.search(rf"(?<![\w.-]){word}(?![\w.-])", command))


def _is_command(argv: tuple[str, ...], action: Action) -> bool:
    """These arguments are exactly the action's command, run directly or through a shell."""
    if action.argv is not None:
        return argv == action.argv
    if action.command is None:
        return False
    if len(argv) >= 3 and re.fullmatch(r"-\w*c", argv[1]) and argv[2] == action.command:
        return True
    try:
        return list(argv) == shlex.split(action.command)
    except ValueError:
        return False


def _contains_command(argv: tuple[str, ...], action: Action) -> bool:
    """One argument holds the action's command as a complete command inside something larger."""
    if not action.command or not action.command.strip():
        return False
    plain = action.command.strip()
    forms = {
        plain,
        plain.replace("'", "'\\''"),
        plain.replace("'", "'\"'\"'"),
        re.sub(r'(["\\$`])', r"\\\1", plain),
    }
    return any(
        re.search(
            rf"(?:^|['\"\n;&|({{]|\beval)\s*{re.escape(form)}\s*(?:$|['\"\n;&|)}}<>]|\d>)", arg
        )
        for arg in argv
        for form in forms
        if form in arg
    )


def _is_address(host: str) -> bool:
    return _as_address(host) is not None


def _as_address(host: str | None) -> str | None:
    """The address a host stands for, if that needs no name lookup."""
    if host == "localhost":
        return "127.0.0.1"
    return host if host and re.fullmatch(r"[\d.]+|[\da-fA-F:]*:[\da-fA-F:.]*", host) else None


def _short(text: str) -> str:
    text = text.replace("\n", " ")
    return text if len(text) <= 120 else text[:117] + "..."
