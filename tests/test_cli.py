"""The three commands, end to end, and what they say when something is wrong."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from turncoat.cli import main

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
        (["record", "/proc/no", "--", "/bin/true"], "/proc/no: No such file"),
        (["record", "a-file", "--", "/bin/true"], "a-file: File exists"),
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
    Path("a-file").touch()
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


def test_works_where_text_is_not_utf8_by_default(tmp_path: Path) -> None:
    names = {"PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0", "LC_ALL": "C", "PATH": "/usr/bin:/bin"}
    script = {"steps": [{"id": "é", "type": "file_write", "path": "plain.txt"}]}
    (tmp_path / "script.json").write_text(json.dumps(script), encoding="utf-8")
    turncoat = [sys.executable, "-m", "turncoat.cli"]
    agent = [sys.executable, "-m", "turncoat_lab.agent", "script.json", "run/agent.jsonl"]
    for arguments in (["record", "run", "--", *agent], ["link", "run"], ["report", "run"]):
        done = subprocess.run(
            [*turncoat, *arguments], cwd=tmp_path, env=names, capture_output=True, text=True
        )
        assert done.returncode == 0, done.stderr
    page = (tmp_path / "run" / "report.html").read_bytes().decode("utf-8")
    assert "→" in page  # from our own script
    assert "certain" in page


@pytest.mark.parametrize("value", ["nan", "inf", "soon"])
def test_numbers_have_to_be_numbers(value: str, capfd: pytest.CaptureFixture[str]) -> None:
    for option in (["record", "x", "--linger", value], ["link", "x", "--clock-offset", value]):
        with pytest.raises(SystemExit):
            main(option)
        assert "invalid" in capfd.readouterr().err
