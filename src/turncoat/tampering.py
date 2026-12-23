"""Did anything touch the evidence? The recording itself can say.

The agent's log is written by the agent, or by whatever helper it logs through. Anything else that
changes it, or the recording, may be hiding something, above all its own entries.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

from turncoat.events import Event
from turncoat.linker import Link

CHANGES = ("file_write", "file_rename", "file_link", "file_delete")


def find_tampering(
    events: Sequence[Event],
    links: Sequence[Link],
    evidence: Iterable[Path],
    hook_logs: Iterable[Path] = (),
) -> list[str]:
    """One warning for each program or action that changed a file we judge by.

    A hook log is written by many short programs that belong to no action, so there only actions
    are suspicious.
    """
    parents = {e.proc: e.parent for e in events if e.type == "process_start"}
    programs = {e.proc: " ".join(e.argv) for e in events if e.type == "exec" and e.argv}
    warnings: dict[str, None] = {}  # keeps their order
    watched = [(path, False) for path in evidence] + [(path, True) for path in hook_logs]
    for path, only_actions in watched:
        file = str(path.resolve())
        keeper: str | None = None
        for event, link in zip(events, links, strict=True):
            if event.type not in CHANGES or event.ok is False or not _touches(event, file):
                continue
            if keeper is None and not link.action_id and not link.candidates:
                keeper = event.proc  # whoever writes it first, before or outside any action
            if event.proc == keeper or (only_actions and not (link.action_id or link.candidates)):
                continue
            if link.action_id or link.candidates:
                who = "Action " + (link.action_id or " or ".join(link.candidates))
                advice = "An action has no business there, so do not trust that file."
            else:
                proc: str | None = event.proc
                while proc and proc not in programs:
                    proc = parents.get(proc)
                who = (
                    f"A program linked to no action ({programs.get(proc or '', event.proc)[:200]})"
                )
                advice = "Unless the agent writes its log that way, do not trust that file."
            warnings[f"{who} changed {file}. {advice}"] = None
    return list(warnings)


def _touches(event: Event, file: str) -> bool:
    """The file itself was changed or given another name, or a folder above it was moved."""
    names = {event.path, event.real_path, event.to_path} - {None}
    if file in names:
        return True
    moved = event.type in ("file_rename", "file_delete")
    return moved and any(file.startswith(f"{name}/") for name in names)
