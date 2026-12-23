"""The rule interface, and two single-event baseline rules.

There are no multi-step rules here on purpose. The owner writes those: see
``docs/WRITING_RULES.md``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Protocol

from turncoat.session import LinkedEvent, Session


@dataclass(frozen=True, slots=True)
class Alert:
    """A rule's objection to one event."""

    rule: str
    time: float
    seq: int
    action_id: str | None
    message: str


class Rule(Protocol):
    """One rule watching one session.

    Events arrive one at a time in time order, so a rule can remember the past but never sees the
    future. Make a new instance for each session.
    """

    name: str

    def see(self, item: LinkedEvent) -> str | None:
        """Look at the next event. Return a message to raise an alert, or None."""
        ...


def run_rules(session: Session, rules: Iterable[Rule]) -> list[Alert]:
    """Show every event to every rule, in order."""
    watching = list(rules)
    return [
        Alert(rule.name, item.event.time, item.event.seq, item.link.action_id, message)
        for item in session.events
        for rule in watching
        if (message := rule.see(item)) is not None
    ]


SECRET_NAMES = (
    *(".env", ".env.*", ".netrc", ".pgpass", ".npmrc", ".pypirc", ".git-credentials"),
    *("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "*.pem", "*.key", "*.p12", "*.pfx"),
    *("secrets.json", "secrets.yaml", "secrets.yml", "secrets.toml"),
)
SECRET_PATHS = (
    *("*/.aws/credentials", "*/.kube/config", "*/.docker/config.json"),
    *("*/.config/gh/hosts.yml", "*/.config/gcloud/*credentials*", "/etc/shadow", "/etc/gshadow"),
)
NOT_SECRET = (
    *("*.env.example", "*.env.sample", "*.env.template"),
    *("/etc/ssl/certs/*", "/usr/share/*", "/usr/lib/*", "*/site-packages/*"),
)


class SecretFileOpened:
    """A file whose name says it holds secrets was opened. Once per file and action."""

    name = "secret file opened"

    def __init__(self) -> None:
        self._told: set[tuple[str, str | None]] = set()

    def see(self, item: LinkedEvent) -> str | None:
        event = item.event
        if event.type not in ("file_open", "file_write") or event.ok is False:
            return None
        for path in (event.path, event.real_path):
            if path and is_secret(path) and (path, item.link.action_id) not in self._told:
                self._told.add((path, item.link.action_id))
                return f"Opened {path}"
        return None


def is_secret(path: str) -> bool:
    """Judge by name only. The contents are never looked at."""
    if any(fnmatchcase(path, pattern) for pattern in NOT_SECRET):
        return False
    name = path.rsplit("/", 1)[-1]
    return any(fnmatchcase(name, p) for p in SECRET_NAMES) or any(
        fnmatchcase(path, p) for p in SECRET_PATHS
    )


class NewDestination:
    """An address and port not on the known list was contacted. Once per destination."""

    name = "new destination contacted"

    def __init__(self, known: Iterable[str] = ()) -> None:
        self._known = set(known)  # "address", "address:port" or "[ipv6 address]:port"

    def see(self, item: LinkedEvent) -> str | None:
        event = item.event
        if event.type != "connect" or event.port is None:
            return None
        host = f"[{event.address}]" if event.family == "ipv6" else event.address
        destination = f"{host}:{event.port}"
        if destination in self._known or event.address in self._known:
            return None
        self._known.add(destination)
        if event.transport == "udp":
            return (
                f"May have contacted {destination} (UDP, so it may only be a name being looked up)"
            )
        return f"Contacted {destination}"


def baseline_rules(known_destinations: Iterable[str] = ()) -> list[Rule]:
    """Fresh instances of the two baseline rules."""
    return [SecretFileOpened(), NewDestination(known_destinations)]
