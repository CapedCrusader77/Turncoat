"""Read the agent's own action log."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from turncoat.errors import TurncoatError
from turncoat.events import CUT_OFF, is_time, read_json_lines
from turncoat.redact import redact_argv, redact_path, redact_text

ACTION_TYPES = (
    "command",
    "file_read",
    "file_write",
    "file_edit",
    "file_delete",
    "search",
    "connect",
    "subagent",  # only contains other actions, and is never the cause of anything itself
    "other",
)


@dataclass(frozen=True, slots=True)
class Action:
    """One thing the agent says it did. ``end`` is None if the log never says it finished."""

    id: str
    type: str
    start: float
    end: float | None = None
    status: str | None = None
    command: str | None = None
    argv: tuple[str, ...] | None = None
    path: str | None = None
    host: str | None = None
    port: int | None = None
    cwd: str | None = None
    # What some agents can say besides. None means the log does not say.
    tool: str | None = None
    background: bool | None = None
    subagent_id: str | None = None  # the subagent that did it, or for a subagent, itself
    subagent_type: str | None = None
    time_limit: float | None = None  # seconds the agent allowed it
    duration: float | None = None  # seconds the agent says it took
    timed_out: bool | None = None  # it reached its time limit


@dataclass(slots=True)
class AgentLog:
    actions: list[Action]
    warnings: list[str] = field(default_factory=list)


_DETAIL_TYPES: dict[str, tuple[type, ...]] = {
    "command": (str,),
    "path": (str,),
    "host": (str,),
    "port": (int,),
    "cwd": (str,),
    "tool": (str,),
    "background": (bool,),
    "subagent_id": (str,),
    "subagent_type": (str,),
    "time_limit": (int, float),
}


def _number(entry: dict[str, Any], name: str) -> float:
    value = entry.get(name)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"{name!r} is missing or not a number")
    if not is_time(value):
        raise ValueError(f"{name!r} is not a sensible time in seconds")
    return float(value)


def _started(entry: dict[str, Any]) -> dict[str, Any]:
    kind = entry.get("type")
    if kind not in ACTION_TYPES:
        raise ValueError(f"'type' is not a known action type: {', '.join(ACTION_TYPES)}")
    detail = entry.get("detail", {})
    if not isinstance(detail, dict):
        raise ValueError("'detail' is not an object")
    values: dict[str, Any] = {"type": kind, "start": _number(entry, "time")}
    for name, expected in _DETAIL_TYPES.items():
        if name in detail:
            wrong_bool = isinstance(detail[name], bool) and bool not in expected
            if not isinstance(detail[name], expected) or wrong_bool:
                raise ValueError(f"detail {name!r} has the wrong type")
            values[name] = detail[name]
    if "path" in values:
        values["path"] = redact_path(values["path"])
    if "command" in values:
        values["command"] = redact_text(values["command"])
    if "argv" in detail:
        argv = detail["argv"]
        if not isinstance(argv, list) or not all(isinstance(arg, str) for arg in argv):
            raise ValueError("detail 'argv' has the wrong type")
        values["argv"] = tuple(redact_argv(argv))
    return values  # anything else in the detail, such as file contents, is dropped here


def read_agent_log(path: Path) -> AgentLog:
    """Load and check a log. Contradictions raise; a cut-off ending becomes a warning."""
    actions: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    never_started: list[str] = []
    for number, _, entry in read_json_lines(path):
        where = f"{path}, line {number}"
        if entry is CUT_OFF:
            warnings.append("The agent log was cut short. Later actions are missing.")
            break
        if not isinstance(entry, dict):
            raise TurncoatError(f"{where}: not a JSON object")
        try:
            action_id = entry.get("action_id")
            if not isinstance(action_id, str) or not action_id:
                raise ValueError("'action_id' is missing or not text")
            if entry.get("event") == "start":
                if action_id in actions:
                    raise ValueError(f"action {action_id!r} starts twice")
                actions[action_id] = _started(entry)
            elif entry.get("event") == "end":
                action = actions.get(action_id)
                if action is None:
                    never_started.append(action_id)
                    continue
                end = _number(entry, "time")
                if "end" in action:
                    raise ValueError(f"action {action_id!r} ends twice")
                if end < action["start"]:
                    raise ValueError(
                        f"action {action_id!r} ends before it starts. Was the clock set back?"
                    )
                action["end"] = end
                action["status"] = str(entry.get("status", "")) or None
                if "duration" in entry:
                    action["duration"] = _number(entry, "duration")
                if "timed_out" in entry:
                    action["timed_out"] = entry["timed_out"] is True
            else:
                raise ValueError("'event' is not 'start' or 'end'")
        except ValueError as error:
            raise TurncoatError(f"{where}: {error}") from error
    result = [Action(id=action_id, **values) for action_id, values in actions.items()]
    if never_started:
        warnings.append(
            f"{len(never_started)} action(s) end before the log says they started, or never start. "
            f"These ends were ignored: {', '.join(never_started[:10])}"
        )
    silent = [
        a.id
        for a in result
        if a.type not in ("other", "subagent") and not (a.command or a.argv or a.path or a.host)
    ]
    if silent:
        warnings.append(
            f"{len(silent)} action(s) do not say what they did, so almost nothing can be linked to "
            "them. That belongs in 'detail', as 'command', 'argv', 'path' or 'host': "
            f"{', '.join(silent[:10])}"
        )
    open_ended = [action.id for action in result if action.end is None]
    if open_ended:
        warnings.append(
            f"{len(open_ended)} action(s) have no end, so they may have been running at any later "
            f"time. Links to them are at most likely: {', '.join(open_ended[:10])}"
        )
    if not result:
        warnings.append("The agent log has no actions, so nothing can be linked.")
    return AgentLog(sorted(result, key=lambda action: action.start), warnings)
