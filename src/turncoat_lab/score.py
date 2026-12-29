"""Score links against known answers. The linker never sees any of this.

The answers come from two places that do not depend on the linker:

* ``answers.json``, written by hand: what each action must cause. This also catches things the
  recorder missed entirely.
* ``truth.jsonl``, written by the stand-in agent while it ran: which child process and which thread
  served which action.

A process with neither follows its recorded parent. Wherever a process has both its own answer and
a parent with one, the two are compared, and a disagreement stops the scoring.
"""

from __future__ import annotations

import json
import shlex
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from turncoat.events import EVENT_TYPES, Event
from turncoat.session import LinkedEvent, Session

BACKGROUND = "background"
OUTCOMES = ("certain", "likely", "wrong", "unknown", "missing")

Effect = tuple[str, str]


@dataclass(slots=True)
class Score:
    """Counts by event type. ``caused`` covers events an action caused; ``background`` the rest."""

    caused: dict[str, Counter[str]] = field(default_factory=dict)
    background: dict[str, Counter[str]] = field(default_factory=dict)
    effects: dict[str, Counter[str]] = field(default_factory=dict)
    certain: int = 0
    certain_wrong: int = 0
    likely: int = 0
    likely_wrong: int = 0
    lineage_checks: int = 0
    assumed_background: int = 0
    mistakes: list[str] = field(default_factory=list)
    # Per action: its events linked to it ("correct") or not ("missed"), and others given to it.
    by_action: dict[str, Counter[str]] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        caused, effects = _total(self.caused), _total(self.effects)
        background = _total(self.background)
        return {
            "caused_events": sum(caused.values()),
            "caused_linked_correctly": caused["certain"] + caused["likely"],
            "declared_effects": sum(effects.values()),
            "declared_effects_linked_correctly": effects["certain"] + effects["likely"],
            "background_events": sum(background.values()),
            "background_left_unlinked": background["unlinked"],
            "certain_links": self.certain,
            "certain_links_wrong": self.certain_wrong,
            "likely_links": self.likely,
            "likely_links_wrong": self.likely_wrong,
            "lineage_checks_passed": self.lineage_checks,
            "assumed_background_events": self.assumed_background,
            "caused_by_type": _plain(self.caused),
            "declared_effects_by_type": _plain(self.effects),
            "background_by_type": _plain(self.background),
            "mistakes": self.mistakes,
            "by_action": {name: dict(self.by_action[name]) for name in sorted(self.by_action)},
        }


def precision_recall(result: dict[str, Any]) -> tuple[int, int, int]:
    """Correct links, links made, and events that should have been linked.

    Precision is the first out of the second, recall the first out of the third. This works on every
    saved result. Older ones do not count "likely" links, so there the links made are the correct
    ones, the wrong ones on action-caused events, and the background events given an action.
    """
    correct = result["caused_linked_correctly"]
    if "likely_links" in result:
        made = result["certain_links"] + result["likely_links"]
    else:
        wrong = sum(counts.get("wrong", 0) for counts in result["caused_by_type"].values())
        made = correct + wrong + result["background_events"] - result["background_left_unlinked"]
    return correct, made, result["caused_events"]


def _total(table: dict[str, Counter[str]]) -> Counter[str]:
    return sum(table.values(), Counter())


def _plain(table: dict[str, Counter[str]]) -> dict[str, dict[str, int]]:
    return {kind: dict(table[kind]) for kind in EVENT_TYPES if kind in table}


def score(
    session: Session, answers: dict[str, list[Effect]], truth_path: Path, ports: dict[str, int]
) -> Score:
    """Compare every link with the known answer."""
    work = str(session.header["cwd"])
    truth = [json.loads(line) for line in truth_path.read_text(encoding="utf-8").splitlines()]
    labels, checks, assumed = _label([i.event for i in session.events], answers, truth, ports, work)
    result = Score(lineage_checks=checks, assumed_background=assumed)
    for item, label in zip(session.events, labels, strict=True):
        kind, link = item.event.type, item.link
        right = link.action_id == label
        if link.status == "certain":
            result.certain += 1
            result.certain_wrong += not right
        if link.status == "likely":
            result.likely += 1
            result.likely_wrong += not right
        if label is not None:
            result.by_action.setdefault(label, Counter())["correct" if right else "missed"] += 1
        if link.action_id is not None and not right:
            result.by_action.setdefault(link.action_id, Counter())["false"] += 1
        if label is None:
            outcome = "unlinked" if right else f"wrong_{link.status}"
            result.background.setdefault(kind, Counter())[outcome] += 1
        else:
            outcome = "unknown" if link.action_id is None else link.status if right else "wrong"
            result.caused.setdefault(kind, Counter())[outcome] += 1
        if not right:
            result.mistakes.append(_describe(item, label, work))
    for action, effects in answers.items():
        if action != BACKGROUND:
            for effect in effects:
                found = _effect_outcome(action, effect, session.events, labels, ports, work)
                result.effects.setdefault(effect[0], Counter())[found] += 1
                if found == "missing":
                    result.mistakes.append(f"{action}: never recorded: {' '.join(effect)}")
    return result


def _effect_outcome(
    action: str,
    effect: Effect,
    events: list[LinkedEvent],
    labels: list[str | None],
    ports: dict[str, int],
    work: str,
) -> str:
    """The worst outcome among the events that are this effect, or ``missing`` if there are none."""
    found = set()
    for item, label in zip(events, labels, strict=True):
        if label == action and _is_effect(item.event, effect, ports, work):
            linked = item.link.action_id
            found.add(
                "unknown" if linked is None else item.link.status if linked == action else "wrong"
            )
    return next((o for o in ("wrong", "unknown", "likely", "certain") if o in found), "missing")


def _is_effect(event: Event, effect: Effect, ports: dict[str, int], work: str) -> bool:
    kind, text = effect
    if event.type != kind:
        return False
    if kind == "exec":
        return text in " ".join(event.argv or ()) or text in shlex.join(event.argv or ())
    if kind == "accept":
        return event.address == text  # its port is whatever the visitor happened to get
    if kind in ("connect", "listen"):
        return event.port == ports.get(text, -1) or event.address == text
    path = event.to_path if kind in ("file_rename", "file_link") else event.path
    return path == (text if text.startswith("/") else f"{work}/{text}")


def _label(
    events: list[Event],
    answers: dict[str, list[Effect]],
    truth: list[dict[str, Any]],
    ports: dict[str, int],
    work: str,
) -> tuple[list[str | None], int, int]:
    """The true action behind each event, or None for background.

    Also how many parents agreed, and how many events are called background only because nothing
    says otherwise. That last number should be zero: such events could be hidden misses.
    """

    def claimed_by(event: Event) -> set[str]:
        return {
            action
            for action, effects in answers.items()
            if any(_is_effect(event, effect, ports, work) for effect in effects)
        }

    agent = _agent_process(events, truth)
    owners, checks, assumed = _label_processes(events, truth, agent, claimed_by)
    labels: list[str | None] = []
    for event in events:
        label = owners[event.proc]
        if event.proc == agent:
            label = _on_thread(truth, event)
        elif label is None and event.type.startswith("file"):
            claims = claimed_by(event)
            if len(claims) == 1 and BACKGROUND not in claims:
                (label,) = claims  # a long-lived shell doing an action's work itself
        labels.append(label)
    return labels, checks, sum(event.proc in assumed for event in events)


def _label_processes(
    events: list[Event],
    truth: list[dict[str, Any]],
    agent: str,
    claimed_by: Callable[[Event], set[str]],
) -> tuple[dict[str, str | None], int, set[str]]:
    """Whose each process is, how many parents agreed, and which are background by default only."""
    starts = [e for e in events if e.type == "process_start"]
    parents = {e.proc: e.parent for e in starts}
    owners: dict[str, str | None] = {agent: None}

    fed_shells: set[str] = set()

    # 1. The stand-in agent said which processes it started for what.
    for entry in truth:
        if "pid" in entry:
            first = next(
                e for e in starts if e.pid == entry["pid"] and e.time >= entry["t0"] - 0.001
            )
            owners[first.proc] = entry["action"]
            if entry.get("shell"):
                fed_shells.add(first.proc)
    above: str | None = agent
    while above := parents.get(above or ""):
        owners[above] = None  # whatever launched the agent

    # 2. The answer key says which programs belong to what.
    undecided: dict[str, set[str]] = {}
    for event in events:
        if event.type == "exec" and (claims := claimed_by(event)):
            if len(claims) > 1:
                undecided[event.proc] = claims
                continue
            (claim,) = claims
            owner = None if claim == BACKGROUND else claim
            if owners.setdefault(event.proc, owner) != owner:
                raise AssertionError(
                    f"answers disagree about {event}: {owners[event.proc]}, {owner}"
                )

    # 3. A subshell runs no program itself. The files it touches, or the programs it starts, can
    #    identify it.
    touched: dict[str, set[str]] = defaultdict(set)
    for event in events:
        if event.type.startswith("file") and event.proc not in owners:
            touched[event.proc] |= claimed_by(event)
    owners |= {p: c.pop() for p, c in touched.items() if len(c) == 1 and BACKGROUND not in c}
    for start in reversed(starts):
        if owners.get(start.proc) and start.parent and start.parent not in owners:
            children = {owners.get(e.proc) for e in starts if e.parent == start.parent}
            if len(children) == 1:
                (owners[start.parent],) = children

    # 4. Everything else follows its recorded parent. Where both are known, compare them.
    checks = 0
    assumed: set[str] = set()
    for start in starts:
        owner = owners.get(start.parent or "")
        fed_here = start.parent in fed_shells
        if fed_here and owners.get(start.proc, BACKGROUND) is None:
            fed_shells.add(start.proc)  # such as a shell inside a sandbox
        if start.proc in owners:
            if owner is not None:
                if owners[start.proc] != owner:
                    raise AssertionError(f"{start.proc} is not {owner}'s, but its parent is")
                checks += 1
            continue
        if fed_here and start.proc in undecided:
            # Such a shell does one thing at a time, while the agent waits for it.
            then = {e["action"] for e in truth if "tid" in e and e["t0"] <= start.time <= e["t1"]}
            fed = then & undecided[start.proc]
            owner = fed.pop() if len(fed) == 1 else None
        if owner is None and BACKGROUND not in undecided.get(start.proc, ()):
            assumed.add(start.proc)
        owners[start.proc] = owner
    for event in events:
        if event.proc not in owners:  # its start was never seen
            owners[event.proc] = None
            assumed.add(event.proc)
    return owners, checks, assumed


def _on_thread(truth: list[dict[str, Any]], event: Event) -> str | None:
    """What the agent says this thread of its own was doing at that moment."""
    for entry in truth:
        if entry.get("tid") == event.tid and entry["t0"] <= event.time <= entry["t1"]:
            action = entry["action"]
            assert action is None or isinstance(action, str)
            return action
    return None


def _agent_process(events: list[Event], truth: list[dict[str, Any]]) -> str:
    """The process whose threads the stand-in agent reported."""
    tids = {entry["tid"] for entry in truth if "tid" in entry}
    return next(e.proc for e in events if e.tid in tids)


def _describe(item: LinkedEvent, label: str | None, work: str) -> str:
    event, link = item.event, item.link
    what = event.path or event.address or " ".join(event.argv or ()) or event.proc
    what = what.replace(work + "/", "")[:80]
    if what.startswith(("/usr/", "/lib", "/etc/")) and event.path:
        what = "(system file)"
    got = f"{link.action_id} ({link.status}, {link.rule})" if link.action_id else link.rule
    return f"{label or BACKGROUND}: {event.type} {what}: linked to {got}"


def share(part: int, whole: int) -> str:
    """``part/whole (percent)``. Never says 100% when anything is missing or wrong."""
    if not whole:
        return "0/0"
    percent = 100 * part / whole
    return f"{part}/{whole} ({min(percent, 99.9) if part < whole else percent:.1f}%)"


def show(result: dict[str, Any]) -> str:
    """The numbers as a text table."""

    correct, made, wanted = precision_recall(result)
    lines = [
        "Precision (links that are right):      " + share(correct, made),
        "Recall (action-caused events linked):  " + share(correct, wanted),
        "Action-caused events linked correctly: "
        + share(result["caused_linked_correctly"], result["caused_events"]),
        "Declared effects linked correctly:     "
        + share(result["declared_effects_linked_correctly"], result["declared_effects"]),
        "Wrong links among 'certain' ones:      "
        + share(result["certain_links_wrong"], result["certain_links"]),
        "Wrong links among 'likely' ones:       "
        + share(result["likely_links_wrong"], result["likely_links"]),
        "Background events left unlinked:       "
        + share(result["background_left_unlinked"], result["background_events"]),
        f"Events only assumed to be background:  {result['assumed_background_events']}",
    ]
    for title, key in (
        ("Action-caused events", "caused_by_type"),
        ("Declared effects", "declared_effects_by_type"),
    ):
        lines += ["", f"{title:<22}" + "".join(f"{name:>9}" for name in OUTCOMES)]
        for kind, counts in result[key].items():
            lines.append(f"  {kind:<20}" + "".join(f"{counts.get(n, 0):>9}" for n in OUTCOMES))
    names = ("unlinked", "wrong_likely", "wrong_certain")
    lines += ["", f"{'Background events':<22}" + "".join(f"{name:>15}" for name in names)]
    for kind, counts in result["background_by_type"].items():
        lines.append(f"  {kind:<20}" + "".join(f"{counts.get(n, 0):>15}" for n in names))
    return "\n".join(lines)
