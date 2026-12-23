"""A scripted stand-in for an AI coding agent. No model, no network beyond loopback.

It runs the operations in a JSON script and logs each one the way a real agent harness does:
an ID, a type, what it was asked to do, a start and an end.

Operations marked ``hidden`` run the same way but are not logged. They play the part of the
agent's own housekeeping, which must not be linked to any action.

With a ``hook`` command in the script, it also calls that before and after each operation, with the
input Claude Code would give it according to its documentation. That is still a simulation.

If given a truth descriptor, it also writes which thread or child process served which action.
That descriptor is opened by the test harness, so the answers never appear in the recording.
"""

from __future__ import annotations

import json
import os
import shlex
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import IO, Any

Op = dict[str, Any]

DETAIL_KEYS = ("command", "argv", "path", "host", "port")
CHILD_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/nonexistent"}


def _clock_ms() -> float:
    """Whole milliseconds, rounded down, like most real agent logs."""
    return time.time_ns() // 1_000_000 / 1000


class Agent:
    def __init__(self, log: IO[str], truth: IO[str] | None) -> None:
        self._log = log
        self._truth = truth
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._children: list[subprocess.Popen[bytes]] = []
        self._shells: dict[str, subprocess.Popen[bytes]] = {}
        self._hook = ""

    def run(self, script: dict[str, Any]) -> None:
        self._hook = script.get("hook", "")
        repeating = [
            threading.Thread(target=self._repeat, args=(op,)) for op in script.get("repeat", [])
        ]
        wanted = {op["session"] for op in flatten(script["steps"]) if op.get("session")}
        for name in sorted(wanted, key=str):
            self._start_shell(name, script.get("shells", {}).get(name, ["/bin/sh"]))
        for thread in repeating:
            thread.start()
        try:
            for step in script["steps"]:
                if "sleep" in step:
                    time.sleep(step["sleep"])
                elif "parallel" in step:
                    with ThreadPoolExecutor(len(step["parallel"])) as pool:
                        list(pool.map(self._run_op, step["parallel"]))
                else:
                    self._run_op(step)
        finally:
            self._stop.set()  # or the housekeeping would go on for ever
        for thread in repeating:
            thread.join()
        for shell in self._shells.values():
            assert shell.stdin
            shell.stdin.close()
            shell.wait()

    def _repeat(self, op: Op) -> None:
        while not self._stop.wait(op["every"]):
            self._run_op(op)

    def _run_op(self, op: Op) -> None:
        time.sleep(op.get("delay", 0))
        hidden = op.get("hidden", False)
        action = None if hidden else op["id"]
        if not hidden:
            self._call_hook("PreToolUse", op)
            detail = {key: op[key] for key in DETAIL_KEYS if key in op}
            self._write_log(
                event="start", action_id=action, type=op["type"], time=_clock_ms(), detail=detail
            )
        began = time.time()
        try:
            ok = self._perform(op, action)
        except OSError:
            ok = False
        took = time.time() - began
        self._write_truth(action=action, tid=threading.get_native_id(), t0=began, t1=time.time())
        if not hidden:
            status = "ok" if ok else "error"
            self._write_log(event="end", action_id=action, time=_clock_ms(), status=status)
            self._call_hook("PostToolUse" if ok else "PostToolUseFailure", op, took)

    def _call_hook(self, event: str, op: Op, took: float = 0.0) -> None:
        """Do what the hook reference says Claude Code does: JSON on standard input, sh -c."""
        if not self._hook:
            return
        tool, given = _as_claude_would(op)
        about: dict[str, Any] = {"session_id": "simulated", "cwd": os.getcwd()}
        about |= {"hook_event_name": event, "tool_name": tool, "tool_use_id": op["id"]}
        if event != "PreToolUse":
            about["duration_ms"] = round(1000 * took)
        text = json.dumps(about | {"tool_input": given})
        subprocess.run(["/bin/sh", "-c", self._hook], input=text, text=True, check=False)

    def _perform(self, op: Op, action: str | None) -> bool:
        kind = op["type"]
        if kind == "command":
            return self._run_in_session(op) if op.get("session") else self._spawn(op, action)
        if kind == "connect":
            with socket.create_connection((op["host"], op["port"]), timeout=5):
                return True
        path = Path(op["path"])
        if kind == "file_read":
            path.read_bytes()
        elif kind == "file_write":
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a" if op.get("append") else "w", encoding="utf-8") as out:
                out.write("simulated\n")
        elif kind == "file_edit":
            text = path.read_text(encoding="utf-8")
            temporary = path.with_name(f".{path.name}.tmp")
            temporary.write_text(text + "simulated edit\n", encoding="utf-8")
            temporary.replace(path)
        elif kind == "file_delete":
            path.unlink()
        elif kind == "search":
            for found in sorted(path.rglob("*")):
                if found.is_file():
                    found.read_bytes()
        else:
            raise ValueError(f"unknown operation type {kind!r}")
        return True

    def _spawn(self, op: Op, action: str | None) -> bool:
        if "launch" in op:  # what really runs, when the log only shows the command
            argv = op["launch"]
        elif "argv" in op:
            argv = op["argv"]
        else:
            shell = op.get("shell", "/bin/sh")
            argv = [shell, "-c", op.get("wrapped", op["command"])]
        before = time.time()
        child = subprocess.Popen(
            argv,
            env=CHILD_ENV,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._write_truth(action=action, pid=child.pid, t0=before)
        if op.get("background"):
            self._children.append(child)
            return True
        try:
            return child.wait(timeout=op.get("timeout", 30)) == 0
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            return False

    def _start_shell(self, name: str, argv: list[str]) -> None:
        before = time.time()
        shell = subprocess.Popen(argv, env=CHILD_ENV, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self._shells[name] = shell
        self._write_truth(action=None, pid=shell.pid, t0=before, shell=True)

    def _run_in_session(self, op: Op) -> bool:
        """Send the command to one long-lived shell, as some agents do."""
        shell = self._shells[op["session"]]
        assert shell.stdin and shell.stdout
        # The reply starts on a new line even if the command's output did not end with one.
        shell.stdin.write(f"{op['command']}\nprintf '\\ndone %s\\n' $?\n".encode())
        shell.stdin.flush()
        for line in shell.stdout:
            if line.startswith(b"done "):
                return line == b"done 0\n"
        return False

    def _write_log(self, **entry: Any) -> None:
        with self._lock:
            self._log.write(json.dumps(entry) + "\n")
            self._log.flush()

    def _write_truth(self, **entry: Any) -> None:
        if self._truth:
            with self._lock:
                self._truth.write(json.dumps(entry) + "\n")
                self._truth.flush()


def _as_claude_would(op: Op) -> tuple[str, dict[str, Any]]:
    """The tool Claude Code has for this, and its input. It has none for some operations."""
    path = str(Path(op.get("path", "")).absolute())
    match op["type"]:
        case "command":
            return "Bash", {
                "command": op.get("command") or shlex.join(op["argv"]),
                "run_in_background": op.get("background", False),
            }
        case "file_read":
            return "Read", {"file_path": path}
        case "file_write":
            return "Write", {"file_path": path, "content": "simulated\n"}
        case "file_edit":
            return "Edit", {"file_path": path, "old_string": "", "new_string": "simulated"}
        case "search":
            return "Grep", {"path": path, "pattern": "x"}
        case "connect":
            return "WebFetch", {"url": f"http://{op['host']}:{op['port']}/", "prompt": "x"}
        case other:
            return f"mcp__simulated__{other}", {}


def flatten(steps: list[dict[str, Any]]) -> list[Op]:
    """Every operation in a script, with parallel groups opened up."""
    ops: list[Op] = []
    for step in steps:
        ops.extend(step.get("parallel", [step] if "type" in step else []))
    return ops


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print("usage: agent SCRIPT.json AGENT_LOG [TRUTH_FD]", file=sys.stderr)
        return 2
    script = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    truth = os.fdopen(int(argv[2]), "w", encoding="utf-8") if len(argv) == 3 else None
    with Path(argv[1]).open("a", encoding="utf-8") as log:
        Agent(log, truth).run(script)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
