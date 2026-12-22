"""Run a scenario with the stand-in agent under the real recorder."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sys
import threading
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from turncoat.errors import TurncoatError
from turncoat.recorder import record


@dataclass(frozen=True, slots=True)
class Run:
    """Where one run left its files. ``truth`` is for scoring only."""

    folder: Path
    ports: dict[str, int]

    @property
    def work(self) -> Path:
        return self.folder / "work"

    @property
    def events(self) -> Path:
        return self.folder / "events.jsonl"

    @property
    def agent_log(self) -> Path:
        return self.folder / "agent.jsonl"

    @property
    def truth(self) -> Path:
        return self.folder / "truth" / "truth.jsonl"


def run_scenario(scenario: dict[str, Any], folder: Path, *, linger: float = 5.0) -> Run:
    """Set up files and loopback servers, then record the stand-in agent doing its script."""
    folder = folder.resolve()
    work = folder / "work"
    for name, text in scenario.get("files", {}).items():
        file = work / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
    work.mkdir(parents=True, exist_ok=True)
    for name, target in scenario.get("symlinks", {}).items():
        (work / name).symlink_to(target)
    (folder / "truth").mkdir()

    with ExitStack() as stack:
        ports: dict[str, int] = {}
        for name, address in scenario.get("ports", {}).items():
            server = socket.create_server((address, 0))
            stack.callback(server.close)
            ports[name] = server.getsockname()[1]
            if name.startswith("closed"):
                server.close()  # connections to it will be refused
            else:
                threading.Thread(target=_serve, args=(server,), daemon=True).start()
        run = Run(folder, ports)
        script = folder / "script.json"
        script.write_text(json.dumps(_fill_in(scenario, ports, work)), encoding="utf-8")
        truth = stack.enter_context(run.truth.open("w", encoding="utf-8"))
        os.set_inheritable(truth.fileno(), True)
        command = [sys.executable, "-m", "turncoat_lab.agent"]
        arguments = [str(script), str(run.agent_log), str(truth.fileno())]
        record(
            [*scenario.get("launcher", []), *command, *arguments],
            run.events,
            cwd=work,
            linger=linger,
            pass_fds=[truth.fileno()],
            label="SIMULATED",
        )
    return run


MARKER = ".turncoat-lab-run"


def fresh_folder(path: Path) -> Path:
    """An empty folder for a run. Replaces an earlier run, and never anything else."""
    if path.exists() and any(path.iterdir()):
        if not (path / MARKER).is_file():
            raise TurncoatError(f"{path} is not an earlier run, so it will not be replaced")
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)
    (path / MARKER).touch()
    return path


def _serve(server: socket.socket) -> None:
    while True:
        try:
            connection, _ = server.accept()
        except OSError:
            return
        connection.close()


def _fill_in(value: Any, ports: dict[str, int], work: Path) -> Any:
    """Replace ``{port:name}`` and ``{work}`` everywhere in a scenario."""
    if isinstance(value, dict):
        return {key: _fill_in(item, ports, work) for key, item in value.items()}
    if isinstance(value, list):
        return [_fill_in(item, ports, work) for item in value]
    if not isinstance(value, str):
        return value
    if whole := re.fullmatch(r"\{port:(\w+)\}", value):
        return ports[whole[1]]
    text = re.sub(r"\{port:(\w+)\}", lambda m: str(ports[m[1]]), value)
    return text.replace("{work}", str(work))
