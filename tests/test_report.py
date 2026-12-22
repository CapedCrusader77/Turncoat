"""The report shows everything and trusts nothing it shows."""

import json
import re
from importlib.resources import files
from pathlib import Path

import pytest

from tests.builders import Tape, command, on_path
from turncoat.errors import TurncoatError
from turncoat.report import build_report
from turncoat.rules import Alert
from turncoat.session import LinkedEvent, Session, load_session

HOSTILE = (
    "</script><script>alert(1)</script><img src=x onerror=alert(2)><!--<script>&\"'\u2028\udcff"
)


def hostile_session() -> Session:
    tape = Tape()
    tape.spawn(1.0, "2.1", "/bin/sh", "-c", HOSTILE)
    tape.add(1.1, "file_write", "2.1", path=f"/w/{HOSTILE}", real_path=HOSTILE)
    tape.add(1.2, "file_rename", "1.1", path=f"/w/{HOSTILE}", to_path=HOSTILE, error=HOSTILE)
    tape.add(1.3, "connect", "2.1", family=HOSTILE, address=HOSTILE)
    actions = [command(HOSTILE, 0.9, 2, HOSTILE), on_path("p", "file_write", 0.9, 2, HOSTILE)]
    links = tape.link(*actions)
    return Session(
        actions=actions,
        events=[LinkedEvent(e, link) for e, link in zip(tape.events, links, strict=True)],
        header={"command": [HOSTILE], "label": HOSTILE, "cwd": "/w"},
        warnings=[HOSTILE],
    )


def embedded(page: str) -> dict[str, object]:
    found = re.search(r'<script type="application/json" id="data">(.*?)</script>', page, re.DOTALL)
    assert found
    data = json.loads(found[1])
    assert isinstance(data, dict)
    return data


def test_hostile_text_cannot_become_markup() -> None:
    page = build_report(hostile_session(), [Alert(HOSTILE, 1.0, 0, HOSTILE, HOSTILE)])
    page.encode("utf-8")  # odd names must not break saving
    assert page.lower().count("<script") == 2
    assert page.lower().count("</script") == 2
    assert "<img" not in page
    assert "<!--" not in page
    assert "alert(1)</" not in page


def test_page_script_never_builds_markup_from_text() -> None:
    script = files("turncoat").joinpath("report.js").read_text()
    for danger in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        ".href",
    ):
        assert danger not in script


def test_page_is_self_contained_and_locked_down() -> None:
    page = build_report(hostile_session())
    assert "default-src 'none'" in page
    assert "unsafe-inline" not in page
    assert not re.search(r"(src|href)=[\"']?https?:", page)


def test_every_event_and_reason_reaches_the_page() -> None:
    session = hostile_session()
    data = embedded(build_report(session))
    events, reasons = data["events"], data["reasons"]
    assert isinstance(events, list) and isinstance(reasons, list)
    assert len(events) == len(session.events)
    for shown, item in zip(events, session.events, strict=True):
        assert reasons[shown["why"]] == item.link.reason
        assert (shown["action"], shown["status"]) == (item.link.action_id, item.link.status)
        assert shown.get("path") == item.event.path


def test_linked_session_survives_saving(tmp_path: Path) -> None:
    session = hostile_session()
    session.save(tmp_path / "linked.json")
    assert load_session(tmp_path / "linked.json") == session


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('"certain"', '"certin"', "checksum is wrong"),
        ('"schema": 1', '"schema": 9', "unsupported schema"),
        ('"kind": "linked"', '"kind": "other"', "not a linked session"),
        ('"schema"', "", "not valid JSON"),
    ],
)
def test_damaged_linked_session_is_refused(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    path = tmp_path / "linked.json"
    hostile_session().save(path)
    path.write_text(path.read_text().replace(old, new, 1))
    with pytest.raises(TurncoatError, match=message):
        load_session(path)


def test_empty_session_still_makes_a_page() -> None:
    assert embedded(build_report(Session([], [])))["events"] == []
