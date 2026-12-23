"""Turn a log made by Claude Code's hooks into an agent log Turncoat can link.

UNVERIFIED on real sessions. Everything here comes from the official reference as it was on 23
December 2026, https://code.claude.com/docs/en/hooks. It was tried on made-up samples, and on the
real Claude Code 2.1.357 with a script in place of the model. What the reference does not provide is
reported, never filled in.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from turncoat.claude_hook import keep
from turncoat.errors import TurncoatError
from turncoat.events import CUT_OFF, is_time, read_json_lines

UNVERIFIED = (
    "UNVERIFIED: this importer was written from the official documentation of 23 December 2026 and "
    "has never been tried on a real session. Check a few actions by hand."
)

_KINDS = {
    **dict.fromkeys(("Bash", "PowerShell", "Monitor"), "command"),
    "Read": "file_read",
    "Write": "file_write",
    **dict.fromkeys(("Edit", "NotebookEdit"), "file_edit"),
    **dict.fromkeys(("Glob", "Grep"), "search"),
    "WebFetch": "connect",
    **dict.fromkeys(("Agent", "Task"), "subagent"),  # Task is its name before version 2.1.63
}
_RESULTS = {"PostToolUse": "ok", "PostToolUseFailure": "error", "PermissionDenied": "denied"}
_DEFAULT_PORTS = {"http": 80, "https": 443}


@dataclass(slots=True)
class _Call:
    """One tool call, put together from the hooks that mention it."""

    id: str
    tool: str
    start: float
    given: dict[str, Any]
    end: float | None = None
    status: str | None = None
    duration: float | None = None
    timed_out: bool | None = None
    background: bool | None = None
    started_agent: str | None = None


@dataclass(slots=True)
class Imported:
    """Lines for ``agent.jsonl``, and what the hook log could not tell."""

    lines: list[dict[str, Any]]
    actions: int
    notes: list[str] = field(default_factory=list)


def import_hooks(path: Path, session: str | None = None) -> Imported:
    """Read one session from a hook log. Raises with a line number if the log is broken."""
    reader = _Reader(path)
    entries = reader.entries()
    sessions = sorted({str(entry.get("session_id")) for _, entry in entries})
    if session is None and len(sessions) > 1:
        raise TurncoatError(
            f"{path} holds {len(sessions)} sessions. Choose one with --session: "
            + ", ".join(sessions[:10])
        )
    if session is not None and session not in sessions:
        raise TurncoatError(f"{path} holds no session with that ID")
    for number, entry in entries:
        if session is None or str(entry.get("session_id")) == session:
            reader.take(number, entry)
    return reader.finish()


class _Reader:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.calls: dict[str, _Call] = {}
        self.agent_types: dict[str, str] = {}
        self.agent_stops: dict[str, float] = {}
        self.notes: list[str] = []
        self.batches: dict[str, float] = {}
        self.strangers: list[str] = []  # results without a call
        self.repeats: list[str] = []
        self.unused: Counter[str] = Counter()

    def entries(self) -> list[tuple[int, dict[str, Any]]]:
        found = []
        for number, _, entry in read_json_lines(self.path):
            if entry is CUT_OFF:
                self.notes.append("The hook log was cut short. Later actions are missing.")
                break
            if not isinstance(entry, dict):
                raise self._wrong(number, "not a JSON object")
            time = entry.get("time")
            if not isinstance(time, (int, float)) or isinstance(time, bool) or not is_time(time):
                raise self._wrong(
                    number,
                    "'time' is missing or not a time in seconds. Claude Code does not provide one, "
                    "so the log must be made with Turncoat's own hook",
                )
            if not isinstance(entry.get("hook_event_name"), str):
                raise self._wrong(number, "'hook_event_name' is missing or not text")
            # The same filter the hook uses, in case the log was made some other way.
            found.append((number, keep(entry, float(time))))
        if not found:
            raise TurncoatError(f"{self.path} is empty. Did the hook run?")
        return found

    def _wrong(self, number: int, what: str) -> TurncoatError:
        return TurncoatError(f"{self.path}, line {number}: {what}")

    # ---- one hook at a time

    def take(self, number: int, entry: dict[str, Any]) -> None:
        event, time = entry["hook_event_name"], entry["time"]
        if event == "PreToolUse" or event in _RESULTS:
            name, tool = entry.get("tool_use_id"), entry.get("tool_name")
            if not isinstance(name, str) or not name:
                raise self._wrong(number, "'tool_use_id' is missing or not text")
            if not isinstance(tool, str) or not tool:
                raise self._wrong(number, "'tool_name' is missing or not text")
            call = self.calls.get(name)
            if event == "PreToolUse":
                if call:
                    self.repeats.append(name)
                else:
                    self.calls[name] = _Call(name, tool, time, entry)
            elif call is None:
                self.strangers.append(name)
            elif time < call.start:
                raise self._wrong(
                    number, "this result is older than its call. Was the clock set back?"
                )
            else:
                self._result(call, event, entry)
        elif event == "PostToolBatch":
            for item in entry.get("tool_calls", []):
                self.batches[item["tool_use_id"]] = time
        elif event in ("SubagentStart", "SubagentStop"):
            agent, kind = entry.get("agent_id"), entry.get("agent_type")
            if isinstance(agent, str):
                if isinstance(kind, str) and kind:
                    self.agent_types[agent] = kind
                if event == "SubagentStop":
                    self.agent_stops[agent] = time
        else:
            self.unused[event] += 1

    def _result(self, call: _Call, event: str, entry: dict[str, Any]) -> None:
        # Some set-ups run PostToolUse for failed calls as well. Failure is the stronger news.
        if call.status != "error":
            call.status = _RESULTS[event]
        call.end = entry["time"] if call.end is None else call.end
        if isinstance(entry.get("duration_ms"), (int, float)):
            call.duration = entry["duration_ms"] / 1000
        answer = entry.get("tool_response", {})
        call.timed_out = "timedOutAfterMs" in answer or bool(entry.get("timed_out"))
        if "backgroundTaskId" in answer:
            call.background = True
        if isinstance(answer.get("agentId"), str):
            call.started_agent = answer["agentId"]
            if answer.get("status") != "completed":
                call.end = None  # it was only started, and works on in the background

    # ---- the whole session

    def finish(self) -> Imported:
        lines: list[dict[str, Any]] = []
        by_batch, endless, vague = [], [], Counter[str]()
        for call in sorted(self.calls.values(), key=lambda c: c.start):
            kind, detail = self._describe(call)
            if call.started_agent and call.end is None:
                stopped = self.agent_stops.get(call.started_agent, 0.0)
                call.end = stopped if stopped >= call.start else None
            elif call.end is None and call.id in self.batches:
                call.end = max(self.batches[call.id], call.start)
                by_batch.append(call.id)
            if kind == "other":
                vague[call.tool] += 1
            start = {"event": "start", "action_id": call.id, "type": kind, "time": call.start}
            lines.append(start | {"detail": detail})
            if call.end is None:
                endless.append(call.id)
                continue
            end: dict[str, Any] = {"event": "end", "action_id": call.id, "time": call.end}
            if call.status:
                end["status"] = call.status
            if call.duration is not None:
                end["duration"] = call.duration
            if call.timed_out is not None:
                end["timed_out"] = call.timed_out
            lines.append(end)
        lines.sort(key=lambda line: (line["time"], line["event"] == "end"))
        self._explain(by_batch, endless, vague)
        return Imported(lines, len(self.calls), self.notes)

    def _describe(self, call: _Call) -> tuple[str, dict[str, Any]]:
        """The action's type, and what the log says about it. Nothing is guessed."""
        given = call.given.get("tool_input", {})
        kind = _KINDS.get(call.tool, "other")
        detail: dict[str, Any] = {"tool": call.tool}
        cwd = call.given.get("cwd")
        if cwd:
            detail["cwd"] = cwd
        if kind == "command" and isinstance(given.get("command"), str):
            detail["command"] = given["command"]
        elif kind.startswith("file") and (path := given.get("file_path") or _notebook(given)):
            detail["path"] = path
        elif kind == "search" and (path := given.get("path") or cwd):
            detail["path"] = path  # the reference says it defaults to the working folder
        elif kind == "connect" and (place := _place(given.get("url", ""))):
            detail["host"], detail["port"] = place
        elif kind != "subagent":
            kind = "other"  # an unknown tool, or a known one that did not say what it touched

        asked = given.get("run_in_background")
        if kind == "command":
            if call.tool == "Monitor" or asked is True:
                call.background = True  # the reference says Monitor always is
            elif asked is False and call.background is None:
                call.background = False
            if call.background is not None:
                detail["background"] = call.background
        limit = given.get("timeout", given.get("timeout_ms"))
        if isinstance(limit, (int, float)):
            detail["time_limit"] = limit / 1000
        agent = call.started_agent if kind == "subagent" else call.given.get("agent_id")
        if agent:
            detail["subagent_id"] = agent
            which = self.agent_types.get(agent) or (
                given.get("subagent_type") if kind == "subagent" else call.given.get("agent_type")
            )
            if which:
                detail["subagent_type"] = which
        return kind, detail

    def _explain(self, by_batch: list[str], endless: list[str], vague: Counter[str]) -> None:
        calls = self.calls.values()
        if by_batch:
            self.notes.append(
                f"{len(by_batch)} action(s) had no result of their own, so whether they worked is "
                "unknown. The end of their batch is used as the latest they can have ended: "
                f"{_some(by_batch)}"
            )
        if endless:
            self.notes.append(
                f"{len(endless)} action(s) have no end. They may have been refused, cancelled or "
                f"cut off. The hook reference names no event that would tell: {_some(endless)}"
            )
        if vague:
            listed = ", ".join(f"{tool} ({count})" for tool, count in sorted(vague.items()))
            self.notes.append(
                "These tools do not say what they touch, so they are logged as 'other'. While one "
                f"runs, nothing can be linked as certain: {listed}"
            )
        if late := [c.id for c in calls if c.background and c.status == "ok" and c.end is not None]:
            self.notes.append(
                f"{len(late)} command(s) ran in the background. Their end is when the agent got "
                f"its answer, not when the command ended: {_some(late)}"
            )
        silent = [c.id for c in calls if c.status in ("ok", "error") and c.duration is None]
        if silent:
            self.notes.append(
                f"{len(silent)} result(s) came without 'duration_ms', which is optional: "
                f"{_some(silent)}"
            )
        if self.strangers:
            self.notes.append(
                f"{len(self.strangers)} result(s) belong to calls that are not in the log. Their "
                f"start is unknown, so they were left out: {_some(self.strangers)}"
            )
        if self.repeats:
            self.notes.append(
                f"{len(self.repeats)} call(s) were announced more than once. The first time is "
                f"used: {_some(self.repeats)}"
            )
        if self.unused:
            listed = ", ".join(f"{name} ({n})" for name, n in sorted(self.unused.items()))
            self.notes.append(f"Lines about other events were not used: {listed}")


def _notebook(given: dict[str, Any]) -> str | None:
    path = given.get("notebook_path")
    return path if isinstance(path, str) else None


def _place(url: str) -> tuple[str, int] | None:
    parts = urlsplit(url)
    port = parts.port or _DEFAULT_PORTS.get(parts.scheme)
    return (parts.hostname, port) if parts.hostname and port else None


def _some(names: Iterable[str]) -> str:
    listed = list(names)
    return ", ".join(listed[:10]) + (" and others" if len(listed) > 10 else "")


def write_agent_log(imported: Imported, out: Path) -> None:
    """Save as ``agent.jsonl``. Never overwrites."""
    try:
        with out.open("x", encoding="utf-8") as file:
            out.chmod(0o600)
            file.writelines(json.dumps(line) + "\n" for line in imported.lines)
    except FileExistsError as error:
        raise TurncoatError(f"{out} already exists. Agent logs are never overwritten.") from error
