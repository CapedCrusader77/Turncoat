"""Large, broken and awkward input. The rule: fail clearly, never invent a link."""

import json
import random
from pathlib import Path
from typing import Any

import pytest

from turncoat.errors import TurncoatError
from turncoat.session import Session, link_files
from turncoat_lab.runner import Run, fresh_folder, run_scenario
from turncoat_lab.score import score

ODD_NAMES = [
    "new\nline",
    'quo"te',
    "it's",
    "a>b<c",
    "back\\slash",
    "\udcff\udcfe",
    "é漢字",
    ") = 3",
    "<unfinished ...>",
    "9 1.0 +++ exited with 0 +++",
    "$(touch hacked)",
    "-rf",
    " ",
    "</script>",
]


def certain(session: Session) -> dict[int, str | None]:
    return {i.event.seq: i.link.action_id for i in session.events if i.link.status == "certain"}


@pytest.fixture(scope="module")
def ordinary(tmp_path_factory: pytest.TempPathFactory) -> tuple[Run, Session]:
    """A dozen different, unhurried actions, linked with nothing wrong."""
    steps: list[dict[str, Any]] = []
    for i in range(4):
        steps += [
            {"id": f"c{i}", "type": "command", "command": f"sleep 0.02; cat in/{i} > out{i}"},
            {"id": f"r{i}", "type": "file_read", "path": f"in/r{i}"},
            {"id": f"w{i}", "type": "file_write", "path": f"w{i}"},
            {"sleep": 0.03},
        ]
    files = {f"in/{name}{i}": "x" for i in range(4) for name in ("", "r")}
    folder = fresh_folder(tmp_path_factory.mktemp("ordinary") / "run")
    run = run_scenario({"files": files, "steps": steps}, folder)
    session = link_files(run.events, run.agent_log)
    assert session.warnings == []
    assert len({a for a in certain(session).values() if a}) == 12
    return run, session


def test_fifty_parallel_processes_and_ten_thousand_events(tmp_path: Path) -> None:
    group = [
        {"id": f"p{i}", "type": "command", "command": f": job{i}; for f in in/*; do : < $f; done"}
        for i in range(50)
    ]
    scenario = {
        "files": {f"in/{n}": "x" for n in range(210)},
        "steps": [{"parallel": group}],
        "repeat": [{"every": 0.01, "type": "file_read", "path": "in/0", "hidden": True}],
    }
    run = run_scenario(scenario, fresh_folder(tmp_path / "run"))
    session = link_files(run.events, run.agent_log)
    assert len(session.events) > 10_000
    answers = {f"p{i}": [("exec", f": job{i};")] for i in range(50)} | {
        "background": [("file_open", "in/0")]
    }
    result = score(session, answers, run.truth, run.ports).to_json()
    assert result["caused_events"] > 10_000
    assert result["caused_linked_correctly"] == result["caused_events"]
    assert result["certain_links_wrong"] == 0
    assert result["background_left_unlinked"] == result["background_events"]


def test_recording_cut_anywhere(ordinary: tuple[Run, Session], tmp_path: Path) -> None:
    run, whole = ordinary
    raw = run.events.read_bytes()
    right = certain(whole)
    header = raw.index(b"\n") + 1
    cut = tmp_path / "events.jsonl"
    for size in random.Random(1).sample(range(header, len(raw) - 1), 60):
        cut.write_bytes(raw[:size])
        session = link_files(cut, run.agent_log)
        assert any("cut short" in warning for warning in session.warnings)
        assert certain(session).items() <= right.items()


def test_agent_log_cut_anywhere(ordinary: tuple[Run, Session], tmp_path: Path) -> None:
    run, whole = ordinary
    raw = run.agent_log.read_bytes()
    right = certain(whole)
    cut = tmp_path / "agent.jsonl"
    for size in random.Random(2).sample(range(len(raw)), 60):
        cut.write_bytes(raw[:size])
        assert certain(link_files(run.events, cut)).items() <= right.items()


@pytest.mark.parametrize(
    "offset", [-7200.0, -30.0, -0.5, -0.05, -0.01, 0.01, 0.05, 0.5, 30.0, 7200.0]
)
def test_clocks_that_differ(ordinary: tuple[Run, Session], offset: float) -> None:
    run, whole = ordinary
    session = link_files(run.events, run.agent_log, clock_offset=offset)
    assert certain(session).items() <= certain(whole).items()
    assert any("happened outside" in w or "do not overlap" in w for w in session.warnings)
    if abs(offset) >= 0.5:
        assert not any(item.link.action_id for item in session.events)


def test_known_clock_difference_can_be_undone(
    ordinary: tuple[Run, Session], tmp_path: Path
) -> None:
    run, whole = ordinary
    moved = tmp_path / "agent.jsonl"
    entries = [json.loads(line) for line in run.agent_log.read_text().splitlines()]
    moved.write_text("".join(json.dumps(e | {"time": e["time"] - 3600}) + "\n" for e in entries))
    refused = link_files(run.events, moved)
    assert certain(refused) == {}
    assert (
        "--clock-offset" in " ".join(refused.warnings) or "do not overlap" in refused.warnings[-1]
    )
    assert certain(link_files(run.events, moved, clock_offset=3600)) == certain(whole)


def test_any_damage_to_a_recording_is_noticed(
    ordinary: tuple[Run, Session], tmp_path: Path
) -> None:
    run, _ = ordinary
    raw = bytearray(run.events.read_bytes())
    damaged = tmp_path / "events.jsonl"
    chance = random.Random(3)
    for _ in range(60):
        where = chance.randrange(len(raw))
        original = raw[where]
        raw[where] = chance.choice([b for b in range(256) if b != original])
        damaged.write_bytes(raw)
        raw[where] = original
        try:
            session = link_files(damaged, run.agent_log)
        except TurncoatError as error:
            assert str(damaged) in str(error)
        else:
            assert any("cut short" in warning for warning in session.warnings)


def test_damage_to_an_agent_log_never_crashes(
    ordinary: tuple[Run, Session], tmp_path: Path
) -> None:
    run, _ = ordinary
    raw = bytearray(run.agent_log.read_bytes())
    damaged = tmp_path / "agent.jsonl"
    chance = random.Random(4)
    for _ in range(60):
        where = chance.randrange(len(raw))
        original = raw[where]
        raw[where] = chance.randrange(256)
        damaged.write_bytes(raw)
        raw[where] = original
        try:
            link_files(run.events, damaged)
        except TurncoatError as error:
            assert str(damaged) in str(error)


@pytest.mark.parametrize(
    "content", [b"", b"\n\n", b"null\n", b"[]\n", b"\x00\x01\x02", b"{" * 50_000]
)
def test_files_that_are_not_logs(
    ordinary: tuple[Run, Session], tmp_path: Path, content: bytes
) -> None:
    run, _ = ordinary
    junk = tmp_path / "junk"
    junk.write_bytes(content)
    with pytest.raises(TurncoatError):
        link_files(junk, run.agent_log)
    if content.strip() in (b"null", b"[]"):
        with pytest.raises(TurncoatError):
            link_files(run.events, junk)
    else:
        session = link_files(run.events, junk)
        assert not any(item.link.action_id for item in session.events)
        assert any("nothing can be linked" in warning for warning in session.warnings)


def test_odd_file_names_link_like_any_other(tmp_path: Path) -> None:
    steps: list[dict[str, Any]] = []
    for i, name in enumerate(ODD_NAMES):
        steps += [
            {"id": f"w{i}", "type": "file_write", "path": f"d/{name}"},
            {"id": f"c{i}", "type": "command", "argv": ["/bin/cat", f"d/{name}"]},
        ]
    run = run_scenario({"steps": steps}, fresh_folder(tmp_path / "run"))
    session = link_files(run.events, run.agent_log)
    assert session.warnings == []
    assert not (run.work / "hacked").exists()
    found = {
        (i.link.action_id, i.link.status, i.event.path)
        for i in session.events
        if i.event.path and i.event.path.startswith(f"{run.work}/d/")
    }
    assert found == {
        (f"{kind}{i}", "certain", f"{run.work}/d/{name}")
        for i, name in enumerate(ODD_NAMES)
        for kind in "wc"
    }
    session.save(tmp_path / "linked.json")
