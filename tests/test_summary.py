"""The summary: every number on it has to be right, and it must admit what it cannot know."""

from pathlib import Path

import pytest

from tests.builders import Tape, command, on_path
from turncoat.agentlog import Action
from turncoat.cli import main
from turncoat.linker import Link
from turncoat.session import LinkedEvent, Session, link_files
from turncoat.summary import kind_of_reason, summarise
from turncoat.triggers import Trigger
from turncoat_lab.measure import load_set
from turncoat_lab.runner import fresh_folder, run_scenario


def session(tape: Tape, *actions: Action) -> Session:
    links = tape.link(*actions)
    events = [LinkedEvent(e, link) for e, link in zip(tape.events, links, strict=True)]
    return Session(list(actions), sorted(events, key=lambda i: i.event.time))


def test_what_was_linked_and_what_was_not() -> None:
    tape = Tape()
    tape.spawn(1.0, "2.1", "make")  # two events
    for tid in (1, 2):
        tape.add(1.5, "file_open", "1.1", tid=tid, path="/w/a")  # repeated
    tape.add(1.6, "file_open", "1.1", path="/w/other")
    tape.add(9.0, "file_open", "1.1", path="/w/a")
    for pid in (3, 4):
        tape.spawn(5.0, f"{pid}.1", "twin")
    for pid in (5, 6):
        tape.spawn(7.0, f"{pid}.1", "single")
    tape.add(3.0, "file_open", "99.1", path="/x")
    tape.add(3.0, "process_exit", "99.1", exit_code=0)
    whole = session(
        tape,
        command("m", 0.9123, 2, "make"),  # not round, or the log's clock would seem coarse
        on_path("r", "file_read", 0.9, 2, "a"),
        command("t1", 4.9, 6, "twin"),
        command("t2", 4.9, 6, "twin"),
        command("s", 6.9, 8, "single"),
        Action("sub", "subagent", 0.9, 8),
    )
    whole.warnings = ["mind the gap"]
    text = summarise(whole)
    assert "6 actions, 17 events in 9.0 seconds." in text
    assert "Linked to an action: 4 of 17 (23.5%). 2 certain, 2 likely." in text
    assert "2 are repeated touches" in text
    assert "Actions with no event at all: s, t1, t2" in text
    assert "own hook" not in text
    told = text.split("by reason:\n")[1].split("\n\n")[0].splitlines()
    assert sorted(line.split(maxsplit=1)[1] for line in told) == [
        "an action was running, but none declared this",
        "it is unknown who started the program",
        "no action was running",
        "several actions fit equally well",
        "several programs fit one action equally well",
        "the agent program itself starting and ending",
    ]
    assert sum(int(line.split()[0]) for line in told) == 13
    assert text.endswith("Warnings:\n  mind the gap")
    assert "UNVERIFIED" not in text  # this log does not come from the importer


def test_turncoats_own_hook_is_left_out() -> None:
    tape = Tape()
    tape.spawn(1.0, "2.1", "/bin/sh", "-c", "python -I -m turncoat.claude_hook || true")
    tape.spawn(1.1, "3.1", parent="2.1")
    tape.add(1.2, "file_open", "3.1", path="/x")
    tape.spawn(2.0, "4.1", "make")
    text = summarise(session(tape, command("m", 1.9, 3, "make")))
    assert "7 events" in text
    assert "4 of those come from Turncoat's own hook" in text
    assert "Linked to an action: 2 of 3 (66.7%)" in text


def test_missing_fields_are_counted_and_named() -> None:
    full = Action(
        *("a", "command", 1.0, 2.0, "ok", "ls"),
        tool="Bash",
        background=False,
        time_limit=9.0,
        duration=0.5,
    )
    text = summarise(Session([full], []))
    assert "UNVERIFIED" in text  # only the importer knows the tool's name
    assert "nothing is missing" in text
    assert "0 of 0" in text
    actions = [full, Action("b", "command", 1.0), Action("c", "other", 1.0, 2.0)]
    actions += [Action("d", "subagent", 1.0, 2.0, "ok")]
    told = summarise(Session(actions, [])).split("does not say:\n")[1].split("\n\n")[0]
    assert [" ".join(line.split()) for line in told.splitlines()] == [
        "1 of 4 when it ended: b",
        "1 of 4 whether it worked: c",
        "2 of 3 what it did: a command, path or host: b, c",
        "2 of 3 how long it took, by the agent's own count: b, c",
        "1 of 2 whether it ran in the background: b",
        "1 of 2 its time limit: b",
    ]


def ran(name: str, text: str, took: float | None, **more: object) -> Action:
    return Action(name, "command", 1.0, 3.0, "ok", text, duration=took, **more)  # type: ignore[arg-type]


def slowdown(actions: list[Action], unrecorded: list[Action] | None) -> str:
    text = summarise(Session(actions, []), unrecorded)
    return text.split("Slowed down by recording:\n")[1]


def test_slowdown_is_unknown_without_something_to_compare() -> None:
    assert "By how much is unknown. One session alone" in slowdown([ran("a", "make", 9.0)], None)
    other = [ran("b", "make other", 1.0)]
    assert "no finished command in common" in slowdown([ran("a", "make", 9.0)], other)


def test_slowdown_against_the_same_commands_without_recording() -> None:
    recorded = [
        *(ran("a", "make", 6.0), ran("b", "test", 3.0), ran("c", "test", 5.0)),
        *(ran("d", "only here", 99.0), ran("e", "ls", None)),  # 2 s from its start and end
        ran("f", "serve", 99.0, background=True),
        ran("g", "slow", 120.0, timed_out=True, time_limit=120.0),
        ran("h", "nearly", 110.0, time_limit=120.0),
        ran("i", "far", 10.0, time_limit=120.0),
    ]
    alone = [
        *(ran("1", "make", 2.0), ran("2", "test", 2.0), ran("3", "test", 1.0)),
        *(ran("4", "ls", 1.0), ran("5", "serve", 1.0), ran("6", "slow", 60.0)),
        Action("7", "command", 1.0, 2.0, "error", "nearly", duration=1.0),  # ended differently
    ]
    text = slowdown(recorded, alone)
    assert "1 command ran out of time: g." in text
    assert "Close to the time limit: h" in text
    assert "4 commands ran in both sessions" in text
    assert "2.7 times as long in total" in text  # 16 s against 6
    assert "2.5 times in the middle, 1.5 to 5.0" in text
    assert "too few to say much" in text
    assert "too few" not in slowdown(
        [ran(str(n), "x", 2.0) for n in range(5)],
        [*alone, *(ran(str(n), "x", 1.0) for n in range(5))],
    )


def test_notes_are_counted() -> None:
    tape = Tape()
    index = tape.add(1.0, "accept", "1.1")
    items = [LinkedEvent(e, link) for e, link in zip(tape.events, tape.link(), strict=True)]
    items[index] = LinkedEvent(items[index].event, items[index].link, Trigger("b", "certain", "r"))
    assert "1 arrival at a server also say which action" in summarise(Session([], items))


def test_every_reason_the_linker_gives_has_a_group(tmp_path: Path) -> None:
    scenario, _ = load_set(Path(__file__).parent.parent / "testsets" / "development")
    run = run_scenario(scenario, fresh_folder(tmp_path / "run"), linger=1.0)
    linked = link_files(run.events, run.agent_log)
    unknown = [item for item in linked.events if item.link.status == "unknown"]
    assert not {kind_of_reason(item) for item in unknown} & {item.link.rule for item in unknown}
    differ = LinkedEvent(linked.events[0].event, Link(None, "unknown", "clocks-differ", "x"))
    assert kind_of_reason(differ) == "the two clocks differ, so nothing was linked"


def test_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["record", str(tmp_path), "--", "/bin/true"]) == 0
    start = (
        '{"event":"start","action_id":"a","type":"command","time":1,"detail":{"command":"ls"}}\n'
    )
    end = '{"event":"end","action_id":"a","time":2,"status":"ok"}\n'
    (tmp_path / "agent.jsonl").write_text(start + end)
    assert main(["link", str(tmp_path)]) == 0
    capsys.readouterr()
    assert main(["summary", str(tmp_path), "--unrecorded", str(tmp_path / "agent.jsonl")]) == 0
    printed = capsys.readouterr().out
    assert "Not linked, by reason:" in printed
    assert "1 command ran in both sessions" in printed
