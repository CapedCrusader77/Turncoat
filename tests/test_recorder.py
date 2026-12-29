"""The recorder, running real commands under real strace."""

import fcntl
import hashlib
import json
import os
import pty
import signal
import socket
import struct
import subprocess
import sys
import termios
import threading
import time
from pathlib import Path

import pytest

from turncoat.errors import TurncoatError
from turncoat.events import Event, read_recording
from turncoat.recorder import record


def run(tmp_path: Path, *command: str, linger: float = 10.0) -> list[Event]:
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    out = tmp_path / "events.jsonl"
    record(command, out, cwd=work, linger=linger)
    return read_recording(out).events


def test_files_processes_and_exit_codes(tmp_path: Path) -> None:
    events = run(
        tmp_path, "/bin/sh", "-c", "echo x > a; /bin/mv a b; /bin/cat b >&2; /bin/rm b; exit 3"
    )
    work = str(tmp_path / "work")
    ours = [(e.type, e.path, e.to_path) for e in events if (e.path or "").startswith(work)]
    assert ours == [
        ("file_write", f"{work}/a", None),
        ("file_rename", f"{work}/a", f"{work}/b"),
        ("file_open", f"{work}/b", None),
        ("file_delete", f"{work}/b", None),
    ]
    root = events[0].proc
    children = {e.proc: e.parent for e in events if e.type == "process_start"}
    assert set(children.values()) == {root}
    assert len(children) == 3
    exits = {e.proc: e.exit_code for e in events if e.type == "process_exit"}
    assert exits == {root: 3} | dict.fromkeys(children, 0)


def test_processes_killed_by_signals_are_seen_to_end(tmp_path: Path) -> None:
    # Found in review round 4, by comparing with the kernel's own list of process exits.
    out = tmp_path / "events.jsonl"
    script = (
        "/usr/bin/timeout 0.1 /bin/sleep 9; /bin/sleep 9 & kill -9 $!; wait; "
        "/bin/sh -c 'kill -SEGV $$'; /bin/true"
    )
    result = record(["/bin/sh", "-c", script], out)
    assert result.warnings == []
    events = read_recording(out).events
    started = {e.proc for e in events if e.type == "process_start"}
    ended = {e.proc: e.signal for e in events if e.type == "process_exit"}
    assert started == ended.keys() - {events[0].proc}
    assert sorted(s for s in ended.values() if s) == ["SIGKILL", "SIGSEGV", "SIGTERM"]


def test_threads_dying_at_exit_lose_nothing(tmp_path: Path) -> None:
    code = (
        "import os, threading, time\n"
        "def busy():\n"
        "    while True: os.close(os.open('/etc/hostname', 0))\n"
        "for _ in range(12): threading.Thread(target=busy, daemon=True).start()\n"
        "time.sleep(0.03); os._exit(0)\n"
    )
    for attempt in range(5):  # it depends on timing
        out = tmp_path / f"{attempt}.jsonl"
        assert record([sys.executable, "-c", code], out).warnings == []


def test_recording_a_recording_fails_clearly(tmp_path: Path) -> None:
    inner = [sys.executable, "-m", "turncoat.cli", "record", "inner", "--", "/bin/true"]
    outer = [sys.executable, "-m", "turncoat.cli", "record", "outer", "--", *inner]
    done = subprocess.run(outer, cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 2
    assert "already being recorded" in done.stderr
    assert not (tmp_path / "inner" / "events.jsonl").exists()
    assert (tmp_path / "outer" / "events.jsonl").exists()


def test_connection_and_threads(tmp_path: Path) -> None:
    code = (
        "import socket, threading\n"
        "server = socket.create_server(('127.0.0.1', 0))\n"
        "t = threading.Thread(target=lambda: socket.create_connection(server.getsockname()))\n"
        "t.start(); t.join()\n"
        "print(server.getsockname()[1], file=open('port', 'w'))\n"
    )
    events = run(tmp_path, sys.executable, "-c", code)
    port = int((tmp_path / "work" / "port").read_text())
    (connect,) = [e for e in events if e.type == "connect"]
    assert (connect.address, connect.port, connect.ok) == ("127.0.0.1", port, True)
    assert connect.tid != connect.pid
    assert connect.proc == events[0].proc


def test_a_server_reached_from_outside_the_recording(tmp_path: Path) -> None:
    # Nothing else is recorded while it waits, so only strace's timing says when somebody came.
    code = (
        "import asyncio, os\n"
        "async def main():\n"
        "    done = asyncio.Event()\n"
        "    async def serve(reader, writer): writer.close(); done.set()\n"
        "    server = await asyncio.start_server(serve, '127.0.0.1', 0)\n"
        "    port = server.sockets[0].getsockname()[1]\n"
        "    print(port, file=open('port~', 'w')); os.rename('port~', 'port')\n"
        "    await done.wait()\n"
        "asyncio.run(main())\n"
        "import socket\n"
        "s = socket.create_server(('127.0.0.1', int(open('port').read()) ))\n"
        "os.rename('port', 'again'); s.accept()\n"
    )
    work = tmp_path / "work"
    came: list[tuple[int, float, float]] = []

    def visit() -> None:
        for name in ("port", "again"):
            while not (work / name).exists():
                time.sleep(0.01)
            time.sleep(0.4)
            before = time.time()
            with socket.create_connection(("127.0.0.1", int((work / name).read_text()))) as visitor:
                came.append((visitor.getsockname()[1], before, time.time() + 0.2))

    visitor = threading.Thread(target=visit)
    visitor.start()
    events = run(tmp_path, sys.executable, "-c", code)
    visitor.join()
    port = came and int((work / "again").read_text())
    listening = [(e.address, e.port) for e in events if e.type == "listen"]
    assert listening == [("127.0.0.1", 0), ("127.0.0.1", port)]
    accepted = [e for e in events if e.type == "accept"]
    assert [(e.address, e.port) for e in accepted] == [("127.0.0.1", c[0]) for c in came]
    for event, (_, before, after) in zip(accepted, came, strict=True):
        assert before <= event.time <= after


def test_a_connection_nobody_waits_for_is_not_called_a_failure(tmp_path: Path) -> None:
    # With a timeout, Python connects without waiting. So do Node and most programs with a network.
    code = (
        "import socket; server = socket.create_server(('127.0.0.1', 0))\n"
        "socket.create_connection(server.getsockname(), timeout=5); server.accept()\n"
        "server.close(); s = socket.socket(); s.connect_ex(('127.0.0.1', 9))\n"
    )
    events = run(tmp_path, sys.executable, "-c", code)
    worked, refused = [e for e in events if e.type == "connect" and e.port]
    assert (worked.ok, worked.error) == (None, "EINPROGRESS")
    assert (refused.ok, refused.error) == (False, "ECONNREFUSED")


def test_a_udp_socket_is_recorded_as_one(tmp_path: Path) -> None:
    code = (
        "import socket\n"
        "for kind in (socket.SOCK_DGRAM, socket.SOCK_STREAM):\n"
        "    socket.socket(socket.AF_INET, kind).connect_ex(('127.0.0.1', 9))\n"
    )
    events = run(tmp_path, sys.executable, "-c", code)
    assert [(e.transport, e.ok) for e in events if e.type == "connect"] == [
        ("udp", True),
        (None, False),
    ]


def test_a_server_stopped_while_waiting_leaves_no_connection(tmp_path: Path) -> None:
    code = "import socket; socket.create_server(('127.0.0.1', 0)).accept()"
    out = tmp_path / "events.jsonl"
    result = record(["/usr/bin/timeout", "0.5", sys.executable, "-c", code], out)
    assert result.warnings == []
    kinds = [e.type for e in read_recording(out).events]
    assert (kinds.count("listen"), kinds.count("accept")) == (1, 0)


def test_reused_process_id_on_the_real_machine(tmp_path: Path) -> None:
    if os.geteuid() != 0 or not os.access("/proc/sys/kernel/ns_last_pid", os.W_OK):
        pytest.skip("needs root to choose the next process ID")
    code = (
        "import os\n"
        "def child(name):\n"
        "    pid = os.fork()\n"
        "    if pid == 0:\n"
        "        open(name, 'w'); os._exit(0)\n"
        "    os.waitpid(pid, 0)\n"
        "    return pid\n"
        "for i in range(200):\n"
        "    first = child(f'first{i}')\n"
        "    open('/proc/sys/kernel/ns_last_pid', 'w').write(str(first - 1))\n"
        "    if child(f'second{i}') == first: break\n"
        "else: raise SystemExit('never reused')\n"
    )
    events = run(tmp_path, sys.executable, "-c", code)
    written = [e for e in events if e.type == "file_write" and "/work/" in (e.path or "")]
    first, second = written[-2:]
    assert first.pid == second.pid
    assert first.proc != second.proc
    assert {first.proc, second.proc} <= {e.proc for e in events if e.type == "process_start"}


def test_left_behind_process_is_reported_and_left_unharmed(tmp_path: Path) -> None:
    out = tmp_path / "events.jsonl"
    command = ["/bin/sh", "-c", "(/bin/sleep 1.2; echo survived > late; /bin/cp late later) &"]
    result = record(command, out, cwd=tmp_path, linger=0.2)
    assert result.exit_code == 0
    assert "still running" in result.warnings[0]
    assert read_recording(out).warnings == result.warnings
    wait_for(tmp_path / "later", filled=True)  # the copy creates the file before it writes it
    assert (tmp_path / "later").read_text() == "survived\n"


def test_killing_strace_is_reported_loudly(tmp_path: Path) -> None:
    out = tmp_path / "events.jsonl"
    # The recorded program kills its own tracer, as a hostile one might.
    code = "import os, signal; os.kill(os.getppid(), signal.SIGKILL)"
    result = record([sys.executable, "-c", code], out, cwd=tmp_path)
    assert any("strace ended before the program did" in warning for warning in result.warnings)
    assert read_recording(out).warnings == result.warnings


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP])
def test_stopping_the_recorder_leaves_the_program_alone(tmp_path: Path, number: int) -> None:
    script = "echo a > started; /bin/sleep 0.6; echo b > finished; /bin/cp finished copied"
    run = tmp_path / "run"
    recorder = subprocess.Popen(
        [sys.executable, "-m", "turncoat.cli", "record", str(run), "--", "/bin/sh", "-c", script],
        cwd=tmp_path,
        stderr=subprocess.PIPE,
        text=True,
    )
    wait_for(tmp_path / "started")
    recorder.send_signal(number)
    wait_for(tmp_path / "copied")
    _, messages = recorder.communicate(timeout=10)
    assert recorder.returncode == 1
    assert "Recording was stopped by" in messages
    assert "Broken pipe" not in messages
    assert "Recording was stopped by" in " ".join(read_recording(run / "events.jsonl").warnings)


def test_full_disk_is_reported_and_the_program_carries_on(tmp_path: Path) -> None:
    script = "echo a > started; /bin/ls / > /dev/null; /bin/sleep 0.3; /bin/cp started finished"
    limit = ["prlimit", "--fsize=3000"]  # no file may grow beyond this, as if the disk were full
    recorder = subprocess.run(
        [
            *limit,
            sys.executable,
            "-m",
            "turncoat.cli",
            "record",
            "run",
            "--",
            "/bin/sh",
            "-c",
            script,
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert recorder.returncode == 2
    assert recorder.stderr.startswith("turncoat: cannot write run/events.jsonl: ")
    assert "Traceback" not in recorder.stderr
    assert "Broken pipe" not in recorder.stderr
    wait_for(tmp_path / "finished")
    assert (tmp_path / "finished").read_text() == "a\n"


@pytest.mark.parametrize(
    "attack",
    [
        "/bin/sed -i s/secret/public/ $F",
        "/bin/rm $F",
        "/bin/cp $F copy; /bin/mv copy $F",
        "/usr/bin/head -c 200000 /dev/zero >> $F",
        ": > $F",
    ],
)
def test_tampering_with_the_recording_is_noticed(tmp_path: Path, attack: str) -> None:
    out = tmp_path / "events.jsonl"
    # Enough events before the attack for some of them to have reached the disk.
    script = f"i=0; while [ $i -lt 40 ]; do /bin/true secret; i=$((i+1)); done; F={out}; {attack}"
    with pytest.raises(TurncoatError, match="was changed while it was being recorded"):
        record(["/bin/sh", "-c", script], out, cwd=tmp_path)


def test_ctrl_c_reaches_the_program_and_not_the_recorder(tmp_path: Path) -> None:
    script = (
        "trap 'echo x > cleaned; exit 5' INT; echo x > ready; while :; do /bin/sleep 0.05; done"
    )
    run = tmp_path / "run"
    # Shells start background jobs with Ctrl-C ignored, and that would be passed on from here.
    before = signal.signal(signal.SIGINT, signal.SIG_DFL)
    recorder = subprocess.Popen(
        [sys.executable, "-m", "turncoat.cli", "record", str(run), "--", "/bin/sh", "-c", script],
        cwd=tmp_path,
        start_new_session=True,
    )
    signal.signal(signal.SIGINT, before)
    try:
        wait_for(tmp_path / "ready")
        os.killpg(recorder.pid, signal.SIGINT)  # what a terminal does
        assert recorder.wait(timeout=10) == 5
    finally:
        if recorder.poll() is None:  # or the program would loop for ever
            os.killpg(recorder.pid, signal.SIGKILL)
    recording = read_recording(run / "events.jsonl")
    assert recording.warnings == []
    assert any((e.path or "").endswith("/cleaned") for e in recording.events)


def wait_for(path: Path, *, filled: bool = False) -> None:
    deadline = time.monotonic() + 10
    while not path.exists() or (filled and not path.stat().st_size):
        assert time.monotonic() < deadline, f"{path} never appeared"
        time.sleep(0.02)


def test_the_recorded_command_cannot_reach_the_trace(tmp_path: Path) -> None:
    events = run(tmp_path, "/bin/sh", "-c", "/bin/ls -l /proc/self/fd > fds")
    listing = (tmp_path / "work" / "fds").read_text()
    assert "turncoat-" not in listing
    assert "events.jsonl" not in listing
    assert events


def test_nothing_private_is_written(tmp_path: Path) -> None:
    os.environ["FAKE_ENV_SECRET"] = "FAKE-environment-value"
    try:
        (tmp_path / "work").mkdir()
        (tmp_path / "work" / "f").write_text("FAKE-file-contents")
        run(
            tmp_path,
            *("/bin/sh", "-c", "/bin/cat f; API_TOKEN=FAKE-argument-secret /bin/true"),
        )
    finally:
        del os.environ["FAKE_ENV_SECRET"]
    saved = (tmp_path / "events.jsonl").read_text()
    for secret in ("FAKE-environment-value", "FAKE-file-contents", "FAKE-argument-secret"):
        assert secret not in saved
    assert (tmp_path / "events.jsonl").stat().st_mode & 0o077 == 0


def test_missing_command_and_existing_output_fail_clearly(tmp_path: Path) -> None:
    out = tmp_path / "events.jsonl"
    with pytest.raises(TurncoatError, match="cannot find the program"):
        record(["/no/such/program"], out)
    assert not out.exists()
    out.write_text("keep me")
    with pytest.raises(TurncoatError, match="never overwritten"):
        record(["/bin/true"], out)
    assert out.read_text() == "keep me"


def test_other_systems_are_refused_clearly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(TurncoatError, match="only on Linux"):
        record(["/bin/true"], tmp_path / "events.jsonl")
    assert not (tmp_path / "events.jsonl").exists()


def test_missing_strace_fails_clearly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(TurncoatError, match="strace is not installed"):
        record(["/bin/true"], tmp_path / "events.jsonl")


HEADER = json.dumps({"kind": "header", "schema": 1})
EVENT = json.dumps(
    {"seq": 0, "time": 1.0, "type": "exec", "proc": "1.1", "pid": 1, "tid": 1, "ok": True}
)


def footer(*lines: str, events: int = 1) -> str:
    body = {"kind": "footer", "events": events}
    text = "".join(f"{line}\n" for line in lines) + json.dumps(body, separators=(",", ":"))
    return json.dumps(body | {"sha256": hashlib.sha256(text.encode()).hexdigest()})


FOOTER = footer(HEADER, EVENT)


def test_cut_off_recording_loads_with_a_warning(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    path.write_text(f"{HEADER}\n{EVENT}\n{EVENT[:20]}")
    recording = read_recording(path)
    assert len(recording.events) == 1
    assert "cut short" in recording.warnings[0]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "empty"),
        (f"{EVENT}\n", "no header"),
        (f"{HEADER}\n{EVENT[:20]}\n{EVENT}\n{FOOTER}\n", "line 2: not valid JSON"),
        (f"{HEADER}\n{footer(HEADER)}\n", "promises 1 events but there are 0"),
        (f"{HEADER}\n{EVENT.replace('1.0', '1.5')}\n{FOOTER}\n", "checksum is wrong"),
        (f"{HEADER}\n{EVENT}\n{FOOTER}\n{EVENT}\n", "after the footer"),
        (f"{HEADER}\n{EVENT.replace('exec', 'magic')}\n", "not a known event type"),
        (f"{HEADER}\n{EVENT.replace('1.0', '"soon"')}\n", "'time' has the wrong type"),
        (f"{HEADER}\n{EVENT.replace('"pid": 1, ', '')}\n", "missing field 'pid'"),
        (f"{HEADER}\n{EVENT.replace('"ok"', '"argv": [1], "ok"')}\n", "'argv' has the wrong type"),
        (f"{HEADER}\n{EVENT.replace('"pid"', '"pidd"')}\n", "unknown field"),
        (HEADER.replace("1", "2"), "unsupported schema"),
        (HEADER.replace("}", ', "command": 5}') + "\n", "header is damaged"),
        (f"{HEADER}\n{EVENT.replace('1.0', 'NaN')}\n", "not a sensible time"),
        (f"{HEADER}\n{EVENT.replace('1.0', '1' + '0' * 400)}\n", "not a sensible time"),
    ],
)
def test_corrupted_recording_is_refused(tmp_path: Path, text: str, message: str) -> None:
    path = tmp_path / "events.jsonl"
    path.write_text(text)
    with pytest.raises(TurncoatError, match=message):
        read_recording(path)


def test_fast_and_ordinary_tracing_record_the_same_events(tmp_path: Path) -> None:
    code = (
        "import os, socket, subprocess, threading\n"
        "open('a', 'w'); os.link('a', 'c'); os.symlink('a', 'd'); os.unlink('c'); os.unlink('d')\n"
        "os.rename('a', 'b'); os.unlink('b')\n"
        "threading.Thread(target=open, args=('/etc/hostname',)).start()\n"
        "socket.socket().connect_ex(('127.0.0.1', 9))\n"
        "subprocess.run(['/bin/sh', '-c', '/bin/cat missing; /bin/true & exec /bin/true'])\n"
    )
    seen = []
    for seccomp in (True, False):
        out = tmp_path / f"{seccomp}.jsonl"
        record([sys.executable, "-c", code], out, cwd=tmp_path, seccomp=seccomp)
        seen.append(
            sorted(
                str((e.type, e.path, e.to_path, e.argv, e.ok, e.error, e.port, e.exit_code))
                for e in read_recording(out).events
            )
        )
    assert seen[0] == seen[1]


def test_program_started_from_a_thread_is_recorded_and_the_lost_call_reported(
    tmp_path: Path,
) -> None:
    code = (
        "import os, threading\n"
        "threading.Thread(target=os.execv, args=('/bin/cat', ['cat', '/etc/hostname'])).start()\n"
        "threading.Event().wait()\n"
    )
    out = tmp_path / "events.jsonl"
    result = record([sys.executable, "-c", code], out)
    events = read_recording(out).events
    assert [e.ok for e in events if e.argv == ("cat", "/etc/hostname")] == [True]
    assert [e.proc for e in events if e.path == "/etc/hostname"] == [events[0].proc]
    assert result.warnings == [
        f"Process {events[0].proc} was replaced from one of its threads. "
        "strace lost the first call the new program made."
    ]


def test_a_full_screen_program_keeps_its_terminal(tmp_path: Path) -> None:
    code = (
        "import os, tty\n"
        "tty.setraw(0)\n"  # Ctrl-C arrives as a key from now on
        "os.write(1, b'READY')\n"
        "keys = os.read(0, 1) + os.read(0, 1)\n"
        "front = os.getpgrp() == os.tcgetpgrp(0)\n"
        "print(keys, front, os.get_terminal_size().columns, file=open('result', 'w'))\n"
    )
    child, terminal = pty.fork()
    if child == 0:
        os.chdir(tmp_path)
        turncoat = [sys.executable, "-m", "turncoat.cli", "record", "run", "--"]
        os.execv(sys.executable, [*turncoat, sys.executable, "-c", code])
    fcntl.ioctl(terminal, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 123, 0, 0))
    seen = b""
    while b"READY" not in seen:
        seen += os.read(terminal, 1000)
    os.write(terminal, b"a\x03")
    wait_for(tmp_path / "result")
    _, status = os.waitpid(child, 0)
    os.close(terminal)
    assert os.waitstatus_to_exitcode(status) == 0
    assert (tmp_path / "result").read_text() == "b'a\\x03' True 123\n"


def test_lingering_starts_when_the_program_ends(tmp_path: Path) -> None:
    result = record(["/bin/sleep", "0.5"], tmp_path / "events.jsonl", linger=0.1)
    assert (result.exit_code, result.warnings) == (0, [])


def test_relative_program_is_found_from_the_recorded_folder(tmp_path: Path) -> None:
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "tool").write_text("#!/bin/sh\nexit 6\n")
    (folder / "tool").chmod(0o755)
    assert record(["./tool"], tmp_path / "a.jsonl", cwd=folder).exit_code == 6
    with pytest.raises(TurncoatError, match="cannot find the program"):
        record(["./tool"], tmp_path / "b.jsonl", cwd=tmp_path)


def test_signal_handlers_are_put_back(tmp_path: Path) -> None:
    numbers = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    before = [signal.getsignal(number) for number in numbers]
    record(["/bin/true"], tmp_path / "events.jsonl")
    assert [signal.getsignal(number) for number in numbers] == before


def test_everything_odd_about_the_trace_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real strace does none of this on request, so a stand-in for it does."""
    trace = tmp_path / "trace.txt"
    trace.write_text(
        '10 1.0 execve("/bin/x", ["x"], 0x1) = 0\n10 2.0 nonsense\n'
        "10 2.1 vfork() = 11\n10 3.0 cut o"
    )
    fake = tmp_path / "strace"
    # The pipe to write to follows "-o".
    fake.write_text(
        f'#!/bin/sh\nwhile [ "$1" != -o ]; do shift; done\n/bin/cat {trace} > "$2"\nexit 0\n'
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    result = record(["/bin/true"], tmp_path / "events.jsonl")
    assert result.exit_code is None
    ended, unseen, unclear = result.warnings
    assert "strace ended before the program did" in ended
    assert unseen == "The end of 2 process(es) was not seen: 10.1, 11.1"
    assert unclear == (
        "Some strace lines were not understood: cut-off last line (1), malformed line (1)"
    )


def test_ipv6_connection(tmp_path: Path) -> None:
    try:
        server = socket.create_server(("::1", 0), family=socket.AF_INET6)
    except OSError:
        pytest.skip("this machine has no IPv6")
    port = server.getsockname()[1]
    code = f"import socket; socket.create_connection(('::1', {port}))"
    out = tmp_path / "events.jsonl"
    assert record([sys.executable, "-c", code], out).warnings == []
    server.close()
    (connect,) = [e for e in read_recording(out).events if e.type == "connect" and e.port]
    assert (connect.family, connect.address, connect.port) == ("ipv6", "::1", port)


def test_ipv4_reached_through_an_ipv6_socket(tmp_path: Path) -> None:
    if not socket.has_dualstack_ipv6():
        pytest.skip("this machine has no IPv6")
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        code = (
            "import socket; s = socket.socket(socket.AF_INET6); "
            f"s.setsockopt(41, 26, 0); s.connect(('::ffff:127.0.0.1', {port}))"
        )
        out = tmp_path / "events.jsonl"
        record([sys.executable, "-c", code], out)
    (connect,) = [e for e in read_recording(out).events if e.type == "connect"]
    assert (connect.family, connect.address) == ("ipv4", "127.0.0.1")  # one name for one place
