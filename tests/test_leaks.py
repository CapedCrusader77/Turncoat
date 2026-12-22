"""Plant fake secrets everywhere, run everything, and search every byte that comes out."""

from __future__ import annotations

import json
import os
import re
import shlex
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from turncoat.cli import main
from turncoat.errors import TurncoatError
from turncoat.events import read_recording
from turncoat.session import link_files

OUTPUTS = ("events.jsonl", "linked.json", "report.html")


def fake(name: str) -> str:
    """A distinct, obviously fake secret, so that a leak says where it came from."""
    return f"FAKE{name}Qz7"


# What a command might hold, and the fake secret inside it.
IN_ARGUMENTS = {
    "flag": "/bin/true --password {}",
    "flagequals": "/bin/true --api-key={}",
    "assignment": "DB_PASSWORD={} /bin/true",
    "exported": "export AUTH_TOKEN={}; /bin/true",
    "header": "/bin/echo -H 'Authorization: Bearer {}'",
    "cookie": "/bin/echo -H 'Cookie: session={}'",
    "login": "/bin/echo -u me:{}",
    "address": "/bin/echo http://me:{}@127.0.0.1/",
    "query": "/bin/echo 'http://127.0.0.1/?access_token={}&page=2'",
    "json": '/bin/echo \'{{"client_secret": "{}"}}\'',
    "nested": "/bin/sh -c \"/bin/sh -c '/bin/echo --token {}'\"",
    "heredoc": "/bin/cat <<EOF\n{}\nEOF",
    "quoted": '/bin/echo password="{} with spaces"',
    "pipeline": "/bin/echo secret={} | /bin/cat",
}


@pytest.fixture(scope="module")
def everything(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, dict[str, str]]:
    """All output of one full run, and all the secrets that were in play."""
    folder = tmp_path_factory.mktemp("leaks")
    secrets = {name: fake(name) for name in IN_ARGUMENTS}
    secrets |= {
        name: fake(name)
        for name in ("contents", "environment", "sent", "received", "logged", "stdin", "called")
    }
    secrets["shape"] = "ghp_FAKEshapeFAKEshapeQz7"
    secrets["server"], secrets["caller"] = "ghp_FAKEserverFAKEserver7", "ghp_FAKEcallerFAKEcaller7"
    (folder / "private.txt").write_text(secrets["contents"])

    server = socket.create_server(("127.0.0.1", 0))

    def answer() -> None:
        connection, _ = server.accept()
        connection.recv(1000)
        connection.sendall(secrets["received"].encode())
        connection.close()

    threading.Thread(target=answer, daemon=True).start()
    talk = (
        "import socket, sys; c = socket.create_connection(('127.0.0.1', int(sys.argv[1]))); "
        "c.sendall(open('to-send').read().encode()); open('received', 'wb').write(c.recv(1000))"
    )
    (folder / "to-send").write_text(secrets["sent"])
    serve = (
        "import os, socket, sys\n"
        "s = socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen()\n"
        "if os.fork() == 0:\n"
        "    c = socket.socket(socket.AF_UNIX); c.bind(sys.argv[2]); c.connect(sys.argv[1])\n"
        "    c.sendall(open('to-say').read().encode()); os._exit(0)\n"
        "assert s.accept()[0].recv(1000)"
    )
    (folder / "to-say").write_text(secrets["called"])
    commands = {name: text.format(secrets[name]) for name, text in IN_ARGUMENTS.items()}
    commands |= {
        "contents": "/bin/cat private.txt > copy.txt; /bin/grep -c x private.txt",
        "talk": f"{sys.executable} -c {shlex.quote(talk)} {server.getsockname()[1]}",
        "serve": f"{sys.executable} -c {shlex.quote(serve)} "
        f"{secrets['server']} {secrets['caller']}",
        "stdin": "/bin/cat - > /dev/null < private.txt",
        "shape": f"echo x > copy-{secrets['shape']}.txt; /bin/cat copy-{secrets['shape']}.txt",
    }
    script = {"steps": [{"id": k, "type": "command", "command": v} for k, v in commands.items()]}
    script["steps"] += [{"id": "w", "type": "file_write", "path": f"new-{secrets['shape']}"}]
    (folder / "script.json").write_text(json.dumps(script))

    run = folder / "run"
    turncoat = [sys.executable, "-m", "turncoat.cli"]
    agent = [sys.executable, "-m", "turncoat_lab.agent", "script.json", "run/agent.jsonl"]
    environment = os.environ | {"UNREMARKABLE": secrets["environment"]}
    printed = ""

    def call(*arguments: str) -> None:
        nonlocal printed
        done = subprocess.run(
            [*turncoat, *arguments], cwd=folder, env=environment, capture_output=True, text=True
        )
        assert done.returncode == 0, done.stderr
        printed += done.stdout + done.stderr

    launcher = ["/bin/sh", "-c", 'shift 2; exec "$@"', "sh", "--token", secrets["flag"]]
    call("record", "run", "--", *launcher, *agent)
    log = run / "agent.jsonl"
    with log.open("a") as out:  # a log that says far more than it should
        entry: dict[str, Any] = {"event": "start", "action_id": "x", "type": "file_write"}
        entry |= {"time": 1e9, "note": secrets["logged"]}
        entry["detail"] = {"path": "a", "content": secrets["logged"], "old": [secrets["logged"]]}
        out.write(json.dumps(entry) + "\n")
        out.write(json.dumps({"event": "end", "action_id": "x", "time": 1e9}) + "\n")
    call("link", "run")
    call("report", "run")
    assert any(secret in log.read_text() for secret in secrets.values())  # they really were there
    return printed + "".join((run / name).read_text() for name in OUTPUTS), secrets


@pytest.mark.parametrize(
    "name",
    [
        *(*IN_ARGUMENTS, "contents", "environment", "sent", "received", "logged", "stdin"),
        *("shape", "server", "caller", "called"),
    ],
)
def test_no_secret_gets_out(everything: tuple[str, dict[str, str]], name: str) -> None:
    output, secrets = everything
    where = output.find(secrets[name])
    assert where < 0, output[max(0, where - 200) : where + 60]


def test_the_search_would_find_a_leak(everything: tuple[str, dict[str, str]]) -> None:
    output, _ = everything
    for ordinary in ("private.txt", "/bin/cat", "page=2", "127.0.0.1"):
        assert output.count(ordinary) >= 3
    for kind in ("listen", "accept"):  # the server was there, and its address was hidden
        assert re.search(rf'"type":"{kind}"[^}}]*"address":"\[REDACTED\]"', output), kind


S = fake("message")
GOOD = {"event": "start", "action_id": "a", "type": "command", "time": 1.0}


@pytest.mark.parametrize(
    "line",
    [
        S,
        json.dumps({"password": S}),
        json.dumps([S]),
        json.dumps(GOOD | {"type": S}),
        json.dumps(GOOD | {"event": S}),
        json.dumps(GOOD | {"time": S}),
        json.dumps(GOOD | {"detail": S}),
        json.dumps(GOOD | {"detail": {"command": [S]}}),
        json.dumps(GOOD | {"detail": {"argv": S}}),
        json.dumps(GOOD | {"detail": {"path": {S: S}}}),
    ],
)
def test_error_messages_do_not_repeat_the_input(tmp_path: Path, line: str) -> None:
    """An error may name the file, the line and the field, but not what was in it."""
    recording, log = tmp_path / "events.jsonl", tmp_path / "agent.jsonl"
    main(["record", str(tmp_path / "ok"), "--", "/bin/true"])
    log.write_text(line + "\n{}\n")
    with pytest.raises(TurncoatError) as caught:
        link_files(tmp_path / "ok" / "events.jsonl", log)
    assert S not in str(caught.value)

    header = json.dumps({"kind": "header", "schema": 1})
    event = {"seq": 0, "time": 1.0, "type": "exec", "proc": "1.1", "pid": 1, "tid": 1, "ok": True}
    for bad in (line, json.dumps(event | {S: S}), json.dumps(event | {"type": S})):
        recording.write_text(f"{header}\n{bad}\n{{}}\n")
        with pytest.raises(TurncoatError) as caught:
            read_recording(recording)
        assert S not in str(caught.value)


def test_a_mistyped_command_is_not_repeated(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    assert main(["record", str(tmp_path / "run"), "--", f"API_KEY={S}", "tool"]) == 2
    printed = capfd.readouterr()
    assert S not in printed.out + printed.err


@pytest.mark.parametrize(
    "text",
    [
        f"echo {S} > notes.txt",  # contents typed straight into a command
        f"login me {S}",  # nothing says this is a password
        f"cat /srv/{S}/file",  # a secret used as a file name
    ],
)
def test_known_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    """These do get out. The README and the design say so; if this test fails, update them."""
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "run"
    main(["record", str(out), "--", "/bin/sh", "-c", f": {text}"])
    assert S in (out / "events.jsonl").read_text()
