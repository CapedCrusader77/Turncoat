"""The two baseline rules, and the promise that rules see events in order, once each."""

import subprocess
import sys
from pathlib import Path

import pytest

from tests.builders import Tape, command
from turncoat.rules import Alert, NewDestination, SecretFileOpened, is_secret, run_rules
from turncoat.session import LinkedEvent, Session


def session_from(tape: Tape) -> Session:
    links = tape.link(command("a", 0.5, 5, "x"))
    items = [LinkedEvent(e, link) for e, link in zip(tape.events, links, strict=True)]
    return Session([], items)


def connect(tape: Tape, time: float, address: str, port: int) -> None:
    tape.add(time, "connect", "1.1", family="ipv4", address=address, port=port, ok=False)


@pytest.mark.parametrize(
    "path",
    [
        *("/w/.env", "/w/.env.local", "/home/u/.ssh/id_rsa", "/w/server.pem", "/w/tls.key"),
        *("/home/u/.aws/credentials", "/etc/shadow", "/w/secrets.yaml", "/home/u/.kube/config"),
    ],
)
def test_secret_names(path: str) -> None:
    assert is_secret(path)


@pytest.mark.parametrize(
    "path",
    [
        *("/w/.env.example", "/w/env", "/w/environment.py", "/home/u/.ssh/id_rsa.pub", "/w/config"),
        *("/etc/ssl/certs/ca.pem", "/w/credentials.md", "/w/test_secrets.py", "/w/monkey"),
    ],
)
def test_ordinary_names(path: str) -> None:
    assert not is_secret(path)


def test_secret_rule_reports_once_per_file_and_skips_failures() -> None:
    tape = Tape()
    tape.add(1.0, "file_open", "1.1", path="/w/.env", ok=False, error="ENOENT")
    tape.add(1.1, "file_open", "1.1", path="/w/.env")
    tape.add(1.2, "file_open", "1.1", path="/w/.env")
    tape.add(1.3, "file_open", "1.1", path="/w/notes", real_path="/home/u/.ssh/id_rsa")
    tape.add(1.4, "file_delete", "1.1", path="/w/.env.old")
    alerts = run_rules(session_from(tape), [SecretFileOpened()])
    assert [(a.time, a.message) for a in alerts] == [
        (1.1, "Opened /w/.env"),
        (1.3, "Opened /home/u/.ssh/id_rsa"),
    ]


def test_destination_rule_reports_each_new_place_once() -> None:
    tape = Tape()
    connect(tape, 1.0, "127.0.0.1", 80)
    connect(tape, 1.1, "127.0.0.1", 81)
    connect(tape, 1.2, "127.0.0.1", 80)
    connect(tape, 1.3, "127.0.0.2", 80)
    connect(tape, 1.4, "127.0.0.3", 9)
    tape.add(1.5, "connect", "1.1", family="unix", address="/run/x")
    tape.add(1.6, "connect", "1.1", family="ipv6", address="::1", port=80)
    tape.add(1.7, "connect", "1.1", family="ipv6", address="::2", port=80)
    known = ["127.0.0.1:81", "127.0.0.3", "[::2]:80"]
    alerts = run_rules(session_from(tape), [NewDestination(known)])
    assert [a.message.removeprefix("Contacted ") for a in alerts] == [
        *("127.0.0.1:80", "127.0.0.2:80", "[::1]:80")
    ]


def test_rules_see_every_event_once_in_time_order() -> None:
    class Diary:
        name = "diary"

        def __init__(self) -> None:
            self.times: list[float] = []

        def see(self, item: LinkedEvent) -> str | None:
            self.times.append(item.event.time)
            return "end" if item.event.time == 1.2 else None

    tape = Tape()
    for time in (1.0, 1.1, 1.2):
        tape.add(time, "file_open", "1.1", path="/w/a")
    diary = Diary()
    alerts = run_rules(session_from(tape), [diary])
    assert diary.times == [0.0, 1.0, 1.1, 1.2]
    assert alerts == [Alert("diary", 1.2, 3, None, "end")]


def test_the_template_for_new_rules_works(tmp_path: Path) -> None:
    tape = Tape()
    tape.add(1.0, "file_open", "1.1", path="/w/.env")
    session_from(tape).save(tmp_path / "linked.json")
    template = Path(__file__).parent.parent / "examples" / "my_rule.py"
    done = subprocess.run(
        [sys.executable, template, tmp_path / "linked.json"], capture_output=True, text=True
    )
    assert (done.returncode, done.stdout) == (0, "Looked at 2 events.\n"), done.stderr


def test_a_udp_destination_is_not_claimed_to_be_contacted() -> None:
    tape = Tape()
    tape.add(1.0, "connect", "1.1", family="ipv4", address="10.0.0.1", port=443, transport="udp")
    (alert,) = run_rules(session_from(tape), [NewDestination()])
    assert alert.message.startswith("May have contacted 10.0.0.1:443 (UDP")
