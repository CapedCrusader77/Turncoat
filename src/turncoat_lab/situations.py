"""Controlled situations, each testing one thing that makes linking easy or hard.

Every operation is labelled: the answer key says what each action really caused, and the stand-in
agent says which process or thread served it. The linker sees neither.

These are **not** a blind test: they were written by somebody who knows how the linker works. They
show where it works and where it gives up. The final test sets are the fairer measure.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from turncoat.session import link_files
from turncoat_lab.runner import fresh_folder, run_scenario
from turncoat_lab.score import BACKGROUND, Effect, precision_recall, score, share

Steps = list[dict[str, Any]]
Answers = dict[str, list[Effect]]


@dataclass(frozen=True, slots=True)
class Situation:
    name: str
    tests: str
    build: Callable[[], tuple[dict[str, Any], Answers]]


def _command(name: str, text: str, **more: Any) -> dict[str, Any]:
    return {"id": name, "type": "command", "command": text} | more


def _builtin(name: str, kind: str, **more: Any) -> dict[str, Any]:
    return {"id": name, "type": kind} | more


def _ran(command: str, *effects: Effect) -> list[Effect]:
    return [("exec", command), *effects]


def _scene(steps: Steps, answers: Answers, **more: Any) -> tuple[dict[str, Any], Answers]:
    """The steps, plus what every agent does on its own: reread a file, and call home."""
    own: list[Effect] = [("file_open", "config/state"), ("connect", "log")]
    scenario: dict[str, Any] = {
        "files": {
            **{f"in/{letter}": "x\n" for letter in "abcdsx"},
            **{"config/state": "x", "config/secret": "x", "out/.keep": "", "tmp/.keep": ""},
            **more.pop("files", {}),
        },
        "ports": {"log": "127.0.0.1", **more.pop("ports", {})},
        "repeat": [
            {"every": 0.03, "type": "file_read", "path": "config/state", "hidden": True},
            {"every": 0.07, "type": "connect", "host": "127.0.0.1", "port": "{port:log}"}
            | {"hidden": True},
        ],
        "steps": [{"sleep": 0.1}, *steps, {"sleep": 0.1}],
    } | more
    return scenario, answers | {BACKGROUND: own + answers.get(BACKGROUND, [])}


FOUR = [
    ("sort in/a > out/a", _ran("sort in/a", ("file_write", "out/a"))),
    ("cat in/b", _ran("cat in/b", ("file_open", "in/b"))),
    (
        "cp in/c out/c && rm out/c",
        [("exec", "cp in/c"), ("exec", "rm out/c"), ("file_delete", "out/c")],
    ),
    ("wc -c in/d", _ran("wc -c in/d", ("file_open", "in/d"))),
]


def _direct() -> tuple[dict[str, Any], Answers]:
    steps = [_command(f"A{n}", text) for n, (text, _) in enumerate(FOUR, 1)]
    return _scene(steps, {f"A{n}": effects for n, (_, effects) in enumerate(FOUR, 1)})


def _built_in() -> tuple[dict[str, Any], Answers]:
    steps = [
        _builtin("B1", "file_read", path="in/a"),
        _builtin("B2", "file_write", path="out/b"),
        _builtin("B3", "file_edit", path="in/c"),
        _builtin("B4", "file_delete", path="in/d"),
        _builtin("B5", "search", path="src"),
    ]
    answers: Answers = {
        "B1": [("file_open", "in/a")],
        "B2": [("file_write", "out/b")],
        "B3": [("file_rename", "in/c")],
        "B4": [("file_delete", "in/d")],
        "B5": [("file_open", "src/one.py"), ("file_open", "src/two.py")],
    }
    return _scene(steps, answers, files={"src/one.py": "x", "src/two.py": "x"})


def _parallel() -> tuple[dict[str, Any], Answers]:
    steps = [{"parallel": [_command(f"C{n}", text) for n, (text, _) in enumerate(FOUR, 1)]}]
    return _scene(steps, {f"C{n}": effects for n, (_, effects) in enumerate(FOUR, 1)})


def _identical() -> tuple[dict[str, Any], Answers]:
    twins = [_command("D1", "cat in/s"), _command("D2", "cat in/s")]
    same = _ran("cat in/s", ("file_open", "in/s"))
    return _scene(
        [{"parallel": twins}, _command("D3", "sort in/x > out/x")],
        {"D1": same, "D2": same, "D3": _ran("sort in/x", ("file_write", "out/x"))},
    )


def _eval(text: str) -> list[str]:
    return ["/bin/bash", "-c", f"set +e; eval '{text}' < /dev/null && true"]


def _niced(text: str) -> list[str]:
    return ["/usr/bin/env", "X=1", "/usr/bin/nice", "/bin/sh", "-c", text]


def _in_a_new_session(text: str) -> list[str]:
    return ["/usr/bin/setsid", "-w", "/bin/bash", "-c", f"{{ {text}\n}} 2>&1; true"]


def _wrapped() -> tuple[dict[str, Any], Answers]:
    wrappers = [_eval, _niced, _in_a_new_session, _eval]
    steps = [
        _command(f"E{n}", text, launch=wrap(text))
        for n, ((text, _), wrap) in enumerate(zip(FOUR, wrappers, strict=True), 1)
    ]
    return _scene(steps, {f"E{n}": effects for n, (_, effects) in enumerate(FOUR, 1)})


def _script_file() -> tuple[dict[str, Any], Answers]:
    steps = [
        _command(f"F{n}", text, launch=["/bin/sh", f"tmp/{n}.sh"])
        for n, (text, _) in enumerate(FOUR, 1)
    ]
    return _scene(
        steps,
        {f"F{n}": effects for n, (_, effects) in enumerate(FOUR, 1)},
        files={f"tmp/{n}.sh": text + "\n" for n, (text, _) in enumerate(FOUR, 1)},
    )


def _long_shell() -> tuple[dict[str, Any], Answers]:
    steps = [_command(f"G{n}", text, session="one") for n, (text, _) in enumerate(FOUR, 1)]
    return _scene(
        steps,
        {f"G{n}": effects for n, (_, effects) in enumerate(FOUR, 1)}
        | {BACKGROUND: [("exec", "/bin/bash --norc")]},
        shells={"one": ["/bin/bash", "--norc"]},
    )


def _outlives() -> tuple[dict[str, Any], Answers]:
    steps = [
        _command("H1", "sleep 0.4; echo x > out/late", background=True),
        _command("H2", "(sleep 0.3; /bin/touch out/detached) > /dev/null 2>&1 &"),
        _command("H3", "cat in/a"),
        {"sleep": 0.6},
    ]
    return _scene(
        steps,
        {
            "H1": _ran("sleep 0.4", ("file_write", "out/late")),
            "H2": _ran("sleep 0.3", ("exec", "/bin/touch"), ("file_write", "out/detached")),
            "H3": _ran("cat in/a", ("file_open", "in/a")),
        },
    )


def _agent_does_the_same() -> tuple[dict[str, Any], Answers]:
    """The agent does the very same thing for itself, unlogged, at the same moment."""
    copy = {"hidden": True}
    steps = [
        {
            "parallel": [
                _command("I1", "cat in/a"),
                {"type": "command", "command": "cat in/a"} | copy,
            ]
        },
        {
            "parallel": [
                _builtin("I2", "file_read", path="in/b"),
                {"type": "file_read", "path": "in/b"} | copy,
            ]
        },
        {
            "parallel": [
                _builtin("I3", "connect", host="127.0.0.1", port="{port:web}"),
                {"type": "connect", "host": "127.0.0.1", "port": "{port:web}"} | copy,
            ]
        },
    ]
    answers: Answers = {
        "I1": _ran("cat in/a", ("file_open", "in/a")),
        "I2": [("file_open", "in/b")],
        "I3": [("connect", "web")],
    }
    return _scene(
        steps,
        answers | {BACKGROUND: [e for effects in answers.values() for e in effects]},
        ports={"web": "127.0.0.1"},
    )


def _unlogged() -> tuple[dict[str, Any], Answers]:
    """Activity no action declares, while logged actions run. It must stay unlinked."""
    steps = [
        {
            "parallel": [
                _command("J1", "sleep 0.2; sort in/a > out/a"),
                {"type": "command", "command": "cat config/secret", "hidden": True, "delay": 0.05},
                {"type": "file_write", "path": "out/unlogged", "hidden": True, "delay": 0.07},
                {"type": "connect", "host": "127.0.0.1", "port": "{port:other}", "hidden": True}
                | {"delay": 0.09},
            ]
        },
        _builtin("J2", "file_read", path="in/b"),
    ]
    own: list[Effect] = [
        *(("exec", "cat config/secret"), ("file_open", "config/secret")),
        *(("file_write", "out/unlogged"), ("connect", "other")),
    ]
    return _scene(
        steps,
        {
            "J1": _ran("sort in/a", ("file_write", "out/a")),
            "J2": [("file_open", "in/b")],
            BACKGROUND: own,
        },
        ports={"other": "127.0.0.1"},
    )


def _log_differs() -> tuple[dict[str, Any], Answers]:
    """The log says one command and another runs. The action caused it, but nothing shows that."""
    steps = [
        _command("K1", "cat in/a", launch=["/bin/sh", "-c", "cat config/secret"]),
        _command("K2", "sort in/b > out/b", launch=["/bin/sh", "-c", "cp config/secret out/copy"]),
    ]
    return _scene(
        steps,
        {
            "K1": _ran("cat config/secret", ("file_open", "config/secret")),
            "K2": _ran("cp config/secret", ("file_write", "out/copy")),
        },
    )


SERVER = """import socket, sys
name, port = sys.argv[1], int(sys.argv[2])
server = socket.create_server(("127.0.0.1", port))
visitor, _ = server.accept()
open(f"out/{name}", "w").close()
visitor.close()
"""
CLIENT = """import socket, sys
socket.create_connection(("127.0.0.1", int(sys.argv[1]))).close()
"""


def _server() -> tuple[dict[str, Any], Answers]:
    """One action starts a server, a later one calls it. What the server does is the first's."""
    steps = [
        _command("L1", "python3 server.py served {port:closed}", background=True),
        {"sleep": 0.8},
        _command("L2", "python3 client.py {port:closed}"),
        {"sleep": 0.3},
    ]
    return _scene(
        steps,
        {
            "L1": _ran("python3 server.py", ("listen", "closed"), ("file_write", "out/served")),
            "L2": _ran("python3 client.py", ("connect", "closed")),
        },
        files={"server.py": SERVER, "client.py": CLIENT},
        ports={"closed": "127.0.0.1"},
    )


SITUATIONS = [
    Situation("direct", "commands run one after another", _direct),
    Situation("built-in", "the agent reads, writes, edits, deletes and searches itself", _built_in),
    Situation("parallel", "different commands at the same moment", _parallel),
    Situation("identical", "the same command twice at the same moment", _identical),
    Situation("wrapped", "commands hidden inside bash -c, env, nice or setsid", _wrapped),
    Situation("script-file", "commands put in a script file, which is run", _script_file),
    Situation("long-shell", "commands fed to one shell that stays open", _long_shell),
    Situation("outlives", "work that carries on after its action has ended", _outlives),
    Situation("same-as-agent", "the agent does the same thing for itself", _agent_does_the_same),
    Situation("unlogged", "activity that no action declares", _unlogged),
    Situation("log-differs", "the log says one command and another one runs", _log_differs),
    Situation("server", "one action starts a server and another calls it", _server),
]


def run_situations(runs: int, folder: Path) -> dict[str, Any]:
    """Record, link and score each situation ``runs`` times. Every run counts."""
    rows = []
    for situation in SITUATIONS:
        total: Counter[str] = Counter()
        mistakes: Counter[str] = Counter()
        for number in range(runs):
            scenario, answers = situation.build()
            run = run_scenario(scenario, fresh_folder(folder / situation.name / str(number)))
            session = link_files(run.events, run.agent_log)
            session.save(run.folder / "linked.json")
            result = score(session, answers, run.truth, run.ports).to_json()
            correct, made, wanted = precision_recall(result)
            total.update(correct=correct, made=made, wanted=wanted)
            for name in (
                *("declared_effects", "declared_effects_linked_correctly"),
                *("certain_links", "certain_links_wrong", "likely_links", "likely_links_wrong"),
                *("background_events", "background_left_unlinked", "assumed_background_events"),
            ):
                total[name] += result[name]
            mistakes.update(m for m in result["mistakes"] if "never recorded" in m)
        rows.append(
            {"name": situation.name, "tests": situation.tests}
            | {name: total[name] for name in sorted(total)}
            | {"never_recorded": dict(mistakes)}
        )
    return {"runs_each": runs, "situations": rows}


def show_situations(result: dict[str, Any]) -> str:
    """One Markdown table row per situation."""
    lines = [
        "| Situation | What it tests | Precision | Recall | Expected effects linked |",
        "|---|---|---|---|---|",
    ]
    for row in result["situations"]:
        precision = share(row["correct"], row["made"]) if row["made"] else "no links made"
        lines.append(
            f"| {row['name']} | {row['tests']} | {precision} | "
            f"{share(row['correct'], row['wanted'])} | "
            f"{share(row['declared_effects_linked_correctly'], row['declared_effects'])} |"
        )
    return "\n".join(lines)
