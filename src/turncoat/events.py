"""Recorded system events and the file that holds them."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from turncoat.errors import TurncoatError

SCHEMA = 1

EVENT_TYPES = (
    "process_start",
    "exec",
    "process_exit",
    "file_open",
    "file_write",
    "file_rename",
    "file_delete",
    "connect",
)


@dataclass(frozen=True, slots=True)
class Event:
    """One thing that happened on the machine. ``docs/DESIGN.md`` explains the fields."""

    seq: int
    time: float
    type: str
    proc: str
    pid: int
    tid: int
    ok: bool | None = True  # None: the process died before we saw the result
    error: str | None = None
    parent: str | None = None
    exe: str | None = None
    argv: tuple[str, ...] | None = None
    exit_code: int | None = None
    signal: str | None = None
    path: str | None = None
    real_path: str | None = None
    to_path: str | None = None
    family: str | None = None
    transport: str | None = None
    address: str | None = None
    port: int | None = None

    def to_json(self) -> dict[str, Any]:
        """Only the fields that say something."""
        values = {name: getattr(self, name) for name in _FIELD_NAMES}
        return {k: v for k, v in values.items() if v is not None or k == "ok"}


_FIELD_NAMES = tuple(f.name for f in fields(Event))
_NUMBER = (int, float)
_EXPECTED: dict[str, tuple[type, ...]] = {
    "seq": (int,),
    "time": _NUMBER,
    "type": (str,),
    "proc": (str,),
    "pid": (int,),
    "tid": (int,),
    "ok": (bool, type(None)),
    "argv": (list,),
    "exit_code": (int,),
    "port": (int,),
}


def is_time(value: float) -> bool:
    """Rules out NaN, infinity and numbers too large to compare safely. JSON allows them all."""
    return 0 <= value < 1e12


def event_from_json(data: object) -> Event:
    """Check and convert one decoded line. Raises ValueError if anything is off."""
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    unknown = data.keys() - set(_FIELD_NAMES)
    if unknown:
        raise ValueError(f"unknown field {sorted(unknown)[0]!r}")
    for name in ("seq", "time", "type", "proc", "pid", "tid", "ok"):
        if name not in data:
            raise ValueError(f"missing field {name!r}")
    for name, value in data.items():
        allowed = _EXPECTED.get(name, (str,))
        if not isinstance(value, allowed) or (isinstance(value, bool) and bool not in allowed):
            raise ValueError(f"field {name!r} has the wrong type")
    if not is_time(data["time"]):
        raise ValueError("'time' is not a sensible time")
    if data["type"] not in EVENT_TYPES:
        raise ValueError(f"unknown event type {data['type']!r}")
    values = dict(data)
    if "argv" in values:
        if not all(isinstance(arg, str) for arg in values["argv"]):
            raise ValueError("field 'argv' has the wrong type")
        values["argv"] = tuple(values["argv"])
    return Event(**values)


@dataclass(slots=True)
class Recording:
    """Everything read from one ``events.jsonl``."""

    header: dict[str, Any]
    events: list[Event]
    footer: dict[str, Any] | None
    warnings: list[str] = field(default_factory=list)


CUT_OFF = object()


def read_json_lines(path: Path) -> Iterator[tuple[int, bytes, object]]:
    """Yield (line number, raw line, decoded line).

    A broken last line without a newline is what a crash leaves behind, so CUT_OFF stands in for it.
    A broken line anywhere else is corruption, and stops everything.
    """
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise TurncoatError(f"cannot read {path}: {error.strerror}") from error
    lines = raw.split(b"\n")
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            yield number, line, json.loads(line)
        except (ValueError, RecursionError) as error:
            if number == len(lines):
                yield number, line, CUT_OFF
                return
            raise TurncoatError(f"{path}, line {number}: not valid JSON") from error


def read_recording(path: Path) -> Recording:
    """Load and check a recording. Corruption raises; a cut-off ending becomes a warning."""
    header: dict[str, Any] | None = None
    footer: dict[str, Any] | None = None
    events: list[Event] = []
    digest = hashlib.sha256()
    for number, line, data in read_json_lines(path):
        where = f"{path}, line {number}"
        if footer is not None:
            raise TurncoatError(f"{where}: more data after the footer")
        if data is CUT_OFF:
            break
        if header is None:
            if not isinstance(data, dict) or data.get("kind") != "header":
                raise TurncoatError(f"{where}: this is not a Turncoat recording (no header)")
            if data.get("schema") != SCHEMA:
                raise TurncoatError(f"{where}: unsupported schema {data.get('schema')!r}")
            command = data.get("command", [])
            if not (
                isinstance(command, list)
                and all(isinstance(arg, str) for arg in command)
                and isinstance(data.get("cwd", ""), str)
            ):
                raise TurncoatError(f"{where}: the header is damaged")
            header = data
        elif isinstance(data, dict) and data.get("kind") == "footer":
            footer = data
            promised = footer.pop("sha256", None)
            digest.update(json.dumps(footer, separators=(",", ":")).encode())
            if promised != digest.hexdigest():
                raise TurncoatError(f"{path}: the checksum is wrong, so the recording is damaged")
        else:
            try:
                events.append(event_from_json(data))
            except ValueError as error:
                raise TurncoatError(f"{where}: {error}") from error
        digest.update(line + b"\n")
    if header is None:
        raise TurncoatError(f"{path}: the recording is empty")
    recording = Recording(header, events, footer)
    if footer is None:
        recording.warnings.append("The recording was cut short. Events after that point are lost.")
    elif footer.get("events") != len(events):
        raise TurncoatError(
            f"{path}: the footer promises {footer.get('events')} events but there are {len(events)}"
        )
    else:
        recording.warnings.extend(str(w) for w in footer.get("warnings", []))
    return recording
