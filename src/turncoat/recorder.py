"""Run a command under strace and save what it did."""

from __future__ import annotations

import hashlib
import json
import os
import select
import shutil
import signal
import subprocess
import sys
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
    seccomp: bool = True,
) -> Result:
    """Run ``command``, recording it and all its descendants into ``out``.

    When the command itself has ended but processes it left behind have not, wait ``linger``
    seconds more, then stop recording. Those processes carry on unharmed.

    ``seccomp`` makes the kernel stop a process only for the calls we record. It is much faster, and
    the only reason to turn it off is to measure the difference.
    """
    if sys.platform != "linux":  # Git for Windows has a program called strace too
        raise TurncoatError("recording works only on Linux")
    strace = shutil.which("strace")
    if not strace:
        raise TurncoatError("strace is not installed. On Debian or Ubuntu: apt install strace")
    folder = str((cwd or Path.cwd()).resolve())
    # strace would say this too, but it would repeat the text, which may be a misplaced secret.
    program = os.path.join(folder, command[0]) if "/" in command[0] else command[0]
    if not shutil.which(program):
        raise TurncoatError("cannot find the program to record. Check what comes after --")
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

    try:
        result, digest = _record_into(
            descriptor, header, strace, command, linger, pass_fds, seccomp
        )
    except OSError as error:
        raise TurncoatError(f"cannot write {out}: {error.strerror}") from error
    except _NothingRecordedError:
        out.unlink()
        raise
    # The recorded program runs as the same user, so it could have edited this file.
    if _checksum(out) != digest:
        raise TurncoatError(
            f"{out} was changed while it was being recorded, by something other than Turncoat. "
            "Do not trust it. The recorded program may have tried to hide something"
        )
    return result


def _checksum(path: Path) -> str | None:
    try:
        with path.open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest()
    except OSError:
        return None


class _NothingRecordedError(TurncoatError):
    pass


def _record_into(
    descriptor: int,
    header: dict[str, Any],
    strace: str,
    command: Sequence[str],
    linger: float,
    pass_fds: Sequence[int],
    seccomp: bool,
) -> tuple[Result, str]:
    """Record, and also return the checksum of every byte written."""
    with os.fdopen(descriptor, "wb") as file:
        digest = hashlib.sha256()

        def write(data: dict[str, Any]) -> None:
            line = json.dumps(data, separators=(",", ":")).encode() + b"\n"
            digest.update(line)
            file.write(line)

        def save(event: Event) -> None:
            write(event.to_json())

        write(header)

        parser = StraceParser(save, cwd=header["cwd"])
        with tempfile.TemporaryDirectory(prefix="turncoat-") as private:
            fifo = Path(private, "trace")
            os.mkfifo(fifo, 0o600)
            source = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            try:
                process = _start(strace, fifo, command, header["cwd"], pass_fds, seccomp=seccomp)
                with _Signals() as signals:
                    stopped_early = _pump(source, process, parser, linger, signals)
            except BaseException:
                _let_go(source)  # whatever went wrong, the recorded program must not suffer
                raise
            finally:
                os.close(source)
        if not parser.root_ran:
            raise _NothingRecordedError(
                "strace could not watch the program, so nothing was recorded. This machine may not "
                "allow tracing, or this is already being recorded or debugged."
            )
        warnings = _wrap_up(parser, stopped_early, signals)
        footer = {
            "kind": "footer",
            "events": parser.events,
            "exit_code": parser.root_exit_code,
            "unparsed": dict(parser.unparsed),
            "warnings": warnings,
        }
        before = digest.copy()  # the checksum in the footer cannot include itself
        before.update(json.dumps(footer, separators=(",", ":")).encode())
        write(footer | {"sha256": before.hexdigest()})
    return Result(parser.root_exit_code, parser.events, warnings), digest.hexdigest()


def _start(
    strace: str,
    fifo: Path,
    command: Sequence[str],
    cwd: str,
    pass_fds: Sequence[int],
    *,
    seccomp: bool,
) -> subprocess.Popen[bytes]:
    options = [
        *(["--seccomp-bpf"] if seccomp else []),
        # Not -yy: it looks up every socket's protocol, which takes a millisecond per connection.
        *("-f", "-ttt", "-T", "-y", "--pidns-translation", "--quiet=attach,personality"),
        *("-s", str(LONGEST_ARGUMENT)),
        # "?" lets strace skip calls this processor does not have, such as fork on ARM.
        *("-e", "trace=" + ",".join(f"?{call}" for call in TRACED_CALLS)),
        # Hiding a signal also hides processes killed by it, so only hide ones that cannot kill.
        *("-e", "signal=!SIGCHLD,SIGURG,SIGWINCH,SIGCONT"),
        *("-o", str(fifo)),
    ]
    return subprocess.Popen([strace, *options, "--", *command], cwd=cwd, pass_fds=pass_fds)


def _pump(
    source: int,
    process: subprocess.Popen[bytes],
    parser: StraceParser,
    linger: float,
    signals: _Signals,
) -> bool:
    """Feed strace's output to the parser until it ends. True if we had to stop it ourselves."""
    poll = select.poll()
    poll.register(source, select.POLLIN)
    leftover = b""
    deadline: float | None = None
    ended = False
    while True:
        # Before strace opens the pipe there is nothing to poll; after it closes, POLLHUP.
        ready = poll.poll(100)
        if ready and ready[0][1] & select.POLLIN:
            chunk = os.read(source, 1 << 20)
            *lines, leftover = (leftover + chunk).split(b"\n")
            for line in lines:
                parser.feed(line.decode("utf-8", "surrogateescape"))
        elif ready or ended:
            break
        else:
            ended = process.poll() is not None  # then look once more for its last lines
        if parser.root_exited:
            deadline = deadline or time.monotonic() + linger
        if signals.told_to_stop or (deadline and time.monotonic() > deadline):
            _let_go(source)
            return True
    process.wait()
    if leftover:
        parser.unparsed["cut-off last line"] += 1
    return False


def _let_go(source: int) -> None:
    """Stop recording without disturbing the processes that are still running.

    strace has to stay: once it is gone, the calls it watched for would fail in those processes. So
    something must keep reading what it writes, and throw it away. Both end when they do.
    """
    os.set_blocking(source, True)
    subprocess.Popen(
        ["/bin/cat"],
        stdin=source,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        cwd="/",
    )


def _wrap_up(parser: StraceParser, stopped_early: bool, signals: _Signals) -> list[str]:
    running = parser.finish()
    warnings = list(parser.warnings)
    if signals.told_to_stop:
        warnings.append(
            f"Recording was stopped by {signals.told_to_stop} before the program ended. "
            "What it did after that is not recorded."
        )
    elif not parser.root_exited:
        warnings.append(
            "strace ended before the program did. What the program did after that is not recorded. "
            "Something may have killed strace on purpose."
        )
    if stopped_early:
        warnings.append(
            f"Stopped recording while {len(running)} process(es) were still running: "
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


class _Signals:
    """While recording: leave Ctrl-C to the recorded command, and stop tidily when told to.

    Dying at once would leave the recorded program's strace with nobody reading what it writes.
    """

    def __init__(self) -> None:
        self.told_to_stop = ""
        self._before: dict[signal.Signals, Any] = {}

    def __enter__(self) -> _Signals:
        if threading.current_thread() is threading.main_thread():
            self._before[signal.SIGINT] = signal.signal(signal.SIGINT, signal.SIG_IGN)
            for number in (signal.SIGTERM, signal.SIGHUP):
                self._before[number] = signal.signal(number, self._stop)
        return self

    def __exit__(self, *_: object) -> None:
        for number, handler in self._before.items():
            signal.signal(number, handler)

    def _stop(self, number: int, _: object) -> None:
        self.told_to_stop = signal.Signals(number).name
