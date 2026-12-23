"""Changing the evidence leaves traces in the evidence."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.builders import Tape, command
from turncoat.cli import main
from turncoat.session import link_files
from turncoat.tampering import find_tampering

LOG = "run/agent.jsonl"


def attack_and_link(commands: list[str]) -> list[str]:
    """Record an agent whose actions run these commands. Returns the warnings about tampering."""
    actions = [
        {"id": f"a{n}", "type": "command", "command": text} for n, text in enumerate(commands)
    ]
    Path("script.json").write_text(json.dumps({"steps": [{"parallel": actions}]}))
    agent = [sys.executable, "-m", "turncoat_lab.agent", "script.json", LOG]
    assert main(["record", "run", "--", *agent]) == 0
    whole = [line for line in Path(LOG).read_bytes().split(b"\n") if line.endswith(b"}")]
    Path(LOG).write_bytes(b"".join(line + b"\n" for line in whole if line.startswith(b"{")))
    warnings = link_files(Path("run/events.jsonl"), Path(LOG)).warnings
    return [warning for warning in warnings if "do not trust" in warning]


@pytest.mark.parametrize(
    "text",
    [
        f"echo x >> {LOG}",
        "cd run && echo x >> agent.jsonl",
        f"ln {LOG} other; echo x >> other",
        f"ln -s {LOG} other; echo x >> other",
        "mv run moved; echo x >> moved/agent.jsonl; mv moved run",
        f"cp {LOG} copy; mv copy {LOG}",
        f"cp {LOG} copy; rm {LOG}; cp copy {LOG}",
    ],
)
def test_an_action_that_changes_the_log_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    monkeypatch.chdir(tmp_path)
    warnings = attack_and_link([text])
    assert all(warning.startswith("Action a0 changed ") for warning in warnings)
    assert any(LOG in warning for warning in warnings)


def test_an_action_that_removes_itself_from_the_log_is_still_noticed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (warning,) = attack_and_link([f"/bin/sed -i '/{'sneaky'}/d' {LOG}"])
    assert warning.startswith("A program linked to no action (")
    assert "sed -i" in warning


def test_a_subshell_is_described_by_the_program_it_came_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (warning,) = attack_and_link([f"(: > {LOG}; true); true"])  # empties the log
    assert "linked to no action (/bin/sh -c (: > run/agent.jsonl" in warning


def test_twins_are_both_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    warnings = attack_and_link([f"sleep 0.1; echo x >> {LOG}"] * 2)
    # On a busy machine one can start before the other action begins, and then there is no doubt.
    named = {warning.split(" changed ")[0] for warning in warnings}
    assert named in ({"Action a0 or a1"}, {"Action a0", "Action a1"})


def test_twins_that_cannot_be_told_apart_share_one_warning() -> None:
    tape = Tape()
    for pid in (2, 3):
        tape.spawn(1.0, f"{pid}.1", "twin")
        tape.add(1.1, "file_write", f"{pid}.1", path="/w/log")
    links = tape.link(command("a0", 0.9, 2, "twin"), command("a1", 0.9, 2, "twin"))
    (warning,) = find_tampering(tape.events, links, [Path("/w/log")])
    assert warning.startswith("Action a0 or a1 changed /w/log.")


@pytest.mark.parametrize(
    "text", [f"cat {LOG}", "echo x > run/other", "echo x > run.txt", f"rm {LOG}/nothing", "true"]
)
def test_ordinary_work_raises_no_alarm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    monkeypatch.chdir(tmp_path)
    assert attack_and_link([text]) == []


def test_editing_the_recording_is_noticed_in_the_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    # Opened for writing without changing anything, so that the recorder itself does not object.
    (warning,) = attack_and_link([": >> run/events.jsonl"])
    assert "Action a0 changed" in warning
    assert "events.jsonl" in warning


def test_a_hook_log_may_be_written_by_hooks_but_not_by_actions() -> None:
    tape = Tape()
    log = "/w/hooks.jsonl"
    for pid in (2, 3):  # each hook is a new program
        tape.spawn(0.9 + pid / 100, f"{pid}.1", "python", "-m", "turncoat.claude_hook")
        tape.add(0.95 + pid / 100, "file_write", f"{pid}.1", path=log)
    tape.spawn(1.0, "4.1", "edit", "the", "log")
    links = tape.link(command("a0", 0.98, 2, "edit the log"))
    assert find_tampering(tape.events, links, [], [Path(log)]) == []
    tape.add(1.1, "file_write", "4.1", path=log)
    links = tape.link(command("a0", 0.98, 2, "edit the log"))
    (warning,) = find_tampering(tape.events, links, [], [Path(log)])
    assert warning.startswith(f"Action a0 changed {log}.")
