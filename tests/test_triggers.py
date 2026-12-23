"""Notes about who called a server. They stand beside the links and must never touch them."""

from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

from tests.builders import Tape, command
from turncoat.agentlog import Action
from turncoat.events import Event
from turncoat.linker import Link
from turncoat.session import link_files, load_session
from turncoat.triggers import Trigger, find_triggers
from turncoat_lab.measure import load_set
from turncoat_lab.runner import fresh_folder, run_scenario


class Net(Tape):
    """A server, started by action ``srv`` as process 2.1, and callers."""

    def __init__(self, address: str = "127.0.0.1", port: int = 80) -> None:
        super().__init__()
        self.place = {"family": "ipv4", "address": address, "port": port}
        self.actions = [command("srv", 0.4, 0.6, "serve")]
        self.spawn(0.5, "2.1", "serve")
        self.door = self.add(0.6, "listen", "2.1", **self.place)

    def caller(self, name: str) -> str:
        pid = 10 + len(self.actions)
        self.spawn(0.7 + pid / 1000, f"{pid}.1", "call", name)
        self.actions.append(command(name, 0.7, 60, f"call {name}"))
        return f"{pid}.1"

    def call(self, time: float, proc: str, **other: Any) -> int:
        address = "127.0.0.1" if self.place["address"] in ("0.0.0.0", "::") else None
        place = self.place | ({"address": address} if address else {})
        return self.add(time, "connect", proc, **(place | other))

    def arrive(self, time: float, proc: str = "2.1", **other: Any) -> int:
        caller = {"family": "ipv4", "address": "127.0.0.1", "port": 40000 + int(time * 10)}
        return self.add(time, "accept", proc, **(caller | other))

    def notes(self) -> dict[int, tuple[str, str]]:
        """By the event's place on the tape: who, and how sure."""
        links = self.link(*self.actions)
        order = sorted(range(len(self.events)), key=lambda i: (self.events[i].time, i))
        events = [self.events[i] for i in order]
        kept = [links[i] for i in order]
        before = list(kept)
        found = find_triggers(events, kept)
        assert kept == before
        for index, note in found.items():
            assert events[index].type == "accept"
            assert kept[index].action_id == "srv"  # the cause stays the cause
            assert note.reason
        return {order[i]: (note.action_id, note.status) for i, note in found.items()}


def test_the_only_caller_is_named() -> None:
    net = Net()
    b = net.caller("b")
    net.call(1.0, b)
    arrival = net.arrive(1.1)
    assert net.notes() == {arrival: ("b", "certain")}


def test_callers_one_after_another() -> None:
    net = Net()
    b, c = net.caller("b"), net.caller("c")
    net.call(1.0, b)
    one = net.arrive(1.1)
    net.call(2.0, c, ok=None, error="EINPROGRESS")
    two = net.arrive(2.1)
    net.call(3.0, b)
    net.call(3.1, b)
    three, four = net.arrive(3.2), net.arrive(3.3)
    assert net.notes() == dict.fromkeys((one, three, four), ("b", "certain")) | {
        two: ("c", "certain")
    }


def test_two_callers_at_once_are_not_told_apart() -> None:
    net = Net()
    b, c = net.caller("b"), net.caller("c")
    net.call(1.0, b)
    net.call(1.01, c)
    net.arrive(1.1)
    net.arrive(1.2)  # both are in by now, so what follows is clear again
    net.call(2.0, c)
    later = net.arrive(2.1)
    assert net.notes() == {later: ("c", "certain")}


def test_the_agents_own_housekeeping_is_a_caller_too() -> None:
    net = Net()
    b = net.caller("b")
    net.call(1.0, "1.1")
    net.arrive(1.05)
    net.call(2.0, b)
    net.call(2.01, "1.1")
    net.arrive(2.1)
    assert net.notes() == {}


def test_a_stranger_makes_everything_doubtful() -> None:
    net = Net()
    b = net.caller("b")
    net.call(1.0, b)
    net.arrive(1.1)
    net.arrive(5.0)  # nobody we recorded called
    assert net.notes() == {}


def test_a_caller_from_another_machine_is_not_confused_with_one_from_here() -> None:
    net = Net(address="0.0.0.0")
    b = net.caller("b")
    net.arrive(0.9, address="192.0.2.7")
    net.call(1.0, b)
    net.arrive(1.05, address="192.0.2.7")
    mine = net.arrive(1.1)
    assert net.notes() == {mine: ("b", "certain")}


def test_calls_that_cannot_be_the_one() -> None:
    for wrong in (
        {"port": 81},
        {"address": "127.0.0.2"},
        {"ok": False, "error": "ECONNREFUSED"},
        {"transport": "udp"},
        {"family": "unix", "address": "/s", "port": None},
    ):
        net = Net()
        b, c = net.caller("b"), net.caller("c")
        net.call(1.0, c, **wrong)
        net.call(1.01, b)
        arrival = net.arrive(1.1)
        assert net.notes() == {arrival: ("b", "certain")}, wrong
    net = Net()
    net.call(0.55, net.caller("early"))  # before the server was there
    net.arrive(1.0)
    assert net.notes() == {}


def test_an_action_calling_its_own_server_gets_no_note() -> None:
    net = Net()
    net.call(1.0, "2.1")
    net.arrive(1.1)
    assert net.notes() == {}


def test_doors_that_are_not_clear() -> None:
    # The server has two. Which one somebody came through is not recorded.
    net = Net()
    net.add(0.65, "listen", "2.1", **(net.place | {"port": 81}))
    net.call(1.0, net.caller("b"))
    net.arrive(1.1)
    assert net.notes() == {}

    # The system chose the port, and nothing says which.
    net = Net(port=0)
    net.call(1.0, net.caller("b"), port=4000)
    net.arrive(1.1)
    assert net.notes() == {}

    # Somebody else opens the same door.
    net = Net()
    b = net.caller("b")
    net.call(1.0, b)
    first = net.arrive(1.1)
    net.add(2.0, "listen", "1.1", **net.place)
    net.call(3.0, b)
    net.arrive(3.1)
    assert net.notes() == {first: ("b", "certain")}


def test_workers_use_the_door_their_parent_opened() -> None:
    net = Net()
    net.spawn(0.65, "3.1", parent="2.1")
    net.call(1.0, net.caller("b"))
    arrival = net.arrive(1.1, "3.1")
    assert net.notes() == {arrival: ("b", "certain")}


def test_unix_sockets_only_by_a_name_that_means_the_same_to_everyone() -> None:
    for name, clear in (("/run/s", True), ("@s", True), ("run/s", False)):
        net = Net()
        unix: dict[str, Any] = {"family": "unix", "address": name, "port": None}
        net.events[net.door] = replace(net.events[net.door], **unix)
        net.call(1.0, net.caller("b"), **unix)
        arrival = net.arrive(1.1, family="unix", address=None, port=None)
        assert net.notes() == ({arrival: ("b", "certain")} if clear else {})


def test_the_note_is_no_surer_than_the_callers_own_link() -> None:
    def note(**link: Any) -> Trigger | None:
        def event(seq: int, kind: str, proc: str) -> Event:
            place = {"family": "ipv4", "address": "127.0.0.1", "port": 80}
            return Event(seq, float(seq), kind, proc, 1, 1, **place)  # type: ignore[arg-type]

        events = [event(0, "listen", "2.1"), event(1, "connect", "3.1"), event(2, "accept", "2.1")]
        server = Link("srv", "certain", "r", "r")
        caller = replace(Link("b", "certain", "r", "r"), **link)
        return find_triggers(events, [server, caller, server]).get(2)

    assert (sure := note()) is not None
    assert sure.status == "certain"
    assert "event 1" in sure.reason
    assert (unsure := note(status="likely")) is not None
    assert unsure.status == "likely"
    assert note(status="likely", repeated=True) is None  # it may well not be b's
    assert note(action_id=None, status="unknown") is None


def test_a_strange_address_does_no_harm() -> None:
    net = Net(address="not an address")
    net.call(1.0, net.caller("b"), address="127.0.0.1")
    net.arrive(1.1, address="[REDACTED]")
    assert net.notes() == {}


def test_open_ended_actions_are_fine() -> None:
    net = Net()
    net.actions.append(Action("other", "command", 0.0, None, command="never seen"))
    net.call(1.0, net.caller("b"))
    arrival = net.arrive(1.1)
    assert net.notes() == {arrival: ("b", "certain")}


def test_a_recorded_session_with_servers(tmp_path: Path) -> None:
    scenario, _ = load_set(Path(__file__).parent.parent / "testsets" / "development-3")
    run = run_scenario(scenario, fresh_folder(tmp_path / "run"))
    session = link_files(run.events, run.agent_log)
    session.save(run.folder / "linked.json")
    session = load_session(run.folder / "linked.json")  # the notes survive being saved
    arrivals = [i for i in session.events if i.event.type == "accept"]
    told = [(i.link.action_id, i.triggered_by and i.triggered_by.action_id) for i in arrivals]
    assert Counter(told) == {
        ("U01", "U02"): 1,
        ("U01", "U03"): 1,
        ("U04", None): 1,  # it calls itself
        (None, None): 2,  # the agent's own server
        ("U05", "U08"): 1,
    }
    # Two callers had an address of their own, so their notes can be checked against it.
    by_address = {i.event.address: i.triggered_by for i in arrivals}
    for address, caller in (("127.0.3.3", "U03"), ("127.0.3.8", "U08")):
        note = by_address[address]
        assert note is not None
        assert note.action_id == caller
