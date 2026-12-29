"""The report shows everything and trusts nothing it shows."""

import json
import re
from importlib.resources import files
from pathlib import Path

import pytest

from tests.builders import Tape, command, on_path
from turncoat.errors import TurncoatError
from turncoat.report import build_report, is_library
from turncoat.rules import Alert
from turncoat.session import LinkedEvent, Session, load_session
from turncoat.triggers import Trigger

HOSTILE = (
    "</script><script>alert(1)</script><img src=x onerror=alert(2)><!--<script>&\"'\u2028\udcff"
)


def hostile_session() -> Session:
    tape = Tape()
    tape.spawn(1.0, "2.1", "/bin/sh", "-c", HOSTILE)
    tape.add(1.1, "file_write", "2.1", path=f"/w/{HOSTILE}", real_path=HOSTILE)
    tape.add(1.2, "file_rename", "1.1", path=f"/w/{HOSTILE}", to_path=HOSTILE, error=HOSTILE)
    for kind in ("connect", "listen", "accept"):
        tape.add(1.3, kind, "2.1", family=HOSTILE, address=HOSTILE)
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


def test_the_page_opens_on_the_timeline() -> None:
    page = build_report(hostile_session())
    assert 'value="timeline" checked' in page
    assert '<input type="radio" name="view" value="actions">' in page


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


@pytest.mark.parametrize(
    ("path", "real_path", "folded"),
    [
        ("/usr/lib/x86_64-linux-gnu/libc.so.6", None, True),
        ("/lib/x86_64-linux-gnu/libz.so.1", "/usr/lib/x86_64-linux-gnu/libz.so.1.3", True),
        ("/etc/ld.so.cache", None, True),
        ("/usr/share/locale/locale.alias", "/etc/locale.alias", True),
        ("/usr/lib/innocent.so", "/home/u/.ssh/id_rsa", False),
        ("/home/u/innocent", "/usr/lib/x/libc.so.6", False),
        ("/home/u/usr/lib/x", None, False),
        ("/etc/shadow", None, False),
        (None, None, False),
    ],
)
def test_only_real_library_files_are_folded_away(
    path: str | None, real_path: str | None, folded: bool
) -> None:
    assert is_library(path, real_path) == folded
    tape = Tape()
    tape.add(1.0, "file_open", "1.1", path=path, real_path=real_path)
    tape.add(1.1, "file_write", "1.1", path="/usr/lib/planted.so")
    items = [LinkedEvent(e, link) for e, link in zip(tape.events, tape.link(), strict=True)]
    events = embedded(build_report(Session([], items)))["events"]
    assert isinstance(events, list)
    assert [event.get("library", False) for event in events] == [False, folded, False]


def test_a_library_file_somebody_asked_for_is_not_folded_away() -> None:
    lib = "/usr/lib/python3/tool.py"
    tape = Tape()
    tape.add(1.0, "file_open", "1.1", path=lib)  # the action's own target
    tape.add(1.1, "file_open", "1.1", path="/usr/lib/a/b.py")  # inside the folder it searched
    tape.spawn(3.0, "2.1", "python3", lib)
    tape.add(3.1, "file_open", "2.1", path=lib)  # named on the command line
    tape.add(3.2, "file_open", "2.1", path="/usr/lib/python3/os.py")  # just loaded
    tape.spawn(4.0, "3.1", "other")
    tape.add(4.1, "file_open", "3.1", path=lib)  # named, but by another process
    actions = [
        on_path("r", "file_read", 0.9, 2.0, lib),
        on_path("s", "search", 0.9, 2.0, "/usr/lib/a"),
    ]
    links = tape.link(*actions)
    items = [LinkedEvent(e, link) for e, link in zip(tape.events, links, strict=True)]
    events = embedded(build_report(Session(actions, items)))["events"]
    assert isinstance(events, list)
    folded = [event.get("library", False) for event in events if event["type"] == "file_open"]
    assert folded == [False, False, False, True, True]


def test_what_the_page_says_before_any_script_runs() -> None:
    session = hostile_session()
    session.header = {"command": ["run", "me"], "label": "SIMULATED"}
    session.warnings = ["mind the gap"]
    alerts = [Alert("rule one", 1.5, 0, "a7", "Opened x"), Alert("rule two", 2.0, 0, None, "y")]
    page = build_report(session, alerts)
    assert '<p class="label">SIMULATED</p>' in page
    assert "<code>run me</code>" in page
    assert '<h2>Warnings</h2><ul class="notes"><li>mind the gap</li></ul>' in page
    assert page.count('<li class="alert">') == 2
    assert '<span class="when">1.500 s</span><span>rule one</span><span>a7</span>' in page
    assert "<span>rule two</span><span>not linked</span>" in page
    for name in ("certain", "likely", "unknown", "process", "file", "connection"):
        assert f'name="{name}" checked>' in page
        assert (f'class="key {name}"' in page) == (name in ("process", "file", "connection"))
    assert 'name="library">' in page  # off, and the page says how many are hidden

    plain = build_report(Session([], []))
    assert "<h2>Warnings</h2>" not in plain
    assert 'class="label"' not in plain
    assert "<li>None.</li>" in plain


def test_marks_and_notes_reach_the_page() -> None:
    tape = Tape()
    for tid in (1, 2):
        tape.add(1.0, "file_open", "1.1", tid=tid, path="/w/a")
    links = tape.link(on_path("a", "file_read", 0.9, 2.0, "a"))
    note = Trigger("b", "likely", HOSTILE)
    items = [LinkedEvent(e, link, note) for e, link in zip(tape.events, links, strict=True)]
    page = build_report(Session([], items))
    events = embedded(page)["events"]
    assert isinstance(events, list)
    assert [event.get("repeated", False) for event in events] == [False, True, True]
    assert events[1]["triggered_by"] == {"action_id": "b", "status": "likely", "reason": HOSTILE}
    assert page.lower().count("<script") == 2
