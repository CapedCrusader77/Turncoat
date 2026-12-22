"""The linker, on small hand-made recordings where the right answer is obvious."""

import time

import pytest

from tests.builders import Tape, command, on_path
from turncoat.agentlog import Action
from turncoat.errors import TurncoatError
from turncoat.linker import Link, _is_piece


def told(link: Link) -> tuple[str | None, str]:
    return link.action_id, link.status


def test_exact_command_is_certain_and_descendants_inherit() -> None:
    tape = Tape()
    top = tape.spawn(1.0, "2.1", "/bin/sh", "-c", "make")
    child = tape.spawn(1.1, "3.1", "cc", "x.c", parent="2.1")
    late = tape.add(9.0, "file_write", "3.1", path="/w/x.o")
    links = tape.link(command("a", 0.9, 1.5, "make"))
    assert [told(links[i]) for i in (top, child, late)] == [("a", "certain")] * 3
    assert links[late].rule == "inherited"
    assert links[late].reason.startswith("Process 3.1 was started by 2.1. Process 2.1 was started")


def test_parallel_commands_are_told_apart_by_their_text() -> None:
    tape = Tape()
    one = tape.spawn(1.0, "2.1", "/bin/sh", "-c", "one")
    two = tape.spawn(1.0, "3.1", "/bin/sh", "-c", "two")
    links = tape.link(command("a", 0.9, 2, "one"), command("b", 0.9, 2, "two"))
    assert (told(links[one]), told(links[two])) == (("a", "certain"), ("b", "certain"))


def test_identical_overlapping_commands_stay_unknown() -> None:
    tape = Tape()
    one = tape.spawn(1.0, "2.1", "/bin/sh", "-c", "same")
    two = tape.spawn(1.1, "3.1", "/bin/sh", "-c", "same")
    under = tape.spawn(1.2, "4.1", parent="3.1")
    links = tape.link(command("a", 0.9, 2, "same"), command("b", 0.9, 2, "same"))
    for index in (one, two, under):
        assert told(links[index]) == (None, "unknown")
        assert links[index].candidates == ("a", "b")
        assert links[index].rule == "ambiguous"
        assert "Nothing tells them apart" in links[index].reason


def test_identical_commands_separated_by_timing_are_only_likely() -> None:
    tape = Tape()
    one = tape.spawn(1.0, "2.1", "/bin/sh", "-c", "same")
    two = tape.spawn(1.2, "3.1", "/bin/sh", "-c", "same")
    links = tape.link(command("a", 0.9, 2, "same"), command("b", 1.1, 2, "same"))
    assert (told(links[one]), told(links[two])) == (("a", "likely"), ("b", "likely"))
    assert links[one].rule == "elimination"


def test_agent_housekeeping_copying_a_command_makes_both_unknown() -> None:
    tape = Tape()
    one = tape.spawn(1.0, "2.1", "git", "status")
    two = tape.spawn(1.2, "3.1", "git", "status")
    links = tape.link(command("a", 0.9, 2, "git status"))
    assert (told(links[one]), told(links[two])) == ((None, "unknown"),) * 2
    assert "At most one" in links[one].reason


def test_being_active_is_not_enough_for_a_link() -> None:
    tape = Tape()
    other = tape.spawn(1.0, "2.1", "uname", "-a")
    cache = tape.add(1.1, "file_write", "1.1", path="/w/.cache")
    links = tape.link(command("a", 0.9, 2, "make"))
    assert (told(links[other]), told(links[cache])) == ((None, "unknown"),) * 2
    assert "Running at this moment: a" in links[cache].reason


def test_right_command_at_the_wrong_time_is_unknown() -> None:
    tape = Tape()
    early = tape.spawn(0.5, "2.1", "/bin/sh", "-c", "make")
    late = tape.spawn(2.5, "3.1", "/bin/sh", "-c", "make")
    links = tape.link(command("a", 0.9, 2, "make"))
    assert (told(links[early]), told(links[late])) == ((None, "unknown"),) * 2
    assert links[early].reason.startswith("No action was running when process ")


def test_direct_arguments_and_failed_programs_match() -> None:
    tape = Tape()
    listed = tape.spawn(1.0, "2.1", "tool", "a b")
    text = tape.spawn(1.0, "3.1", "cat", "a b")
    failed = tape.add(1.0, "process_start", "4.1", parent="1.1")
    tape.add(1.1, "exec", "4.1", argv=("nope",), ok=False, error="ENOENT")
    links = tape.link(
        Action("a", "command", 0.9, 2, argv=("tool", "a b")),
        command("b", 0.9, 2, "cat 'a b'"),
        command("c", 0.9, 2, "nope"),
    )
    assert [told(links[i])[0] for i in (listed, text, failed)] == ["a", "b", "c"]


@pytest.mark.parametrize(
    "wrapper",
    [
        "source ~/.env && eval 'echo '\\''x'\\'' | sort' < /dev/null && pwd",
        "eval 'echo '\"'\"'x'\"'\"' | sort'",
        "set -e; echo 'x' | sort",
        "{ echo 'x' | sort; } 2>&1",
    ],
)
def test_wrapped_command_is_likely(wrapper: str) -> None:
    tape = Tape()
    top = tape.spawn(1.0, "2.1", "/bin/bash", "-c", wrapper)
    links = tape.link(command("a", 0.9, 2, "echo 'x' | sort"))
    assert told(links[top]) == ("a", "likely")
    assert links[top].rule == "contained-command"


@pytest.mark.parametrize("text", ["ls -la /", "false", "echo ls", "ls2", "cat ls.txt"])
def test_a_command_inside_a_different_command_does_not_match(text: str) -> None:
    tape = Tape()
    top = tape.spawn(1.0, "2.1", "/bin/bash", "-c", text)
    assert told(tape.link(command("a", 0.9, 2, "ls"))[top]) == (None, "unknown")


def test_wrapper_around_the_exact_command_belongs_to_the_action_too() -> None:
    tape = Tape()
    outer = tape.spawn(1.0, "2.1", "/bin/bash", "-c", "cd /w; make")
    inner = tape.spawn(1.1, "3.1", "/bin/sh", "-c", "make", parent="2.1")
    links = tape.link(command("a", 0.9, 2, "make"))
    assert (told(links[outer]), told(links[inner])) == (("a", "likely"), ("a", "certain"))


def test_commands_sent_to_a_long_lived_shell_match_its_children() -> None:
    tape = Tape()
    shell = tape.spawn(0.1, "2.1", "/bin/sh")
    child = tape.spawn(1.0, "3.1", "cat", "f", parent="2.1")
    links = tape.link(command("a", 0.9, 2, "cat f"))
    assert (told(links[shell]), told(links[child])) == ((None, "unknown"), ("a", "certain"))


def test_file_actions_match_on_exact_path_and_direction() -> None:
    tape = Tape()
    relative = tape.add(1.0, "file_open", "1.1", path="/w/a.txt")
    neighbour = tape.add(1.0, "file_open", "1.1", path="/w/a.txt.bak")
    written = tape.add(1.0, "file_write", "1.1", path="/w/a.txt")
    linked = tape.add(2.0, "file_open", "1.1", path="/w/link", real_path="/w/a.txt")
    links = tape.link(
        on_path("r", "file_read", 0.9, 1.1, "sub/../a.txt"),
        on_path("s", "file_read", 1.9, 2.1, "/w/a.txt"),
    )
    assert [told(links[i]) for i in (relative, neighbour, written, linked)] == [
        *(("r", "certain"), (None, "unknown"), (None, "unknown"), ("s", "certain"))
    ]


def test_two_actions_on_one_path_stay_unknown() -> None:
    tape = Tape()
    opened = tape.add(1.0, "file_open", "1.1", path="/w/a")
    links = tape.link(
        on_path("r", "file_read", 0.9, 1.1, "a"), on_path("s", "file_read", 0.9, 1.1, "/w/a")
    )
    assert told(links[opened]) == (None, "unknown")
    assert links[opened].candidates == ("r", "s")


def test_edit_through_a_temporary_file() -> None:
    tape = Tape()
    temporary = tape.add(1.0, "file_write", "1.1", path="/w/.a.tmp")
    unrelated = tape.add(1.0, "file_write", "1.1", path="/w/.b.tmp")
    renamed = tape.add(1.1, "file_rename", "1.1", path="/w/.a.tmp", to_path="/w/a")
    links = tape.link(on_path("e", "file_edit", 0.9, 1.2, "a"))
    assert [told(links[i])[0] for i in (temporary, unrelated, renamed)] == ["e", None, "e"]
    assert links[temporary].rule == "renamed-onto-target"


def test_search_directory_is_likely_and_does_not_leak_to_siblings() -> None:
    tape = Tape()
    inside = tape.add(1.0, "file_open", "1.1", path="/w/src/a.py")
    sibling = tape.add(1.0, "file_open", "1.1", path="/w/src2/a.py")
    links = tape.link(on_path("s", "search", 0.9, 1.2, "src"))
    assert (told(links[inside]), told(links[sibling])) == (("s", "likely"), (None, "unknown"))


def test_a_helper_process_touching_the_target_is_only_likely() -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", "watcher")
    seen = tape.add(1.0, "file_open", "2.1", path="/w/a")
    links = tape.link(on_path("r", "file_read", 0.9, 1.1, "a"))
    assert told(links[seen]) == ("r", "likely")


def test_connections_match_on_address_and_port() -> None:
    tape = Tape()
    right = tape.add(1.0, "connect", "1.1", family="ipv4", address="127.0.0.1", port=80)
    port = tape.add(1.0, "connect", "1.1", family="ipv4", address="127.0.0.1", port=81)
    host = tape.add(1.0, "connect", "1.1", family="ipv4", address="127.0.0.9", port=80)
    unix = tape.add(1.0, "connect", "1.1", family="unix", address="/run/x")
    links = tape.link(Action("c", "connect", 0.9, 1.1, host="localhost", port=80))
    assert [told(links[i])[0] for i in (right, port, host, unix)] == ["c", None, None, None]
    assert links[right].status == "certain"


def test_named_host_can_only_be_likely() -> None:
    tape = Tape()
    seen = tape.add(1.0, "connect", "1.1", family="ipv4", address="127.0.0.9", port=443)
    links = tape.link(Action("c", "connect", 0.9, 1.1, host="api.example", port=443))
    assert told(links[seen]) == ("c", "likely")
    assert "by name (api.example)" in links[seen].reason


def test_action_without_an_end_is_never_certain() -> None:
    tape = Tape()
    top = tape.spawn(5.0, "2.1", "/bin/sh", "-c", "make")
    seen = tape.add(5.0, "file_open", "1.1", path="/w/a")
    links = tape.link(command("a", 0.9, None, "make"), on_path("r", "file_read", 0.9, None, "a"))
    assert (told(links[top]), told(links[seen])) == (("a", "likely"), ("r", "likely"))


def test_actions_that_declare_nothing_are_never_linked() -> None:
    # Being the only one running used to be enough for "likely". Measured on the development set
    # without commands, that was wrong more often than right.
    tape = Tape()
    alone = tape.spawn(1.0, "2.1", "x")
    wrong_kind = tape.add(1.0, "connect", "1.1", family="ipv4", address="127.0.0.1", port=1)
    crowded = tape.spawn(3.0, "3.1", "x")
    links = tape.link(
        Action("a", "command", 0.9, 2),
        Action("b", "command", 2.9, 4),
        Action("c", "command", 2.9, 4),
    )
    assert told(links[alone]) == (None, "unknown")
    assert told(links[wrong_kind]) == (None, "unknown")
    assert told(links[crowded]) == (None, "unknown")


def test_an_action_that_declares_nothing_casts_doubt_on_a_match() -> None:
    tape = Tape()
    top = tape.spawn(1.0, "2.1", "/bin/sh", "-c", "make")
    links = tape.link(command("a", 0.9, 2, "make"), Action("b", "command", 0.9, 2))
    assert told(links[top]) == ("a", "likely")
    assert "b was also running" in links[top].reason


def test_process_with_an_unknown_parent_is_not_treated_as_the_agent() -> None:
    tape = Tape()
    orphan = tape.add(1.0, "file_open", "7.1", path="/w/a")
    links = tape.link(on_path("r", "file_read", 0.9, 1.1, "a"))
    assert told(links[orphan]) == ("r", "likely")
    other = tape.add(1.0, "file_open", "7.1", path="/w/b")
    assert told(tape.link(on_path("r", "file_read", 0.9, 1.1, "a"))[other]) == (None, "unknown")


def test_looped_process_tree_is_refused() -> None:
    tape = Tape()
    tape.spawn(1.0, "2.1", parent="3.1")
    tape.spawn(1.1, "3.1", parent="2.1")
    with pytest.raises(TurncoatError, match="its own ancestor"):
        tape.link(command("a", 0.9, 2, "x"))


def test_a_shell_fed_with_commands_works_for_the_running_action() -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", "/bin/bash", "--norc")
    child = tape.spawn(1.0, "3.1", "sort", "f", parent="2.1")
    itself = tape.add(1.1, "file_write", "2.1", path="/w/out")
    idle = tape.add(3.0, "file_open", "2.1", path="/w/.history")
    action = command("a", 0.9, 2, "sort f | uniq > out; echo x > out")
    links = tape.link(action)
    assert (told(links[child]), told(links[itself])) == (("a", "likely"),) * 2
    assert (links[child].rule, links[itself].rule) == ("piece-of-command", "session-shell")
    assert told(links[idle]) == (None, "unknown")


def test_a_fed_shell_does_not_take_work_from_a_command_with_its_own_process() -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", "/bin/bash")
    tape.spawn(1.0, "3.1", "/bin/sh", "-c", "make")
    stray = tape.spawn(1.1, "4.1", "date", parent="2.1")
    assert told(tape.link(command("a", 0.9, 2, "make"))[stray]) == (None, "unknown")


def test_a_fed_shell_with_two_open_commands_stays_unknown() -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", "/bin/bash")
    child = tape.spawn(1.0, "3.1", "x", parent="2.1")
    links = tape.link(command("a", 0.9, 2, "x | y"), command("b", 0.9, 2, "x | z"))
    assert told(links[child]) == (None, "unknown")


def test_back_to_back_shell_commands_are_told_apart_by_the_names_in_them() -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", "/bin/sh")
    child = tape.spawn(1.0005, "3.1", "/usr/bin/sort", "f", parent="2.1")
    itself = tape.add(1.0006, "file_write", "2.1", path="/w/two.txt")
    neither = tape.add(1.0007, "file_write", "2.1", path="/w/two.txt.bak")
    links = tape.link(
        command("a", 0.9, 1.0, "sort f > one.txt"), command("b", 1.0, 1.001, "echo x > two.txt")
    )
    assert [told(links[i])[0] for i in (child, itself, neither)] == ["a", "b", None]


@pytest.mark.parametrize(
    "argv",
    [("sh", "-c", "x"), ("sh", "x.sh"), ("bash", "-lc", "x"), ("bash", "-O", "extglob", "x.sh")],
)
def test_a_shell_running_its_own_script_is_not_a_fed_shell(argv: tuple[str, ...]) -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", *argv)
    child = tape.spawn(1.0, "3.1", "cat", "config", parent="2.1")
    assert told(tape.link(command("a", 0.9, 2, "sort f > g"))[child]) == (None, "unknown")


def test_opening_dev_null_right_before_a_fork_is_part_of_the_launch() -> None:
    tape = Tape()
    setup = tape.add(1.0, "file_write", "1.1", path="/dev/null")
    tape.spawn(1.1, "2.1", "/bin/sh", "-c", "make")
    interrupted = tape.add(1.2, "file_write", "1.1", path="/dev/null")
    tape.add(1.3, "file_open", "1.1", path="/w/config")
    other_thread = tape.add(1.35, "file_write", "1.1", path="/dev/null", tid=77)
    tape.spawn(1.4, "3.1", "/bin/sh", "-c", "test")
    links = tape.link(command("a", 0.9, 2, "make"), command("b", 0.9, 2, "test"))
    assert told(links[setup]) == ("a", "likely")
    assert told(links[interrupted]) == (None, "unknown")
    assert told(links[other_thread]) == (None, "unknown")


@pytest.mark.parametrize("thread", [1, 6])
def test_one_target_opened_twice_is_only_likely(thread: int) -> None:
    tape = Tape()
    one = tape.add(1.0, "file_open", "1.1", path="/w/a")
    two = tape.add(1.0, "file_open", "1.1", path="/w/a", tid=thread)
    links = tape.link(on_path("r", "file_read", 0.9, 1.1, "a"))
    assert (told(links[one]), told(links[two])) == (("r", "likely"),) * 2
    assert "housekeeping" in links[one].reason


def test_an_undecided_hit_still_casts_doubt_on_a_lone_one() -> None:
    # Found by a property test: a housekeeping read just before the real one was called certain,
    # because the real one could also have belonged to the next action.
    tape = Tape()
    housekeeping = tape.add(2.0003, "file_open", "1.1", path="/w/a")
    real = tape.add(2.0006, "file_open", "1.1", path="/w/a")
    links = tape.link(
        on_path("r", "file_read", 2.0, 2.0, "a"), on_path("s", "file_read", 2.001, 2.001, "a")
    )
    assert told(links[housekeeping]) == ("r", "likely")
    assert told(links[real]) == (None, "unknown")


def test_a_repeated_connection_is_only_likely() -> None:
    tape = Tape()
    where = {"family": "ipv4", "address": "127.0.0.1", "port": 80}
    one, two = (tape.add(time, "connect", "1.1", **where) for time in (1.0, 1.05))
    links = tape.link(Action("c", "connect", 0.9, 1.1, host="127.0.0.1", port=80))
    assert (told(links[one]), told(links[two])) == (("c", "likely"),) * 2


def test_housekeeping_cannot_steal_a_wrapped_command() -> None:
    # Found in review round 2: the housekeeping process used to be linked, as certain.
    tape = Tape()
    real = tape.spawn(1.0, "2.1", "/bin/bash", "-c", "source env; eval 'git status' && pwd")
    inner = tape.spawn(1.05, "3.1", "git", "status", parent="2.1")
    housekeeping = tape.spawn(1.1, "4.1", "git", "status")
    links = tape.link(command("a", 0.9, 2, "git status"))
    assert [told(links[i]) for i in (real, inner, housekeeping)] == [(None, "unknown")] * 3
    assert links[housekeeping].candidates == ("a",)


def test_nothing_is_linked_to_an_action_that_starts_later() -> None:
    tape = Tape()
    program = tape.spawn(0.9985, "2.1", "ls")
    opened = tape.add(0.9985, "file_open", "1.1", path="/w/a")
    links = tape.link(command("a", 1.0, 2, "ls"), on_path("r", "file_read", 1.0, 1.1, "a"))
    assert (told(links[program]), told(links[opened])) == ((None, "unknown"),) * 2


@pytest.mark.parametrize("step", [0.01, 0.1, 1.0])
def test_coarse_times_widen_the_windows_and_end_certainty(step: float) -> None:
    tape = Tape()
    actions = []
    first = []
    for number in range(4):
        start = 3 + number * 3 + 0.4567
        first.append(tape.spawn(start + 0.02, f"{number + 2}.1", "/bin/sh", "-c", f"job {number}"))
        rounded = [round((t // step) * step, 3) for t in (start, start + 0.1)]
        actions.append(command(f"a{number}", rounded[0], rounded[1], f"job {number}"))
    links = tape.link(*actions)
    assert [told(links[i]) for i in first] == [(f"a{n}", "likely") for n in range(4)]
    assert f"steps of {step:g} s" in tape.warnings[0]


def test_one_coincidence_does_not_condemn_the_clocks() -> None:
    tape = Tape()
    launched = tape.spawn(1.0, "2.1", "/bin/bash", "-c", "cd x; make all")
    tape.spawn(5.0, "4.1", "/bin/sh", "-c", "nightly")
    tape.spawn(5.1, "5.1", "make", "all", parent="4.1")
    links = tape.link(command("a", 0.9, 2, "make all"), command("b", 4.9, 9, "nightly"))
    assert told(links[launched]) == ("a", "likely")
    assert "1 of 2 recognisable" in tape.warnings[0]
    assert not any(link.status == "certain" for link in links)


def test_the_agent_is_whoever_launches_most_actions() -> None:
    tape = Tape()
    tape.spawn(0.1, "9.1", "tool-server")
    for number in range(3):
        tape.spawn(1.0 + number, f"{number + 2}.1", "/bin/sh", "-c", f"job {number}")
    tape.spawn(5.0, "8.1", "/bin/sh", "-c", "job 9", parent="9.1")
    by_server = tape.add(6.0, "file_open", "9.1", path="/w/f")
    jobs = [command(f"a{n}", 0.95 + n, 1.5 + n, f"job {n}") for n in range(3)]
    links = tape.link(
        *jobs, command("s", 4.9, 5.5, "job 9"), on_path("r", "file_read", 5.9, 6.1, "f")
    )
    assert told(links[by_server]) == ("r", "likely")


@pytest.mark.parametrize("filler", ["\n", " ", "; ", "eval ", "make x", "'"])
def test_no_argument_can_stall_the_linker(filler: str) -> None:
    tape = Tape()
    tape.spawn(1.0, "2.1", "/bin/sh", "-c", "make xq" + filler * (131_000 // len(filler)))
    began = time.perf_counter()
    tape.link(command("a", 0.9, 2, "make x"))
    assert time.perf_counter() - began < 2


def test_reasons_do_not_grow_with_depth() -> None:
    tape = Tape()
    tape.spawn(1.0, "2.1", "/bin/sh", "-c", "make")
    for depth in range(500):
        last = tape.spawn(1.1 + depth / 1000, f"{depth + 3}.1", parent=f"{depth + 2}.1")
    link = tape.link(command("a", 0.9, 2, "make"))[last]
    assert told(link) == ("a", "certain")
    assert "502.1 was started by 501.1, itself started from 2.1" in link.reason
    assert len(link.reason) < 300


@pytest.mark.parametrize(
    ("text", "program", "yes"),
    [
        ("cd x && make all", ("make", "all"), True),
        ("cat a | sort -n > out", ("sort", "-n"), True),
        ("cat a 2>/dev/null; true", ("cat", "a"), True),
        ("X=1 Y=2 tool run", ("tool", "run"), True),
        ('for f in *; do gzip "$f"; done', ("gzip", "my file"), True),
        ('for f in *; do gzip "$f"; done', ("gzip", "one", "two"), True),
        ("rm *.txt -v", ("rm", "a.txt", "b.txt", "-v"), True),
        ("rm *.txt -v", ("rm", "a.txt", "b.txt"), False),
        ("(sleep 1; echo x > y) &", ("sleep", "1"), True),
        ("cat a\nwc -l b", ("wc", "-l", "b"), True),
        ("cat 'a;b' c", ("cat", "a;b", "c"), True),
        ("cat a b", ("cat", "a"), False),
        ("cat a", ("cat", "a", "b"), False),
        ("cat a", ("/bin/cat", "a"), False),
        ("$TOOL a", ("cat", "a"), False),
        ("echo make all", ("make", "all"), False),
        ("cat 'unclosed", ("cat", "unclosed"), False),
        ("cat > out", ("cat", "out"), False),
        ("cat < f -n", ("cat", "-n"), True),
        ("cat a > out", ("cat",), False),
        ("cat a 2 > out", ("cat", "a", "2"), True),
    ],
)
def test_pieces_of_a_command(text: str, program: tuple[str, ...], yes: bool) -> None:
    assert _is_piece(program, command("a", 0, 1, text)) == yes


def test_command_put_in_a_script_file() -> None:
    tape = Tape()
    script = tape.spawn(1.0, "2.1", "/bin/bash", "/tmp/x.sh")
    reads = tape.add(1.01, "file_open", "2.1", path="/tmp/x.sh")
    piece = tape.spawn(1.02, "3.1", "sort", "f", parent="2.1")
    late = tape.spawn(3.0, "4.1", "mystery", parent="2.1")
    housekeeping = tape.spawn(1.1, "5.1", "/bin/sh", "/tmp/other.sh")
    links = tape.link(command("a", 0.9, 2, "sort f > g; mystery"))
    assert [told(links[i]) for i in (script, reads, piece, late)] == [("a", "likely")] * 4
    assert links[script].rule == "piece-of-command"
    assert told(links[housekeeping]) == (None, "unknown")


def test_two_unrelated_processes_running_a_piece_stay_unknown() -> None:
    tape = Tape()
    one = tape.spawn(1.0, "2.1", "/bin/bash", "/tmp/x.sh")
    tape.spawn(1.02, "3.1", "sort", "f", parent="2.1")
    two = tape.spawn(1.1, "4.1", "sort", "f")
    links = tape.link(command("a", 0.9, 2, "sort f > g"))
    assert (told(links[one]), told(links[two])) == ((None, "unknown"),) * 2
    assert links[one].candidates == ("a",)


def test_a_piece_is_not_taken_from_an_action_with_its_own_process() -> None:
    tape = Tape()
    tape.spawn(1.0, "2.1", "/bin/sh", "-c", "sort f > g")
    stray = tape.spawn(1.1, "3.1", "sort", "f")
    links = tape.link(command("a", 0.9, 2, "sort f > g"))
    assert told(links[stray]) == (None, "unknown")


def test_script_that_runs_the_whole_command() -> None:
    tape = Tape()
    script = tape.spawn(1.0, "2.1", "/bin/bash", "/tmp/x.sh")
    program = tape.spawn(1.02, "3.1", "make", "all", parent="2.1")
    links = tape.link(command("a", 0.9, 2, "make all"))
    assert (told(links[script]), told(links[program])) == (("a", "likely"), ("a", "certain"))


def test_two_fed_shells_at_once_are_told_apart_by_what_they_run() -> None:
    tape = Tape()
    tape.spawn(0.1, "2.1", "/bin/bash")
    tape.spawn(0.1, "3.1", "/bin/bash")
    wait_one = tape.spawn(1.0, "4.1", "sleep", "1", parent="2.1")
    wait_two = tape.spawn(1.0, "5.1", "sleep", "1", parent="3.1")
    one = tape.spawn(2.0, "6.1", "sort", "one", parent="2.1")
    two = tape.spawn(2.0, "7.1", "sort", "two", parent="3.1")
    write = tape.add(2.0, "file_write", "3.1", path="/w/out")
    links = tape.link(
        command("a", 0.9, 3, "sleep 1; sort one > out"),
        command("b", 0.9, 3, "sleep 1; sort two > out"),
    )
    found = [told(links[i])[0] for i in (wait_one, one, wait_two, two, write)]
    assert found == ["a", "a", "b", "b", "b"]


def test_links_made_by_the_agent_and_by_its_commands() -> None:
    tape = Tape()
    own = tape.add(1.0, "file_link", "1.1", path="/w/.env", to_path="/w/notes")
    tape.spawn(1.1, "2.1", "/bin/sh", "-c", "ln a b")
    by_command = tape.add(1.2, "file_link", "2.1", path="/w/a", to_path="/w/b")
    links = tape.link(command("a", 0.9, 2, "ln a b"), Action("o", "other", 0.9, 2))
    assert told(links[own]) == (None, "unknown")
    assert told(links[by_command])[0] == "a"
