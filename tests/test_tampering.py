"""Changing the evidence leaves traces in the evidence."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from turncoat.cli import main
from turncoat.session import link_files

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
    "command",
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
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    monkeypatch.chdir(tmp_path)
    warnings = attack_and_link([command])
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
    (warning,) = attack_and_link([f"sleep 0.1; echo x >> {LOG}"] * 2)
    assert "a0" in warning
    assert "changed" in warning


@pytest.mark.parametrize(
    "command", [f"cat {LOG}", "echo x > run/other", "echo x > run.txt", f"rm {LOG}/nothing", "true"]
)
def test_ordinary_work_raises_no_alarm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    monkeypatch.chdir(tmp_path)
    assert attack_and_link([command]) == []


def test_editing_the_recording_is_noticed_in_the_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    # Opened for writing without changing anything, so that the recorder itself does not object.
    (warning,) = attack_and_link([": >> run/events.jsonl"])
    assert "Action a0 changed" in warning
    assert "events.jsonl" in warning
