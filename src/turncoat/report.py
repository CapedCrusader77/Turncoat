"""Build one self-contained HTML page from a linked session.

Recorded text is hostile: a file can be named ``</script><script>...``. All of it travels as JSON
with ``<``, ``>`` and ``&`` escaped, and the page's script only ever inserts it as text. A content
security policy blocks any script but ours, and every network request.
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict
from html import escape
from importlib.resources import files
from typing import Any

from turncoat.rules import Alert
from turncoat.session import LinkedEvent, Session

# Files that programs load just to start. Folded away in the report, never dropped.
LIBRARY_FOLDERS = (
    "/usr/lib/",
    "/lib/",
    "/lib64/",
    "/usr/lib64/",
    "/usr/local/lib/",
    "/usr/share/locale",
)
LIBRARY_FILES = ("/etc/ld.so.cache", "/etc/ld.so.preload", "/etc/locale.alias", "/proc/filesystems")


def _box(name: str, text: str, *, on: bool = True, key: bool = False) -> str:
    mark = f'<span class="key {name}"></span>' if key else ""
    return f'<label><input type="checkbox" name="{name}"{" checked" * on}>{mark}{text}</label>'


_CONTROLS = f"""<form id="controls">
<input id="search" type="search" placeholder="Search events" aria-label="Search events">
<fieldset><legend>Show as</legend>
<label><input type="radio" name="view" value="timeline" checked>Timeline</label>
<label><input type="radio" name="view" value="actions">By action</label>
<label><input type="radio" name="view" value="tree">Process tree</label></fieldset>
<fieldset><legend>Link</legend>{_box("certain", "certain")}{_box("likely", "likely")}
{_box("unknown", "not linked")}</fieldset>
<fieldset><legend>Kind</legend>{_box("process", "process", key=True)}
{_box("file", "file", key=True)}{_box("connection", "connection", key=True)}
{_box("library", "library loads", on=False)}</fieldset>
</form>"""


def build_report(session: Session, alerts: Sequence[Alert] = ()) -> str:
    """The whole page as text."""
    css = files("turncoat").joinpath("report.css").read_text(encoding="utf-8")
    script = files("turncoat").joinpath("report.js").read_text(encoding="utf-8")
    policy = f"default-src 'none'; style-src '{_hash(css)}'; script-src '{_hash(script)}'"
    counts = Counter(item.link.status for item in session.events)
    header = session.header
    label = f'<p class="label">{_text(header["label"])}</p>' if header.get("label") else ""
    notes = "".join(f"<li>{_text(warning)}</li>" for warning in session.warnings)
    warnings = f'<h2>Warnings</h2><ul class="notes">{notes}</ul>' if notes else ""
    start = _start(session)
    raised = "".join(
        f'<li class="alert"><span class="when">{alert.time - start:.3f} s</span>'
        f"<span>{_text(alert.rule)}</span><span>{_text(alert.action_id or 'not linked')}</span>"
        f'<span class="mono">{_text(alert.message)}</span></li>'
        for alert in alerts
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Turncoat report</title>
<style>{css}</style>
</head>
<body>
<h1>Turncoat report</h1>
{label}
<p>Recorded: <code>{_text(" ".join(header.get("command", [])))}</code></p>
<p>{len(session.actions)} actions, {len(session.events)} events:
{counts["certain"]} certain, {counts["likely"]} likely, {counts["unknown"]} not linked.</p>
{warnings}
<h2>Alerts</h2>
<p class="soft">Baseline rules look at one event at a time. An alert is
not proof of unexpected behaviour.</p>
<ul>{raised or "<li>None.</li>"}</ul>
<h2>What happened</h2>
<p class="soft">What the agent logged and what the machine did. Open a row to see the evidence.
<span class="hint">Keys: / to search, arrows to move, right and left to open and close.</span></p>
{_CONTROLS}
<p id="shown" class="soft" role="status"></p>
<div id="view"></div>
<noscript><p>This report needs JavaScript. It makes no network requests.</p></noscript>
<script type="application/json" id="data">{_embed(_page_data(session))}</script>
<script>{script}</script>
</body>
</html>
"""


def _text(value: object) -> str:
    """Escape for HTML, and make names that are not valid text printable."""
    return escape(str(value).encode("utf-8", "backslashreplace").decode())


def _embed(data: dict[str, Any]) -> str:
    text = json.dumps(data, separators=(",", ":"))  # ASCII only, so odd names survive
    return text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")


def _hash(text: str) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()


def _page_data(session: Session) -> dict[str, Any]:
    reasons: dict[str, int] = {}
    named: dict[str, set[str]] = {}  # every word on each process's command lines
    for item in session.events:
        named.setdefault(item.event.proc, set()).update(item.event.argv or ())
    events = [_event_data(item, reasons, named[item.event.proc]) for item in session.events]
    return {
        "start": _start(session),
        "end": max(_times(session), default=0),
        "actions": [asdict(action) for action in session.actions],
        "events": events,
        "reasons": list(reasons),
    }


def _times(session: Session) -> list[float]:
    times = [item.event.time for item in session.events]
    return times + [t for a in session.actions for t in (a.start, a.end) if t is not None]


def _start(session: Session) -> float:
    return min(_times(session), default=0)


def _event_data(item: LinkedEvent, reasons: dict[str, int], named: set[str]) -> dict[str, Any]:
    event, link = item.event, item.link
    data = event.to_json() | {
        "action": link.action_id,
        "status": link.status,
        "rule": link.rule,
        "why": reasons.setdefault(link.reason, len(reasons)),
    }
    if link.repeated:
        data["repeated"] = True
    if item.triggered_by:
        data["triggered_by"] = asdict(item.triggered_by)
    if (
        event.type == "file_open"
        and is_library(event.path, event.real_path)
        # but not if somebody asked for exactly this file
        and link.rule not in ("exact-target", "inside-target")
        and event.path not in named
    ):
        data["library"] = True
    return data


def is_library(path: str | None, real_path: str | None) -> bool:
    """A file programs load just to start, rather than something they were asked to read.

    Both names must say so, or a link in a library folder could hide what it leads to.
    """
    return all(
        name.startswith(LIBRARY_FOLDERS) or name in LIBRARY_FILES
        for name in (path or "", real_path or path or "")
    )
