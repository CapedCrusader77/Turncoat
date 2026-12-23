"""Turn strace's text output into events.

Lines arrive interleaved. Two problems follow, and most of this file is about them:

* A call can be split into ``name(args <unfinished ...>`` and ``<... name resumed>rest``. The halves
  are joined per thread.
* A new process can act before its parent's fork returns. Its lines are held back until the fork
  tells us who the parent is and whether it is a process or just a thread.
"""

from __future__ import annotations

import ipaddress
import os.path
import re
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from turncoat.events import Event
from turncoat.redact import redact_argv, redact_path

FORKS = ("fork", "vfork", "clone", "clone3")
TRACED_CALLS = (
    *FORKS,
    *("execve", "execveat", "open", "openat", "openat2", "creat", "truncate"),
    *("rename", "renameat", "renameat2", "unlink", "unlinkat", "rmdir"),
    *("link", "linkat", "symlink", "symlinkat"),
    *("socket", "connect", "bind", "listen", "accept", "accept4"),
    *("chdir", "fchdir", "io_uring_setup"),
)

_LINE = re.compile(r"(\d+)\s+(\d+\.\d+) (.*)", re.DOTALL)
_CALL = re.compile(r"(\w+)\((.*)", re.DOTALL)
_RESUMED = re.compile(r"<\.\.\. (\w+) resumed>(.*)", re.DOTALL)
# A process killed as it entered a call, or before it did anything. strace then has no call to name,
# and prints question marks or a meaningless number. All calls we ask for have names.
_NEVER_RAN = re.compile(
    r"(?:<\.\.\. )?\?+(?:\(| resumed>)|syscall_0x[0-9a-f]+\(.*<unfinished \.\.\.>$"
)
_EXITED = re.compile(r"\+\+\+ (?:exited with (\d+)|killed by (\w+)(?: \(core dumped\))?) \+\+\+")
_PID_CHANGED = re.compile(r" <pid changed to (\d+) \.\.\.>$")
_WORKED = re.compile(r"\)\s+= [0?]")
_UNFINISHED = re.compile(r"\s*<unfinished \.\.\.>$")

_TEXT = r"\"(?:[^\"\\]|\\.)*\""
_STR = rf"({_TEXT}(?:\.\.\.)?|NULL|0x[0-9a-f]+)"
_NOTE = r"(?:<((?:[^<>]|<[^<>]*>)*)>(?:\(deleted\))?)?"
_FD = rf"(AT_FDCWD|-?\d+){_NOTE}"
_FLAGS = r"([\w|]+(?: /\* [^*]* \*/)?)"
_REST = r"[^\"]*?"
_ARGV = rf"(\[(?:{_TEXT}(?:\.\.\.)?|[^\"\]])*\]|NULL|0x[0-9a-f]+(?: /\* [^*]* \*/)?)"
_ERROR = r"(?: (E\w+) \(.*\)| \(errno \d+\))?"
_RESULT = (
    rf"\)\s+= (\?|-?\d+)(?: <unavailable>)?{_NOTE}{_ERROR}(?: /\* (\d+) in strace's PID NS \*/)?"
    r"(?: <(\d+\.\d+)>)?$"  # how long the call took
)

_PATTERNS = {
    name: re.compile(arguments + _RESULT, re.DOTALL)
    for name, arguments in {
        **{name: r"(.*?)" for name in FORKS},
        "execve": rf"{_STR}, {_ARGV}, {_REST}",
        "execveat": rf"{_FD}, {_STR}, {_ARGV}, {_REST}",
        "open": rf"{_STR}, {_FLAGS}(?:, \w+)?",
        "openat": rf"{_FD}, {_STR}, {_FLAGS}(?:, \w+)?",
        "openat2": rf"{_FD}, {_STR}, \{{flags={_FLAGS}{_REST}",
        "creat": rf"{_STR}, \w+",
        "truncate": rf"{_STR}, \d+",
        "rename": rf"{_STR}, {_STR}",
        "renameat": rf"{_FD}, {_STR}, {_FD}, {_STR}",
        "renameat2": rf"{_FD}, {_STR}, {_FD}, {_STR}, {_REST}",
        "link": rf"{_STR}, {_STR}",
        "linkat": rf"{_FD}, {_STR}, {_FD}, {_STR}, {_REST}",
        "symlink": rf"{_STR}, {_STR}",
        "symlinkat": rf"{_STR}, {_FD}, {_STR}",
        "unlink": _STR,
        "rmdir": _STR,
        "unlinkat": rf"{_FD}, {_STR}, {_REST}",
        "chdir": _STR,
        "fchdir": _FD,
        **{name: rf"{_FD}, (\{{.*\}}), \d+" for name in ("connect", "bind")},
        "socket": r"(.*?)",
        "listen": rf"{_FD}, -?\d+",
        # A server that is still waiting when it ends leaves only the first argument.
        **{name: rf"{_FD},\s*(\{{.*\}})?{_REST}" for name in ("accept", "accept4")},
        "io_uring_setup": r".*",
    }.items()
}

_ESCAPE = re.compile(rb"\\([0-7]{1,3}|.)", re.DOTALL)
_ESCAPED = {
    b"n": b"\n",
    b"t": b"\t",
    b"r": b"\r",
    b"v": b"\v",
    b"f": b"\f",
    b"a": b"\a",
    b"b": b"\b",
}
_ONE_STRING = re.compile(rf"({_TEXT})(\.\.\.)?", re.DOTALL)
# A path through an open folder: /proc/self/fd/12/notes.txt. Claude Code writes files this way.
_THROUGH_FOLDER = re.compile(r"/(?:proc/(self|thread-self|\d+)|dev)/fd/(\d+)/+(.+)", re.DOTALL)
_WRITE_FLAGS = {"O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC", "O_APPEND"}


def _unescape(text: str) -> str:
    """Undo strace's C escapes. Bytes that are not UTF-8 survive as surrogates."""

    def one(match: re.Match[bytes]) -> bytes:
        code = match[1]
        if code[:1].isdigit():
            return bytes([int(code, 8) & 0xFF])
        return _ESCAPED.get(code, code)

    raw = text.encode("utf-8", "surrogateescape")
    return _ESCAPE.sub(one, raw).decode("utf-8", "surrogateescape")


def _string(token: str) -> str | None:
    """A quoted token's value, or None if strace could only print an address."""
    match = _ONE_STRING.fullmatch(token)
    return _unescape(match[1][1:-1]) + (match[2] or "") if match else None


@dataclass(slots=True)
class _Process:
    id: str
    pid: int
    cwd: str | None
    # What each descriptor was last opened as. We do not see them closed or copied.
    opened: dict[int, str] = field(default_factory=dict)


@dataclass(slots=True)
class _Half:
    """The first half of a call whose second half has not arrived."""

    time: float
    name: str
    text: str


@dataclass(slots=True)
class StraceParser:
    """Feed it lines, then call :meth:`finish`. Events go to ``emit`` as they become clear."""

    emit: Callable[[Event], None]
    cwd: str | None = None
    unparsed: Counter[str] = field(default_factory=Counter)
    warnings: list[str] = field(default_factory=list)
    root: str | None = None
    root_ran: bool = False  # it got as far as running a program
    root_exited: bool = False
    root_exit_code: int | None = None
    events: int = 0
    _threads: dict[int, _Process] = field(default_factory=dict)
    _lifetimes: Counter[int] = field(default_factory=Counter)
    _halves: dict[int, _Half] = field(default_factory=dict)
    _already_done: set[int] = field(default_factory=set)
    _queue: deque[str] = field(default_factory=deque)
    # Where each socket was bound, by strace's note for it. None once it is known to be listening.
    _bound: dict[str, dict[str, Any] | None] = field(default_factory=dict)
    _udp: set[str] = field(default_factory=set)  # sockets that are UDP, by the same note
    _latest: float = 0.0  # when the newest line was written
    _set_back: float = 0.0
    # Lines from IDs that no fork has explained yet.
    _held: dict[int, list[str]] = field(default_factory=dict)

    # ---- lines

    def feed(self, line: str) -> None:
        """Handle one line, without its newline."""
        self._take(line, new=True)
        self._take_queued()

    def _take_queued(self) -> None:
        while self._queue:
            self._take(self._queue.popleft())

    def _take(self, line: str, *, new: bool = False) -> None:
        head = _LINE.fullmatch(line)
        if not head:
            if line.strip():
                self.unparsed["malformed line"] += 1
            return
        tid, time, body = int(head[1]), float(head[2]), head[3]
        if new:  # strace writes them in order, so only the clock can make one earlier
            self._set_back = max(self._set_back, self._latest - time)
            self._latest = time
        if tid not in self._threads:
            if self.root is not None:
                self._held.setdefault(tid, []).append(line)
                return
            self.root = self._new_process(tid, self.cwd).id
        self._line(tid, time, body)

    def finish(self) -> list[str]:
        """Account for everything still open. Returns the processes that were still running."""
        while self._held:
            tid = next(iter(self._held))
            lines = self._held.pop(tid)
            process = self._new_process(tid, None)
            self.warnings.append(f"Process {process.id} appeared without a visible parent.")
            self._queue.extend(lines)
            self._take_queued()
        for tid in list(self._halves):
            self._complete_without_result(tid)
        if self._set_back > 0.001:
            self.warnings.append(
                "The machine's clock was set back during the recording, by up to "
                f"{self._set_back:.3f} s. Do not trust links around that moment."
            )
        return sorted({process.id for process in self._threads.values()})

    def _line(self, tid: int, time: float, body: str) -> None:
        if _NEVER_RAN.match(body):
            return
        if resumed := _RESUMED.fullmatch(body):
            if tid in self._already_done and resumed[1].startswith("execve"):
                self._already_done.remove(tid)
                # An exec that got this far has worked. Any other result belongs to a lost call.
                if not _WORKED.match(resumed[2]):
                    self.warnings.append(
                        f"Process {self._threads[tid].id} was replaced from one of its threads. "
                        "strace lost the first call the new program made."
                    )
                return
            half = self._halves.pop(tid, None)
            if half is None or half.name != resumed[1]:
                self.unparsed[resumed[1]] += 1
                return
            self._call(tid, half.time, half.name, half.text + resumed[2], ended=time)
        elif body.startswith("+++"):
            self._status(tid, time, body)
        elif call := _CALL.fullmatch(body):
            name, text = call[1], call[2]
            if changed := _PID_CHANGED.search(text):
                leader = int(changed[1])
                self._exec_from_thread(tid, leader)
                # The ID only changes once the exec can no longer fail. In seccomp mode strace then
                # confuses the next call with the end of this one, so do not trust that line.
                self._already_done.add(leader)
                self._call(leader, time, name, text[: changed.start()] + ") = 0")
            elif unfinished := _UNFINISHED.search(text):
                self._complete_without_result(tid)
                self._halves[tid] = _Half(time, name, text[: unfinished.start()])
            else:
                self._call(tid, time, name, text)
        elif not body.startswith("---"):  # signals are not interesting here
            self.unparsed["malformed line"] += 1

    def _status(self, tid: int, time: float, body: str) -> None:
        exited = _EXITED.fullmatch(body)
        if not exited:
            if "superseded by execve" not in body:
                self.unparsed["malformed line"] += 1
            return
        self._complete_without_result(tid)
        process = self._threads.pop(tid)
        if tid != process.pid:
            return  # only a thread ended
        self._end_threads(process)
        code = int(exited[1]) if exited[1] is not None else None
        if process.id == self.root:
            self.root_exited, self.root_exit_code = True, code
        self._emit(
            "process_exit", process, tid, time, exit_code=code, signal=exited[2], ok=code == 0
        )

    def _exec_from_thread(self, tid: int, leader: int) -> None:
        """A thread that execs takes over the process ID, and every other thread ends."""
        process = self._threads[tid]
        self._end_threads(process)
        self._threads[leader] = process

    def _end_threads(self, process: _Process) -> None:
        for tid in [t for t, p in self._threads.items() if p is process]:
            self._complete_without_result(tid)
            del self._threads[tid]

    def _complete_without_result(self, tid: int) -> None:
        """The other half will never come: the call was made, but how it went is unknown."""
        if half := self._halves.pop(tid, None):
            self._call(tid, half.time, half.name, f"{half.text}) = ?")

    # ---- processes

    def _new_process(self, pid: int, cwd: str | None) -> _Process:
        self._lifetimes[pid] += 1
        process = _Process(f"{pid}.{self._lifetimes[pid]}", pid, cwd)
        self._threads[pid] = process
        return process

    def _forked(self, parent: _Process, tid: int, time: float, child: int, is_thread: bool) -> None:
        if child in self._threads:
            old = self._threads[child]
            self.warnings.append(f"Process {old.id} was replaced without a visible exit.")
            self._end_threads(old)
        if is_thread:
            self._threads[child] = parent
        else:
            process = self._new_process(child, parent.cwd)
            process.opened = dict(parent.opened)
            self._emit("process_start", process, tid, time, parent=parent.id)
        # If the ID was reused before we got here, the first exit among these lines ends this
        # lifetime, and what follows is held back again for the next fork to explain.
        self._queue.extendleft(reversed(self._held.pop(child, [])))

    # ---- calls

    def _emit(self, kind: str, process: _Process, tid: int, time: float, **extra: Any) -> None:
        for name in ("path", "real_path", "to_path", "exe", "address"):
            if extra.get(name):
                extra[name] = redact_path(extra[name])
        event = Event(self.events, time, kind, process.id, process.pid, tid, **extra)
        self.events += 1
        self.emit(event)

    def _call(
        self, tid: int, time: float, name: str, text: str, ended: float | None = None
    ) -> None:
        pattern = _PATTERNS.get(name)
        match = pattern.fullmatch(text) if pattern else None
        if match is None:
            self.unparsed[name] += 1
            return
        *args, returned, note, error, real_pid, took = match.groups()
        process = self._threads[tid]
        ok = None if returned == "?" else not returned.startswith("-")

        if name in FORKS:
            if ok:
                child = int(real_pid or returned)
                self._forked(process, tid, time, child, "CLONE_THREAD" in args[0])
            return
        if name in ("chdir", "fchdir"):
            if ok:
                process.cwd = (
                    _noted_path(args[1]) if name == "fchdir" else self._path(process, args[0])
                )
            return
        if name == "io_uring_setup":
            warning = (
                f"Process {process.id} set up io_uring. Anything it does to files or the network "
                "that way is invisible to this recording."
            )
            if ok is not False and warning not in self.warnings:
                self.warnings.append(warning)
            return

        if ok and name.startswith(("socket", "accept")):
            process.opened.pop(int(returned), None)
        if name == "socket":
            if ok and note and re.match(r"AF_INET6?, SOCK_DGRAM", args[0]):
                self._udp.add(note)
            return

        extra: dict[str, Any] = {"ok": ok, "error": error}
        if name in ("connect", "bind"):
            kind = "connect"
            destination = _destination(args[2])
            if destination is None:
                self.unparsed[name] += 1
                return
            if name == "bind":
                if ok and args[1]:
                    self._bound[args[1]] = destination
                return  # only matters if the program then listens
            if destination["family"] == "unspec":
                return  # this undoes an earlier connect; nothing is contacted
            if error in ("EINPROGRESS", "EINTR"):
                extra["ok"] = None  # the kernel goes on connecting, and we do not see how it ends
            if args[1] in self._udp:
                extra["transport"] = "udp"
            extra |= destination
        elif name == "listen":
            kind = "listen"
            where = self._bound.get(args[1], {})
            if where is None:
                return  # some programs say it twice
            if ok and args[1]:
                self._bound[args[1]] = None
            extra |= where
        elif name.startswith("accept"):
            kind = "accept"
            if not ok:
                return  # nobody connected
            # It may have waited a long time for this. When it ended is exact. How long it took is
            # measured with another clock, and the two drift apart while the time is corrected.
            time = ended if ended is not None else time + float(took or 0)
            extra |= (args[2] and _destination(args[2])) or {}
        elif name in ("execve", "execveat"):
            kind = "exec"
            self.root_ran |= process.id == self.root
            base = self._base(process, *args[:2]) if name == "execveat" else process.cwd
            argv = [_string(m[0]) or "" for m in _ONE_STRING.finditer(args[-1])]
            exe = self._absolute(process, base, args[-2])
            extra |= {"exe": exe, "argv": tuple(redact_argv(argv))}
            if ok:
                process.opened.clear()  # most are closed now, and we do not know which
        elif name.startswith("symlink"):
            kind = "file_link"
            base = self._base(process, *args[1:3]) if name == "symlinkat" else process.cwd
            new = self._absolute(process, base, args[-1])
            # What a symbolic link says is relative to where the link is.
            old = _join(os.path.dirname(new) if new else None, _string(args[0]))
            extra |= {"path": old, "to_path": new}
        elif name.startswith(("rename", "link")):
            kind = "file_rename" if name.startswith("rename") else "file_link"
            if name in ("rename", "link"):
                old, new = self._path(process, args[0]), self._path(process, args[1])
            else:
                old = self._absolute(process, self._base(process, *args[0:2]), args[2])
                new = self._absolute(process, self._base(process, *args[3:5]), args[5])
            extra |= {"path": old, "to_path": new}
        else:
            at = name in ("openat", "openat2", "unlinkat")
            base = self._base(process, *args[:2]) if at else process.cwd
            real = _noted_path(note)
            path = self._absolute(process, base, args[2 if at else 0], real)
            extra["path"] = path
            if name.startswith("open") or name in ("creat", "truncate"):
                writes = name in ("creat", "truncate") or bool(
                    _WRITE_FLAGS.intersection(args[-1].split("|"))
                )
                kind = "file_write" if writes else "file_open"
                extra["real_path"] = real if real != path else None
                if ok and real:
                    process.opened[int(returned)] = real
            else:
                kind = "file_delete"
        self._emit(kind, process, tid, time, **extra)

    def _path(self, process: _Process, token: str) -> str | None:
        return self._absolute(process, process.cwd, token)

    def _absolute(
        self, process: _Process, base: str | None, token: str, real: str | None = None
    ) -> str | None:
        """An absolute path. One through an open folder is written as that folder's own path.

        ``real`` is strace's note for the file that was opened. It also tells what the folder is,
        which matters because a descriptor may have been closed and used again without our seeing.
        """
        path = _string(token)
        through = _THROUGH_FOLDER.fullmatch(path) if path else None
        if through and through[1] in (None, "self", "thread-self", str(process.pid)):
            number, rest = int(through[2]), through[3]
            if real and real.endswith("/" + rest):
                process.opened[number] = real[: -len(rest) - 1] or "/"
            if folder := process.opened.get(number):
                base, path = folder, rest
        return _join(base, path)

    def _base(self, process: _Process, fd: str, note: str | None) -> str | None:
        """The directory an ``*at`` call works from. strace's own note is the best source."""
        directory = _noted_path(note)
        if fd == "AT_FDCWD":
            if directory:
                process.cwd = directory
            return process.cwd
        return directory


def _noted_path(note: str | None) -> str | None:
    """The path in a descriptor note such as ``/dev/null<char 1:3>``, if it is one."""
    if not note or not note.startswith("/"):
        return None
    return _unescape(note.split("<", 1)[0])


def _join(base: str | None, path: str | None) -> str | None:
    """An absolute, tidied path. Stays relative if we do not know the working directory."""
    if path is None:
        return None
    joined = os.path.join(base, path) if base else path
    normal = os.path.normpath(joined)
    return normal[1:] if normal.startswith("//") else normal


_IPV4 = re.compile(r'sin_port=htons\((\d+)\), sin_addr=inet_addr\("([\d.]+)"\)')
_IPV6 = re.compile(r'sin6_port=htons\((\d+)\).*inet_pton\(AF_INET6, "([\da-fA-F:.]+)"')
_UNIX = re.compile(rf"sun_path=(@?)({_TEXT})")
_FAMILY = re.compile(r"\{sa_family=(?:AF_)?(\w+)")


def _destination(token: str) -> dict[str, Any] | None:
    family = _FAMILY.match(token)
    if not family:
        return None
    if match := _IPV4.search(token):
        return {"family": "ipv4", "address": match[2], "port": int(match[1])}
    if match := _IPV6.search(token):
        address = ipaddress.IPv6Address(match[2])
        if address.ipv4_mapped:
            return {"family": "ipv4", "address": str(address.ipv4_mapped), "port": int(match[1])}
        return {"family": "ipv6", "address": str(address), "port": int(match[1])}
    if match := _UNIX.search(token):
        return {"family": "unix", "address": match[1] + (_string(match[2]) or "")}
    return {"family": family[1].lower()}
