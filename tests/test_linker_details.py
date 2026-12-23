"""Corners of the linker that breaking it on purpose showed were not tested."""

from __future__ import annotations

import time

import pytest

from tests.builders import Tape, command, on_path
from tests.test_linker import told
from turncoat.agentlog import Action
from turncoat.errors import TurncoatError


def jobs(tape: Tape, right: int, wrong: int, by: float = 5.0) -> list[Action]:
    """Actions with their processes. The last few actions claim a time that is off by ``by``."""
    actions = []
    for n in range(right + wrong):
        at = 100.0 + 20 * n + 0.0137 * n
        tape.spawn(at, f"{n + 2}.1", "/bin/sh", "-c", f"job {n}")
        moved = 0.0 if n < right else -by
        actions.append(command(f"a{n}", at - 0.1 + moved, at + 0.1 + moved, f"job {n}"))
    return actions


@pytest.mark.parametrize(
    ("right", "wrong", "certain", "linked", "says"),
    [
        (12, 0, 12, 12, ""),
        (20, 1, 20, 20, "1 of 21"),  # one odd case among many is only mentioned
        (9, 1, 0, 9, "no link is called certain"),
        (2, 2, 0, 2, "no link is called certain"),
        (2, 3, 0, 0, "nothing was linked"),
        (0, 1, 0, 0, "no link is called certain"),
    ],
)
def test_how_many_misplaced_actions_it_takes(
    right: int, wrong: int, certain: int, linked: int, says: str
) -> None:
    tape = Tape()
    actions = jobs(tape, right, wrong)
    links = [
        link
        for link, event in zip(tape.link(*actions), tape.events, strict=True)
        if event.type == "process_start"
    ]
    assert sum(link.status == "certain" for link in links) == certain
    assert sum(link.action_id is not None for link in links) == linked
    assert says in " ".join(tape.warnings)
    assert bool(tape.warnings) == bool(says)


@pytest.mark.parametrize("by", [5.0, -5.0])
def test_the_clock_warning_gives_the_size_and_direction(by: float) -> None:
    tape = Tape()
    tape.link(*jobs(tape, 0, 3, by))
    assert f"typically by {by - 0.1 if by > 0 else by + 0.1:+.3f} s" in tape.warnings[0]


@pytest.mark.parametrize(
    ("start", "end", "refused"),
    [
        (1.0, 2.0, True),
        (99.0, 99.5, True),
        (1.0, 10.5, False),
        (19.5, 99.0, False),
        (1.0, None, False),
    ],
)
def test_logs_that_never_overlap_are_refused(
    start: float, end: float | None, refused: bool
) -> None:
    tape = Tape()
    tape.events.clear()
    for at in (10.0, 20.0):
        tape.add(at, "file_open", "1.1", path="/w/a")
    links = tape.link(Action("x", "other", start, end))
    assert (links[0].rule == "clocks-differ") == refused
    assert ("do not overlap" in " ".join(tape.warnings)) == refused


def test_repeated_commands_and_targets_say_nothing_about_the_clock() -> None:
    tape = Tape()
    tape.spawn(50.0, "2.1", "/bin/sh", "-c", "same")
    tape.add(50.0, "file_open", "1.1", path="/w/f")
    tape.link(
        command("a", 1.0137, 2, "same"),
        command("b", 3, 4, "same"),
        on_path("c", "file_read", 1, 2, "f"),
        on_path("d", "file_read", 3, 4, "f"),
    )
    assert tape.warnings == []


def test_argument_lists_paths_and_addresses_can_show_a_clock_problem() -> None:
    tape = Tape()
    tape.spawn(50.0, "2.1", "tool", "x")
    tape.add(50.0, "file_open", "1.1", path="/w/f")
    tape.add(50.0, "connect", "1.1", family="ipv4", address="127.0.0.1", port=80)
    tape.link(
        Action("a", "command", 1, 2, argv=("tool", "x")),
        on_path("b", "file_read", 1, 2, "f"),
        Action("c", "connect", 1, 2, host="localhost", port=80),
    )
    assert "3 of 3 recognisable" in tape.warnings[0]


def test_wrapper_without_a_visible_inner_process_still_competes() -> None:
    tape = Tape()
    real = tape.spawn(1.0, "2.1", "/bin/bash", "-c", "cd x; echo hi")
    copy = tape.spawn(1.1, "3.1", "echo", "hi")
    links = tape.link(command("a", 0.9, 2, "echo hi"))
    assert (told(links[real]), told(links[copy])) == ((None, "unknown"),) * 2
    assert links[real].candidates == ("a",)
    assert "so does 3.1" in links[real].reason


def test_agent_started_by_a_launcher_is_recognised() -> None:
    tape = Tape()  # 1.1 is only the launcher here
    tape.spawn(0.1, "2.1", "agent")
    tape.spawn(1.0, "3.1", "/bin/sh", "-c", "make", parent="2.1")
    opened = tape.add(5.0, "file_open", "2.1", path="/w/f")
    links = tape.link(command("a", 0.9, 2, "make"), on_path("r", "file_read", 4.9, 5.1, "f"))
    assert told(links[opened]) == ("r", "certain")
    assert links[opened].reason.startswith("The agent touched /w/f")


def test_wrapper_far_above_the_exact_command() -> None:
    tape = Tape()
    outer = tape.spawn(1.0, "2.1", "/bin/bash", "-c", "cd x; make all")
    middle = tape.spawn(1.1, "3.1", "helper", parent="2.1")
    inner = tape.spawn(1.2, "4.1", "make", "all", parent="3.1")
    links = tape.link(command("a", 0.9, 2, "make all"))
    assert [told(links[i]) for i in (outer, middle, inner)] == [
        *(("a", "likely"), ("a", "likely"), ("a", "certain"))
    ]
    assert "ran a wrapper around" in links[outer].reason
    assert "ran exactly" in links[inner].reason


def test_process_start_that_comes_late_or_has_an_unseen_parent() -> None:
    tape = Tape()
    tape.add(1.0, "exec", "2.1", argv=("/bin/sh", "-c", "make"))
    late = tape.add(1.00001, "process_start", "2.1", parent="1.1")
    lost = tape.add(1.1, "process_start", "3.1", parent="99.1")
    links = tape.link(command("a", 0.9, 2, "make"))
    assert told(links[late]) == ("a", "certain")
    assert links[lost].reason == "Where process 3.1 came from was not recorded."
    assert links[0].reason == "This is the recorded program itself."


@pytest.mark.parametrize("host", ["::1", "127.0.0.1"])
def test_literal_addresses_are_compared_exactly(host: str) -> None:
    tape = Tape()
    right = tape.add(1.0, "connect", "1.1", family="ipv6", address=host, port=80)
    wrong = tape.add(1.0, "connect", "1.1", family="ipv6", address="::2", port=80)
    links = tape.link(Action("c", "connect", 0.9, 1.1, host=host, port=80))
    assert (told(links[right]), told(links[wrong])) == (("c", "certain"), (None, "unknown"))
    assert f"touched {host} while" in links[right].reason


def test_shell_options_do_not_hide_a_fed_shell() -> None:
    for argv in (
        *(["bash", "-i"], ["/bin/bash", "--norc", "--noprofile"], ["-zsh"]),
        *(["bash", "--rcfile", "my.rc", "-i"], ["bash", "-O", "extglob"], ["sh", "+o", "posix"]),
    ):
        tape = Tape()
        tape.spawn(0.1, "2.1", *argv)
        child = tape.spawn(1.0, "3.1", "mystery", parent="2.1")
        assert told(tape.link(command("a", 0.9, 2, "$X"))[child]) == ("a", "likely")


def test_reasons_name_what_matters() -> None:
    tape = Tape()
    one = tape.spawn(1.0, "2.1", "/bin/sh", "-c", "same")
    tape.spawn(1.2, "3.1", "/bin/sh", "-c", "same")
    links = tape.link(command("a", 0.9, 2, "same"), command("b", 1.1, 2, "same"))
    assert "a and b had the same command" in links[one].reason
    assert "timing leaves only this pairing" in links[one].reason

    tape = Tape()
    stray = tape.add(1.0, "file_write", "1.1", path="/w/x")
    many = [on_path(f"r{n}", "file_read", 0.9, 1.1, f"f{n}") for n in range(7)]
    assert "r0, r1, r2, r3, r4 and others. None" in tape.link(*many)[stray].reason
    assert "r0, r1, r2, r3, r4. None" in tape.link(*many[:5])[stray].reason

    tape = Tape()
    renamed = tape.add(1.0, "file_rename", "1.1", path="/w/old", to_path="/w/new")
    links = tape.link(on_path("w", "file_write", 0.9, 1.1, "new"), Action("o", "other", 0.9, 1.1))
    assert "touched /w/new while w" in links[renamed].reason
    assert "o was also running and does not say what it touched" in links[renamed].reason

    tape = Tape()
    long = "line one\n" + "x" * 200
    top = tape.spawn(1.0, "2.1", "/bin/sh", "-c", long)
    reason = tape.link(command("a", 0.9, 2, long))[top].reason
    assert "line one x" in reason
    assert reason.endswith("x...")
    assert len(reason) < 260


def test_a_write_to_the_real_target_keeps_its_own_reason() -> None:
    tape = Tape()
    written = tape.add(1.0, "file_write", "1.1", path="/w/a")
    tape.add(1.05, "file_rename", "1.1", path="/w/a", to_path="/w/b")
    links = tape.link(on_path("w", "file_write", 0.9, 1.1, "a"))
    assert links[written].rule == "exact-target"


def test_nothing_to_link_is_not_a_crash() -> None:
    tape = Tape()
    tape.events.clear()
    assert tape.link(command("a", 1, 2, "x")) == []
    assert tape.link() == []


def test_a_command_that_runs_itself_is_one_action() -> None:
    tape = Tape()
    outer = tape.spawn(1.0, "2.1", "/bin/sh", "-c", "make")
    inner = tape.spawn(1.1, "3.1", "/bin/sh", "-c", "make", parent="2.1")
    links = tape.link(command("a", 0.9, 2, "make"))
    assert (links[outer].rule, links[inner].rule) == ("exact-command", "inherited")
    assert (told(links[outer]), told(links[inner])) == (("a", "certain"),) * 2


def test_two_fed_shells_running_the_same_piece_stay_unknown() -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", "/bin/bash")
    tape.spawn(0.1, "3.1", "/bin/bash")
    one = tape.spawn(1.0, "4.1", "sort", "f", parent="2.1")
    two = tape.spawn(1.0, "5.1", "sort", "f", parent="3.1")
    links = tape.link(command("a", 0.9, 2, "sort f > g"))
    assert (told(links[one]), told(links[two])) == ((None, "unknown"),) * 2


def test_a_shell_is_not_given_work_from_an_action_launched_elsewhere() -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", "/bin/bash")
    tape.spawn(1.0, "3.1", "/bin/bash", "/tmp/x.sh")
    tape.spawn(1.1, "4.1", "sort", "f", parent="3.1")
    stray = tape.add(1.2, "file_write", "2.1", path="/w/x")
    assert told(tape.link(command("a", 0.9, 2, "sort f > g"))[stray]) == (None, "unknown")


def test_reasons_only_add_what_applies() -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", "watcher")
    seen = tape.add(1.0, "file_open", "2.1", path="/w/a")
    exact = tape.add(1.0, "connect", "1.1", family="ipv4", address="127.0.0.1", port=80)
    links = tape.link(
        on_path("r", "file_read", 0.9, 1.1, "a"),
        Action("c", "connect", 0.9, 1.1, host="127.0.0.1", port=80),
    )
    assert links[seen].reason.startswith("Process 2.1, which is not the agent itself, touched")
    assert "by name" not in links[exact].reason

    tape = Tape()
    twice = [tape.add(1.0, "file_open", "1.1", path="/w/a") for _ in range(2)]
    links = tape.link(
        on_path("r", "file_read", 0.9, 1.1, "a"), on_path("s", "file_read", 0.9, 1.1, "a")
    )
    assert "housekeeping" not in links[twice[0]].reason


@pytest.mark.parametrize(("delay", "linked"), [(0.5, True), (1.5, False)])
def test_a_piece_counts_as_evidence_only_soon_after_the_action(delay: float, linked: bool) -> None:
    tape = Tape()
    top = tape.spawn(1.0, "2.1", "daemon")
    tape.spawn(2.0 + delay, "3.1", "sort", "f", parent="2.1")
    links = tape.link(command("a", 0.9, 2.0, "sort f > g"))
    assert (told(links[top]) == ("a", "likely")) == linked


def test_pieces_work_for_an_action_that_never_ended() -> None:
    tape = Tape()
    top = tape.spawn(1.0, "2.1", "/bin/bash", "/tmp/x.sh")
    tape.spawn(9.0, "3.1", "sort", "f", parent="2.1")
    assert told(tape.link(command("a", 0.9, None, "sort f > g"))[top]) == ("a", "likely")


def test_opening_the_searched_folder_itself_stays_certain() -> None:
    tape = Tape()
    folder = tape.add(1.0, "file_open", "1.1", path="/w/src")
    inside = [tape.add(1.01, "file_open", "1.1", path=f"/w/src/{n}") for n in range(2)]
    links = tape.link(on_path("s", "search", 0.9, 1.1, "src"))
    assert told(links[folder]) == ("s", "certain")
    assert [told(links[i]) for i in inside] == [("s", "likely")] * 2
    assert "housekeeping" not in links[inside[0]].reason


def test_program_with_no_readable_arguments() -> None:
    tape = Tape()
    index = tape.add(1.0, "process_start", "2.1", parent="1.1")
    tape.add(1.1, "exec", "2.1", argv=())
    assert told(tape.link(command("a", 0.9, 2, "x"))[index]) == (None, "unknown")


def test_every_piece_of_a_pipeline_from_one_fed_shell_is_recognised() -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", "/bin/bash")
    parts = [tape.spawn(1.0, f"{n + 3}.1", *argv, parent="2.1") for n, argv in enumerate(PIPELINE)]
    links = tape.link(command("a", 0.9, 2, "sort f | uniq -c | tee g"))
    assert [(told(links[i]), links[i].rule) for i in parts] == [
        (("a", "likely"), "piece-of-command")
    ] * 3


PIPELINE = (("sort", "f"), ("uniq", "-c"), ("tee", "g"))


def test_confusion_about_one_action_does_not_spread_to_another() -> None:
    tape = Tape()
    before = tape.spawn(1.0, "2.1", "make")
    both = [tape.spawn(1.0, f"{pid}.1", "git", "status") for pid in (3, 4)]
    after = tape.spawn(1.0, "5.1", "build")
    links = tape.link(
        command("a", 0.9, 2, "git status"),
        command("b", 0.9, 2, "make"),
        command("c", 0.9, 2, "build"),
    )
    assert [told(links[i]) for i in both] == [(None, "unknown")] * 2
    assert (told(links[before]), told(links[after])) == (("b", "certain"), ("c", "certain"))


def test_an_ordinary_helper_is_not_a_fed_shell() -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", "tool-server")
    child = tape.spawn(1.0, "3.1", "mystery", parent="2.1")
    itself = tape.add(1.1, "file_write", "2.1", path="/w/x")
    links = tape.link(command("a", 0.9, 2, "$X"))
    assert (told(links[child]), told(links[itself])) == ((None, "unknown"),) * 2


@pytest.mark.parametrize("program", [("step",), ("sort", "f"), ("/bin/sh", "-c", "sort f | uniq")])
def test_a_very_deep_chain_of_processes_does_not_stall_the_linker(program: tuple[str, ...]) -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", "helper")
    for depth in range(5000):
        tape.spawn(1 + depth * 1e-5, f"{depth + 3}.1", *program, parent=f"{depth + 2}.1")
    began = time.perf_counter()
    tape.link(command("a", 0.9, 2, "sort f | uniq"), command("b", 0.9, 2, "sort f | tac"))
    assert time.perf_counter() - began < 3


def in_the_background(late: float) -> Tape:
    """Three commands seen to start in time, or not, and two launched through a wrapper."""
    tape = Tape()
    for n in range(3):
        tape.spawn(1.0 + n + late, f"{n + 2}.1", "quick", str(n))
    for n in (3, 4):  # logged as finished as soon as the wrapper runs
        tape.spawn(1.0 + n + late, f"{n + 2}.1", "/bin/bash", "-c", f"eval 'serve {n}' && true")
        tape.spawn(1.02 + n + late, f"{n + 7}.1", "sh", parent=f"{n + 2}.1")
        tape.spawn(1.03 + n + late, f"{n + 12}.1", "serve", str(n), parent=f"{n + 7}.1")
    return tape


def in_the_background_log() -> list[Action]:
    quick = [command(f"a{n}", 0.995 + n, 1.4 + n, f"quick {n}") for n in range(3)]
    return quick + [command(f"a{n}", 0.995 + n, 1.005 + n, f"serve {n}") for n in (3, 4)]


def test_a_command_that_starts_after_its_background_launch_is_no_clock_error() -> None:
    tape = in_the_background(late=0)
    links = tape.link(*in_the_background_log())
    assert not tape.warnings
    assert [told(link)[0] for link in links[1::2]][:3] == ["a0", "a1", "a2"]
    assert links[1].status == "certain"


def test_a_real_clock_error_moves_the_wrapper_too() -> None:
    for late in (0.012, -0.05):  # small enough that the longer actions hide it
        tape = in_the_background(late)
        tape.link(*in_the_background_log())
        assert "clocks" in tape.warnings[0], late
    tape = in_the_background(late=0.5)
    assert tape.link(*in_the_background_log())[1].rule == "clocks-differ"


def test_the_clock_warning_gives_the_usual_difference_even_for_a_shell_kept_open() -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", "/bin/bash", "--norc")  # started long before any of them
    late = (0.3, 0.4, 0.5, 2.0, 2.1)
    for n, by in enumerate(late):
        tape.spawn(10.0 * (n + 1) + by, f"{n + 3}.1", "job", str(n), parent="2.1")
    log = [command(f"a{n}", 10.0 * (n + 1), 10.0 * (n + 1) + 0.01, f"job {n}") for n in range(5)]
    assert tape.link(*log)[0].rule == "clocks-differ"
    assert "typically by +0.490 s" in tape.warnings[0]


def test_the_reason_quotes_a_command_given_as_a_list() -> None:
    tape = Tape()
    made = tape.spawn(1.0, "2.1", "make", "it", "so")
    link = tape.link(Action("a", "command", 0.9, 2.0, argv=("make", "it", "so")))[made]
    assert "make it so" in link.reason


def test_a_process_that_is_its_own_parent_is_refused() -> None:
    tape = Tape()
    tape.spawn(1.0, "2.1", "loop", parent="2.1")
    with pytest.raises(TurncoatError, match=r"2\.1 is its own ancestor"):
        tape.link()


def test_a_reason_about_when_a_process_started_says_so() -> None:
    tape = Tape()
    tape.spawn(1.0, "2.1", "early")
    tape.spawn(5.0, "3.1", "late")
    ended = [tape.add(9.0, "process_exit", proc, exit_code=0) for proc in ("2.1", "3.1")]
    links = tape.link(command("a", 4.0, 6.0, "something else"), command("b", 8.0, 9.5, "x"))
    first, second = (links[index].reason for index in ended)
    assert first == "No action was running when process 2.1 started."
    assert second.startswith("Running when process 3.1 started: a. None of them declared")


def test_elimination_names_every_action_with_the_same_command() -> None:
    tape = Tape()
    early = tape.spawn(1.0, "2.1", "twin")
    late = tape.spawn(2.0, "3.1", "twin")
    links = tape.link(command("a", 0.9, 3, "twin"), command("b", 1.9, 3, "twin"))
    for index, action in ((early, "a"), (late, "b")):
        assert (links[index].action_id, links[index].rule) == (action, "elimination")
        assert "a and b had the same command" in links[index].reason


def test_repeated_touches_are_marked_in_the_data() -> None:
    tape = Tape()
    twice = [tape.add(1.0 + n / 10, "file_open", "1.1", tid=1 + n, path="/w/a") for n in range(2)]
    once = tape.add(1.2, "file_open", "1.1", path="/w/b")
    child = tape.spawn(1.3, "2.1", "cat", "a")
    links = tape.link(
        on_path("a", "file_read", 0.9, 2.0, "a"),
        on_path("b", "file_read", 0.9, 2.0, "b"),
        command("c", 0.9, 2.0, "cat a"),
    )
    assert [(links[i].status, links[i].repeated) for i in twice] == [("likely", True)] * 2
    assert (links[once].status, links[once].repeated) == ("certain", False)
    assert (links[child].status, links[child].repeated) == ("certain", False)


def test_a_temporary_file_is_no_surer_than_its_rename() -> None:
    # Housekeeping edits the same file at the same moment. One of the two is not the action's.
    tape = Tape()
    for n in (1, 2):
        tape.add(1.0 + n / 100, "file_write", "1.1", tid=n, path=f"/w/.{n}.tmp")
        tape.add(1.1 + n / 100, "file_rename", "1.1", tid=n, path=f"/w/.{n}.tmp", to_path="/w/x")
    links = tape.link(on_path("e", "file_edit", 0.9, 2.0, "x"))[1:]
    assert [(link.action_id, link.status, link.repeated) for link in links] == [
        ("e", "likely", True)
    ] * 4
