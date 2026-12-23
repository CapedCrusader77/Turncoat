# Morning report

> **Later on 23 December.** You chose to build only the Claude Code importer (item 7), with six additions, and not
> items 5 and 6. That is done: see "Item 7 and six additions" in STATUS. Point 1 under "Decide first" is settled.
> The numbers below are as they were in the morning.
>
> **One correction.** This report said that secrets in arguments are handled. That was too strong: with
> quotes around them, many were not. See "Trying to leak secrets" in RESULTS. It is fixed.

The 4-hour clock started at **20:22:28 on 22 December** and work ended at **00:22:41 on 23 December 2026** (UTC).

**In one line:** for a scripted stand-in agent, Turncoat now links 91% to 95% of events to the action that
caused them, and in twelve final tests it was never wrong when it said "certain". **No real agent has been
recorded, and nothing here detects unexpected behaviour.**

## Decide first

1. **Do you want the simulated sessions, the evaluator and the Claude Code importer** (Part 2, items 5 to
   7)? I skipped them because you said to if the target was still missed, and it was. Later versions meet
   it, but not the condition I had written down for bringing them back, and I did not move that afterwards.
2. **Is this the right meaning of "caused"?** If action A starts a server and action B calls it, what the
   server does belongs to A (DECISIONS 2).
3. **Will your agent's log contain the commands?** Without them almost nothing can be linked (DECISIONS 1).
4. **How far do you trust "likely"?** One of its rules was wrong 43% of the time, in cases made to be
   hard (DECISIONS 26). Read `docs/RULES_TODO.md` before writing rules.

GitHub made my branch, `claude/magical-wright-2qxgv2`, the default, because the repository was empty.

## Measured, all SIMULATED

Each final test was written after the linker was frozen, and run once. "Effects" counts only what each
action was meant to do, which is the harder number.

| Final test | Events linked (target 90%) | Effects linked | Wrong "certain" (limit 2%) |
|---|---|---|---|
| 1, simple shapes | 98.5% | 100% | 0 of 1,625 |
| 2, harder | **88.1%, missed** | 87.1% | 0 of 1,085 |
| 3 and 4, wrapped commands, long-lived shells | **76.8% and 84.7%, missed** | 80.6%, 85.1% | 0 of 2,394 |
| 5, 6 and 7, the same kinds, improved linker | 91.0%, 91.6%, 94.2% | 94.8%, 91.4%, 96.6% | 0 of 2,496 |
| 8 and 11, 80 random sessions | 95.1%, 94.2% | 96.1%, 95.5% | 0 of 47,055 |
| 9 and 10, servers | 90.8%, 92.1% | 87.7%, 93.2% | 0 of 676 |
| 12, 40 random sessions, **the final linker** | **95.2%** | 96.1% | **0 of 24,531** |

- The "certain" events rest on about 2,400 separate decisions. That supports "wrong less than about 1
  time in 800", no more.
- I wrote both the tests and the linker, and chose what to improve after seeing tests 3, 4 and 9.
- Recording makes most programs 1.4 to 2.5 times slower, connection-heavy ones 5 times, and file-heavy
  ones 7 to 18 times.
- On real builds and test programs it recorded exactly the processes, file opens, renames, deletes and
  connections that the kernel itself reported.

## What works
Recording, linking, and an HTML report with the evidence for every link. 526 tests pass from a fresh clone.
Clock errors, damaged files, secrets in arguments and simple tampering are handled.

## What failed or is missing
- Items 5 to 7, so **nothing is measured about detection**.
- **Blind spots:** UDP sent without connecting, work handed to Docker or cron, and possibly io_uring.
- Two identical commands started together can never be told apart. They stay "unknown".
- A determined agent on the same machine can still beat it. See "Known weaknesses" in DESIGN.
- I made mistakes and wrote them down in REVIEWS. Rounds 19 and 29 are about my own tools and claims,
  31 and 32 about connections that were reported wrongly until the last half hour.

## Try it

```bash
uv sync && uv run pytest
```

Then "Try it" in the README (two minutes). To start a rule of your own, copy `examples/my_rule.py`.

## Does the evidence support continuing?

**Yes, for one more step.** For a scripted agent that logs its commands, Turncoat can tell which action
caused what. Whether that holds for a real one is unknown. So next, record a few short real sessions in a
throwaway machine (docs/VM_GUIDE.md) and check them by hand, **before** writing rules on top.
