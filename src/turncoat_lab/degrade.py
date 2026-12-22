"""How much does linking depend on the agent's log? Link the same recordings with worse logs."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

from turncoat.session import link_files
from turncoat_lab.runner import fresh_folder, run_scenario
from turncoat_lab.score import score

Entry = dict[str, Any]


def _without(*names: str) -> Callable[[Entry], Entry]:
    def change(entry: Entry) -> Entry:
        detail = {k: v for k, v in entry.get("detail", {}).items() if k not in names}
        return entry | ({"detail": detail} if "detail" in entry else {})

    return change


def _rounded(step: float) -> Callable[[Entry], Entry]:
    return lambda entry: entry | {"time": round(math.floor(entry["time"] / step) * step, 3)}


def _moved(by: float) -> Callable[[Entry], Entry]:
    return lambda entry: entry | {"time": entry["time"] + by}


WORSE_LOGS: dict[str, Callable[[Entry], Entry]] = {
    "as written": lambda entry: entry,
    "no commands": _without("command", "argv"),
    "no paths or destinations": _without("path", "host", "port"),
    "only ID, type, start and end": _without("command", "argv", "path", "host", "port"),
    "times in steps of 10 ms": _rounded(0.01),
    "times in steps of 100 ms": _rounded(0.1),
    "times in steps of 1 s": _rounded(1),
    **{
        f"log clock {abs(ms) / 1000:g} s {'ahead' if ms > 0 else 'behind'}": _moved(ms / 1000)
        for ms in (-60_000, -1000, -100, -20, -5, -1, 1, 5, 20, 100, 1000, 60_000)
    },
}


def degrade(test_set: Path, recordings: int, run_folder: Path) -> dict[str, Any]:
    """Counts for every kind of worse log, added up over several recordings."""
    scenario = json.loads((test_set / "scenario.json").read_text(encoding="utf-8"))
    runs = [
        run_scenario(scenario, fresh_folder(run_folder / str(number)))
        for number in range(recordings)
    ]
    answers = json.loads((test_set / "answers.json").read_text(encoding="utf-8"))
    rows: dict[str, dict[str, int]] = {}
    for name, change in WORSE_LOGS.items():
        total = dict.fromkeys(("caused", "correct", "wrong", "certain", "wrong_certain"), 0)
        total |= {"background": 0, "background_linked": 0, "refused": 0}
        for run in runs:
            worse = run.folder / "worse.jsonl"
            entries = [
                json.loads(line) for line in run.agent_log.read_text(encoding="utf-8").splitlines()
            ]
            worse.write_text(
                "".join(json.dumps(change(entry)) + "\n" for entry in entries), encoding="utf-8"
            )
            session = link_files(run.events, worse)
            result = score(session, answers, run.truth, run.ports).to_json()
            total["caused"] += result["caused_events"]
            total["correct"] += result["caused_linked_correctly"]
            total["wrong"] += sum(c.get("wrong", 0) for c in result["caused_by_type"].values())
            total["certain"] += result["certain_links"]
            total["wrong_certain"] += result["certain_links_wrong"]
            total["background"] += result["background_events"]
            total["background_linked"] += (
                result["background_events"] - result["background_left_unlinked"]
            )
            total["refused"] += any(i.link.rule == "clocks-differ" for i in session.events)
        rows[name] = total
    return {"set": test_set.name, "recordings": recordings, "logs": rows}


def show_degraded(result: dict[str, Any]) -> str:
    heads = ("correct %", "wrong %", "certain", "wrong certain", "background linked", "refused")
    lines = [f"{'':<30}" + "".join(f"{head:>19}" for head in heads)]
    for name, row in result["logs"].items():
        cells = (
            f"{100 * row['correct'] / row['caused']:.1f}",
            f"{100 * row['wrong'] / row['caused']:.2f}",
            row["certain"],
            row["wrong_certain"],
            f"{row['background_linked']} of {row['background']}",
            f"{row['refused']} of {result['recordings']}",
        )
        lines.append(f"{name:<30}" + "".join(f"{cell:>19}" for cell in cells))
    return "\n".join(lines)
