"""Run a command under strace and save what it did."""

from __future__ import annotations

import json
import os
import select
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from turncoat.errors import TurncoatError
from turncoat.events import SCHEMA, Event
from turncoat.redact import redact_argv
from turncoat.strace import TRACED_CALLS, StraceParser

LONGEST_ARGUMENT = 131072  # Linux's limit for one argument, so none is cut short


@dataclass(frozen=True, slots=True)
class Result:
    exit_code: int | None
    events: int
    warnings: list[str]


def record(
    command: Sequence[str],
    out: Path,
    *,
    linger: float = 5.0,
    cwd: Path | None = None,
    pass_fds: Sequence[int] = (),
    label: str | None = None,
) -> Result:
    """Run ``command``, recording it and all its descendants into ``out``.

    When the command itself has ended but processes it left behind have not, wait ``linger``
    seconds more, then stop watching. Those processes carry on unharmed.
    """
    strace = shutil.which("strace")
    if not strace:
        raise TurncoatError("strace is not installed. On Debian or Ubuntu: apt install strace")
    folder = str((cwd or Path.cwd()).resolve())
    header = {
        "kind": "header",
        "schema": SCHEMA,
        "started": time.time(),
        "command": redact_argv(command),
        "cwd": folder,
        "label": label,
    }
    try:
        descriptor = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
    except FileExistsError as error:
        raise TurncoatError(f"{out} already exists. Recordings are never overwritten.") from error
    except OSError as error:
        raise TurncoatError(f"cannot create {out}: {error.strerror}") from error

    with os.fdopen(descriptor, "w") as file:
        file.write(json.dumps(header) + "\n")

        def save(event: Event) -> None:
            file.write(json.dumps(event.to_json(), separators=(",", ":")) + "\n")

        parser = StraceParser(save, cwd=folder)
        with tempfile.TemporaryDirectory(prefix="turncoat-") as private:
            fifo = Path(private, "trace")
            os.mkfifo(fifo, 0o600)
            source = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            try:
                process = _start(strace, fifo, command, folder, pass_fds)
                with _ignoring_interrupts():
                    stopped_early = _pump(source, process, parser, linger)
            finally:
                os.close(source)
        if parser.events == 0:
            out.unlink()
            raise TurncoatError(
                f"strace recorded nothing (it ended with code {process.returncode}). "
                "The command may not exist, or this machine may not allow tracing."
            )
        warnings = _wrap_up(parser, stopped_early)
        footer = {
            "kind": "footer",
            "events": parser.events,
            "exit_code": parser.root_exit_code,
            "unparsed": dict(parser.unparsed),
            "warnings": warnings,
        }
        file.write(json.dumps(footer) + "\n")
    return Result(parser.root_exit_code, parser.events, warnings)


def _start(
    strace: str, fifo: Path, command: Sequence[str], cwd: str, pass_fds: Sequence[int]
) -> subprocess.Popen[bytes]:
    options = [
        *("-f", "-ttt", "-yy", "--pidns-translation", "--quiet=attach,personality"),
        *("-s", str(LONGEST_ARGUMENT)),
        *("-e", "trace=" + ",".join(TRACED_CALLS), "-e", "signal=none"),
        *("-o", str(fifo)),
    ]
    return subprocess.Popen([strace, *options, "--", *command], cwd=cwd, pass_fds=pass_fds)


def _pump(
    source: int, process: subprocess.Popen[bytes], parser: StraceParser, linger: float
) -> bool:
    """Feed strace's output to the parser until it ends. True if we had to stop it ourselves."""
    poll = select.poll()
    poll.register(source, select.POLLIN)
    leftover = b""
    deadline: float | None = None
    stopped = False
    while True:
        # Before strace opens the pipe there is nothing to poll; after it closes, POLLHUP.
        ready = poll.poll(100)
        if ready and ready[0][1] & select.POLLIN:
            chunk = os.read(source, 1 << 20)
            *lines, leftover = (leftover + chunk).split(b"\n")
            for line in lines:
                parser.feed(line.decode("utf-8", "surrogateescape"))
        elif ready or process.poll() is not None:
            break
        if parser.root_exited and not stopped:
            deadline = deadline or time.monotonic() + linger
            if time.monotonic() > deadline:
                process.kill()  # strace ignores gentler signals; what it traced lives on
                stopped = True
    process.wait()
    if leftover:
        parser.unparsed["cut-off last line"] += 1
    return stopped


def _wrap_up(parser: StraceParser, stopped_early: bool) -> list[str]:
    running = parser.finish()
    warnings = list(parser.warnings)
    if stopped_early:
        warnings.append(
            f"Stopped watching while {len(running)} process(es) were still running: "
            + ", ".join(running)
        )
    elif running:
        warnings.append(
            f"The end of {len(running)} process(es) was not seen: " + ", ".join(running)
        )
    if parser.unparsed:
        listed = ", ".join(f"{name} ({count})" for name, count in sorted(parser.unparsed.items()))
        warnings.append(f"Some strace lines were not understood: {listed}")
    return warnings


class _ignoring_interrupts:
    """Ctrl-C belongs to the recorded command. The recorder ends when the command does."""

    def __enter__(self) -> None:
        self._old: Any = None
        if threading.current_thread() is threading.main_thread():
            self._old = signal.signal(signal.SIGINT, signal.SIG_IGN)

    def __exit__(self, *_: object) -> None:
        if self._old is not None:
            signal.signal(signal.SIGINT, self._old)
