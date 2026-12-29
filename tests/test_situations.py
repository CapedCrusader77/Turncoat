"""The controlled situations must be fair before their numbers mean anything."""

from pathlib import Path

from turncoat_lab.random_sessions import launch_style, make_session
from turncoat_lab.situations import SITUATIONS, run_situations, show_situations


def test_each_situation_records_what_its_key_says_and_nothing_certain_is_wrong(
    tmp_path: Path,
) -> None:
    result = run_situations(1, tmp_path)
    rows = {row["name"]: row for row in result["situations"]}
    assert len(rows) == len(SITUATIONS) == len({s.name for s in SITUATIONS})
    for name, row in rows.items():
        assert row["never_recorded"] == {}, name
        assert row["assumed_background_events"] == 0, name
        assert row["certain_links_wrong"] == 0, name
        assert row["wanted"] > 0, name
    assert rows["direct"]["correct"] == rows["direct"]["wanted"]
    assert "| log-differs |" in show_situations(result)


def test_every_way_of_launching_in_random_sessions_is_named() -> None:
    seen = set()
    for seed in range(20):
        scenario, answers = make_session(seed, 25)
        for step in scenario["steps"]:
            for op in step.get("parallel", [step]):
                if op.get("id"):
                    assert op["id"] in answers
                    seen.add(launch_style(op, scenario))
    assert seen == {
        *("direct", "wrapped", "script file", "long-lived shell", "background"),
        *("built-in action", "the agent does the same"),
    }
