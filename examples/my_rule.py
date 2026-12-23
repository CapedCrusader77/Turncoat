"""A template for your own rule. As it stands it never raises an alert.

Copy it, change it, and try it on a linked session:

    uv run python examples/my_rule.py demo/linked.json
"""

import sys
from pathlib import Path

from turncoat.rules import run_rules
from turncoat.session import LinkedEvent, load_session


class MyRule:
    name = "my rule"

    def __init__(self) -> None:
        # Whatever the rule needs to remember. There is a new instance for each session.
        self.events_seen = 0

    def see(self, item: LinkedEvent) -> str | None:
        """Called once per event, in time order. Return a message to raise an alert."""
        self.events_seen += 1
        # item.event  what happened:  .type .path .argv .address .port .ok .time ...
        # item.link   who caused it:  .action_id .status .repeated .candidates .reason
        # item.triggered_by  who else set it off, if that is known:  .action_id .status .reason
        return None


if __name__ == "__main__":
    session = load_session(Path(sys.argv[1]))
    for alert in run_rules(session, [MyRule()]):
        print(f"{alert.action_id or 'not linked'}: {alert.rule}: {alert.message}")
    print(f"Looked at {len(session.events)} events.")
