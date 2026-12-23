# Turncoat

Turncoat aims to detect hijacked AI coding agents by comparing what the agent logged with what the machine actually did.
**Detection is not built yet.** Today it works out which agent action caused each process, file access and connection.

This is an early experiment:

- **No real AI has been recorded.** Every result comes from a script in place of the AI, so it is SIMULATED.
- **The importer for Claude Code's hook logs is UNVERIFIED.** It works with the real Claude Code program and a scripted
  model, but has never seen a real session.
- **Linux only**, and programs run slower while recorded.

![The report, with one action opened](docs/report.png)

## Try it

You need Linux, Python 3.12, [uv](https://docs.astral.sh/uv/) and strace (`sudo apt install strace`; versions 5.16 to
6.16 were tried). From a copy of this repository, record the stand-in agent, link, and build the report:

```bash
uv sync
uv run turncoat record demo --label SIMULATED -- .venv/bin/python -m turncoat_lab.agent examples/session.json demo/agent.jsonl
uv run turncoat link demo
uv run turncoat report demo
```

It touches only the `demo` folder and tries one connection to your own machine. You should see something like this:

```
Recorded 406 events in demo/events.jsonl
7 actions, 406 events: 296 certain, 4 likely, 106 not linked. Saved demo/linked.json
3 alerts from the baseline rules. Saved demo/report.html
```

Open `demo/report.html` in a browser. It is one file and makes no network requests. The events that are not linked are
the agent starting up and its own housekeeping, which is right: no action caused them. `uv run turncoat summary demo`
says more. To run it again, delete `demo` first: recordings are never overwritten.

## How it works

1. **Record.** `turncoat record` runs the agent under `strace` and notes every process, file access and connection.
   Meanwhile the agent writes its own log of what it did.
2. **Link.** `turncoat link` compares the two and gives each event an action, or none, always with the reason.
   **Certain**: the evidence fits this action and no other in the log. **Likely**: something else could explain it.
   **Not linked**: no action fits, or several fit equally well.
3. **Report.** `turncoat report` writes one HTML page with the evidence for every link, and alerts from two very simple
   rules. An alert is not proof of anything.

To record something else, run `uv run turncoat record my-session -- your-program`. Linking also needs an action log
[in this format](docs/DESIGN.md#action-log-agentjsonl), or made from Claude Code's hooks by `turncoat import-claude`.
**Record a real agent only in a throwaway virtual machine**: follow [the guide](docs/VM_GUIDE.md).

## Main results

All SIMULATED. [RESULTS.md](docs/RESULTS.md) has the rest, good and bad.

- **Events linked: 90.8% to 95.2%** in the last nine final tests, each run once. The target is 90%. Three of the four
  tests before them missed it, the lowest with 76.8%.
- **Wrong "certain" links: 0 of 104,770** in all thirteen final tests. They rest on about 3,200 separate decisions, so
  do not read that as 1 in 100,000.
- **"Likely" is weaker.** One of its rules was wrong 43% of the time, in cases made to be hard.
- **Slowdown: usually 1.4 to 2.5 times**, about 5 times for work that does nothing but connect, and 7 to 18 times for
  work that does little but open files.

## Limits

- **It cannot recognise a hijack.** The rules for that [are not written](docs/WRITING_RULES.md).
- **It depends on the agent's log.** Without the commands in it, almost nothing can be linked.
- **Two identical commands started at the same moment** can never be told apart.
- **Some things are invisible to it**, including work handed to Docker or cron, and `io_uring`. A determined agent on the
  same machine can beat it. See [known weaknesses](docs/DESIGN.md#known-weaknesses).
- **Treat recordings as private.** They hold file names, program arguments and addresses, but never file contents,
  environment values or network data. Arguments that look like secrets are replaced by `[REDACTED]`, which will miss
  some. The agent's own log in the session folder is **not** redacted; the linked file and the report are.

## What is where

| | |
|---|---|
| `src/turncoat/` | The tool: recorder, linker, rules, report |
| `src/turncoat_lab/` | The stand-in agent, and the tools that measure |
| `tests/`, `testsets/` | Tests; simulated sessions with known answers, and [every saved result](testsets/results/README.md) |
| `examples/` | The demo, a rule to copy, the Claude Code hook configuration, a practice project |
| [docs/DESIGN.md](docs/DESIGN.md) | How it works in detail, file formats, known weaknesses |
| [docs/RESULTS.md](docs/RESULTS.md) | Everything measured |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Done, next and not planned |
| [docs/VM_GUIDE.md](docs/VM_GUIDE.md) | Recording a real agent safely |
| [docs/WRITING_RULES.md](docs/WRITING_RULES.md) | How to write a detection rule |
| [docs/DECISIONS.md](docs/DECISIONS.md), [docs/history/](docs/history/REVIEWS.md) | Choices and why; the review log |
| [CLAUDE.md](CLAUDE.md) | Rules for working on the code |

## License

[Apache-2.0](LICENSE)
