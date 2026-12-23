"""Keep a log of what Claude Code says it does. Claude Code itself runs this, as a hook.

UNVERIFIED on real sessions. Written from the official documentation of 23 December 2026:
https://code.claude.com/docs/en/hooks for what a hook receives, and
https://code.claude.com/docs/en/agent-sdk/typescript for what tools answer.
``examples/claude-code-hooks.json`` is the configuration.

Claude Code hands over one JSON object on standard input. It has no time in it, so this adds one.
It does hold file contents, command output and prompts, so this copies only the few fields named
below, and drops the rest before anything is written.

This must never get in the agent's way. It prints nothing on standard output, which Claude Code
would read, and never exits with 2, which would block the agent's tool.
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Any
from urllib.parse import urlsplit

from turncoat.redact import redact_path, redact_text

LOG_VARIABLE = "TURNCOAT_HOOK_LOG"

_AS_THEY_ARE = (
    *("hook_event_name", "session_id", "agent_id", "agent_type"),
    *("tool_name", "tool_use_id", "duration_ms", "timed_out"),
)
_FROM_TOOL_INPUT = ("run_in_background", "timeout", "timeout_ms", "subagent_type")
_PATHS = ("file_path", "notebook_path", "path")
# Of what a tool answered: which subagent or background task it started, and whether it was cut
# short. Never what it printed or read.
_FROM_ANSWER = ("agentId", "backgroundTaskId", "timedOutAfterMs", "interrupted")


def keep(given: dict[str, Any], now: float) -> dict[str, Any]:
    """The line to log: only what linking needs, with secrets hidden."""
    kept: dict[str, Any] = {"time": round(now, 6)}
    kept |= {name: given[name] for name in _AS_THEY_ARE if _is_plain(given.get(name))}
    if isinstance(cwd := given.get("cwd"), str):
        kept["cwd"] = redact_path(cwd)
    if isinstance(tool := given.get("tool_input"), dict):
        wanted = {name: tool[name] for name in _FROM_TOOL_INPUT if _is_plain(tool.get(name))}
        wanted |= {n: redact_path(tool[n]) for n in _PATHS if isinstance(tool.get(n), str)}
        if isinstance(command := tool.get("command"), str):
            wanted["command"] = redact_text(command)
        if isinstance(url := tool.get("url"), str):
            wanted["url"] = _origin(url)
        kept["tool_input"] = wanted
    if isinstance(answer := given.get("tool_response"), dict):
        told = {name: answer[name] for name in _FROM_ANSWER if _is_plain(answer.get(name))}
        if given.get("tool_name") in ("Agent", "Task") and _is_plain(answer.get("status")):
            told["status"] = answer["status"]  # whether the subagent is done, or only started
        kept["tool_response"] = told
    # The text of an error holds the command's output. Only keep whether it was about time.
    if isinstance(error := given.get("error"), str):
        kept["timed_out"] = "Command timed out after" in error
    if isinstance(calls := given.get("tool_calls"), list):
        ids = [call.get("tool_use_id") for call in calls if isinstance(call, dict)]
        kept["tool_calls"] = [{"tool_use_id": name} for name in ids if isinstance(name, str)]
    return kept


def _is_plain(value: object) -> bool:
    return isinstance(value, (str, int, float, bool))


def _origin(url: str) -> str:
    """Scheme, host and port. The rest of an address can hold a login, a key or a search."""
    try:
        parts = urlsplit(url)
        port = f":{parts.port}" if parts.port else ""
        host = f"[{parts.hostname}]" if ":" in (parts.hostname or "") else parts.hostname or ""
    except ValueError:
        return ""
    return f"{parts.scheme}://{host}{port}"


def main() -> int:
    now = time.time()
    log = os.environ.get(LOG_VARIABLE)
    if not log:
        return 0  # not recording
    try:
        given = json.loads(sys.stdin.buffer.read())
        if not isinstance(given, dict):
            raise ValueError
        line = json.dumps(keep(given, now), separators=(",", ":")).encode() + b"\n"
        # One write to a file opened for appending, so hooks running at once cannot mix their lines.
        file = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(file, line)
        finally:
            os.close(file)
    except OSError as error:
        print(f"turncoat hook: cannot write the log: {error.strerror}", file=sys.stderr)
        return 1
    except (ValueError, RecursionError):
        print("turncoat hook: this is not a hook input. Nothing was logged", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
