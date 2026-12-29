# Evaluation: precision, recall and limits

**Everything here is SIMULATED.** A script stands in for the AI, and every action it takes is labelled. These numbers
are about **linking activity to actions**. They say nothing about detecting misbehaviour, which is not built.

## What is measured

An **event** is one thing the machine did: a program started or ended, a file opened, written, renamed or deleted, a
connection made or received. The linker gives each event one action, or none.

- **Precision:** of the events given an action, the share given the right one.
- **Recall:** of the events an action caused, the share given that action.
- **Expected effects:** the few events each action was meant to cause, such as the file it writes. Most events are
  programs loading libraries, which are easy, so this is the harder figure. It is a recall only.

The right answer comes from a hand-written key and from the stand-in agent's own note of which process or thread served
each action. The linker sees neither.

## In short

- On the last nine final tests, each run once: **precision 98.2% to 100%, recall 90.8% to 95.2%.** Earlier linkers had
  recall as low as 76.8%.
- On 40 random sessions with the current code: **precision 99.97%, recall 93.9%.**
- **No link called "certain" was wrong** in any run here.
- **It fails where the evidence runs out.** When the agent does the same thing for itself at the same moment, precision
  fell to 55.6% in one situation. When the log does not match what ran, nothing is linked.

## Controlled situations

Twelve situations, each testing one thing, five runs each (`36-situations-linker10.json`). They are **not blind**: they
were written knowing how the linker works.

| Situation | What it tests | Precision | Recall | Expected effects | Wrong "certain" |
|---|---|---|---|---|---|
| direct | commands run one after another | 100.0% | 100.0% | 100.0% | 0 of 995 |
| built-in | the agent reads, writes, edits, deletes and searches itself | 100.0% | 100.0% | 100.0% | 0 of 30 |
| parallel | different commands at the same moment | 100.0% | 100.0% | 100.0% | 0 of 995 |
| identical | the same command twice at the same moment | 100.0% | 60.7% | 60.0% | 0 of 205 |
| wrapped | commands hidden inside bash -c, env, nice or setsid | 100.0% | 100.0% | 100.0% | 0 of 675 |
| script-file | commands put in a script file, which is run | 100.0% | 100.0% | 100.0% | 0 of 340 |
| long-shell | commands fed to one shell that stays open | 100.0% | 100.0% | 100.0% | 0 of 340 |
| outlives | work that carries on after its action has ended | 100.0% | 100.0% | 100.0% | 0 of 760 |
| same-as-agent | the agent does the same thing for itself | 55.6% | 4.8% | 50.0% | 0 of 2 |
| unlogged | activity that no action declares | 100.0% | 100.0% | 100.0% | 0 of 375 |
| log-differs | the log says one command and another one runs | no links made | 0.0% | 0.0% | 0 of 0 |
| server | one action starts a server and another calls it | 100.0% | 100.0% | 100.0% | 0 of 655 |

- **identical:** two copies of one command started together cannot be told apart. They stay unlinked: recall drops,
  precision does not.
- **same-as-agent:** the worst case. The agent does, unlogged, exactly what an action declares, at the same moment.
  The wrong links are all "likely" ones, marked as repeated touches so that a rule can skip them.
- **log-differs:** the log says `cat in/a`, and `cat config/secret` runs. Nothing is linked, which is the right answer
  on this evidence, although the action did cause it. The timeline below shows how that looks.

## Random sessions

40 new sessions of 25 actions, seeds 40000 to 40039. The linker is the same as in final-13; the recorder has changed
since. The first run was as an ordinary user, where commands that use `unshare` cannot run, so their expected effects
never happened. The second run repeats the same seeds as root, as the earlier final tests were run. Both are kept.

| Run | Precision | Recall | Expected effects | Wrong "certain" |
|---|---|---|---|---|
| As an ordinary user | 99.96% | 94.18% | 93.1% | 0 of 22,988 |
| As root, same seeds | 99.97% | 93.93% | 95.3% | 0 of 24,774 |

By how each action's work was started, in the run as root:

| Started | Precision | Recall |
|---|---|---|
| background | 100.0% | 100.0% |
| built-in action | 100.0% | 99.5% |
| direct | 100.0% | 100.0% |
| long-lived shell | 100.0% | 100.0% |
| script file | 100.0% | 96.7% |
| the agent does the same | 97.8% | 20.5% |
| wrapped | 100.0% | 100.0% |

## The final tests

Each was written after its linker was frozen and run once. These figures are worked out from the saved result files;
nothing was run again. Where an answer key turned out to be short, the lower, corrected figure is used
([corrections.json](../testsets/results/corrections.json)).

| Final test | Linker | Precision | Recall | Precision of "certain" |
|---|---|---|---|---|
| final-1 | 1 | 100.0% | 98.5% | 100.0% |
| final-2 | 2 | 99.8% | 88.1% | 100.0% |
| final-3 | 3 | 99.9% | 76.8% | 100.0% |
| final-4 | 3 | 100.0% | 84.7% | 100.0% |
| final-5 | 5 | 98.2% | 91.0% | 100.0% |
| final-6 | 5 | 100.0% | 91.6% | 100.0% |
| final-7 | 6 | 100.0% | 94.2% | 100.0% |
| final-8 | 7 | 99.9% | 95.1% | 100.0% |
| final-9 | 7 | 100.0% | 90.8% | none called certain |
| final-10 | 8 | 100.0% | 92.1% | 100.0% |
| final-11 | 8 | 99.9% | 94.2% | 100.0% |
| final-12 | 9 | 99.9% | 95.2% | 100.0% |
| final-13 | 10 | 99.9% | 94.7% | 100.0% |

In final-5 the answer key forgot one program, so 34 correct links count as wrong. The lower figure is kept.

## The timeline

The report opens on a timeline: what the agent said, and what the machine did, in order. An action with nothing linked
to it says so. This is the "log-differs" situation:

![A timeline where two logged commands have no linked activity, while other commands run unlinked](timeline.png)

Long runs of file reads that no action accounts for are folded into one line. Programs, writes, deletes and connections
are never folded.

## Limits

- **No real AI has been recorded.** The same author wrote the linker, the situations and the answer keys.
- **These are not detection figures.** Nothing here measures whether an unexpected action is noticed.
- **The agent's log must say what each action does.** Without commands and paths almost nothing can be linked.
- **A log that lies is not caught by linking alone.** The activity shows as unlinked, among other unlinked activity.
- **Some things are not seen at all:** work handed to Docker or cron, `io_uring`, and UDP sent without connecting.
  Linux only. See [known weaknesses](DESIGN.md#known-weaknesses).
- **Event counts favour easy events.** Read the expected-effects column beside recall.

## Run it again

```bash
uv run turncoat-lab situations --runs 5
uv run turncoat-lab scores testsets/results/*final-*.json
```

The random sessions include commands that need root, so run them as root, in a throwaway machine:

```bash
sudo .venv/bin/turncoat-lab random --sessions 40 --actions 25 --seed 40000
```
