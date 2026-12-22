"""A linked session: actions, events, and which caused which. Saved as ``linked.json``."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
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
        path.write_text(json.dumps(data) + "\n")


def link_files(recording_path: Path, agent_log_path: Path) -> Session:
    """Link a recording with an agent log."""
    recording = read_recording(recording_path)
    log = read_agent_log(agent_log_path)
    events = sorted(recording.events, key=lambda event: (event.time, event.seq))
    links = link_events(events, log.actions, recording.header.get("cwd"))
    warnings = recording.warnings + log.warnings
    return Session(
        actions=log.actions,
        events=[LinkedEvent(e, link) for e, link in zip(events, links, strict=True)],
        header=recording.header,
        warnings=warnings,
    )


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
        raise TurncoatError(f"{path}: unsupported schema {data.get('schema')!r}")
    try:
        events = []
        for item in data["events"]:
            link = item.pop("link")
            link["candidates"] = tuple(link["candidates"])
            events.append(LinkedEvent(event_from_json(item), Link(**link)))
        actions = []
        for action in data["actions"]:
            action["argv"] = tuple(action["argv"]) if action["argv"] is not None else None
            actions.append(Action(**action))
        return Session(actions, events, data["header"], data["warnings"])
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise TurncoatError(f"{path}: damaged linked session ({error})") from error
