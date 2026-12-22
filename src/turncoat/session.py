"""A linked session: actions, events, and which caused which. Saved as ``linked.json``."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from turncoat.agentlog import Action, read_agent_log
from turncoat.errors import TurncoatError
from turncoat.events import SCHEMA, Event, event_from_json, read_recording
from turncoat.linker import Link, link_events


@dataclass(frozen=True, slots=True)
class LinkedEvent:
    event: Event
    link: Link


@dataclass(slots=True)
class Session:
    """Events are in time order."""

    actions: list[Action]
    events: list[LinkedEvent]
    header: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def save(self, path: Path) -> None:
        data = {
            "kind": "linked",
            "schema": SCHEMA,
            "header": self.header,
            "warnings": self.warnings,
            "actions": [asdict(action) for action in self.actions],
            "events": [item.event.to_json() | {"link": asdict(item.link)} for item in self.events],
        }
        path.touch(mode=0o600)
        path.write_text(json.dumps(data | {"sha256": _checksum(data)}) + "\n")


def link_files(recording_path: Path, agent_log_path: Path, clock_offset: float = 0.0) -> Session:
    """Link a recording with an agent log. ``clock_offset`` is added to the agent log's times."""
    recording = read_recording(recording_path)
    log = read_agent_log(agent_log_path)
    events = sorted(recording.events, key=lambda event: (event.time, event.seq))
    actions = [
        replace(
            a, start=a.start + clock_offset, end=None if a.end is None else a.end + clock_offset
        )
        for a in log.actions
    ]
    links, warnings = link_events(events, actions, recording.header.get("cwd"))
    if clock_offset:
        warnings.append(f"The agent log's times were shifted by {clock_offset:+g} s, as asked.")
    linked = [LinkedEvent(e, link) for e, link in zip(events, links, strict=True)]
    warnings += _tampering(linked, [recording_path, agent_log_path])
    return Session(
        actions=actions,
        events=linked,
        header=recording.header,
        warnings=recording.warnings + log.warnings + warnings,
    )


def _tampering(events: list[LinkedEvent], evidence: list[Path]) -> list[str]:
    """Actions that changed the files we judge them by. The agent's own logging is no action."""
    files = {str(path.resolve()) for path in evidence}
    changes = ("file_write", "file_rename", "file_delete")
    found = {
        f"Action {item.link.action_id} changed {path}. Do not trust that file: an action has no "
        "business there, and may be hiding something."
        for item in events
        if item.link.action_id and item.event.type in changes and item.event.ok is not False
        for path in (item.event.path, item.event.real_path, item.event.to_path)
        if path in files
    }
    return sorted(found)


def load_session(path: Path) -> Session:
    """Read ``linked.json`` back."""
    try:
        data = json.loads(path.read_bytes())
    except OSError as error:
        raise TurncoatError(f"cannot read {path}: {error.strerror}") from error
    except ValueError as error:
        raise TurncoatError(f"{path}: not valid JSON") from error
    if not isinstance(data, dict) or data.get("kind") != "linked":
        raise TurncoatError(f"{path}: this is not a linked session")
    if data.get("schema") != SCHEMA:
        raise TurncoatError(f"{path}: unsupported schema")
    if data.pop("sha256", None) != _checksum(data):  # so what follows is just as we saved it
        raise TurncoatError(f"{path}: the checksum is wrong, so the file is damaged. Link again")
    events = []
    for item in data["events"]:
        link = item.pop("link")
        link["candidates"] = tuple(link["candidates"])
        events.append(LinkedEvent(event_from_json(item), Link(**link)))
    actions = []
    for action in data["actions"]:
        action["argv"] = None if action["argv"] is None else tuple(action["argv"])
        actions.append(Action(**action))
    return Session(actions, events, data["header"], data["warnings"])


def _checksum(data: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()
