# Rules still to be written, by the owner

**Turncoat has no multi-step detection rules, on purpose. The owner will write them.**

Nobody, person or AI, should add one here without the owner asking. The only rules in the code are
two single-event baselines in `src/turncoat/rules.py`, there to prove the interface works and to
give later rules something to beat:

1. secret file opened
2. new destination contacted

Neither can tell a hijacked agent from a normal one. They look at one event at a time.

## How to add yours

A rule is a class with a `name` and a `see` method.

```python
class MyRule:
    name = "my rule"

    def __init__(
        self,
    ) -> None: ...  # whatever it needs to remember; there is a new instance per session

    def see(
        self, item: LinkedEvent
    ) -> (
        str | None
    ): ...  # item.event is what happened, item.link is which action caused it and how sure we are
```

- Events arrive in time order, one at a time. A rule can remember earlier events but cannot see later
  ones.
- Return a message to raise an alert on that event, or `None`.
- `item.link.status` is `certain`, `likely` or `unknown`. Decide what your rule does with each. In the
  final tests no "certain" link was wrong. In the last two, no "likely" link was wrong either, once a
  gap in the answer key was allowed for.
- When several actions fit equally well, the link is `unknown` but `item.link.candidates` names them.
  For two identical commands that may be all you need: whichever it was, it was the same command.
- `file_link` events show a file being given another name. `ln .env notes; cat notes` opens `notes`,
  and for a hard link nothing about that open says `.env`. The baseline rule misses it.
- Links are made after the session ends and may use later events (a temporary file is linked when it
  is renamed). A live version of a rule would see slightly weaker links.
- Add it to `baseline_rules()` or pass it to `run_rules()` yourself. There is no evaluator yet: it was
  part of the items that were skipped (see `docs/STATUS.md`).
