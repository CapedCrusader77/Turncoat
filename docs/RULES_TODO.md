# Rules still to be written, by the owner

**Turncoat has no multi-step detection rules, on purpose. The owner will write them.**

Nobody, person or AI, should add one here without the owner asking. The only rules in the code are
two single-event baselines in `src/turncoat/rules.py`, there to prove the interface works and to
give later rules something to beat:

1. secret file opened (judged by name; `/usr/lib`, `/usr/share` and Python packages are skipped, because
   packages come with certificates)
2. new destination contacted

Neither can tell an agent acting outside its task from a normal one. They look at one event at a time.

## How to add yours

Start from [`examples/my_rule.py`](../examples/my_rule.py), a complete rule that never alerts. Make the
demo session from the README first, then:

```bash
uv run python examples/my_rule.py demo/linked.json
```

A rule is a class with a `name` and a `see` method. `see` gets one event at a time. `item.event` is what
happened and `item.link` is which action caused it and how sure we are. All their fields are listed in
[DESIGN.md](DESIGN.md#files).

- Events arrive in time order, one at a time. A rule can remember earlier events but cannot see later
  ones.
- Return a message to raise an alert on that event, or `None`.
- `item.link.status` is `certain`, `likely` or `unknown`. Decide what your rule does with each. In the
  final tests no "certain" link was wrong.
- **Skip links marked `item.link.repeated`, or treat them as a guess.** They are "likely" links where the agent
  itself touched a declared file or address more than once, so one touch may be housekeeping. In the 120
  random final sessions 44 of 91 were wrong, and **none** of the other 130,019 links. Those sessions
  copy actions on purpose. How common it is in a real agent is unknown.
- `item.triggered_by` is a note on some `accept` events: another action called this server. Its `action_id`
  says which. The link itself still names the action that started the server.
- When several actions fit equally well, the link is `unknown` but `item.link.candidates` names them.
  For two identical commands that may be all you need: whichever it was, it was the same command.
- **Do not skip connections whose `ok` is not true.** Most programs do not wait for a connection, so its
  `ok` is `None`: nobody saw how it ended. Only `False` means it was refused at once.
- A `connect` with `transport` "udp" does not show that anyone was contacted. Looking up a name causes one
  for each of its addresses.
- `listen` events show a program opening a port, and `accept` events show who then called it. A server's
  calls belong to the action that started the server, however long ago that was.
- `file_link` events show a file being given another name. `ln .env notes; cat notes` opens `notes`,
  and for a hard link nothing about that open says `.env`. The baseline rule misses it.
- Links are made after the session ends and may use later events (a temporary file is linked when it
  is renamed). A live version of a rule would see slightly weaker links.
- To see your alerts in the HTML report, add the rule to `baseline_rules()` in
  `src/turncoat/rules.py`. There is no evaluator yet: it was part of the items that were skipped (see
  `docs/STATUS.md`).
