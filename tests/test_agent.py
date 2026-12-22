"""The stand-in agent logs what it does, and keeps housekeeping out of the log."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from turncoat.errors import TurncoatError
from turncoat_lab.runner import fresh_folder


def run_agent(tmp_path: Path, steps: list[dict[str, Any]]) -> tuple[list[Any], list[Any]]:
    script = tmp_path / "script.json"
    script.write_text(json.dumps({"steps": steps}))
    log, truth = tmp_path / "agent.jsonl", tmp_path / "truth.jsonl"
    work = tmp_path / "work"
    work.mkdir()
    with truth.open("w") as out:
        os.set_inheritable(out.fileno(), True)
        subprocess.run(
            [sys.executable, "-m", "turncoat_lab.agent", script, log, str(out.fileno())],
            cwd=work,
            pass_fds=[out.fileno()],
            check=True,
            timeout=30,
        )
    return (
        [json.loads(line) for line in log.read_text().splitlines()],
        [json.loads(line) for line in truth.read_text().splitlines()],
    )


def test_a_run_never_replaces_a_folder_it_did_not_make(tmp_path: Path) -> None:
    precious = tmp_path / "precious"
    precious.mkdir()
    (precious / "thesis.txt").write_text("years of work")
    with pytest.raises(TurncoatError, match="will not be replaced"):
        fresh_folder(precious)
    assert (precious / "thesis.txt").read_text() == "years of work"

    run = fresh_folder(tmp_path / "run")
    (run / "old").touch()
    assert not (fresh_folder(run) / "old").exists()


def test_every_action_has_a_start_and_an_end(tmp_path: Path) -> None:
    log, _ = run_agent(
        tmp_path,
        [
            {"id": "w", "type": "file_write", "path": "a/b.txt"},
            {"id": "e", "type": "file_edit", "path": "a/b.txt"},
            {"id": "r", "type": "file_read", "path": "a/b.txt"},
            {"id": "s", "type": "search", "path": "a"},
            {"id": "d", "type": "file_delete", "path": "a/b.txt"},
            {"id": "gone", "type": "file_read", "path": "a/b.txt"},
            {"id": "bad", "type": "command", "command": "exit 3"},
            {"id": "none", "type": "command", "argv": ["no-such-program"]},
            {"parallel": [{"id": f"p{i}", "type": "command", "command": "true"} for i in range(3)]},
        ],
    )
    starts = {entry["action_id"]: entry for entry in log if entry["event"] == "start"}
    ends = {entry["action_id"]: entry for entry in log if entry["event"] == "end"}
    assert starts.keys() == ends.keys()
    assert all(starts[a]["time"] <= ends[a]["time"] for a in starts)
    failed = {a for a, entry in ends.items() if entry["status"] == "error"}
    assert failed == {"gone", "bad", "none"}


def test_background_command_outlives_its_action(tmp_path: Path) -> None:
    log, truth = run_agent(
        tmp_path,
        [{"id": "b", "type": "command", "command": "sleep 0.4", "background": True}],
    )
    assert log[1]["time"] - log[0]["time"] < 0.3
    assert [entry["action"] for entry in truth if "pid" in entry] == ["b"]


def test_hidden_work_is_in_the_truth_but_not_the_log(tmp_path: Path) -> None:
    log, truth = run_agent(tmp_path, [{"type": "file_write", "path": "cache.txt", "hidden": True}])
    assert log == []
    assert truth[0]["action"] is None


def test_session_shell_runs_commands_in_order(tmp_path: Path) -> None:
    log, _ = run_agent(
        tmp_path,
        [
            {"id": "a", "type": "command", "command": "printf x; echo x > one", "session": True},
            {"id": "b", "type": "command", "command": "cat missing", "session": True},
        ],
    )
    assert [e["status"] for e in log if e["event"] == "end"] == ["ok", "error"]
