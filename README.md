# Turncoat

Turncoat works out which action of an AI coding agent caused each process, file access and network
connection on the machine. It compares the agent's own log with what `strace` saw. The aim is to spot
agents that have been hijacked: an agent whose log says one thing while the machine does another.

**This is an early experiment. Read these limits first.**

- **No real AI agent has been recorded.** Every result comes from a scripted stand-in agent.
- **It does not detect hijacks yet.** It links actions to activity and has two very simple alert
  rules. The rules that would recognise a hijack are not written.
- **It meets its own target, on simulated sessions.** The target is 90% of events linked. The last nine
  final tests, each run once, gave between 90.8% and 95.2%. Three of the four before them missed it.
  Two identical commands started at the same moment can never be told apart.
- **When it says "certain", it has been right**: 0 of 104,770 such links were wrong in the thirteen
  final tests. They rest on about 3,200 separate decisions, so do not read that as 1 in 100,000. The
  rest it calls "likely", which is weaker, or leaves unlinked. See [the results](docs/RESULTS.md).
- **There is an importer for Claude Code's hook logs, UNVERIFIED.** It was written from the official
  documentation and has never seen a real session. [The guide](docs/VM_GUIDE.md) shows how to try it safely.
- **Linux only**, and programs run slower while recorded: usually 1.4 to 2.5 times, about 5 times
  for work that does nothing but connect, and 7 to 18 times for work that does little but open files.
- **Some things are invisible to it**, including work handed to Docker or cron, and `io_uring`. See
  [known weaknesses](docs/DESIGN.md#known-weaknesses).

## Try it

You need Linux, Python 3.12, [uv](https://docs.astral.sh/uv/) and strace (`sudo apt install strace`;
versions 5.16 to 6.16 were tried).
From a copy of this repository:

```bash
uv sync
```

Record the stand-in agent working through a short script. It touches only the `demo` folder and tries
one connection to your own machine.

```bash
uv run turncoat record demo --label SIMULATED -- .venv/bin/python -m turncoat_lab.agent examples/session.json demo/agent.jsonl
```

Link what happened to the agent's log, then build the report.

```bash
uv run turncoat link demo
```

```bash
uv run turncoat report demo
```

You should see something like this:

```
Recorded 462 events in demo/events.jsonl
7 actions, 462 events: 300 certain, 4 likely, 158 not linked. Saved demo/linked.json
3 alerts from the baseline rules. Saved demo/report.html
```

For a summary, including why events were not linked and what the agent's log lacks:

```bash
uv run turncoat summary demo
```

Open `demo/report.html` in a browser. It is one file and makes no network requests.

![The report, with one action opened](docs/report.png)

Action `a5` started a background command and finished at once. The file that command wrote a second
later is still linked to `a5`. The 158 events that were not linked are the agent starting up and its
own housekeeping, which is right: no action caused them.

To run it again, delete the `demo` folder first. Recordings are never overwritten.

## What the words mean

- **certain**: the evidence fits this action and no other action in the log.
- **likely**: the evidence points to this action, but something else could explain it.
- **not linked**: no action fits, or several fit equally well. The report says which.

Open a row in the report to read the evidence for each link.

## Recording your own program

```bash
uv run turncoat record my-session -- your-program --its-options
```

`turncoat link` needs an action log in [this format](docs/DESIGN.md#action-log-agentjsonl), at
`my-session/agent.jsonl` or given with `--agent-log`. For Claude Code, `turncoat import-claude` makes
that log from the agent's hook log. It is UNVERIFIED on real sessions. To record a real agent, use a
throwaway virtual machine and follow [the guide](docs/VM_GUIDE.md).

## Privacy

Recordings hold file names, program arguments and addresses. They never hold file contents,
environment values or network data. Arguments that look like secrets are replaced by `[REDACTED]`, but
this works by pattern and will miss some, so treat recordings as private. Only your user can open the
session folder. The agent's own log in it is **not** redacted; the linked file and the report are.

## More

| | |
|---|---|
| [docs/DESIGN.md](docs/DESIGN.md) | How it works, file formats, weaknesses |
| [docs/RESULTS.md](docs/RESULTS.md) | Measurements, good and bad |
| [docs/RULES_TODO.md](docs/RULES_TODO.md) | How to write a detection rule |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Choices made and why |
| [CLAUDE.md](CLAUDE.md) | Rules for working on the code |
