"""Who set a server to work? A note beside the link, which stays as it is.

What a server does belongs to the action that started it. If another action connects to that server,
the arrival gets a note naming that action. This only reads finished links and never changes one.

strace shows both ends of a connection, but nothing that says they are the same connection: the
server learns the caller's port, and the caller's own calls do not show it. So a note is made only
when every connection that could be the one arriving belongs to the same action. The note is on the
arrival alone: system calls cannot tell which of the server's later deeds were for that caller.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from ipaddress import ip_address

from turncoat.events import Event
from turncoat.linker import CERTAIN, LIKELY, Link


@dataclass(frozen=True, slots=True)
class Trigger:
    """The action whose connection this was, although another one is the cause."""

    action_id: str
    status: str  # as sure as we are that the connection was that action's
    reason: str


def find_triggers(events: Sequence[Event], links: Sequence[Link]) -> dict[int, Trigger]:
    """Notes for some of the ``accept`` events, by position. Events must be in time order."""
    parents = {e.proc: e.parent for e in events if e.type == "process_start"}
    listening: dict[str, list[int]] = defaultdict(list)  # by process
    for index, event in enumerate(events):
        if event.type == "listen" and event.ok is not False:
            listening[event.proc].append(index)

    arrivals: dict[int, list[int]] = defaultdict(list)  # by the event that opened the door
    for index, event in enumerate(events):
        if event.type == "accept" and links[index].action_id:
            # A worker uses a door its parent opened. With more than one, we cannot tell which.
            doors: list[int] = []
            process: str | None = event.proc
            while process:
                doors += [door for door in listening.get(process, []) if door < index]
                process = parents.get(process)
            if len(doors) == 1:
                arrivals[doors[0]].append(index)

    found: dict[int, Trigger] = {}
    for door, arrived in arrivals.items():
        found |= _match(events, links, door, arrived)
    return found


def _match(
    events: Sequence[Event], links: Sequence[Link], door: int, arrived: list[int]
) -> dict[int, Trigger]:
    """Pair the arrivals at one door with connections to it, or give up."""
    place = events[door]
    # Another program may open the same door later. What happens from then on is not clear.
    closed = next(
        (i for i in range(door + 1, len(events)) if _is_same_door(events[i], place)), len(events)
    )
    calls = [i for i in range(door, closed) if _leads_to(events[i], place)]
    found: dict[int, Trigger] = {}
    waiting: list[int] = []  # connections that may not have been let in yet
    let_in = 0  # how many of those were, when it was not clear which
    for index in arrived:
        if index >= closed:
            break
        if _is_from_elsewhere(events[index], place):
            continue
        while calls and calls[0] < index:
            waiting.append(calls.pop(0))
        if len(waiting) <= let_in:
            return {}  # somebody we did not record calls here too, so nothing is sure any more
        owners = {links[i].action_id for i in waiting}
        if len(owners) > 1:
            let_in += 1
            if let_in == len(waiting):
                waiting, let_in = [], 0
            continue
        owner = links[waiting[0]].action_id
        doubtful = any(links[i].status != CERTAIN for i in waiting)
        if (
            owner
            and owner != links[index].action_id
            and not any(links[i].repeated for i in waiting)
        ):
            numbers = ", ".join(str(events[i].seq) for i in waiting[:5])
            found[index] = Trigger(
                owner,
                LIKELY if doubtful else CERTAIN,
                f"{owner} connected to {_name(place)}, where this server was waiting (event "
                f"{numbers}). No other recorded connection could be the one that arrived here.",
            )
        waiting.pop(0)
    return found


def _name(event: Event) -> str:
    return f"{event.address}:{event.port}" if event.port else str(event.address)


def _kind_of_address(address: str | None) -> str:
    """Whether it is this machine only ("loopback"), all of its addresses ("any"), or neither."""
    try:
        parsed = ip_address(address or "")
    except ValueError:
        return ""
    return "loopback" if parsed.is_loopback else "any" if parsed.is_unspecified else ""


def _is_same_door(event: Event, place: Event) -> bool:
    return (
        event.type == "listen"
        and event.ok is not False
        and (event.family, event.port) == (place.family, place.port)
        and (event.address == place.address or place.family != "unix")
    )


def _leads_to(event: Event, place: Event) -> bool:
    if event.type != "connect" or event.transport or not place.address:
        return False
    # Recordings made before 23 December 2026 call a connection in progress a failed one.
    if event.ok is False and event.error not in ("EINPROGRESS", "EINTR"):
        return False
    if place.family == "unix":
        # A relative path may be another file for another program.
        return event.address == place.address and place.address.startswith(("/", "@"))
    if not place.port or event.port != place.port or not event.address:
        return False
    if event.address == place.address:
        return True
    # "Any address of this machine". Of those, only this one is sure to be this machine.
    kinds = _kind_of_address(place.address), _kind_of_address(event.address)
    return kinds == ("any", "loopback")


def _is_from_elsewhere(event: Event, place: Event) -> bool:
    """Whether the caller's address rules out every connection we recorded to this machine."""
    if place.family == "unix" or not event.address or not _kind_of_address(place.address):
        return False
    return _kind_of_address(event.address) != "loopback"
