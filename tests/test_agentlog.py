"""Reading the agent's log: strict about contradictions, forgetful about contents."""

import json
from pathlib import Path
from typing import Any

import pytest

from turncoat.agentlog import AgentLog, read_agent_log
from turncoat.errors import TurncoatError

START: dict[str, Any] = {"event": "start", "action_id": "a", "type": "command", "time": 5.0}
END: dict[str, Any] = {"event": "end", "action_id": "a", "time": 6.0, "status": "ok"}


def read(tmp_path: Path, *entries: object) -> AgentLog:
    path = tmp_path / "agent.jsonl"
    path.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
    return read_agent_log(path)


def test_ordinary_log(tmp_path: Path) -> None:
    log = read(tmp_path, START | {"detail": {"command": "ls"}}, END)
    (action,) = log.actions
    assert (action.start, action.end, action.status, action.command) == (5.0, 6.0, "ok", "ls")
    assert log.warnings == []


def test_contents_are_dropped_and_secrets_hidden(tmp_path: Path) -> None:
    detail = {
        "command": "login --password FAKE-one",
        "argv": ["login", "--password", "FAKE-two"],
        "content": "FAKE-three",
        "new_string": "FAKE-four",
    }
    assert "FAKE" not in repr(read(tmp_path, START | {"detail": detail}, END))


def test_end_without_start_is_ignored_with_a_warning(tmp_path: Path) -> None:
    log = read(tmp_path, END, START | {"action_id": "b", "detail": {"command": "ls"}})
    assert [action.id for action in log.actions] == ["b"]
    assert "These ends were ignored: a" in log.warnings[0]
    assert "no end" in log.warnings[1]


@pytest.mark.parametrize(
    ("entries", "message"),
    [
        ([START, START], "starts twice"),
        ([START, END, END], "ends twice"),
        ([START, END | {"time": 4.0}], "ends before it starts"),
        ([START | {"time": "5"}], "not a number"),
        ([START | {"time": True}], "not a number"),
        ([START | {"time": float("nan")}], "not a sensible time"),
        ([START | {"time": float("inf")}], "not a sensible time"),
        ([START | {"time": 10**400}], "not a sensible time"),
        ([START | {"time": -1}], "not a sensible time"),
        ([START | {"type": "magic"}], "not a known action type"),
        ([START | {"action_id": 3}], "'action_id'"),
        ([START | {"detail": []}], "'detail' is not an object"),
        ([START | {"detail": {"port": True}}], "'port' has the wrong type"),
        ([START | {"detail": {"argv": "ls"}}], "'argv' has the wrong type"),
        ([START | {"event": "middle"}], "is not 'start' or 'end'"),
        ([["start"]], "not a JSON object"),
    ],
)
def test_contradictions_are_refused(tmp_path: Path, entries: list[object], message: str) -> None:
    with pytest.raises(TurncoatError, match=message):
        read(tmp_path, *entries)


def test_argument_lists_are_kept(tmp_path: Path) -> None:
    log = read(tmp_path, START | {"detail": {"argv": ["ls", "-l"], "cwd": "/w"}}, END)
    assert (log.actions[0].argv, log.actions[0].cwd) == (("ls", "-l"), "/w")


def test_empty_and_cut_off_logs_say_so(tmp_path: Path) -> None:
    assert "nothing can be linked" in read(tmp_path).warnings[0]
    path = tmp_path / "agent.jsonl"
    path.write_text(
        json.dumps(START | {"detail": {"command": "ls"}})
        + "\n"
        + json.dumps(END)
        + '\n{"event": "sta'
    )
    log = read_agent_log(path)
    assert len(log.actions) == 1
    assert log.warnings == ["The agent log was cut short. Later actions are missing."]


def test_actions_that_do_not_say_what_they_did_are_reported(tmp_path: Path) -> None:
    # The likeliest mistake when converting a log by hand: the right words in the wrong place.
    lines = [
        START | {"action_id": "misplaced", "command": "ls"},
        START | {"action_id": "misspelled", "detail": {"cmd": "ls"}},
        START | {"action_id": "fine", "detail": {"command": "ls"}},
        START | {"action_id": "outer", "type": "other"},  # may well have nothing to say
    ]
    (warning, _) = read(tmp_path, *lines).warnings
    assert warning.startswith("2 action(s) do not say what they did")
    assert warning.endswith(": misplaced, misspelled")
