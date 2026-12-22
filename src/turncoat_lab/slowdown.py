"""How much slower does a program run while it is being recorded?"""

from __future__ import annotations

import random
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from turncoat.recorder import record

WORKLOADS = {
    "start 300 processes": [
        *("/bin/sh", "-c", "i=0; while [ $i -lt 300 ]; do /bin/true; i=$((i+1)); done")
    ],
    "open 10,000 files": [
        *("/usr/bin/python3", "-c", "for _ in range(10000): open('/etc/hostname').close()")
    ],
    "40,000 small reads and writes": [
        *("/bin/dd", "if=/dev/zero", "of=/dev/null", "bs=1", "count=20000", "status=none")
    ],
    "pure computation": ["/usr/bin/python3", "-c", "sum(i * i for i in range(5_000_000))"],
}
MODES = ("plain", "ordinary strace", "seccomp strace")


def _time(mode: str, command: list[str], folder: Path) -> float:
    began = time.perf_counter()
    if mode == "plain":
        subprocess.run(command, check=True)
    else:
        record(command, folder / "events.jsonl", seccomp=mode == "seccomp strace")
    took = time.perf_counter() - began
    (folder / "events.jsonl").unlink(missing_ok=True)
    return took


def slowdown(rounds: int) -> dict[str, Any]:
    """Time every workload in every mode, in a fresh random order each round."""
    times: dict[tuple[str, str], list[float]] = {(w, m): [] for w in WORKLOADS for m in MODES}
    chance = random.Random(0)
    with tempfile.TemporaryDirectory() as folder:
        for _ in range(rounds):
            for workload, mode in chance.sample(list(times), len(times)):
                times[workload, mode].append(_time(mode, WORKLOADS[workload], Path(folder)))
    result: dict[str, Any] = {"rounds": rounds, "workloads": {}}
    for workload in WORKLOADS:
        plain = times[workload, "plain"]
        rows = {}
        for mode in MODES:
            ratios = [t / p for t, p in zip(times[workload, mode], plain, strict=True)]
            rows[mode] = {
                "median_seconds": round(statistics.median(times[workload, mode]), 4),
                "median_ratio": round(statistics.median(ratios), 2),
                "lowest_ratio": round(min(ratios), 2),
                "highest_ratio": round(max(ratios), 2),
            }
        result["workloads"][workload] = rows
    return result


def show_slowdown(result: dict[str, Any]) -> str:
    lines = [f"{'':<32}{'':<17}{'median':>9}{'times slower (lowest to highest)':>36}"]
    for workload, rows in result["workloads"].items():
        for mode, row in rows.items():
            spread = f"{row['median_ratio']} ({row['lowest_ratio']} to {row['highest_ratio']})"
            lines.append(f"{workload:<32}{mode:<17}{row['median_seconds']:>8.3f}s{spread:>36}")
    return "\n".join(lines)
