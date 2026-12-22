"""The linker sees the recording and the agent's log. Never answers, truth or scenarios.

Checked the strong way: Turncoat's own recorder watches the linker work.
"""

import json
import sys
from pathlib import Path

from turncoat.events import read_recording
from turncoat.recorder import record
from turncoat_lab.runner import fresh_folder, run_scenario

REPOSITORY = Path(__file__).parent.parent


def test_linking_opens_only_its_two_inputs(tmp_path: Path) -> None:
    scenario = {
        "files": {"a.txt": "x"},
        "steps": [
            {"id": "a", "type": "command", "command": "cat a.txt"},
            {"id": "b", "type": "file_read", "path": "a.txt"},
        ],
    }
    run = run_scenario(scenario, fresh_folder(tmp_path / "run"))
    output = tmp_path / "linked.json"
    code = (
        "import sys; from pathlib import Path; from turncoat.session import link_files; "
        "link_files(Path(sys.argv[1]), Path(sys.argv[2])).save(Path(sys.argv[3]))"
    )
    watched = tmp_path / "linker-events.jsonl"
    record([sys.executable, "-c", code, str(run.events), str(run.agent_log), str(output)], watched)

    opened = {
        path
        for event in read_recording(watched).events
        for path in (event.path, event.real_path)
        if path and event.type.startswith("file")
    }
    inputs = {str(run.events), str(run.agent_log)}
    assert inputs <= opened
    data = {p for p in opened if p.startswith(str(tmp_path)) or p.endswith((".json", ".jsonl"))}
    assert data == inputs | {str(output)}
    assert not any("testsets" in p or "turncoat_lab" in p or "/truth/" in p for p in opened)
    linked = {e["link"]["action_id"] for e in json.loads(output.read_text())["events"]}
    assert linked == {"a", "b", None}


def test_the_tool_never_imports_the_lab() -> None:
    for source in (REPOSITORY / "src" / "turncoat").glob("*.py"):
        assert "turncoat_lab" not in source.read_text(), source
