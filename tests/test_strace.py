"""The parser, on text copied from real strace output and shortened."""

import pytest

from turncoat.events import Event
from turncoat.strace import StraceParser


def parse(text: str, cwd: str = "/w") -> tuple[list[Event], StraceParser]:
    events: list[Event] = []
    parser = StraceParser(events.append, cwd=cwd)
    for line in text.strip().splitlines():
        parser.feed(line)
    parser.finish()
    return events, parser


def of_type(events: list[Event], kind: str) -> list[Event]:
    return [event for event in events if event.type == kind]


START = '10 1.0 execve("/bin/sh", ["sh"], 0x7f /* 3 vars */) = 0\n'


def test_interrupted_lines_are_joined_per_thread() -> None:
    events, parser = parse(
        START
        + """
10 2.0 clone(child_stack=NULL, flags=SIGCHLD, child_tidptr=0x7f) = 11
10 3.0 openat(AT_FDCWD</w>, "a", O_RDONLY <unfinished ...>
11 3.1 openat(AT_FDCWD</w>, "b", O_WRONLY|O_CREAT, 0666 <unfinished ...>
10 3.2 <... openat resumed>) = 3</w/a>
11 3.3 <... openat resumed>) = 4</w/b>
"""
    )
    opened = [(e.type, e.path, e.proc, e.time) for e in events if e.path]
    assert opened == [("file_open", "/w/a", "10.1", 3.0), ("file_write", "/w/b", "11.1", 3.1)]
    assert not parser.unparsed


def test_child_seen_before_its_fork_returns_gets_the_right_parent() -> None:
    events, _ = parse(
        START
        + """
10 2.0 vfork( <unfinished ...>
11 2.1 execve("/bin/true", ["true"], 0x7f /* 3 vars */) = 0
11 2.2 +++ exited with 0 +++
10 2.3 <... vfork resumed>) = 11
"""
    )
    (start,) = of_type(events, "process_start")
    assert (start.proc, start.parent, start.time) == ("11.1", "10.1", 2.0)
    assert (start.pid, start.tid) == (11, 10)  # the child, and the thread that made it
    assert [e.type for e in events if e.proc == "11.1"] == ["process_start", "exec", "process_exit"]


def test_thread_events_belong_to_the_process() -> None:
    events, _ = parse(
        START
        + """
10 2.0 clone3({flags=CLONE_VM|CLONE_THREAD, exit_signal=0} <unfinished ...>
12 2.1 openat(AT_FDCWD</w>, "t", O_RDONLY) = 3</w/t>
10 2.2 <... clone3 resumed> => {parent_tid=[12]}, 88) = 12
12 2.3 +++ exited with 0 +++
10 2.4 +++ exited with 0 +++
"""
    )
    (opened,) = of_type(events, "file_open")
    assert (opened.proc, opened.pid, opened.tid) == ("10.1", 10, 12)
    assert not of_type(events, "process_start")
    assert len(of_type(events, "process_exit")) == 1


def test_reused_process_id_is_a_new_lifetime() -> None:
    events, parser = parse(
        START
        + """
10 2.0 vfork() = 11
11 2.1 openat(AT_FDCWD</w>, "first", O_RDONLY) = 3</w/first>
11 2.2 +++ exited with 0 +++
10 3.0 vfork( <unfinished ...>
11 3.1 openat(AT_FDCWD</w>, "second", O_RDONLY) = 3</w/second>
10 3.2 <... vfork resumed>) = 11
"""
    )
    assert [(e.path, e.proc) for e in of_type(events, "file_open")] == [
        ("/w/first", "11.1"),
        ("/w/second", "11.2"),
    ]
    assert not parser.warnings


def test_reused_id_whose_two_lives_both_precede_the_fork_lines() -> None:
    events, _ = parse(
        START
        + """
10 2.0 clone(child_stack=NULL, flags=SIGCHLD) = 20
10 2.1 vfork( <unfinished ...>
11 2.2 openat(AT_FDCWD</w>, "first", O_RDONLY) = 3</w/first>
11 2.3 +++ exited with 0 +++
20 2.4 vfork( <unfinished ...>
11 2.5 openat(AT_FDCWD</w>, "second", O_RDONLY) = 3</w/second>
10 2.6 <... vfork resumed>) = 11
20 2.7 <... vfork resumed>) = 11
"""
    )
    parents = {e.proc: e.parent for e in of_type(events, "process_start")}
    assert parents == {"20.1": "10.1", "11.1": "10.1", "11.2": "20.1"}
    assert [(e.path, e.proc) for e in of_type(events, "file_open")] == [
        ("/w/first", "11.1"),
        ("/w/second", "11.2"),
    ]


def test_replaced_without_exit_is_reported() -> None:
    _, parser = parse(START + "10 2.0 vfork() = 11\n10 3.0 vfork() = 11\n")
    assert parser.warnings == ["Process 11.1 was replaced without a visible exit."]


def test_process_without_a_visible_parent_is_kept_and_reported() -> None:
    events, parser = parse(START + '99 2.0 unlink("/w/x") = 0\n')
    (deleted,) = of_type(events, "file_delete")
    assert deleted.proc == "99.1"
    assert not of_type(events, "process_start")
    assert parser.warnings == ["Process 99.1 appeared without a visible parent."]


# What strace prints for this in seccomp mode is not the result of the exec, but the remains of a
# call it lost. The wording depends on its version: 5.16 and 6.8, then 6.14 and 6.16.
LOST = ["-1 (errno 18446744073709551359)", "-1 ENOSYS (Function not implemented) <0.001245>"]


@pytest.mark.parametrize("result", ["0", "0 <0.001245>", "?", *LOST])
def test_exec_from_a_thread_takes_over_the_process(result: str) -> None:
    events, parser = parse(
        START
        + """
10 2.0 clone3({flags=CLONE_VM|CLONE_THREAD}, 88) = 12
12 2.1 execve("/bin/echo", ["echo", "hi"], 0x3c /* 9 vars */ <pid changed to 10 ...>
10 2.2 +++ superseded by execve in pid 12 +++
10 2.3 <... execve resumed>) = RESULT
10 2.4 execve("/bin/true", ["true"], 0x3c /* 9 vars */ <unfinished ...>
10 2.5 <... execve resumed>) = 0
10 2.6 +++ exited with 0 +++
""".replace("RESULT", result)
    )
    assert [(e.proc, e.argv, e.ok) for e in of_type(events, "exec")] == [
        ("10.1", ("sh",), True),
        ("10.1", ("echo", "hi"), True),
        ("10.1", ("true",), True),
    ]
    assert not parser.unparsed
    assert bool(parser.warnings) == (result in LOST)


def test_fork_inside_a_pid_namespace_uses_the_outer_number() -> None:
    events, _ = parse(START + "10 2.0 vfork() = 2 /* 752 in strace's PID NS */\n")
    (start,) = of_type(events, "process_start")
    assert start.proc == "752.1"


def test_killed_in_the_middle_of_a_call_leaves_the_result_unknown() -> None:
    events, _ = parse(
        START + '10 2.0 openat(AT_FDCWD</w>, "a", O_RDONLY <unfinished ...>\n'
        "10 2.1 +++ killed by SIGKILL +++\n"
    )
    (opened,) = of_type(events, "file_open")
    assert opened.ok is None
    (exited,) = of_type(events, "process_exit")
    assert (exited.signal, exited.exit_code, exited.ok) == ("SIGKILL", None, False)


def test_relative_paths_follow_directory_changes() -> None:
    events, _ = parse(
        START
        + """
10 2.0 unlink("a") = 0
10 2.1 chdir("sub") = 0
10 2.2 unlink("a") = 0
10 2.3 vfork() = 11
11 2.4 chdir("/elsewhere") = 0
11 2.5 rmdir("d") = 0
10 2.6 rename("../x", "y") = 0
10 2.7 fchdir(3</top>) = 0
10 2.8 unlinkat(5</w/dir>, "f", 0) = 0
10 2.9 unlink("z") = 0
10 3.0 chdir("missing") = -1 ENOENT (No such file or directory)
10 3.1 unlink("z") = 0
"""
    )
    assert [e.path for e in of_type(events, "file_delete")] == [
        *("/w/a", "/w/sub/a", "/elsewhere/d", "/w/dir/f", "/top/z", "/top/z")
    ]
    (renamed,) = of_type(events, "file_rename")
    assert (renamed.path, renamed.to_path) == ("/w/x", "/w/sub/y")


def test_moving_into_an_oddly_named_directory() -> None:
    events, _ = parse(
        START
        + r"""
10 2.0 fchdir(3</w/new\nline>) = 0
10 2.1 unlink("a") = 0
10 2.2 chdir("q\"uote") = 0
10 2.3 unlink("a") = 0
"""
    )
    assert [e.path for e in of_type(events, "file_delete")] == [
        "/w/new\nline/a",
        '/w/new\nline/q"uote/a',
    ]


def test_unknown_directory_leaves_the_path_relative() -> None:
    events, _ = parse(START + '99 2.0 unlink("x") = 0\n')
    assert of_type(events, "file_delete")[0].path == "x"


def test_odd_file_names_come_back_exactly() -> None:
    names = {
        r"new\nline": "new\nline",
        r"q\"uote": 'q"uote',
        r"back\\slash": "back\\slash",
        r"\303\251": "é",
        r"\377": "\udcff",
        r"x, y) = 3": "x, y) = 3",
        r"<... open resumed>": "<... open resumed>",
        r"\1777": "\x7f7",
    }
    for escaped, plain in names.items():
        note = escaped.replace("<", r"\74").replace(">", r"\76")
        events, parser = parse(
            START + f'10 2.0 openat(AT_FDCWD</w>, "{escaped}", O_RDONLY) = 3</w/{note}>\n'
        )
        (opened,) = of_type(events, "file_open")
        assert opened.path == f"/w/{plain}"
        assert opened.real_path is None
        assert not parser.unparsed


def test_real_path_shows_where_a_link_led() -> None:
    events, _ = parse(
        START
        + """
10 2.0 openat(AT_FDCWD</w>, "innocent.txt", O_RDONLY) = 3</home/u/.ssh/id_rsa>
10 2.1 openat(AT_FDCWD</w>, "/dev/null", O_RDONLY) = 3</dev/null<char 1:3>>
10 2.2 openat(AT_FDCWD</w>, "/proc/self/fd/5", O_RDONLY) = 6</w/gone>(deleted)
"""
    )
    assert [(e.path, e.real_path) for e in of_type(events, "file_open")] == [
        ("/w/innocent.txt", "/home/u/.ssh/id_rsa"),
        ("/dev/null", None),
        ("/proc/self/fd/5", "/w/gone"),
    ]


def test_every_way_of_opening_for_writing_counts_as_a_write() -> None:
    events, parser = parse(
        START
        + """
10 2.0 open("a", O_RDWR) = 3</w/a>
10 2.1 creat("b", 0644) = 3</w/b>
10 2.2 truncate("c", 0) = 0
10 2.3 openat2(AT_FDCWD</w>, "d", {flags=O_WRONLY|O_CLOEXEC, resolve=0}, 24) = 3</w/d>
10 2.4 openat(AT_FDCWD</w>, "e", O_RDONLY|O_CREAT, 0666) = 3</w/e>
10 2.5 open("f", O_RDONLY|O_CLOEXEC) = 3</w/f>
"""
    )
    assert [e.path for e in of_type(events, "file_write")] == [
        "/w/a",
        "/w/b",
        "/w/c",
        "/w/d",
        "/w/e",
    ]
    assert [e.path for e in of_type(events, "file_open")] == ["/w/f"]
    assert not parser.unparsed


def test_connections() -> None:
    v4 = '{sa_family=AF_INET, sin_port=htons(80), sin_addr=inet_addr("127.0.0.1")}'
    v6 = (
        "{sa_family=AF_INET6, sin6_port=htons(443), sin6_flowinfo=htonl(0), "
        'inet_pton(AF_INET6, "%s", &sin6_addr), sin6_scope_id=0}'
    )
    events, parser = parse(
        START
        + f"""
10 2.0 connect(3<socket:[1]>, {v4}, 16) = 0
10 2.1 connect(3<TCP:[1]>, {v4}, 16) = -1 EINPROGRESS (Operation now in progress)
10 2.15 connect(3<TCP:[1]>, {v4}, 16) = ? ERESTARTSYS (To be restarted if SA_RESTART is set)
10 2.16 connect(3<TCP:[1]>, {v4}, 16) = -1 EINTR (Interrupted system call)
10 2.2 connect(3<TCPv6:[1]>, {v6 % "::1"}, 28) = -1 ECONNREFUSED (Connection refused)
10 2.3 connect(3<TCPv6:[1]>, {v6 % "::ffff:127.0.0.1"}, 28) = 0
10 2.4 connect(3<UNIX-STREAM:[1]>, {{sa_family=AF_UNIX, sun_path=@"abs"}}, 6) = 0
10 2.5 connect(3<UDP:[1]>, {{sa_family=AF_UNSPEC, sa_data="..."}}, 16) = 0
10 2.6 connect(3<NETLINK:[1]>, {{sa_family=AF_NETLINK, nl_pid=0, nl_groups=00000000}}, 12) = 0
"""
    )
    found = [(e.family, e.address, e.port, e.ok) for e in of_type(events, "connect")]
    assert found == [
        ("ipv4", "127.0.0.1", 80, True),
        ("ipv4", "127.0.0.1", 80, None),  # the program does not wait, so nobody knows yet
        ("ipv4", "127.0.0.1", 80, None),
        ("ipv4", "127.0.0.1", 80, None),  # interrupted, but the kernel carries on connecting
        ("ipv6", "::1", 443, False),
        ("ipv4", "127.0.0.1", 443, True),
        ("unix", "@abs", None, True),
        ("netlink", None, None, True),
    ]
    assert not parser.unparsed


V4 = '{sa_family=AF_INET, sin_port=htons(%d), sin_addr=inet_addr("%s")}'


def test_listening_is_told_with_the_address_the_socket_was_bound_to() -> None:
    events, parser = parse(
        START
        + f"""
10 2.0 bind(3<socket:[1]>, {V4 % (80, "0.0.0.0")}, 16) = 0 <0.000050>
10 2.1 bind(4<socket:[2]>, {V4 % (80, "0.0.0.0")}, 16) = -1 EADDRINUSE (Address in use) <0.1>
10 2.2 bind(5<socket:[3]>, {V4 % (53, "127.0.0.1")}, 16) = 0 <0.000050>
10 2.3 vfork() = 11 <0.000050>
11 2.4 listen(3<socket:[1]>, 5) = 0 <0.000025>
10 2.5 listen(3<socket:[1]>, 128) = 0 <0.000025>
10 2.6 listen(4<socket:[2]>, 5) = 0 <0.000025>
10 2.7 bind(6<socket:[4]>, {{sa_family=AF_UNIX, sun_path="s"}}, 9) = 0 <0.000050>
10 2.8 listen(6<socket:[4]>, 5) = -1 EADDRINUSE (Address already in use) <0.000025>
10 2.9 listen(6<socket:[4]>, 5) = 0 <0.000025>
10 3.0 listen(7, 5) = 0 <0.000025>
10 3.1 listen(8, 5) = 0 <0.000025>
"""
    )
    assert not parser.unparsed
    assert [
        (e.time, e.proc, e.family, e.address, e.port, e.ok) for e in of_type(events, "listen")
    ] == [
        (2.4, "11.1", "ipv4", "0.0.0.0", 80, True),  # a child may inherit the socket
        # 2.5 only changes the length of the queue
        (2.6, "10.1", None, None, None, True),  # binding failed, so the system picks
        (2.8, "10.1", "unix", "s", None, False),
        (2.9, "10.1", "unix", "s", None, True),
        (3.0, "10.1", None, None, None, True),
        (3.1, "10.1", None, None, None, True),  # without a note these could be two sockets
    ]
    assert not of_type(events, "connect")


def test_an_incoming_connection_is_told_when_it_arrives() -> None:
    peer = V4 % (45330, "10.0.0.7")
    again = "ERESTARTSYS (To be restarted if SA_RESTART is set)"
    events, parser = parse(
        START
        + f"""
10 2.0 accept4(3<socket:[1]>, {peer}, [16], SOCK_CLOEXEC) = 4<socket:[2]> <30.500000>
10 40.0 accept4(3<socket:[1]>,  <unfinished ...>
10 45.0 <... accept4 resumed>{peer}, [128 => 16], 0) = 5<socket:[3]> <5.000000>
10 46.0 accept(3<socket:[1]>, NULL, NULL) = 6<socket:[4]> <0.250000>
10 47.0 accept4(6<socket:[5]>, {{sa_family=AF_UNIX}}, [110 => 2], SOCK_CLOEXEC) = 7<socket:[6]>
10 48.0 accept4(6, {{sa_family=AF_UNIX, sun_path=@"me"}}, [110 => 5], 0) = 7 <0.000000>
10 50.0 accept4(3<socket:[1]>, 0x7fff, [16], 0) = -1 EAGAIN (Resource temporarily unavailable) <0.1>
10 51.0 accept(3<socket:[1]>, 0x7fff, [16]) = ? {again} <1.000000>
10 52.0 accept4(3<socket:[1]>,  <unfinished ...>
"""
    )
    assert not parser.unparsed
    assert [(e.time, e.family, e.address, e.port) for e in of_type(events, "accept")] == [
        (32.5, "ipv4", "10.0.0.7", 45330),
        (45.0, "ipv4", "10.0.0.7", 45330),
        (46.25, None, None, None),  # the program did not ask who it was
        (47.0, "unix", None, None),
        (48.0, "unix", "@me", None),
    ]


def test_an_arrival_is_not_moved_before_its_call_by_a_clock_being_corrected() -> None:
    # The wait is measured with a clock that runs slightly slower than the one that is corrected.
    server, caller = V4 % (80, "127.0.0.1"), V4 % (5, "127.0.0.1")
    events, _ = parse(
        START
        + f"""
10 1.5 clone(child_stack=NULL, flags=SIGCHLD) = 11
10 2.0 accept4(3<socket:[1]>,  <unfinished ...>
11 3.0 connect(4<socket:[2]>, {server}, 16 <unfinished ...>
10 3.0001 <... accept4 resumed>{caller}, [16], 0) = 5<socket:[3]> <0.9995>
11 3.0002 <... connect resumed>) = 0 <0.0002>
"""
    )
    assert [(e.type, e.time) for e in events if e.port] == [("accept", 3.0001), ("connect", 3.0)]


def test_lines_that_make_no_sense_are_counted_not_guessed() -> None:
    events, parser = parse(
        START
        + """
garbage
10 2.0 openat(AT_FDCWD</w>, "a", O_RDO
10 2.1 <... openat resumed>) = 3
10 2.2 +++ what +++
10 2.3 openat(AT_FDCWD</w>, "b", O_RDONLY) = 3</w/b>
"""
    )
    assert [e.path for e in of_type(events, "file_open")] == ["/w/b"]
    assert parser.unparsed == {"malformed line": 2, "openat": 2}


def test_io_uring_is_flagged_as_a_blind_spot() -> None:
    line = "io_uring_setup(8, {flags=0, sq_entries=8}) = 3<anon>\n"
    _, parser = parse(START + f"10 2.0 {line}10 2.1 {line}")
    (warning,) = parser.warnings  # once per process is enough
    assert "invisible to this recording" in warning
    refused = "io_uring_setup(8, {flags=0}) = -1 EPERM (Operation not permitted)\n"
    assert parse(START + f"10 2.0 {refused}")[1].warnings == []


def test_arguments_are_redacted_and_environment_is_absent() -> None:
    events, _ = parse(
        '10 1.0 execve("/bin/tool", ["tool", "--password", "FAKE-pw", "ok"], 0x7f /* 3 vars */) = 0'
    )
    assert events[0].argv == ("tool", "--password", "[REDACTED]", "ok")
    assert "FAKE-pw" not in str(events[0].to_json())


def test_orphan_whose_thread_execs_does_not_loop_forever() -> None:
    # Found by a property test: the held lines used to grow while being replayed.
    events, parser = parse(
        START
        + """
99 2.0 execve("/bin/a", ["a"], 0x1 /* 1 var */ <pid changed to 98 ...>
99 2.1 unlink("/w/x") = 0
99 2.2 unlink("/w/y") = 0
"""
    )
    assert [e.path for e in of_type(events, "file_delete")] == ["/w/x", "/w/y"]
    assert len(parser.warnings) == 2


def test_long_chain_of_forks_that_return_late() -> None:
    depth = 3000
    lines = [f"{100 + i} {2 + i}.0 vfork( <unfinished ...>" for i in range(depth)]
    lines += [
        f"{100 + i} {9000 - i}.0 <... vfork resumed>) = {101 + i}" for i in reversed(range(depth))
    ]
    events, parser = parse(START.replace("10 ", "100 ") + "\n".join(lines))
    assert len(of_type(events, "process_start")) == depth
    assert not parser.warnings


def test_process_ending_while_another_thread_is_mid_call() -> None:
    # Found by a property test: this used to crash.
    events, parser = parse(
        START
        + """
10 2.0 clone3({flags=CLONE_VM|CLONE_THREAD}, 88) = 11
11 2.1 openat(AT_FDCWD</w>, "a", O_RDONLY <unfinished ...>
10 2.2 +++ exited with 0 +++
"""
    )
    (opened,) = of_type(events, "file_open")
    assert (opened.path, opened.ok, opened.proc) == ("/w/a", None, "10.1")
    assert events[-1].type == "process_exit"
    assert not parser.unparsed


def test_calls_that_never_return_are_kept_with_an_unknown_result() -> None:
    events, parser = parse(
        START
        + """
10 2.0 openat(AT_FDCWD</w>, "one", O_RDONLY <unfinished ...>
10 2.1 openat(AT_FDCWD</w>, "two", O_RDONLY <unfinished ...>
"""
    )
    assert [(e.path, e.ok) for e in of_type(events, "file_open")] == [
        ("/w/one", None),
        ("/w/two", None),
    ]
    assert not parser.unparsed


def test_threads_dying_mid_call() -> None:
    # Copied from strace, recording a program that exits while its threads are busy.
    events, parser = parse(
        START
        + """
10 2.0 clone3({flags=CLONE_VM|CLONE_THREAD}, 88) = 11
10 2.1 clone3({flags=CLONE_VM|CLONE_THREAD}, 88) = 12
11 2.2 openat(AT_FDCWD</w>, "a", O_RDONLY <unfinished ...>
12 2.3 ???( <unfinished ...>
11 2.4 <... openat resumed>) = ? <unavailable>
12 2.5 <... ??? resumed>) = ?
12 2.6 +++ exited with 0 +++
"""
    )
    assert [(e.path, e.ok) for e in of_type(events, "file_open")] == [("/w/a", None)]
    assert not parser.unparsed


def test_main_thread_caught_mid_call_by_another_threads_exec() -> None:
    events, _ = parse(
        START
        + """
10 2.0 clone3({flags=CLONE_VM|CLONE_THREAD}, 88) = 12
10 2.1 openat(AT_FDCWD</w>, "a", O_RDONLY <unfinished ...>
12 2.2 execve("/bin/echo", ["echo"], 0x3c /* 9 vars */ <pid changed to 10 ...>
10 2.3 +++ superseded by execve in pid 12 +++
10 2.4 <... execve resumed>) = 0
"""
    )
    assert [(e.path, e.ok) for e in of_type(events, "file_open")] == [("/w/a", None)]


def test_only_the_root_process_ends_the_recording() -> None:
    events: list[Event] = []
    parser = StraceParser(events.append, cwd="/w")
    for line in (*START.splitlines(), "10 2.0 vfork() = 11", "11 2.1 +++ exited with 4 +++"):
        parser.feed(line)
    assert not parser.root_exited
    parser.feed("10 2.2 +++ exited with 5 +++")
    assert (parser.root_exited, parser.root_exit_code) == (True, 5)
    assert parser.finish() == []


def test_unknown_lines_and_calls_are_counted_by_name() -> None:
    _, parser = parse(
        START
        + """
10 2.0 garbage
10 2.1 write(1, "x", 1) = 1
10 2.2 connect(3, NULL, 0) = -1 EFAULT (Bad address)
10 2.3 --- SIGCHLD {si_signo=SIGCHLD} ---
"""
    )
    assert parser.unparsed == {"malformed line": 1, "write": 1, "connect": 1}


def test_a_replaced_process_takes_its_threads_with_it() -> None:
    _, parser = parse(
        START
        + """
10 2.0 vfork() = 11
11 2.1 clone3({flags=CLONE_VM|CLONE_THREAD}, 88) = 12
10 2.2 vfork() = 11
12 2.3 unlink("/w/x") = 0
"""
    )
    assert parser.warnings == [
        "Process 11.1 was replaced without a visible exit.",
        "Process 12.1 appeared without a visible parent.",
    ]


def test_unreadable_and_empty_paths() -> None:
    events, parser = parse(
        START
        + """
10 2.0 open(NULL, O_RDONLY) = -1 EFAULT (Bad address)
10 2.1 openat(AT_FDCWD</w>, 0x7ffe12, O_RDONLY) = -1 EFAULT (Bad address)
10 2.2 execve("/bin/x", NULL, NULL) = -1 EFAULT (Bad address)
10 2.3 execveat(5</bin/tool>, "", ["tool", "a"], 0x7f /* 3 vars */, AT_EMPTY_PATH) = 0
10 2.4 execveat(6</opt>, "bin/b", ["b"], 0x7f /* 3 vars */, 0) = 0
10 2.5 execve("./c", ["c"], 0x7f /* 3 vars */) = 0
"""
    )
    assert [e.path for e in of_type(events, "file_open")] == [None, None]
    assert [(e.exe, e.argv) for e in of_type(events, "exec")][1:] == [
        *(("/bin/x", ()), ("/bin/tool", ("tool", "a")), ("/opt/bin/b", ("b",)), ("/w/c", ("c",)))
    ]
    assert not parser.unparsed


def test_paths_are_tidied_so_that_tricks_do_not_hide_them() -> None:
    events, _ = parse(
        START
        + """
10 2.0 openat(AT_FDCWD</w>, "//etc/shadow", O_RDONLY) = 3
10 2.1 openat(AT_FDCWD</w>, "/tmp/../etc/./shadow", O_RDONLY) = 3
10 2.2 openat(AT_FDCWD</w>, "../etc//shadow", O_RDONLY) = 3
"""
    )
    assert {e.path for e in of_type(events, "file_open")} == {"/etc/shadow"}


def test_working_directory_is_learned_from_the_calls_themselves() -> None:
    events, _ = parse(
        START
        + """
99 2.0 openat(AT_FDCWD</found>, "a", O_RDONLY) = 3
99 2.1 unlink("b") = 0
10 2.2 openat(AT_FDCWD, "c", O_RDONLY) = 3
"""
    )
    assert [e.path for e in events if e.path] == ["/w/c", "/found/a", "/found/b"]


def paths(text: str) -> list[tuple[str, str | None, str | None, str | None]]:
    events, parser = parse(START + text)
    assert not parser.unparsed
    return [(e.type, e.path, e.real_path, e.to_path) for e in events if e.path]


def test_a_path_through_an_open_folder_is_written_as_the_folders_own() -> None:
    # How Claude Code 2.1.357 writes a file, copied from strace.
    found = paths("""
10 2.0 openat(AT_FDCWD</w>, "/w", O_RDONLY|O_CLOEXEC|O_PATH|O_DIRECTORY) = 12</w>
10 2.1 openat(AT_FDCWD</w>, "/proc/self/fd/12/n.txt", O_RDONLY) = -1 ENOENT (No such file)
10 2.2 openat(AT_FDCWD</w>, "/proc/self/fd/12/n.txt.tmp", O_WRONLY|O_CREAT, 0666) = 15</w/n.txt.tmp>
10 2.3 rename("/proc/self/fd/12/n.txt.tmp", "/proc/self/fd/12/n.txt") = 0
""")
    assert found == [
        ("file_open", "/w", None, None),
        ("file_open", "/w/n.txt", None, None),
        ("file_write", "/w/n.txt.tmp", None, None),
        ("file_rename", "/w/n.txt.tmp", None, "/w/n.txt"),
    ]


def test_an_open_folder_is_known_by_all_its_names_and_in_children() -> None:
    found = paths("""
10 2.0 openat(AT_FDCWD</w>, "d", O_RDONLY|O_DIRECTORY) = 3</w/d>
10 2.1 unlink("/dev/fd/3/a") = 0
10 2.2 unlink("/proc/10/fd/3/b") = 0
10 2.3 unlink("/proc/thread-self/fd/3/../c") = 0
10 2.4 clone(child_stack=NULL, flags=SIGCHLD) = 11
11 2.5 unlink("/proc/self/fd/3/e") = 0
11 2.6 linkat(AT_FDCWD</w>, "/proc/self/fd/3/f", AT_FDCWD</w>, "g", 0) = 0
""")
    assert [p for _, p, _, _ in found[1:]] == ["/w/d/a", "/w/d/b", "/w/c", "/w/d/e", "/w/d/f"]


def test_a_folder_we_cannot_be_sure_of_is_left_as_the_program_wrote_it() -> None:
    found = paths("""
10 2.0 openat(AT_FDCWD</w>, "d", O_RDONLY|O_DIRECTORY) = 3</w/d>
10 2.1 unlink("/proc/99/fd/3/a") = 0
10 2.2 unlink("/proc/self/fd/4/a") = 0
10 2.3 socket(AF_UNIX, SOCK_STREAM, 0) = 3<UNIX-STREAM:[1]>
10 2.4 unlink("/proc/self/fd/3/a") = -1 ENOTDIR (Not a directory)
10 2.5 openat(AT_FDCWD</w>, "d", O_RDONLY|O_DIRECTORY) = 5</w/d>
10 2.6 execve("/bin/x", ["x"], 0x7f /* 3 vars */) = 0
10 2.7 unlink("/proc/self/fd/5/a") = -1 ENOENT (No such file or directory)
""")
    left = [p for kind, p, _, _ in found if kind == "file_delete"]
    assert left == ["/proc/99/fd/3/a", *(f"/proc/self/fd/{n}/a" for n in (4, 3, 5))]


def test_what_was_really_opened_corrects_a_reused_number() -> None:
    # Number 3 was closed and copied from another folder in between, which is not recorded.
    found = paths("""
10 2.0 openat(AT_FDCWD</w>, "d", O_RDONLY|O_DIRECTORY) = 3</w/d>
10 2.1 openat(AT_FDCWD</w>, "/proc/self/fd/3/a.tmp", O_WRONLY|O_CREAT, 0666) = 4</w/other/a.tmp>
10 2.2 rename("/proc/self/fd/3/a.tmp", "/proc/self/fd/3/a") = 0
10 2.3 openat(AT_FDCWD</w>, "/proc/self/fd/3/link", O_RDONLY) = 5</w/elsewhere>
""")
    assert found[1:] == [
        ("file_write", "/w/other/a.tmp", None, None),
        ("file_rename", "/w/other/a.tmp", None, "/w/other/a"),
        ("file_open", "/w/other/link", "/w/elsewhere", None),
    ]


def test_impossible_escape_is_not_a_crash() -> None:
    events, _ = parse(START + r'10 2.0 unlink("/w/\777") = 0' + "\n")
    assert of_type(events, "file_delete")[0].path == "/w/\udcff"


def test_links_show_what_they_lead_to() -> None:
    events, parser = parse(
        START
        + """
10 2.0 link(".env", "notes") = 0
10 2.1 linkat(AT_FDCWD</w>, ".env", 5</tmp>, "x", 0) = 0
10 2.2 symlink("../.env", "sub/plain") = 0
10 2.3 symlink("/etc/shadow", "/tmp/y") = 0
10 2.4 symlinkat("a", 5</tmp>, "z") = 0
10 2.5 link("gone", "never") = -1 ENOENT (No such file or directory)
"""
    )
    assert [(e.to_path, e.path, e.ok) for e in of_type(events, "file_link")] == [
        ("/w/notes", "/w/.env", True),
        ("/tmp/x", "/w/.env", True),
        ("/w/sub/plain", "/w/.env", True),
        ("/tmp/y", "/etc/shadow", True),
        ("/tmp/z", "/tmp/a", True),
        ("/w/never", "/w/gone", False),
    ]
    assert not parser.unparsed


def test_only_a_clean_exit_is_ok() -> None:
    script = "10 2.0 vfork() = 11\n11 2.1 +++ exited with %s +++\n"
    for code, ok in (("0", True), ("1", False)):
        (ended,) = of_type(parse(START + script % code)[0], "process_exit")
        assert (ended.exit_code, ended.ok) == (int(code), ok)


def test_values_strace_could_not_read() -> None:
    events, parser = parse(
        START
        + """
10 2.0 symlink("a", 0x7ffc) = -1 EFAULT (Bad address)
10 2.1 connect(3<socket:[1]>, {???}, 16) = -1 EINVAL (Invalid argument)
10 2.2 execve("/bin/a", ["a", "long"...], 0x7f /* 3 vars */) = 0
"""
    )
    (link,) = of_type(events, "file_link")
    assert (link.path, link.to_path) == ("a", None)
    assert parser.unparsed == {"connect": 1}
    assert of_type(events, "exec")[-1].argv == ("a", "long...")


def test_a_process_killed_before_it_did_anything() -> None:
    # Seen on a busy machine. The number is not a call. It happens to be the process's own ID.
    events, parser = parse(
        START
        + """
10 2.0 clone(child_stack=NULL, flags=SIGCHLD, child_tidptr=0x7f) = 18350 <0.000089>
18350 2.1 syscall_0x47ae(0x1200000, 0, 0, 0x7f49c6f70a10, 0, 0x7 <unfinished ...>
18350 2.2 +++ killed by SIGKILL +++
10 2.3 syscall_0x999(0, 0, 0) = 0 <0.000001>
"""
    )
    assert [e.type for e in events] == ["exec", "process_start", "process_exit"]
    assert parser.unparsed == {
        "syscall_0x999": 1
    }  # but one that returned is a mystery worth telling


def test_a_clock_that_is_set_back_is_reported_once_with_the_size() -> None:
    events, parser = parse(
        START
        + """
10 100.0 vfork( <unfinished ...>
11 100.2 unlink("/w/a") = 0 <0.000100>
10 100.3 <... vfork resumed>) = 11 <0.300000>
10 97.5 unlink("/w/b") = 0 <0.000100>
11 97.4995 +++ exited with 0 +++
10 97.0 +++ exited with 0 +++
"""
    )
    (warning,) = parser.warnings
    assert "clock was set back during the recording, by up to 2.800 s" in warning
    assert [e.time for e in of_type(events, "file_delete")] == [100.2, 97.5]


def test_lines_held_back_are_not_a_clock_that_is_set_back() -> None:
    _, parser = parse(
        START
        + """
10 2.0 vfork( <unfinished ...>
11 2.1 unlink("/w/a") = 0
10 9.0 <... vfork resumed>) = 11
12 9.1 unlink("/w/b") = 0
10 20.0 +++ exited with 0 +++
"""
    )
    assert parser.warnings == ["Process 12.1 appeared without a visible parent."]


def test_even_a_small_step_back_is_reported() -> None:
    _, parser = parse(START + '10 2.0 unlink("a") = 0\n10 1.98 unlink("b") = 0\n')
    assert "by up to 0.020 s" in parser.warnings[0]


def test_udp_is_told_apart_because_connecting_it_contacts_nobody() -> None:
    events, parser = parse(
        START
        + f"""
10 2.0 socket(AF_INET, SOCK_DGRAM|SOCK_CLOEXEC, IPPROTO_IP) = 3<socket:[1]> <0.000020>
10 2.1 connect(3<socket:[1]>, {V4 % (443, "10.0.0.1")}, 16) = 0 <0.000020>
10 2.2 socket(AF_INET6, SOCK_STREAM|SOCK_CLOEXEC|SOCK_NONBLOCK, IPPROTO_TCP) = 4<socket:[2]>
10 2.3 connect(4<socket:[2]>, {V4 % (443, "10.0.0.2")}, 16) = 0
10 2.4 socket(AF_UNIX, SOCK_DGRAM|SOCK_CLOEXEC, 0) = 5<socket:[3]>
10 2.5 connect(5<socket:[3]>, {{sa_family=AF_UNIX, sun_path="/dev/log"}}, 110) = 0
10 2.6 socket(AF_INET, SOCK_DGRAM, IPPROTO_IP) = -1 EMFILE (Too many open files)
10 2.7 connect(9, {V4 % (443, "10.0.0.3")}, 16) = 0
"""
    )
    assert [e.transport for e in of_type(events, "connect")] == ["udp", None, None, None]
    assert not parser.unparsed
