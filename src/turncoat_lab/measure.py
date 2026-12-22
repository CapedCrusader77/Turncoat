"""Run a test set through the real recorder and linker, then score it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from turncoat.session import link_files
from turncoat_lab.runner import fresh_folder, run_scenario
from turncoat_lab.score import score


def load_set(folder: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """A test set's scenario and its answers."""
    return (
        json.loads((folder / "scenario.json").read_text(encoding="utf-8")),
        json.loads((folder / "answers.json").read_text(encoding="utf-8")),
    )


def measure(test_set: Path, run_folder: Path) -> dict[str, Any]:
    """Record a test set, link it, and only then open the answers."""
    scenario = json.loads((test_set / "scenario.json").read_text(encoding="utf-8"))
    run = run_scenario(scenario, fresh_folder(run_folder))
    session = link_files(run.events, run.agent_log)
    session.save(run.folder / "linked.json")
    _, answers = load_set(test_set)
    result = score(session, answers, run.truth, run.ports).to_json()
    return result | {"actions": len(session.actions), "warnings": session.warnings}
