"""Measure the same test set many times, on a quiet or a busy machine, and report the spread."""

from __future__ import annotations

import os
import statistics
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from turncoat.events import EVENT_TYPES
from turncoat_lab.measure import measure

SPIN = "while True: sum(range(1000))"
WRITE = (
    "import os, tempfile\n"
    "with tempfile.TemporaryFile() as f:\n"
    "    while True:\n"
    "        f.seek(0); f.write(b'x' * 8_000_000); f.flush(); os.fsync(f.fileno())"
)


@contextmanager
def _load(busy: bool) -> Iterator[None]:
    """Twice as many busy loops as processors, and one process writing to disk without pause."""
    programs = [SPIN] * (2 * (os.cpu_count() or 1)) + [WRITE] if busy else []
    running = [subprocess.Popen([sys.executable, "-c", program]) for program in programs]
    try:
        yield
    finally:
        for process in running:
            process.kill()
            process.wait()


def repeat(test_set: Path, times: int, *, busy: bool, run_folder: Path) -> dict[str, Any]:
    """Every run counts. A run that fails to complete raises instead of being dropped."""
    with _load(busy):
        runs = [measure(test_set, run_folder) for _ in range(times)]
    return {"set": test_set.name, "busy": busy, "times": times} | summarise(runs)


def summarise(runs: list[dict[str, Any]]) -> dict[str, Any]:
    def spread(values: list[float]) -> dict[str, float]:
        return {
            "lowest": round(min(values), 2),
            "median": round(statistics.median(values), 2),
            "highest": round(max(values), 2),
        }

    def linked(counts: dict[str, int]) -> float:
        right = counts.get("certain", 0) + counts.get("likely", 0)
        return 100 * right / sum(counts.values())

    def percent(part: str, whole: str) -> dict[str, float]:
        return spread([100 * run[part] / run[whole] for run in runs])

    return {
        "caused_events_linked_percent": percent("caused_linked_correctly", "caused_events"),
        "declared_effects_linked_percent": percent(
            "declared_effects_linked_correctly", "declared_effects"
        ),
        "wrong_certain_links": spread([run["certain_links_wrong"] for run in runs]),
        "wrong_certain_links_total": sum(run["certain_links_wrong"] for run in runs),
        "certain_links_total": sum(run["certain_links"] for run in runs),
        "background_events_wrongly_linked": spread(
            [run["background_events"] - run["background_left_unlinked"] for run in runs]
        ),
        "declared_effects_linked_percent_by_type": {
            kind: spread([linked(run["declared_effects_by_type"][kind]) for run in runs])
            for kind in EVENT_TYPES
            if all(kind in run["declared_effects_by_type"] for run in runs)
        },
        "warnings": sorted({warning for run in runs for warning in run["warnings"]}),
        "mistakes_by_run": [run["mistakes"] for run in runs],
    }


def show_repeats(result: dict[str, Any]) -> str:
    lines = [f"{result['times']} runs of {result['set']}, {'busy' if result['busy'] else 'idle'}"]
    lines.append(f"{'':<42}{'lowest':>9}{'median':>9}{'highest':>9}")

    def row(name: str, values: dict[str, float]) -> None:
        lines.append(f"{name:<42}" + "".join(f"{value:>9}" for value in values.values()))

    row("Caused events linked, %", result["caused_events_linked_percent"])
    row("Declared effects linked, %", result["declared_effects_linked_percent"])
    for kind, values in result["declared_effects_linked_percent_by_type"].items():
        row(f"  {kind}", values)
    row("Wrong 'certain' links", result["wrong_certain_links"])
    row("Background events wrongly linked", result["background_events_wrongly_linked"])
    wrong, certain = result["wrong_certain_links_total"], result["certain_links_total"]
    lines.append(f"In all runs together: {wrong} of {certain} 'certain' links wrong")
    return "\n".join(lines)
