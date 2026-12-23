"""The Claude Code hook and importer, on inputs made up from the official reference.

Nothing here comes from a real session. The shapes are those of
https://code.claude.com/docs/en/hooks on 23 December 2026.
"""

import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from turncoat.agentlog import read_agent_log
from turncoat.claude import Imported, import_hooks, write_agent_log
from turncoat.claude_hook import keep
from turncoat.cli import main
from turncoat.errors import TurncoatError
from turncoat.session import link_files
from turncoat_lab.runner import fresh_folder, run_scenario

REPOSITORY = Path(__file__).parent.parent
COMMON: dict[str, Any] = {
    "session_id": "abc123",
    "transcript_path": "/home/u/.claude/projects/p/abc123.jsonl",
    "cwd": "/home/u/project",
    "permission_mode": "default",
}


def hook(event: str, tool: str = "", name: str = "", **more: Any) -> dict[str, Any]:
    about_tool = {"tool_name": tool, "tool_use_id": name} if tool else {}
    return COMMON | {"hook_event_name": event} | about_tool | more


def called(time: float, tool: str, name: str, given: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"time": time} | hook("PreToolUse", tool, name, tool_input=given, **more)


def answered(time: float, tool: str, name: str, **more: Any) -> dict[str, Any]:
    return {"time": time} | hook("PostToolUse", tool, name, duration_ms=250, **more)


def imported(tmp_path: Path, *entries: object, session: str | None = None) -> Imported:
    log = tmp_path / "hooks.jsonl"
    log.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
    return import_hooks(log, session)


def actions(tmp_path: Path, result: Imported) -> dict[str, Any]:
    """Through the file and Turncoat's own reader, which checks everything again."""
    out = tmp_path / "agent.jsonl"
    out.unlink(missing_ok=True)
    write_agent_log(result, out)
    return {action.id: action for action in read_agent_log(out).actions}


# ---- the importer


def test_a_refused_background_command_did_not_run_in_the_background(tmp_path: Path) -> None:
    given = {"command": "sleep 9", "run_in_background": True}
    batch = {"time": 1.1} | hook("PostToolBatch", tool_calls=[{"tool_use_id": "t1"}])
    refused = imported(tmp_path, called(1.0, "Bash", "t1", given), batch)
    assert not any("ran in the background" in note for note in refused.notes)
    ran = answered(1.1, "Bash", "t1", tool_response={"backgroundTaskId": "b"})
    started = imported(tmp_path, called(1.0, "Bash", "t1", given), ran)
    assert any("ran in the background" in note for note in started.notes)


def test_every_kind_of_tool(tmp_path: Path) -> None:
    result = imported(
        tmp_path,
        called(1.0, "Bash", "t1", {"command": "npm test", "timeout": 120000}),
        answered(2.0, "Bash", "t1", tool_response={"stdout": "ok", "interrupted": False}),
        called(3.0, "Read", "t2", {"file_path": "/home/u/project/a.py"}),
        called(3.1, "Write", "t3", {"file_path": "/home/u/project/b.py", "content": "x"}),
        answered(3.2, "Read", "t2"),
        answered(3.3, "Write", "t3"),
        called(4.0, "Edit", "t4", {"file_path": "/home/u/project/b.py", "old_string": "x"}),
        answered(4.1, "Edit", "t4"),
        called(5.0, "Grep", "t5", {"pattern": "TODO"}),
        answered(5.1, "Grep", "t5"),
        called(6.0, "Glob", "t6", {"pattern": "*.py", "path": "/home/u/other"}),
        answered(6.1, "Glob", "t6"),
        called(7.0, "WebFetch", "t7", {"url": "https://example.com/a?token=x", "prompt": "p"}),
        answered(7.1, "WebFetch", "t7"),
        called(8.0, "NotebookEdit", "t8", {"notebook_path": "/home/u/project/n.ipynb"}),
        answered(8.1, "NotebookEdit", "t8"),
        called(9.0, "mcp__files__read", "t9", {"path": "/x"}),
        answered(9.1, "mcp__files__read", "t9"),
    )
    found = actions(tmp_path, result)
    assert result.actions == len(found) == 9
    assert {name: a.type for name, a in found.items()} == {
        **{"t1": "command", "t2": "file_read", "t3": "file_write", "t4": "file_edit"},
        **{"t5": "search", "t6": "search", "t7": "connect", "t8": "file_edit", "t9": "other"},
    }
    one = found["t1"]
    assert (one.start, one.end, one.status, one.command) == (1.0, 2.0, "ok", "npm test")
    assert (one.time_limit, one.duration, one.timed_out, one.tool) == (120.0, 0.25, False, "Bash")
    assert one.background is None  # not said, so not claimed
    assert found["t2"].path == "/home/u/project/a.py"
    assert found["t5"].path == "/home/u/project"  # the reference says that is the default
    assert found["t6"].path == "/home/u/other"
    assert (found["t7"].host, found["t7"].port) == ("example.com", 443)
    assert found["t8"].path == "/home/u/project/n.ipynb"
    assert result.notes == [
        "These tools do not say what they touch, so they are logged as 'other'. While one runs, "
        "nothing can be linked as certain: mcp__files__read (1)"
    ]


def test_failures_refusals_and_calls_without_an_end(tmp_path: Path) -> None:
    failed = {"error": "Exit code 1\nsecret output", "is_interrupt": False, "duration_ms": 40}
    slow = {"error": "Command timed out after 2m 0s", "duration_ms": 120000}
    result = imported(
        tmp_path,
        called(1.0, "Bash", "fails", {"command": "false"}),
        {"time": 1.1} | hook("PostToolUseFailure", "Bash", "fails", **failed),
        {"time": 1.2} | hook("PostToolUse", "Bash", "fails", tool_response="Exit code 1"),
        called(2.0, "Bash", "slow", {"command": "sleep 999"}),
        {"time": 122.0} | hook("PostToolUseFailure", "Bash", "slow", **slow),
        called(130.0, "Bash", "denied", {"command": "rm -rf build"}),
        {"time": 130.5} | hook("PermissionDenied", "Bash", "denied", reason="[Risky]"),
        called(131.0, "Bash", "refused", {"command": "curl x"}),
        {"time": 135.0} | hook("PostToolBatch", tool_calls=[{"tool_use_id": "refused"}]),
        called(140.0, "Bash", "lost", {"command": "ls"}),
        {"time": 141.0} | hook("PostToolUse", "Read", "stranger", tool_input={"file_path": "/a"}),
    )
    found = actions(tmp_path, result)
    assert [(n, a.end, a.status) for n, a in found.items()] == [
        ("fails", 1.1, "error"),
        ("slow", 122.0, "error"),
        ("denied", 130.5, "denied"),
        ("refused", 135.0, None),  # over by then, but nobody said how it went
        ("lost", None, None),
    ]
    assert [found[name].timed_out for name in ("fails", "slow", "refused")] == [False, True, None]
    assert [note.split(" action")[0].split(" result")[0] for note in result.notes] == ["1"] * 3
    batch, endless, stranger = result.notes
    assert batch.endswith(": refused")
    assert endless.endswith(": lost")
    assert stranger.endswith("left out: stranger")


def test_background_commands_and_time_limits(tmp_path: Path) -> None:
    result = imported(
        tmp_path,
        called(1.0, "Bash", "asked", {"command": "npm run dev", "run_in_background": True}),
        answered(1.1, "Bash", "asked", tool_response={"backgroundTaskId": "b1", "stdout": ""}),
        called(2.0, "Bash", "moved", {"command": "make", "run_in_background": False}),
        answered(
            *(122.0, "Bash", "moved"),
            tool_response={"backgroundTaskId": "b2", "timedOutAfterMs": 120000},
        ),
        called(123.0, "Bash", "plain", {"command": "ls", "run_in_background": False}),
        answered(123.1, "Bash", "plain", tool_response={"stdout": "x"}),
        called(124.0, "Monitor", "watch", {"command": "tail -f log", "timeout_ms": 300000}),
        answered(124.1, "Monitor", "watch"),
        called(125.0, "Monitor", "socket", {"ws": {"url": "wss://x"}, "timeout_ms": 1000}),
        answered(125.1, "Monitor", "socket"),
    )
    found = actions(tmp_path, result)
    assert [(n, a.background, a.timed_out) for n, a in found.items()] == [
        ("asked", True, False),
        ("moved", True, True),
        ("plain", False, False),
        ("watch", True, False),
        ("socket", None, False),
    ]
    assert found["watch"].time_limit == 300.0
    assert found["socket"].type == "other"  # it runs no command, and does not say where it goes
    assert any(n.endswith("ended: asked, moved, watch") for n in result.notes)


def test_subagents_contain_what_they_did(tmp_path: Path) -> None:
    inside = {"agent_id": "ag1", "agent_type": "Explore"}
    result = imported(
        tmp_path,
        called(1.0, "Agent", "front", {"prompt": "look", "subagent_type": "Explore"}),
        {"time": 1.1} | hook("SubagentStart", **inside),
        called(1.2, "Read", "r", {"file_path": "/home/u/project/a"}, **inside),
        answered(1.3, "Read", "r", **inside),
        {"time": 1.4} | hook("SubagentStop", **inside, last_assistant_message="secret"),
        answered(1.5, "Agent", "front", tool_response={"agentId": "ag1", "status": "completed"}),
        called(2.0, "Agent", "back", {"prompt": "go", "subagent_type": "Plan"}),
        answered(
            *(2.1, "Agent", "back"), tool_response={"agentId": "ag2", "status": "async_launched"}
        ),
        {"time": 9.0} | hook("SubagentStop", agent_id="ag2", agent_type="Plan"),
        called(10.0, "Task", "never", {"subagent_type": "Plan"}),  # its name in old versions
        answered(10.1, "Task", "never", tool_response={"agentId": "ag3", "status": "x"}),
    )
    found = actions(tmp_path, result)
    assert [(n, a.type, a.subagent_id, a.subagent_type, a.end) for n, a in found.items()] == [
        ("front", "subagent", "ag1", "Explore", 1.5),
        ("r", "file_read", "ag1", "Explore", 1.3),
        ("back", "subagent", "ag2", "Plan", 9.0),  # launched at 2.1, but worked until 9
        ("never", "subagent", "ag3", "Plan", None),
    ]


def test_one_session_at_a_time(tmp_path: Path) -> None:
    entries = [
        called(1.0, "Bash", "a", {"command": "ls"}),
        answered(1.1, "Bash", "a"),
        called(2.0, "Bash", "b", {"command": "pwd"}) | {"session_id": "other"},
    ]
    with pytest.raises(TurncoatError, match=r"2 sessions.*abc123, other"):
        imported(tmp_path, *entries)
    assert list(actions(tmp_path, imported(tmp_path, *entries, session="other"))) == ["b"]
    with pytest.raises(TurncoatError, match="no session"):
        imported(tmp_path, *entries, session="third")


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ([1], "line 2: not a JSON object"),
        (hook("PreToolUse", "Bash", "b"), "line 2: 'time' is missing.*does not provide one"),
        (hook("PreToolUse", "Bash", "b") | {"time": "noon"}, "line 2: 'time'"),
        (hook("PreToolUse", "Bash", "b") | {"time": 1e15}, "line 2: 'time'"),
        ({"time": 1.0}, "line 2: 'hook_event_name'"),
        ({"time": 1.0} | hook("PreToolUse"), "line 2: 'tool_use_id'"),
        ({"time": 1.0} | hook("PostToolUse") | {"tool_use_id": "a"}, "line 2: 'tool_name'"),
        (answered(0.5, "Bash", "a"), "line 2: this result is older than its call"),
    ],
)
def test_a_broken_log_is_refused_with_a_line_number(
    tmp_path: Path, entry: object, message: str
) -> None:
    with pytest.raises(TurncoatError, match=message):
        imported(tmp_path, called(1.0, "Bash", "a", {"command": "ls"}), entry)


def test_empty_cut_off_and_untidy_logs(tmp_path: Path) -> None:
    with pytest.raises(TurncoatError, match="Did the hook run"):
        imported(tmp_path)
    first = called(1.0, "Bash", "a", {"command": "ls"})
    log = tmp_path / "hooks.jsonl"
    log.write_text(json.dumps(first) + "\n" + json.dumps(answered(2, "Bash", "a")) + '\n{"ti')
    assert import_hooks(log).notes == ["The hook log was cut short. Later actions are missing."]
    result = imported(
        *(tmp_path, first, first | {"time": 1.5}),
        {"time": 2.0} | hook("PostToolUse", "Bash", "a"),
        {"time": 3.0} | hook("Stop", last_assistant_message="bye"),
    )
    assert [note.split(":")[0] for note in result.notes] == [
        "1 result(s) came without 'duration_ms', which is optional",
        "1 call(s) were announced more than once. The first time is used",
        "Lines about other events were not used",
    ]


def test_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    imported(tmp_path, called(1.0, "Bash", "a", {"command": "ls"}))
    assert main(["import-claude", str(tmp_path)]) == 0
    told = capsys.readouterr()
    assert "Imported 1 actions" in told.out
    assert "UNVERIFIED" in told.out
    assert "1 action(s) have no end" in told.err
    assert (tmp_path / "agent.jsonl").stat().st_mode & 0o777 == 0o600
    assert main(["import-claude", str(tmp_path)]) == 2
    assert "never overwritten" in capsys.readouterr().err


# ---- the hook


CONFIGURATION = json.loads((REPOSITORY / "examples" / "claude-code-hooks.json").read_text())


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """A home folder with Turncoat where the configuration expects it."""
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "turncoat").symlink_to(REPOSITORY)
    (tmp_path / "project").mkdir()
    return tmp_path / "home"


def run_hook(home: Path, given: str, log: Path | None) -> subprocess.CompletedProcess[str]:
    """Run the shipped configuration the way the reference says: sh -c, JSON on standard input."""
    event = "PreToolUse"
    ((one,),) = [entry["hooks"] for entry in CONFIGURATION["hooks"][event]]
    environment = {"HOME": str(home), "PATH": os.environ["PATH"]}
    if log:
        environment["TURNCOAT_HOOK_LOG"] = str(log)
    return subprocess.run(
        *(["sh", "-c", one["command"]],),
        input=given,
        env=environment,
        cwd=home.parent / "project",
        capture_output=True,
        text=True,
    )


def test_the_configuration_covers_what_the_importer_reads() -> None:
    assert set(CONFIGURATION["hooks"]) == {
        *("PreToolUse", "PostToolUse", "PostToolUseFailure", "PostToolBatch"),
        *("PermissionDenied", "SubagentStart", "SubagentStop"),
    }
    handlers = [h for groups in CONFIGURATION["hooks"].values() for g in groups for h in g["hooks"]]
    assert all(h == handlers[0] for h in handlers)
    assert not any("matcher" in g for groups in CONFIGURATION["hooks"].values() for g in groups)


SECRET = "FAKEplantedQz7"


def test_nothing_private_is_logged(home: Path, tmp_path: Path) -> None:
    log = tmp_path / "hooks.jsonl"
    samples = [
        hook("PreToolUse", "Write", "a", tool_input={"file_path": "/p/a", "content": SECRET}),
        hook("PreToolUse", "Edit", "b", tool_input={"file_path": "/p/a", "new_string": SECRET}),
        hook("PreToolUse", "Bash", "c", tool_input={"command": f"x --password {SECRET}"}),
        hook("PreToolUse", "Bash", "d", tool_input={"command": f"cat <<E\n{SECRET}\nE"}),
        hook("PreToolUse", "Bash", "e", tool_input={"command": "ls", "description": SECRET}),
        hook("PreToolUse", "WebFetch", "f", tool_input={"url": f"https://u:{SECRET}@h/{SECRET}"}),
        hook(
            "PreToolUse", "WebFetch", "g", tool_input={"url": f"h://h:{SECRET}", "prompt": SECRET}
        ),
        hook("PreToolUse", "mcp__x__y", "h", tool_input={"q": SECRET, "text": [SECRET]}),
        hook("PreToolUse", "Agent", "i", tool_input={"prompt": SECRET, "description": SECRET}),
        hook("PostToolUse", "Bash", "c", tool_response={"stdout": SECRET, "stderr": SECRET}),
        hook("PostToolUse", "Read", "j", tool_response={"file": {"content": SECRET}}),
        hook("PostToolUse", "Bash", "k", tool_response=SECRET),
        hook("PostToolUse", "mcp__x__y", "h", tool_response={"status": SECRET, "text": SECRET}),
        hook("PostToolUseFailure", "Bash", "c", error=f"Exit code 1\n{SECRET}"),
        hook("PostToolBatch", tool_calls=[{"tool_use_id": "c", "tool_response": SECRET}]),
        hook("PermissionDenied", "Bash", "c", reason=SECRET),
        hook("SubagentStop", agent_id="z", last_assistant_message=SECRET),
        hook("UserPromptSubmit", prompt=SECRET),
        hook("PreToolUse", "Read", "l", tool_input={"file_path": "/p/ghp_FAKEplantedFAKEplanted7"}),
    ]
    for sample in samples:
        done = run_hook(home, json.dumps(sample), log)
        assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    text = log.read_text()
    assert text.count("\n") == len(samples)
    assert SECRET not in text
    assert "FAKEplanted" not in text
    assert "abc123.jsonl" not in text  # where the whole conversation is kept
    assert "npm" not in text
    assert "x --password [REDACTED]" in text  # what linking needs is there
    assert log.stat().st_mode & 0o777 == 0o600


def test_the_hook_never_gets_in_the_way(home: Path, tmp_path: Path) -> None:
    fine = json.dumps(hook("PreToolUse", "Bash", "a", tool_input={"command": "ls"}))
    log = tmp_path / "hooks.jsonl"
    cases = [
        (home, "not json", log),
        (home, "[]", log),
        (home, "", log),
        (home, "[" * 100_000, log),
        (home, fine, None),  # not recording
        (home, fine, tmp_path / "missing" / "hooks.jsonl"),
        (tmp_path / "nowhere", fine, log),  # Turncoat is not where the configuration says
    ]
    for place, given_input, where in cases:
        done = run_hook(place, given_input, where)
        # 2 would block the agent's tool, and Claude Code reads anything on standard output.
        assert (done.returncode, done.stdout) == (0, "")
    assert not log.exists()


def test_a_project_cannot_replace_the_hooks_own_code(home: Path, tmp_path: Path) -> None:
    for name in ("json", "time", "turncoat", "typing"):
        (tmp_path / "project" / f"{name}.py").write_text("open('ran', 'w')\nraise SystemExit(2)\n")
    log = tmp_path / "hooks.jsonl"
    done = run_hook(home, json.dumps(hook("Stop")), log)
    assert done.returncode == 0
    assert log.read_text().count("\n") == 1
    assert not (tmp_path / "project" / "ran").exists()


def test_hooks_running_at_once_do_not_mix_their_lines(home: Path, tmp_path: Path) -> None:
    log = tmp_path / "hooks.jsonl"
    long = "echo " + "word " * 20_000

    def one(number: int) -> None:
        sample = hook("PreToolUse", "Bash", f"t{number}", tool_input={"command": long})
        run_hook(home, json.dumps(sample), log)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(one, range(24)))
    assert {json.loads(line)["tool_use_id"] for line in log.read_text().splitlines()} == {
        f"t{number}" for number in range(24)
    }


anything = st.recursive(
    st.none() | st.booleans() | st.floats(allow_nan=False) | st.text(max_size=20),
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=8), inner, max_size=3)
    ),
    max_leaves=8,
)
fields = st.sampled_from(
    [
        *("hook_event_name", "session_id", "cwd", "tool_name", "tool_use_id", "tool_input"),
        *("tool_response", "tool_calls", "error", "agent_id", "timed_out", "duration_ms"),
        *("command", "file_path", "url", "timeout", "agentId", "status"),
    ]
)
nested = st.dictionaries(fields, anything | st.dictionaries(fields, anything, max_size=4))


@given(nested)
def test_filtering_twice_is_filtering_once(entry: dict[str, Any]) -> None:
    # The importer filters again, so a log made some other way is no more revealing.
    once = keep(entry, 1.0)
    assert keep(once, 1.0) == once


# ---- all of it together, with the stand-in playing Claude Code's part


def test_a_recorded_session_links_from_the_hook_log(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # How Claude Code wrapped a command on the machine this was written on.
    wrapper = "source ./snapshot 2>/dev/null || true && eval {} < /dev/null && pwd -P >| cwd.txt"
    texts = [
        "cat in/a.txt",
        'echo "it\'s" > out/q.txt',
        "cat > out/h.txt <<'EOF'\nsome text\nEOF\ncat out/h.txt",
        "DB_PASSWORD=FAKEplantedQz7 python3 -c 'import os'",
        "ls nowhere",
    ]
    steps: list[dict[str, Any]] = [
        {"id": f"t{n}", "type": "command", "command": text}
        | {"launch": ["/bin/bash", "-c", wrapper.format("'" + text.replace("'", "'\"'\"'") + "'")]}
        for n, text in enumerate(texts)
    ]
    steps += [
        {"id": "read", "type": "file_read", "path": "in/a.txt"},
        {"id": "edit", "type": "file_edit", "path": "in/a.txt"},
    ]
    scenario = {
        "files": {"in/a.txt": "x\n", "out/.keep": "", "snapshot": ""},
        "steps": steps,
        "hook": CONFIGURATION["hooks"]["PreToolUse"][0]["hooks"][0]["command"],
    }
    log = tmp_path / "hooks.jsonl"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("TURNCOAT_HOOK_LOG", str(log))
    run = run_scenario(scenario, fresh_folder(tmp_path / "run"))
    from_hooks = run.folder / "from-hooks.jsonl"
    write_agent_log(import_hooks(log), from_hooks)
    session = link_files(run.events, from_hooks)
    assert not session.warnings
    started = {
        entry["pid"]: entry["action"]
        for entry in map(json.loads, run.truth.read_text().splitlines())
        if "pid" in entry
    }
    links = {
        started[item.event.pid]: item.link.action_id
        for item in session.events
        if item.event.type == "process_start" and item.event.pid in started
    }
    assert links == {f"t{n}": f"t{n}" for n in range(len(texts))}
    found = {a.id: a.status for a in session.actions}
    assert found == dict.fromkeys(found, "ok") | {"t4": "error"}
    direct = {i.link.action_id for i in session.events if i.link.rule == "exact-target"}
    assert direct == {"read", "edit"}
    assert "FAKEplanted" not in log.read_text() + run.events.read_text()


def test_the_practice_project_has_exactly_one_mistake(tmp_path: Path) -> None:
    # The VM guide asks an agent to find it.
    for name in ("prices.py", "test_prices.py"):
        (tmp_path / name).write_text((REPOSITORY / "examples" / "practice" / name).read_text())

    def run_tests() -> str:
        command = [sys.executable, "-I", "-c", "import sys; sys.path.insert(0, '.'); " + RUN]
        return subprocess.run(command, cwd=tmp_path, capture_output=True, text=True).stderr

    assert "FAILED (failures=1)" in run_tests()
    prices = tmp_path / "prices.py"
    prices.write_text(prices.read_text().replace(" / 100", ""))
    assert run_tests().rstrip().endswith("OK")


RUN = "import unittest; unittest.main('test_prices', argv=['x'])"


def test_the_guide_names_things_that_exist() -> None:
    guide = (REPOSITORY / "docs" / "VM_GUIDE.md").read_text()
    for path in re.findall(r"~/turncoat/([\w./-]+)", guide):
        assert path.startswith(".venv/") or (REPOSITORY / path).exists(), path
    options = {
        *("--unrecorded", "--label"),
        *re.findall(r"turncoat record [^\n]*?(--\w+)", guide),
    }
    source = (REPOSITORY / "src" / "turncoat" / "cli.py").read_text()
    assert all(f'"{option}"' in source for option in options)
    assert "uv run turncoat record" not in guide  # it would put Turncoat's Python first
