"""Random sessions for the stand-in agent, with their answers.

Hand-written test sets show what their author thought of. These mix commands, ways of launching
them, overlaps and housekeeping at random, and run through the real recorder.
"""

from __future__ import annotations

import random
import statistics
import subprocess
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from turncoat.session import link_files
from turncoat_lab.agent import flatten
from turncoat_lab.runner import fresh_folder, run_scenario
from turncoat_lab.score import BACKGROUND, Effect, score

Made = tuple[str, list[Effect]]  # a command, and what it must cause

# Every command works on files named after its number, so its traces can be recognised.
COMMANDS: list[Callable[[str], Made]] = [
    lambda n: (f"cat in/{n}", [("exec", f"cat in/{n}"), ("file_open", f"in/{n}")]),
    lambda n: (f"sort in/{n} > out/{n}", [("exec", f"sort in/{n}"), ("file_write", f"out/{n}")]),
    lambda n: (
        f"cat in/{n} | tr x {n} | tee out/{n} > /dev/null",
        [
            *(("file_open", f"in/{n}"), ("file_write", f"out/{n}")),
            *(("exec", f"cat in/{n}"), ("exec", f"tr x {n}"), ("exec", f"tee out/{n}")),
        ],
    ),
    lambda n: (
        f"cp in/{n} out/{n} && mv out/{n} out/{n}.b && rm out/{n}.b",
        [
            *(("file_rename", f"out/{n}.b"), ("file_delete", f"out/{n}.b")),
            *(("exec", f"cp in/{n}"), ("exec", f"mv out/{n}"), ("exec", f"rm out/{n}.b")),
        ],
    ),
    lambda n: (
        f"for i in 1 2; do /bin/touch out/{n}-$i; done",
        [("exec", f"/bin/touch out/{n}-{i}") for i in (1, 2)] + [("file_write", f"out/{n}-2")],
    ),
    lambda n: (
        f"(sleep 0.{n}; echo x > out/{n}) &",
        [("exec", f"sleep 0.{n}"), ("file_write", f"out/{n}")],
    ),
    lambda n: (
        f"sh -c 'sh -c \"wc -c in/{n}\"; true'",
        [("exec", f"wc -c in/{n}"), ("file_open", f"in/{n}")],
    ),
    lambda n: (f"cat missing/{n}", [("exec", f"cat missing/{n}")]),
    lambda n: (f"echo x > out/{n}", [("file_write", f"out/{n}")]),
    lambda n: (
        f"unshare -pf sh -c 'head -n 1 in/{n}; true'",
        [("exec", f"head -n 1 in/{n}"), ("file_open", f"in/{n}")],
    ),
    lambda n: (
        f'python3 -c "import threading as t\n'
        f"for i in range(4): t.Thread(target=open, args=(f'out/{n}-{{i}}', 'w')).start()\"",
        [("exec", f"out/{n}-"), ("file_write", f"out/{n}-0"), ("file_write", f"out/{n}-3")],
    ),
]


def make_session(seed: int, actions: int) -> tuple[dict[str, Any], dict[str, list[Effect]]]:
    """One random scenario and its answer key."""
    chance = random.Random(seed)
    files = {"config/state": "x", "out/.keep": "", "tmp/.keep": ""}
    answers: dict[str, list[Effect]] = {
        BACKGROUND: [
            *(("file_open", "config/state"), ("connect", "log"), ("exec", "/bin/uname -m")),
            *(("exec", "/bin/bash --norc"), ("exec", "/bin/dash")),
        ]
    }

    def one(number: int) -> list[dict[str, Any]]:
        n = str(100 + number)
        name = f"R{n}"
        files[f"in/{n}"] = "x\n"
        if chance.random() < 0.35:
            return builtin(n, name)
        text, answers[name] = chance.choice(COMMANDS)(n)
        op: dict[str, Any] = {"id": name, "type": "command", "command": text}
        style = chance.choice(["direct", "direct", "wrapped", "script", "fed", "fed"])
        if style == "wrapped":
            quoted = text.replace("'", "'\\''")
            op["launch"] = chance.choice(
                [
                    ["/bin/bash", "-c", f"set +e; eval '{quoted}' < /dev/null && true"],
                    ["/usr/bin/env", "X=1", "/usr/bin/nice", "/bin/sh", "-c", text],
                    ["/usr/bin/setsid", "-w", "/bin/bash", "-c", f"{{ {text}\n}} 2>&1; true"],
                ]
            )
        elif style == "script":
            files[f"tmp/{n}.sh"] = text + "\n"
            op["launch"] = [chance.choice(["/bin/sh", "/bin/bash"]), f"tmp/{n}.sh"]
        elif style == "fed":
            op["session"] = chance.choice(["one", "two"])
        elif chance.random() < 0.2:
            op["background"] = True
        copies = []
        if style in ("direct", "wrapped") and chance.random() < 0.15:
            # Housekeeping runs the very same command at the same time.
            copies = [{"type": "command", "hidden": True, "command": text}]
            answers[BACKGROUND] += answers[name]
        return [op, *copies]

    def builtin(n: str, name: str) -> list[dict[str, Any]]:
        path = f"in/{n}"
        kind = chance.choice(["file_read", "file_write", "file_edit", "file_delete", "connect"])
        op: dict[str, Any] = {"id": name, "type": kind, "path": path}
        if kind == "connect":
            op = {"id": name, "type": kind, "host": "127.0.0.1", "port": "{port:web}"}
            answers[name] = [("connect", "web")]
        else:
            what = {"file_read": "file_open", "file_edit": "file_rename"}.get(kind, kind)
            answers[name] = [(what, path)]
        copies = []
        if kind in ("file_read", "connect") and chance.random() < 0.3:
            copies = [{k: v for k, v in op.items() if k != "id"} | {"hidden": True}]
            answers[BACKGROUND] += answers[name]
        return [op, *copies]

    steps: list[dict[str, Any]] = [{"sleep": 0.05}]
    number = 0
    while number < actions:
        size = min(chance.choice([1, 1, 1, 2, 4]), actions - number)
        group = [op for k in range(size) for op in one(number + k)]
        number += size
        for op in group:
            op["delay"] = round(chance.choice([0, 0, chance.uniform(0, 0.03)]), 4)
        # One shell takes one command at a time.
        shells = [op["session"] for op in group if "session" in op]
        apart = len(set(shells)) < len(shells)
        steps += group if apart or len(group) == 1 else [{"parallel": group}]
        if chance.random() < 0.3:
            steps.append({"sleep": round(chance.uniform(0, 0.05), 3)})
    scenario = {
        "name": f"random-{seed}",
        "files": files,
        "ports": {"web": "127.0.0.1", "log": "127.0.0.1"},
        "shells": {"one": ["/bin/bash", "--norc"], "two": ["/bin/dash"]},
        "repeat": [
            {"every": 0.03, "type": "file_read", "path": "config/state", "hidden": True},
            {"every": 0.07, "type": "connect", "host": "127.0.0.1", "port": "{port:log}"}
            | {"hidden": True},
            {"every": 0.11, "type": "command", "argv": ["/bin/uname", "-m"], "hidden": True},
        ],
        "steps": steps,
    }
    return scenario, answers


def launch_style(op: dict[str, Any], scenario: dict[str, Any]) -> str:
    """How an action's work was started, which decides how hard it is to link."""
    what = ("type", "command", "path", "host", "port")
    mine = [op.get(key) for key in what]
    others = flatten(scenario["steps"])
    if any(other.get("hidden") and [other.get(key) for key in what] == mine for other in others):
        return "the agent does the same"
    if op["type"] != "command":
        return "built-in action"
    if "session" in op:
        return "long-lived shell"
    if "launch" in op:
        return "script file" if op["launch"][-1].startswith("tmp/") else "wrapped"
    return "background" if op.get("background") else "direct"


def unshare_works() -> bool:
    """Some commands need it. Where it is not allowed they fail, and prove nothing."""
    try:
        return subprocess.run(["unshare", "-pf", "true"], capture_output=True).returncode == 0
    except OSError:
        return False


def run_random(sessions: int, actions: int, first_seed: int, folder: Path) -> dict[str, Any]:
    """Run many sessions. Every one counts."""
    rows: list[dict[str, Any]] = []
    styles: dict[str, Counter[str]] = {}
    complete = unshare_works()
    for seed in range(first_seed, first_seed + sessions):
        scenario, answers = make_session(seed, actions)
        run = run_scenario(scenario, fresh_folder(folder / str(seed)))
        session = link_files(run.events, run.agent_log)
        result = score(session, answers, run.truth, run.ports).to_json()
        rows.append({"seed": seed} | result | {"warnings": session.warnings})
        for op in flatten(scenario["steps"]):
            if op.get("id"):
                counts = result["by_action"].get(op["id"], {})
                styles.setdefault(launch_style(op, scenario), Counter()).update(counts)
    total = {
        name: sum(row[name] for row in rows)
        for name in (
            *("caused_events", "caused_linked_correctly", "declared_effects"),
            *("declared_effects_linked_correctly", "certain_links", "certain_links_wrong"),
            *("likely_links", "likely_links_wrong", "background_events"),
            *("background_left_unlinked", "assumed_background_events"),
        )
    }
    linked = [100 * row["caused_linked_correctly"] / row["caused_events"] for row in rows]
    by_type: dict[str, Any] = {}
    for key in ("caused_by_type", "background_by_type"):
        summed: dict[str, Counter[str]] = {}
        for row in rows:
            for kind, counts in row[key].items():
                summed.setdefault(kind, Counter()).update(counts)
        by_type[key] = {kind: dict(counts) for kind, counts in summed.items()}
    return (
        total
        | by_type
        | {"by_launch_style": {name: dict(styles[name]) for name in sorted(styles)}}
        | {"unshare_works": complete}
        | {
            "sessions": sessions,
            "actions_each": actions,
            "first_seed": first_seed,
            "linked_percent": {
                "lowest": round(min(linked), 1),
                "median": round(statistics.median(linked), 1),
                "highest": round(max(linked), 1),
            },
            "sessions_with_a_wrong_certain_link": sum(
                row["certain_links_wrong"] > 0 for row in rows
            ),
            "wrong": [
                f"seed {row['seed']}: {text}"
                for row in rows
                for text in row["mistakes"]
                if "(certain" in text or "(likely" in text or "never recorded" in text
            ],
        }
    )
