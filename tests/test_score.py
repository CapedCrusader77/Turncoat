"""The scorer behind every published number, on sessions small enough to count by hand."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from tests.builders import Tape, command, on_path
from turncoat.linker import Link
from turncoat.session import LinkedEvent, Session
from turncoat_lab.score import precision_recall, score, share, show

ANSWERS: dict[str, Any] = {
    "a": [["exec", "sort in"], ["file_write", "out"], ["file_open", "never"]],
    "r": [["file_open", "in"]],
    "background": [["exec", "helper"]],
}


def small_session() -> tuple[Tape, list[dict[str, Any]]]:
    """Seven events of action a, one of action r, and four of background, the agent included."""
    tape = Tape()  # event 0: the agent itself
    tape.spawn(1.0, "2.1", "/bin/sh", "-c", "sort in > out")  # 1, 2: started for a
    tape.spawn(1.1, "3.1", "sort", "in", parent="2.1")  # 3, 4: named by the key
    tape.spawn(1.2, "4.1", parent="3.1")  # 5: known by the file it writes
    tape.add(1.3, "file_write", "4.1", path="/w/out")  # 6
    tape.add(1.4, "process_exit", "2.1", exit_code=0)  # 7
    tape.add(5.0, "file_open", "1.1", path="/w/in")  # 8: r, by the thread and the time
    tape.add(6.0, "file_open", "1.1", path="/w/in")  # 9: the same thread, but not during r
    tape.spawn(7.0, "5.1", "helper")  # 10, 11
    truth: list[dict[str, Any]] = [
        {"action": "a", "pid": 2, "t0": 0.99},
        {"action": "a", "tid": 1, "t0": 0.98, "t1": 2.0},
        {"action": "r", "tid": 1, "t0": 4.9, "t1": 5.1},
        {"action": None, "pid": 5, "t0": 6.99},
    ]
    return tape, truth


def run_score(
    tmp_path: Path, tape: Tape, truth: list[dict[str, Any]], changes: dict[int, Link] | None = None
) -> dict[str, Any]:
    links = tape.link(
        command("a", 0.9, 2, "sort in > out"), on_path("r", "file_read", 4.9, 5.1, "in")
    )
    for index, link in (changes or {}).items():
        links[index] = link
    items = [LinkedEvent(e, link) for e, link in zip(tape.events, links, strict=True)]
    path = tmp_path / "truth.jsonl"
    path.write_text("".join(json.dumps(entry) + "\n" for entry in truth))
    return score(Session([], items, {"cwd": "/w"}), ANSWERS, path, {}).to_json()


def test_a_perfect_link_scores_perfectly_except_for_what_was_not_recorded(tmp_path: Path) -> None:
    result = run_score(tmp_path, *small_session())
    assert (result["caused_events"], result["caused_linked_correctly"]) == (8, 8)
    assert (result["background_events"], result["background_left_unlinked"]) == (4, 4)
    assert (result["certain_links"], result["certain_links_wrong"]) == (8, 0)
    assert (result["declared_effects"], result["declared_effects_linked_correctly"]) == (4, 3)
    assert result["mistakes"] == ["a: never recorded: file_open never"]
    assert result["assumed_background_events"] == 0
    assert result["lineage_checks_passed"] == 2  # 3.1 against 2.1, and 4.1 against 3.1
    assert precision_recall(result) == (8, 8, 8)
    assert result["by_action"] == {"a": {"correct": 7}, "r": {"correct": 1}}


def test_every_kind_of_mistake_is_counted_as_one(tmp_path: Path) -> None:
    result = run_score(
        tmp_path,
        *small_session(),
        {
            4: Link(None, "unknown", "x", "x"),  # a miss
            6: Link("r", "likely", "x", "x"),  # the wrong action
            8: Link("a", "certain", "x", "x"),  # the wrong action, and sure of it
            9: Link("r", "certain", "x", "x"),  # background, and sure of it
            10: Link("a", "likely", "x", "x"),  # background
        },
    )
    assert (result["caused_events"], result["caused_linked_correctly"]) == (8, 5)
    assert (result["background_events"], result["background_left_unlinked"]) == (4, 2)
    assert (result["certain_links"], result["certain_links_wrong"]) == (7, 2)
    assert (result["likely_links"], result["likely_links_wrong"]) == (2, 2)
    assert result["caused_by_type"]["exec"] == {"certain": 1, "unknown": 1}
    assert result["caused_by_type"]["file_write"] == {"wrong": 1}
    assert result["background_by_type"]["file_open"] == {"wrong_certain": 1}
    assert result["background_by_type"]["process_start"] == {"wrong_likely": 1}
    effects = result["declared_effects_by_type"]
    assert effects == {
        "exec": {"unknown": 1},
        "file_open": {"missing": 1, "wrong": 1},
        "file_write": {"wrong": 1},
    }
    assert len(result["mistakes"]) == 6
    # Nine events were given an action. Five of those are right, out of eight that had one.
    assert precision_recall(result) == (5, 9, 8)
    older = {key: value for key, value in result.items() if key != "likely_links"}
    assert precision_recall(older) == (5, 9, 8)
    assert result["by_action"]["a"] == {"correct": 5, "missed": 2, "false": 2}
    assert result["by_action"]["r"] == {"missed": 1, "false": 2}
    assert "Precision (links that are right):      5/9 (55.6%)" in show(result)
    assert "5/8 (62.5%)" in show(result)
    assert "2/7 (28.6%)" in show(result)


def test_a_process_nobody_vouches_for_is_reported(tmp_path: Path) -> None:
    tape, truth = small_session()
    tape.spawn(8.0, "6.1", "mystery", parent="5.1")
    tape.add(8.1, "file_open", "9.1", path="/w/x")
    assert run_score(tmp_path, tape, truth)["assumed_background_events"] == 3


def test_contradicting_answers_stop_the_scoring(tmp_path: Path) -> None:
    tape, truth = small_session()
    truth[0]["action"] = "r"
    with pytest.raises(AssertionError, match="answers disagree"):
        run_score(tmp_path, tape, truth)
    tape, truth = small_session()
    tape.spawn(1.5, "7.1", "helper", parent="2.1")
    with pytest.raises(AssertionError, match="but its parent is"):
        run_score(tmp_path, tape, truth)


def test_a_reused_process_id_goes_to_the_right_life(tmp_path: Path) -> None:
    tape, truth = small_session()
    tape.events[:] = [replace(e, pid=2, proc="2.2") if e.proc == "5.1" else e for e in tape.events]
    truth[3]["pid"] = 2
    result = run_score(tmp_path, tape, truth)
    assert (result["caused_events"], result["background_events"]) == (8, 4)


def test_a_share_is_never_rounded_up_to_all() -> None:
    assert share(9999, 10000) == "9999/10000 (99.9%)"
    assert share(10000, 10000) == "10000/10000 (100.0%)"
    assert share(0, 0) == "0/0"


def test_published_precision_and_recall_come_from_the_saved_files() -> None:
    """Every final test, worked out from its file, gives the recall RESULTS.md states."""
    results = Path(__file__).parent.parent / "testsets" / "results"
    corrections = json.loads((results / "corrections.json").read_text(encoding="utf-8"))
    stated = {"01": 98.5, "02": 88.1, "08": 76.8, "09": 84.7, "12": 91.0, "13": 91.6, "23": 94.2}
    stated |= {"28": 95.1, "29": 90.8, "30": 92.1, "32": 94.2, "33": 95.2, "35": 94.7}
    names = {"01": "02", "02": "04"}  # final-1 and final-2 are files 02 and 04
    for number, recall in stated.items():
        (path,) = results.glob(f"{names.get(number, number)}-*.json")
        result = json.loads(path.read_text(encoding="utf-8")) | corrections.get(path.name, {})
        correct, made, wanted = precision_recall(result)
        assert round(100 * correct / wanted, 1) == recall, path.name
        assert 0 < correct <= made
        if "likely_links" in result and path.name not in corrections:
            right = result["certain_links"] - result["certain_links_wrong"]
            assert correct == right + result["likely_links"] - result["likely_links_wrong"]
