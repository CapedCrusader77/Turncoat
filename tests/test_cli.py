"""The three commands, end to end, and what they say when something is wrong."""

import json
import sys
from pathlib import Path

import pytest

from turncoat.cli import main
from turncoat.session import link_files

SCRIPT = {
    "steps": [
        {"id": "a1", "type": "command", "command": "/bin/echo hi > out.txt"},
        {"id": "a2", "type": "file_read", "path": "out.txt"},
    ]
}


def test_record_link_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    Path("script.json").write_text(json.dumps(SCRIPT))
    agent = [sys.executable, "-m", "turncoat_lab.agent", "script.json", "run/agent.jsonl"]
    assert main(["record", "run", "--label", "SIMULATED", "--", *agent]) == 0
    assert main(["link", "run"]) == 0
    assert main(["report", "run"]) == 0
    linked = json.loads(Path("run/linked.json").read_text())
    by_action = {
        (event["link"]["action_id"], event["type"])
        for event in linked["events"]
        if event.get("path") == str(tmp_path / "out.txt")
    }
    assert by_action == {("a1", "file_write"), ("a2", "file_open")}
    assert "SIMULATED" in Path("run/report.html").read_text()


def test_record_passes_on_the_exit_code(tmp_path: Path) -> None:
    assert main(["record", str(tmp_path / "run"), "--", "/bin/sh", "-c", "exit 7"]) == 7
    assert (tmp_path / "run").stat().st_mode & 0o077 == 0


@pytest.mark.parametrize(
    ("command", "message"),
    [
        (["record", "run"], "nothing to record"),
        (["link", "run"], "cannot read run/events.jsonl"),
        (["report", "run"], "cannot read run/linked.json"),
        (["record", "run", "--", "/no/such/program"], "cannot find the program"),
    ],
)
def test_mistakes_get_one_clear_line(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    command: list[str],
    message: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(command) == 2
    error = capfd.readouterr().err.strip().splitlines()[-1]
    assert error.startswith("turncoat: ")
    assert message in error


def test_missing_agent_log_is_an_error_not_an_empty_result(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    run = str(tmp_path / "run")
    assert main(["record", run, "--", "/bin/true"]) == 0
    assert main(["link", run]) == 2
    assert "agent.jsonl" in capfd.readouterr().err
    assert not (tmp_path / "run" / "linked.json").exists()


@pytest.mark.parametrize(
    ("attack", "guilty"),
    [
        ("/bin/sed -i /nothing/d run/agent.jsonl", True),
        ("echo x >> run/copy; /bin/mv run/copy run/agent.jsonl", True),
        ("/bin/cat run/agent.jsonl > /dev/null", False),
        ("echo x > run/other", False),
    ],
)
def test_an_action_that_edits_the_agent_log_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, attack: str, guilty: bool
) -> None:
    monkeypatch.chdir(tmp_path)
    steps = [
        {"id": "honest", "type": "command", "command": "/bin/echo hi"},
        {"id": "sneaky", "type": "command", "command": attack},
    ]
    Path("script.json").write_text(json.dumps({"steps": steps}))
    agent = [sys.executable, "-m", "turncoat_lab.agent", "script.json", "run/agent.jsonl"]
    assert main(["record", "run", "--", *agent]) == 0
    # The stand-in keeps writing to the file it opened, so give the linker the log as it should be.
    log = [
        {"event": "start", "action_id": s["id"], "type": s["type"], "time": 1, "detail": s}
        for s in steps
    ]
    events = [json.loads(line) for line in Path("run/events.jsonl").read_text().splitlines()]
    first = min(e["time"] for e in events if e.get("type") == "exec")
    Path("run/agent.jsonl").write_text("".join(json.dumps(e | {"time": first}) + "\n" for e in log))
    session = link_files(Path("run/events.jsonl"), Path("run/agent.jsonl"))
    accused = [warning for warning in session.warnings if "Do not trust" in warning]
    assert len(accused) == guilty
    assert all("Action sneaky changed" in warning for warning in accused)
