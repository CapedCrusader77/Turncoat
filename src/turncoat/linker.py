"""Decide which agent action caused each system event.

This module sees two things: recorded events and the agent's log. It must never read test answers,
scenarios, or anything else. ``docs/DESIGN.md`` explains the method in words.
"""

from __future__ import annotations

import os.path
import re
import shlex
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache

from turncoat.agentlog import Action
from turncoat.errors import TurncoatError
from turncoat.events import Event

CERTAIN, LIKELY, UNKNOWN = "certain", "likely", "unknown"

# Most agents log whole milliseconds. Some logs have coarser steps, which are recognised.
FINE_STEP = 0.001
COARSE_STEPS = (1.0, 0.1, 0.01)

# A background command may start its first program just after the action that launched it ended.
SOON = 1.0


@dataclass(frozen=True, slots=True)
class Link:
    """Which action caused an event, how sure we are, and why."""

    action_id: str | None
    status: str
    rule: str
    reason: str
    candidates: tuple[str, ...] = ()
    # The agent itself touched this action's target more than once, so this one may not be the
    # action's. Such a link is weaker than any other "likely" one, and a rule may want to skip it.
    repeated: bool = False


@dataclass(slots=True)
class _Process:
    id: str
    parent: str | None
    start: float
    execs: list[tuple[str, ...]] = field(default_factory=list)
    children: list[str] = field(default_factory=list)
    # The tree is numbered so that a process and all its descendants are exactly first..last.
    first: int = 0
    last: int = 0
    link: Link | None = None  # None: on the agent's side, belongs to no action


def link_events(
    events: Sequence[Event], actions: Sequence[Action], cwd: str | None
) -> tuple[list[Link], list[str]]:
    """One link per event, in the same order, and any warnings about the pair of logs."""
    linker = _Linker(events, actions, cwd)
    return linker.run(), linker.warnings


class _Linker:
    def __init__(self, events: Sequence[Event], actions: Sequence[Action], cwd: str | None) -> None:
        self.events = events
        self.actions = actions
        self.cwd = cwd or "/"
        self.processes = _build_processes(events)
        # Rounded down, a window seems to close up to one step early, and never too late. Nothing
        # comes before its cause, but rounded to nearest, a start can be half a step late.
        self.step = _time_step(actions)
        self.early = self.step / 2
        self.late = self.step
        self.agent_processes: set[str] = set()
        self.warnings: list[str] = []
        self.shells: set[str] = set()  # long-lived shells the agent feeds commands to
        self.origin: dict[str, str | None] = {}  # what started an action's own processes

    def run(self) -> list[Link]:
        doubtful = self._compare_clocks()
        if self.step > FINE_STEP and not doubtful:
            self.warnings.append(
                f"The agent log's times are in steps of {self.step:g} s. Actions that close "
                "together cannot be told apart by time, so no link is called certain."
            )
            doubtful = "doubt"
        if doubtful == "refuse":
            nothing = Link(None, UNKNOWN, "clocks-differ", self.warnings[-1])
            return [nothing] * len(self.events)
        links = self._link_all()
        if doubtful:
            note = f". Not certain: {self.warnings[-1]}"
            links = [
                replace(x, status=LIKELY, reason=x.reason + note) if x.status == CERTAIN else x
                for x in links
            ]
        return links

    def _link_all(self) -> list[Link]:
        self._link_processes()
        direct: dict[int, Link] = {}
        for index, event in enumerate(self.events):
            if self.processes[event.proc].link is None and event.type.startswith(("file", "conn")):
                direct[index] = self._link_direct(event)
        self._doubt_crowded_targets(direct)
        self._link_temporary_files(direct)
        self._link_preparation(direct)
        return [direct.get(i) or self._process_link(e.proc) for i, e in enumerate(self.events)]

    # ---- clocks

    def _compare_clocks(self) -> str:
        """Do the two logs agree about time? Returns "", "doubt" or "refuse".

        Some actions can be recognised without looking at times: exactly one process ran exactly
        that command, or the agent touched exactly that target once. If those happened outside their
        action's window, the clocks differ, and every link made by timing would be suspect.
        """
        if not self.actions or not self.events:
            return ""
        gaps = [self._outside(time, action) for action, time in self._recognised()]
        outside = [gap for gap in gaps if gap]
        if not gaps:
            first, last = min(e.time for e in self.events), max(e.time for e in self.events)
            if any(a.start <= last and (a.end is None or a.end >= first) for a in self.actions):
                return ""
            self.warnings.append(
                "The agent log and the recording do not overlap in time, so nothing was linked. "
                "They may come from different sessions or different clocks."
            )
            return "refuse"
        if not outside:
            return ""
        typical = sorted(outside)[len(outside) // 2]
        found = (
            f"{len(outside)} of {len(gaps)} recognisable actions happened outside the time the "
            f"agent log gives, typically by {typical:+.3f} s"
        )
        if len(outside) > 1 and 2 * len(outside) > len(gaps):
            self.warnings.append(
                f"{found}. The clocks differ, so nothing was linked. If you are sure of the "
                "difference, pass --clock-offset to shift the agent log."
            )
            return "refuse"
        if 10 * len(outside) >= len(gaps):
            self.warnings.append(f"{found}. The clocks may differ, so no link is called certain.")
            return "doubt"
        self.warnings.append(f"{found}.")
        return ""

    def _outside(self, time: float, action: Action) -> float:
        """How far a moment lies outside an action: negative before, positive after, 0 inside."""
        if time < action.start - self.early:
            return time - action.start
        if action.end is not None and time > action.end + self.late:
            return time - action.end
        return 0.0

    def _recognised(self) -> list[tuple[Action, float]]:
        """Actions that can be tied to one moment in the recording by their content alone."""
        found: list[tuple[Action, float]] = []
        ran: dict[tuple[str, ...] | str, set[str]] = defaultdict(set)
        for process in self.processes.values():
            for argv in process.execs:
                ran[argv].add(process.id)
                if (text := _shell_text(argv)) is not None:
                    ran[text].add(process.id)
        touched: dict[str, list[float]] = defaultdict(list)
        for event in self.events:
            for key in {event.path, event.real_path, event.to_path, _place(event)} - {None}:
                touched[str(key)].append(event.time)
        keys = Counter(self._key(action) for action in self.actions)
        for action in self.actions:
            key = self._key(action)
            if not key or keys[key] > 1:
                continue
            if action.argv is not None:
                names = ran[action.argv]
            elif action.command is not None:
                names = ran[action.command] | ran[_split(action.command)]
            else:
                if len(touched[key]) == 1:
                    found.append((action, touched[key][0]))
                continue
            if len(names) == 1:
                (name,) = names
                found.append((action, self._launched(name, action)))
        return found

    def _launched(self, name: str, action: Action) -> float:
        """When a process started, or the wrapper around it, if that was during the action.

        An action that launches something in the background is over at once. Its wrapper started in
        time, but may run the command a moment later. Were the clocks wrong, both would be late.
        """
        started = self.processes[name].start
        process = self.processes[name]
        while action.end is not None and process.start > action.end:
            above = self.processes.get(process.parent or "")
            if above is None or above.parent is None:
                return started  # the recorded program itself launched it
            process = above
        return started if self._outside(process.start, action) else process.start

    def _key(self, action: Action) -> str:
        if action.command is not None or action.argv is not None:
            return action.command or shlex.join(action.argv or ())
        if action.host is not None:
            return f"{_as_address(action.host)}:{action.port}"
        return self._target_path(action) or ""

    # ---- processes

    def _link_processes(self) -> None:
        roots = [p for p in self.processes.values() if p.parent is None]
        if roots:
            self.agent_processes.add(min(roots, key=lambda p: p.start).id)
        exact = self._fitting(_is_command)
        ran_by: dict[str, list[int]] = defaultdict(list)
        for name, found in exact.items():
            for action in found:
                ran_by[action.id].append(self.processes[name].first)
        wrapped: dict[str, list[Action]] = {}
        for name, found in self._fitting(_contains_command).items():
            if name in exact:
                continue
            # If something outside this wrapper ran the exact command, either could be the action.
            wrapper = self.processes[name]
            if rivals := [a for a in found if not _holds(wrapper, ran_by[a.id])]:
                exact[name] = rivals
            else:
                wrapped[name] = found
        self._settle(exact, "exact-command")
        launchers = Counter(
            p.parent for p in self.processes.values() if p.link and p.link.action_id
        )
        if busiest := launchers.most_common(1):
            self.agent_processes.add(busiest[0][0] or "")
        free = {process.id for process in self._agent_side()}
        self._settle({p: a for p, a in wrapped.items() if p in free}, "contained-command")
        self._link_by_pieces()
        self._link_fed_shells()
        self._inherit()

    def _link_by_pieces(self) -> None:
        """Recognise a process by what it goes on to run, when its own arguments say nothing.

        This covers a command put in a script file, and commands fed to a shell the agent keeps
        open: the programs that then run are the pieces of the command.
        """
        self.shells = {
            process.id
            for process in self._agent_side()
            if process.execs and _reads_commands(process.execs[-1])
        }
        done_by: dict[str, list[int]] = defaultdict(list)
        for process in self.processes.values():
            if process.link and process.link.action_id:
                done_by[process.link.action_id].append(process.first)
                self.origin[process.link.action_id] = process.parent
        pieces = self._pieces_run()

        found: dict[str, list[tuple[_Process, str]]] = defaultdict(list)
        for process in _outermost(
            self._agent_side(), lambda p: bool(self._piece_in(p, pieces, done_by))
        ):
            action_id, piece = self._piece_in(process, pieces, done_by) or ("", ())
            found[action_id].append((process, shlex.join(piece)))

        for action_id, group in found.items():
            origins = {process.parent for process, _ in group}
            # A shell can start many processes for one command. The agent starts just one.
            if len(group) > 1 and not (len(origins) == 1 and origins <= self.shells):
                others = [process.id for process, _ in group]
                for process, _ in group:
                    process.link = self._undecided(process, (action_id,), others)
                continue
            for process, ran in group:
                self.origin[action_id] = process.parent
                process.link = Link(
                    action_id,
                    LIKELY,
                    "piece-of-command",
                    f"Process {process.id} started while {action_id} was running. It, or something "
                    f"it started, ran {_short(ran)}, which is part of that action's command. "
                    "Nothing else accounts for that action",
                    (action_id,),
                )

    def _pieces_run(self) -> dict[str, list[tuple[int, tuple[str, ...]]]]:
        """For each command action, where in the tree, in good time, a piece of its command ran."""
        found: dict[str, list[tuple[int, tuple[str, ...]]]] = defaultdict(list)
        commands = [a for a in self.actions if a.type == "command"]
        for process in sorted(self.processes.values(), key=lambda p: p.first):
            for action in commands:
                if action.start - self.early <= process.start and (
                    action.end is None or process.start <= action.end + SOON
                ):
                    for argv in process.execs:
                        if _is_piece(argv, action):
                            found[action.id].append((process.first, argv))
                            break
        return found

    def _piece_in(
        self,
        process: _Process,
        pieces: dict[str, list[tuple[int, tuple[str, ...]]]],
        done_by: dict[str, list[int]],
    ) -> tuple[str, tuple[str, ...]] | None:
        """The one action, if any, that this process and its descendants alone acted out."""
        fits = []
        for action in self._active(process.start):
            ran = pieces.get(action.id, [])
            index = bisect_left(ran, (process.first, ()))
            if (
                index < len(ran)
                and ran[index][0] <= process.last
                and _holds(process, done_by[action.id])
            ):
                fits.append((action.id, ran[index][1]))
        return fits[0] if len(fits) == 1 else None

    def _link_fed_shells(self) -> None:
        """Whatever else such a shell does belongs to the one command it can be busy with."""
        for process in self._agent_side():
            if process.parent in self.shells:
                programs = [argv[0] for argv in process.execs]
                process.link = self._fed_to_shell(process.parent, process.start, programs)

    def _fed_to_shell(self, shell: str, time: float, names: list[str]) -> Link | None:
        waiting = [
            a
            for a in self._active(time)
            if a.type == "command" and self.origin.get(a.id, shell) == shell
        ]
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
            (waiting[0].id,),
        )

    def _agent_side(self) -> list[_Process]:
        """Started processes that belong to no action so far, and neither do their ancestors."""
        found: list[_Process] = []
        queue = [p for p in self.processes.values() if p.parent is None]
        while queue:
            for child in queue.pop().children:
                process = self.processes[child]
                if process.link is None:
                    found.append(process)
                    queue.append(process)
        return found

    def _fitting(self, fits: _Fits) -> dict[str, list[Action]]:
        """For each unlinked process: active actions whose command fits a program it ran."""
        return {
            process.id: found
            for process in self._agent_side()
            if (
                found := [
                    action
                    for action in self._active(process.start)
                    if any(fits(argv, action) for argv in process.execs)
                ]
            )
        }

    def _settle(self, choices: dict[str, list[Action]], rule: str) -> None:
        """Pair processes with actions, one process per action, only where there is no choice."""
        # A child of a claimed process follows its parent, so it does not compete.
        outermost = _outermost((self.processes[name] for name in choices), lambda _: True)
        remaining = {process.id: {a.id for a in choices[process.id]} for process in outermost}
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
            itself = any(_is_command(argv, action) for argv in here.execs)
            how = "ran exactly" if itself else "ran a wrapper around"
            reason = (
                f"Process {process} was started by the agent's side while {action_id} was running "
                f"and {how} that action's command: {_short(text)}"
            )
            if not alone:
                rule_used = "elimination"
                # A few of its rivals are enough to name others: only one of them had no choice.
                same = sorted(set().union(*(remaining[rival] for rival in rivals[action_id][:5])))
                reason += (
                    f". {_listed(same, ' and ')} had the same command. If each started one "
                    "process, timing leaves only this pairing"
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
        # Each entry is a process, and the linked process it descends from, if any.
        queue: list[tuple[_Process, _Process | None]] = [
            (p, None) for p in self.processes.values() if p.parent is None
        ]
        while queue:
            process, source = queue.pop()
            if process.link:
                source = process
            elif source and source.link:
                top = source.link
                how = "" if process.parent == source.id else f", itself started from {source.id}"
                process.link = Link(
                    top.action_id,
                    top.status,
                    "inherited" if top.action_id else top.rule,
                    f"Process {process.id} was started by {process.parent}{how}. {top.reason}",
                    top.candidates,
                )
            queue.extend((self.processes[child], source) for child in process.children)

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
        when = f"when process {process_id} started"
        return Link(None, UNKNOWN, "agent-side", self._no_fit(process.start, "this program", when))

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
        who = "The agent" if by_agent else f"Process {event.proc}, which is not the agent itself,"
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
        renamed: dict[tuple[str, str], Link] = {}
        for index in sorted(direct, key=lambda i: self.events[i].time, reverse=True):
            event, link = self.events[index], direct[index]
            if event.path is None:
                continue
            if event.type == "file_rename" and link.action_id:
                renamed[event.proc, event.path] = link
            elif event.type == "file_write" and link.rule == "agent-side":
                onto = renamed.get((event.proc, event.path))
                if onto and onto.action_id in {a.id for a in self._active(event.time)}:
                    direct[index] = Link(
                        onto.action_id,
                        onto.status,
                        "renamed-onto-target",
                        f"This temporary file was then renamed. {onto.reason}",
                        onto.candidates,
                        onto.repeated,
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
            child = self.processes[event.proc].link  # the new process, if this was a fork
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
        """If one target is hit more than once, some hits may be the agent's own housekeeping."""
        hits: Counter[tuple[str, str]] = Counter()
        for index, link in direct.items():
            if link.rule in ("exact-target", "ambiguous"):
                hits.update((name, self.events[index].type) for name in link.candidates)
        for index, link in direct.items():
            if link.rule == "exact-target":
                times = hits[link.action_id or "", self.events[index].type]
                if times > 1:
                    reason = (
                        f"{link.reason}. That may have happened {times} times, and some of them "
                    )
                    reason += "may be housekeeping"
                    direct[index] = replace(link, status=LIKELY, reason=reason, repeated=True)

    # ---- shared

    def _active(self, time: float) -> list[Action]:
        return [
            a
            for a in self.actions
            if a.start - self.early <= time and (a.end is None or time <= a.end + self.late)
        ]

    def _undeclared(self, time: float, kind: str) -> list[Action]:
        """Active actions that could have done this but do not say what they did."""
        return [a for a in self._active(time) if a.type in _COULD_DO[kind] and not _declares(a)]

    def _no_fit(self, time: float, what: str, when: str = "at this moment") -> str:
        active = [a.id for a in self._active(time)]
        if not active:
            return f"No action was running {when}."
        return f"Running {when}: {_listed(active, ', ')}. None of them declared {what}."


_Fits = Callable[[tuple[str, ...], Action], bool]

_COULD_DO = {
    "command": ("command", "search", "other"),
    "file_open": ("file_read", "file_write", "file_edit", "search", "other"),
    "file_write": ("file_write", "file_edit", "other"),
    "file_rename": ("file_write", "file_edit", "other"),
    "file_link": ("other",),
    "file_delete": ("file_write", "file_edit", "file_delete", "other"),
    "connect": ("connect", "other"),
}


def _time_step(actions: Sequence[Action]) -> float:
    """The largest step that every time in the log is a multiple of. A few could be by chance."""
    times = [t for a in actions for t in (a.start, a.end) if t is not None]
    for step in COARSE_STEPS:
        if len(times) >= 8 and all(abs(t / step - round(t / step)) < 0.001 for t in times):
            return step
    return FINE_STEP


def _place(event: Event) -> str | None:
    return f"{event.address}:{event.port}" if event.type == "connect" else None


def _listed(names: Sequence[str], between: str) -> str:
    return between.join(names[:5]) + (" and others" if len(names) > 5 else "")


def _declares(action: Action) -> bool:
    return any(v is not None for v in (action.command, action.argv, action.path, action.host))


def _holds(process: _Process, places: Sequence[int]) -> bool:
    """Whether all these places in the tree are the process itself or below it."""
    return not places or (process.first <= min(places) and max(places) <= process.last)


def _outermost(processes: Iterable[_Process], wanted: Callable[[_Process], bool]) -> list[_Process]:
    """The wanted processes, leaving out any that are below another one."""
    found: list[_Process] = []
    for process in sorted(processes, key=lambda p: p.first):
        if not (found and process.first <= found[-1].last) and wanted(process):
            found.append(process)
    return found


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
    number = 0
    stack = [(p, False) for p in processes.values() if p.parent is None]
    while stack:
        process, done = stack.pop()
        if done:
            process.last = number
            continue
        number += 1
        process.first = number
        stack.append((process, True))
        stack.extend((processes[child], False) for child in process.children)
    if lost := sorted(p.id for p in processes.values() if not p.first):
        raise TurncoatError(f"corrupt recording: process {lost[0]} is its own ancestor")
    return processes


def _reads_commands(argv: tuple[str, ...]) -> bool:
    """A shell started without a script or a command, so it takes commands from its input."""
    if argv[0].rsplit("/", 1)[-1].lstrip("-") not in ("sh", "bash", "dash", "zsh", "fish"):
        return False
    options = iter(argv[1:])
    for option in options:
        if option in ("-O", "+O", "-o", "+o", "--rcfile", "--init-file"):
            next(options, None)  # its value
        elif not option.startswith(("-", "+")) or re.fullmatch(r"-\w*c", option):
            return False  # a script, or a command
    return True


_OPERATORS = "();<>|&\n"
_KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "{", "!", "time", "exec", "eval"}


def _is_piece(argv: tuple[str, ...], action: Action) -> bool:
    """These arguments are one of the simple commands inside the action's command."""
    return bool(action.command) and (
        _is_command(argv, action)
        or any(_expands_to(piece, argv) for piece in _pieces(action.command or ""))
    )


def _expands_to(piece: tuple[str, ...], argv: tuple[str, ...]) -> bool:
    """Whether the shell could have turned this piece into these arguments.

    A word with a variable or wildcard in it may become any words, but the program must be named.
    """
    if not piece or piece[0] != argv[0]:
        return False
    pattern = "\0".join(
        r"[^\0]*+(?:\0[^\0]*+)*?" if re.search(r"[$`*?\[]", word) else re.escape(word)
        for word in piece
    )
    return re.fullmatch(pattern, "\0".join(argv)) is not None


@lru_cache(maxsize=4096)
def _pieces(command: str) -> frozenset[tuple[str, ...]]:
    """Split a shell command into the simple commands in it, without their redirections."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=_OPERATORS)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    pieces: set[tuple[str, ...]] = set()
    words: list[str] = []
    skip_next = False
    try:
        tokens = [*lexer, ";"]
    except ValueError:
        return frozenset()  # broken quoting
    for token in tokens:
        if token and set(token) <= set(_OPERATORS):
            skip_next = "<" in token or ">" in token  # the next word is a file name
            if skip_next:
                if words and words[-1].isdigit():
                    pieces.add(tuple(words[:-1]))  # the 2 in 2>errors
                continue
            pieces.add(tuple(words))
            words = []
        elif skip_next:
            skip_next = False
        elif words or not (token in _KEYWORDS or re.match(r"\w+=", token)):
            words.append(token)
    return frozenset(pieces - {()})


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
    return _shell_text(argv) == action.command or argv == _split(action.command)


def _shell_text(argv: tuple[str, ...]) -> str | None:
    """What a shell was told to run, for arguments like ``sh -c TEXT``."""
    return argv[2] if len(argv) >= 3 and re.fullmatch(r"-\w*c", argv[1]) else None


@lru_cache(maxsize=4096)
def _split(command: str) -> tuple[str, ...]:
    """The command's words, or nothing if its quoting is broken."""
    try:
        return tuple(shlex.split(command))
    except ValueError:
        return ()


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
            rf"(?:^|['\"\n;&|({{]|\beval)[ \t]*+{re.escape(form)}\s*+(?:$|['\"\n;&|)}}<>]|\d>)", arg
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
