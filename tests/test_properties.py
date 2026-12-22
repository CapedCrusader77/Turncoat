"""Property-based tests: rules that must hold for any history, not just the ones we thought of."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass, replace

from hypothesis import given
from hypothesis import strategies as st

from tests.builders import Tape, shift
from turncoat.agentlog import Action
from turncoat.events import Event
from turncoat.linker import link_events
from turncoat.redact import redact_argv, redact_text
from turncoat.strace import StraceParser

# ---- a random process history, written out the way strace would


@dataclass
class Call:
    """One call by one thread, as two moments: when it was made and when it returned."""

    made: int
    returned: int
    tid: int
    text: str
    result: str


def escape(raw: bytes, extra: bytes = b"") -> str:
    """Escape bytes the way strace does. ``extra`` is escaped too, as octal."""
    names = {10: "\\n", 9: "\\t", 13: "\\r", 11: "\\v", 12: "\\f", 34: '\\"', 92: "\\\\"}
    out = ""
    for i, byte in enumerate(raw):
        if byte in names:
            out += names[byte]
        elif 32 <= byte < 127 and byte not in extra:
            out += chr(byte)
        else:
            digit_next = i + 1 < len(raw) and 48 <= raw[i + 1] <= 55
            out += f"\\{byte:03o}" if digit_next else f"\\{byte:o}"
    return out


file_names = st.binary(min_size=1, max_size=12).filter(
    lambda name: b"\0" not in name and b"/" not in name and name not in (b".", b"..")
)


@dataclass
class History:
    lines: list[str]
    files: set[tuple[str, int, str]]  # (path, pid, lifetime owner)
    parents: list[tuple[int, int]]  # (child pid, parent pid) in order of creation
    exits: int


@st.composite
def histories(draw: st.DrawFn) -> History:
    """Processes and threads that fork, open files and exit, with process IDs that get reused."""
    chance = random.Random(draw(st.integers(0, 2**32)))
    names = draw(st.lists(file_names, min_size=1, max_size=6))
    clock = 0

    def tick() -> int:
        nonlocal clock
        clock += 1
        return clock

    calls = [Call(tick(), tick(), 100, 'execve("/bin/a", ["a"], 0x7f /* 1 vars */', "0")]
    owners: dict[int, str] = {100: "100#1"}  # live thread -> process lifetime
    leaders: dict[str, int] = {"100#1": 100}
    lives: dict[int, int] = {100: 1}
    files: set[tuple[str, int, str]] = set()
    parents: list[tuple[int, int]] = []
    ends: list[tuple[int, int]] = []
    free = list(range(200, 206))
    for _ in range(draw(st.integers(1, 40))):
        tid = chance.choice(sorted(owners))
        owner = owners[tid]
        what = chance.random()
        if what < 0.45:
            name = chance.choice(names)
            made = tick()
            path = b"/w/" + name
            note = escape(path, b"<>")
            text = f'openat(AT_FDCWD</w>, "{escape(name)}", O_RDONLY'
            calls.append(Call(made, tick(), tid, text, f"3<{note}>"))
            plain = path.decode("utf-8", "surrogateescape")
            files.add((plain, leaders[owner], owner))
        elif what < 0.8 and free:
            child = free.pop(chance.randrange(len(free)))
            thread = chance.random() < 0.3
            made = tick()
            # The child can act before the parent's fork has returned.
            late = chance.random() < 0.5
            call = Call(made, 0, tid, "", str(child))
            if thread:
                call.text = "clone3({flags=CLONE_VM|CLONE_THREAD, exit_signal=0}, 88"
                owners[child] = owner
            else:
                call.text = "clone(child_stack=NULL, flags=SIGCHLD"
                lives[child] = lives.get(child, 0) + 1
                owners[child] = f"{child}#{lives[child]}"
                leaders[owners[child]] = child
                parents.append((child, leaders[owner]))
            if late:
                name = chance.choice(names)
                early_path = b"/w/" + name
                early = Call(tick(), tick(), child, "", f"3<{escape(early_path, b'<>')}>")
                early.text = f'openat(AT_FDCWD</w>, "{escape(name)}", O_RDONLY'
                calls.append(early)
                who = owners[child]
                files.add((early_path.decode("utf-8", "surrogateescape"), leaders[who], who))
            call.returned = tick()
            calls.append(call)
        elif tid != 100 and leaders[owner] == tid:
            for other in [t for t, o in owners.items() if o == owner]:
                del owners[other]
                free.append(other)
                if other != tid:
                    ends.append((tick(), other))
            ends.append((tick(), tid))

    rows: list[tuple[int, int, str]] = [(at, tid, "+++ exited with 0 +++") for at, tid in ends]
    timed = draw(st.booleans())  # strace can add how long each call took
    for call in calls:
        if timed:
            call.result += f" <{call.returned - call.made}.000000>"
        call_name = call.text.split("(")[0]
        together = not any(call.made < row[0] < call.returned for row in rows) and not any(
            other is not call
            and (
                call.made < other.made < call.returned or call.made < other.returned < call.returned
            )
            for other in calls
        )
        if together:
            rows.append((call.made, call.tid, f"{call.text}) = {call.result}"))
        else:
            rows.append((call.made, call.tid, f"{call.text} <unfinished ...>"))
            rows.append((call.returned, call.tid, f"<... {call_name} resumed>) = {call.result}"))
    lines = [f"{tid} {at}.000000 {text}" for at, tid, text in sorted(rows)]
    return History(
        lines, files, parents, sum(1 for _, tid in ends if tid in {c for c, _ in parents})
    )


@given(histories())
def test_parser_recovers_any_history(history: History) -> None:
    events: list[Event] = []
    parser = StraceParser(events.append, cwd="/w")
    for line in history.lines:
        parser.feed(line)
    parser.finish()
    assert not parser.unparsed
    assert not parser.warnings
    found = {(e.path, e.pid, e.proc.replace(".", "#")) for e in events if e.type == "file_open"}
    assert found == history.files
    starts = [e for e in events if e.type == "process_start"]
    assert sorted((e.pid, int(str(e.parent).split(".")[0])) for e in starts) == sorted(
        history.parents
    )
    assert len({e.proc for e in starts}) == len(starts)
    assert [e.seq for e in events] == list(range(len(events)))


noisy_line = st.one_of(
    st.text(max_size=80),
    st.builds(
        "{} {}.5 {}".format,
        st.integers(1, 5),
        st.integers(0, 9),
        st.one_of(
            st.text(max_size=60),
            st.sampled_from(
                [
                    "vfork() = 2",
                    "vfork( <unfinished ...>",
                    "<... vfork resumed>) = 3",
                    "+++ exited with 0 +++",
                    "+++ killed by SIGKILL +++",
                    "+++ superseded by execve in pid 2 +++",
                    'execve("/a", ["a"], 0x1) = 0',
                    'execve("/a", ["a"], 0x1 <pid changed to 1 ...>',
                    'openat(AT_FDCWD</>, "a", O_RDONLY <unfinished ...>',
                    "<... openat resumed>) = 3</a>",
                    "clone3({flags=CLONE_THREAD}, 88) = 4",
                    'chdir("x") = 0',
                    'unlink("y") = 0',
                    "connect(3, NULL, 0) = -1 EFAULT (Bad address)",
                    "listen(3<socket:[1]>, 5) = 0 <0.1>",
                    "accept(3<socket:[1]>, NULL, NULL) = 4 <0.1>",
                    "accept(3<socket:[1]>,  <unfinished ...>",
                ]
            ),
        ),
    ),
)


@given(st.lists(noisy_line, max_size=30))
def test_parser_never_crashes_and_events_stay_valid(lines: list[str]) -> None:
    events: list[Event] = []
    parser = StraceParser(events.append)
    for line in lines:
        parser.feed(line)
    parser.finish()
    known = {e.proc for e in events}
    assert parser.events == len(events)
    assert all(e.time >= 0 and e.pid == int(e.proc.split(".")[0]) for e in events)
    assert len([e for e in events if e.type == "process_exit"]) <= len(known)


# ---- redaction


@given(st.text(max_size=200))
def test_redaction_is_stable(text: str) -> None:
    once = redact_text(text)
    assert redact_text(once) == once


SECRET = "FAKEs3cretFAKE"
frames: list[Callable[[str], str]] = [
    lambda s: f"--password {s}",
    lambda s: f"--api-key={s}",
    lambda s: f"DB_PASSWORD={s}",
    lambda s: f"-H 'Authorization: Bearer {s}'",
    lambda s: f"http://user:{s}@127.0.0.1/",
    lambda s: f'\'{{"token": "{s}"}}\'',
    lambda s: f"-u user:{s}",
]
words = st.lists(
    st.sampled_from(["run", "-v", "file.txt", "a=b", "&&", "|", "x:y", "'q r'"]), max_size=4
)


@given(words, st.sampled_from(frames), words)
def test_a_marked_secret_never_survives(
    before: list[str], frame: Callable[[str], str], after: list[str]
) -> None:
    text = " ".join(["tool", *before, frame(SECRET), *after])
    assert SECRET not in redact_text(text)
    assert SECRET not in " ".join(redact_argv(["sh", "-c", text]))


# ---- linking


@dataclass
class Story:
    """A session whose answers are known because it was built from them."""

    tape: Tape
    actions: list[Action]
    truth: dict[int, str | None]
    twins: set[str]


@st.composite
def stories(draw: st.DrawFn) -> Story:
    """Overlapping actions, housekeeping, descendants that outlive them, and sometimes twins."""
    chance = random.Random(draw(st.integers(0, 2**32)))
    tape = Tape()
    truth: dict[int, str | None] = {0: None}
    actions: list[Action] = []
    twins: set[str] = set()
    pid = 1
    for number in range(draw(st.integers(1, 8))):
        start = round(chance.uniform(1, 10), 3)
        end = round(start + chance.uniform(0.01, 3), 3)
        name = f"a{number}"
        if chance.random() < 0.6:
            text = f"job {number}"
            if actions and chance.random() < 0.3 and actions[-1].command:
                text = str(actions[-1].command)
                twins |= {name, actions[-1].id}
            actions.append(Action(name, "command", start, end, command=text))
            parent, at = "1.1", chance.uniform(start, end)
            for depth in range(chance.randint(1, 4)):
                pid += 1
                argv = ("/bin/sh", "-c", text) if depth == 0 else (f"step{depth}",)
                index = tape.spawn(at, f"{pid}.1", *argv, parent=parent)
                truth |= {index: name, index + 1: name}
                parent = f"{pid}.1"
                at += chance.uniform(0.001, 3)  # may be long after the action ended
                truth[tape.add(at, "file_write", parent, path=f"/w/{name}-{depth}")] = name
        else:
            actions.append(Action(name, "file_read", start, end, path=f"f{number}"))
            at = chance.uniform(start, end)
            truth[tape.add(at, "file_open", "1.1", path=f"/w/f{number}")] = name
    for number in range(draw(st.integers(0, 8))):
        at = chance.uniform(0.1, 14)
        if chance.random() < 0.5:
            truth[tape.add(at, "file_open", "1.1", path=f"/w/housekeeping{number}")] = None
        else:
            pid += 1
            index = tape.spawn(at, f"{pid}.1", "helper", str(number))
            truth |= {index: None, index + 1: None}
    return Story(tape, actions, truth, twins)


@given(stories())
def test_certain_is_never_wrong_and_distinct_actions_are_always_found(story: Story) -> None:
    links = story.tape.link(*story.actions)
    assert not story.tape.warnings
    for index, link in enumerate(links):
        right = story.truth[index]
        if link.status == "certain":
            assert link.action_id == right
        if right is None:
            assert link.action_id is None
        elif right not in story.twins:
            assert link.action_id == right


@given(stories(), st.randoms(use_true_random=False), st.floats(-1e6, 1e6))
def test_links_ignore_event_order_and_a_shared_clock_shift(
    story: Story, chance: random.Random, shift_by: float
) -> None:
    before = {
        event.seq: (link.action_id, link.status)
        for event, link in zip(story.tape.events, story.tape.link(*story.actions), strict=True)
    }
    offset = round(shift_by)
    moved = [replace(event, time=event.time + offset) for event in story.tape.events]
    chance.shuffle(moved)
    links, _ = link_events(moved, [shift(action, offset) for action in story.actions], "/w")
    after = {e.seq: (link.action_id, link.status) for e, link in zip(moved, links, strict=True)}
    assert after == before


@given(stories())
def test_a_twin_action_can_only_make_links_weaker(story: Story) -> None:
    before = story.tape.link(*story.actions)
    twin = replace(story.actions[0], id="twin")
    after = story.tape.link(*story.actions, twin)
    for old, new in zip(before, after, strict=True):
        if old.action_id == story.actions[0].id:
            assert new.status != "certain"
        if new.action_id == "twin":
            assert new.status == "likely"


@st.composite
def awkward_stories(draw: st.DrawFn) -> Story:
    """Wrappers, fed shells, edits through temporary files, logs in whole milliseconds, and
    housekeeping that copies whatever an action is doing while it does it.

    Every action really does what it says. If it did not, a copy could be taken for it, which is a
    known weakness rather than a bug.
    """
    chance = random.Random(draw(st.integers(0, 2**32)))
    tape = Tape()
    tape.spawn(0.1, "2.1", "/bin/bash", "--norc")
    truth: dict[int, str | None] = dict.fromkeys(range(3))
    actions: list[Action] = []
    pid = 2
    now = 1.0
    for number in range(draw(st.integers(1, 8))):
        name = f"a{number}"
        begin = now
        end = begin + chance.choice([0.0004, 0.01, 0.5, 2.0])
        # The next action may overlap this one, touch it, or follow later.
        now = chance.choice([begin + 0.0002, begin + 0.1, end, end + 0.0003, end + 1])

        def during(begin: float = begin, end: float = end) -> float:
            return chance.uniform(begin, end)

        def run(parent: str, *argv: str, action: str | None, at: float) -> str:
            nonlocal pid
            pid += 1
            index = tape.spawn(at, f"{pid}.1", *argv, parent=parent)
            truth.update({index: action, index + 1: action})
            return f"{pid}.1"

        shared = chance.randrange(3)  # few names, so actions often collide
        kind = chance.choice(["direct", "wrapped", "fed", "read", "edit", "connect"])
        copied = chance.random() < 0.4
        log: dict[str, object] = {}
        if kind in ("direct", "wrapped", "fed"):
            text = f"job {shared}"
            log = {"type": "command", "command": text}
            if kind == "direct":
                run("1.1", "/bin/sh", "-c", text, action=name, at=during())
            elif kind == "wrapped":
                at = during()
                outer = run("1.1", "/bin/bash", "-c", f"cd /w; eval '{text}'", action=name, at=at)
                run(outer, "job", str(shared), action=name, at=at + 0.0001)
            else:
                run("2.1", "job", str(shared), action=name, at=during())
            if copied:
                run("1.1", "job", str(shared), action=None, at=during())
        elif kind == "connect":
            log = {"type": "connect", "host": "127.0.0.1", "port": 80 + shared}
            where = {"family": "ipv4", "address": "127.0.0.1", "port": 80 + shared}
            truth[tape.add(during(), "connect", "1.1", **where)] = name
            if copied:
                truth[tape.add(during(), "connect", "1.1", **where)] = None
        else:
            path = f"/w/f{shared}"
            log = {"type": f"file_{kind}", "path": path}
            at = during()
            truth[tape.add(at, "file_open", "1.1", path=path)] = name
            if kind == "edit":
                truth[tape.add(at, "file_write", "1.1", path=f"{path}.tmp{number}")] = name
                rename = {"path": f"{path}.tmp{number}", "to_path": path}
                truth[tape.add(at + 0.00001, "file_rename", "1.1", **rename)] = name
            if copied:
                truth[tape.add(during(), "file_open", "1.1", path=path)] = None
        rounded = [int(t * 1000) / 1000 for t in (begin, end)]
        actions.append(Action(name, start=rounded[0], end=rounded[1], **log))  # type: ignore[arg-type]
    return Story(tape, actions, truth, set())


@given(awkward_stories())
def test_certain_is_never_wrong_even_when_housekeeping_copies_the_agent(story: Story) -> None:
    for index, link in enumerate(story.tape.link(*story.actions)):
        if link.status == "certain":
            assert link.action_id == story.truth[index], link


fragments = st.sampled_from(
    [
        *("password", "token", "key", "--", "-", "=", ":", " ", "'", '"', "\\", "\n", "<<", "<<<"),
        *(
            "EOF",
            "[REDACTED]",
            "Bearer",
            "Basic ",
            "://",
            "@",
            "-u ",
            "mysql -p",
            "sk-",
            "aB3",
            "/",
        ),
        *("0123456789abcdef", "-----BEGIN X-----", "-----END X-----", "eyJabcdefgh.", "x", ","),
    ]
)


@given(st.lists(fragments, max_size=25).map("".join))
def test_redaction_is_stable_on_awkward_text(text: str) -> None:
    once = redact_text(text)
    assert redact_text(once) == once
