"""The fault-injection tool must not leave anything running or blame a fault for its own limits."""

import os
import sys
import time

from turncoat_lab.break_it import HANGS, _run


def running(marker: str) -> list[str]:
    found = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as file:
                if marker.encode() in file.read():
                    found.append(pid)
        except OSError:
            continue  # it has just ended
    return found


def test_a_hang_leaves_nothing_running() -> None:
    marker = f"9{os.getpid()}.125"  # seconds nobody else sleeps for
    code = f"import subprocess; subprocess.run(['/bin/sleep', '{marker}'])"
    assert _run([sys.executable, "-c", code], dict(os.environ), 1.0) == HANGS
    deadline = time.monotonic() + 5
    while running(marker) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not running(marker)


def test_failures_are_told_apart_from_success() -> None:
    assert _run(["/bin/true"], {}, 10) == ""
    assert _run(["/bin/false"], {}, 10)
    assert "why" in _run(["/bin/sh", "-c", "echo why; exit 1"], {}, 10)


def test_many_threads_fit_within_the_limits() -> None:
    # A limit on address space made these hang, and every fault looked noticed.
    code = (
        "from concurrent.futures import ThreadPoolExecutor as Pool; import time\n"
        "def work(_): bytes(9999); time.sleep(0.2)\n"
        "with Pool(100) as pool: list(pool.map(work, range(100)))"
    )
    assert _run([sys.executable, "-c", code], dict(os.environ), 20) == ""
