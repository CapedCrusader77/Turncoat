# Measured results

Everything here is **SIMULATED**: a scripted stand-in agent on one cloud VM. No real agent has been
recorded. Raw numbers are in `testsets/results/`.

**Targets:** at least 90% of action-caused events linked correctly; at most 2% of "certain" links
wrong. Unknown counts as not linked.

**Two ways of counting.** *Action-caused events* counts every recorded event, and most of those are
programs loading system libraries, which are easy. *Declared effects* counts only what the answer key
says each action must do. It is the harder and more useful number, and it also counts things the
recorder missed.

## Linker 1 (`6ce3523`)

| Set | Actions | Caused events linked | Declared effects linked | Wrong "certain" links | Background left alone |
|---|---|---|---|---|---|
| development | 40 | 1128/1336 (84.4%) **misses target** | 66/76 (86.8%) | 1/939 (0.1%) | 4622/4623 |
| final-1, run once | 35 | 1747/1773 (98.5%) | 93/93 (100%) | 0/1625 (0.0%) | 421/421 |

The final set scored higher because it is easier, not because the linker is better than development
suggests. Development includes pairs of identical commands started at the same moment, and two reads
of one file at once. Those cannot be told apart from the available evidence, so the linker says
unknown. The final set has nothing like that.

### Every development mistake, traced to a cause

| Cause | Events | What was done |
|---|---|---|
| The agent opens `/dev/null` for a process it is about to start | 26 missed | Fixed: linked when the same thread's next act is that fork |
| Work done by a long-lived shell the agent feeds commands to | 36 missed | Fixed: linked when exactly one running command is otherwise unaccounted for |
| Housekeeping on another thread opened the action's own file | 1 wrong "certain" | Fixed: several threads on one target makes it "likely" |
| Two identical commands started in the same millisecond | 144 missed | **Impossible from this evidence.** The linker names both candidates and says unknown |
| Two reads of one file in the same millisecond | 2 missed | **Impossible**, same reason |

## Linker 2 (`9e1f280`)

| Set | Actions | Caused events linked | Declared effects linked | Wrong "certain" links | Background left alone |
|---|---|---|---|---|---|
| development | 40 | 1188/1336 (88.9%) **misses target** | 70/76 (92.1%) | 0/937 (0.0%) | 4588/4589 |
| final-2, run once | 36 | 1398/1587 (88.1%) **misses target** | 81/93 (87.1%) | 0/1085 (0.0%) | 2413/2416 |

Final set 2 was written to be as hard as development: it has identical twins, housekeeping on an
action's own target, and an edit overlapping a read. It misses the 90% target. Of its 189 missed
events, 146 belong to one pair of identical simultaneous commands. Another 39 were done by the
long-lived shell within a millisecond of the agent's next command.

The 2% limit on wrong "certain" links holds everywhere.

## Recording slowdown

Ten rounds, random order, on a 4-CPU cloud VM. "Times slower" is the median, with lowest and highest.
Raw numbers: `testsets/results/05-slowdown.json`.

| Workload | Ordinary strace | Seccomp strace (used) |
|---|---|---|
| start 300 processes | 3.6x (3.4 to 4.1) | **1.7x** (1.6 to 1.8) |
| open 10,000 files | 66x (64 to 74) | **18x** (18 to 20) |
| 40,000 small reads and writes | 401x (380 to 423) | **2.1x** (2.0 to 2.4) |
| pure computation | 1.2x (1.1 to 1.2) | **1.0x** (1.0 to 1.1) |

Seccomp mode stops a process only for the calls Turncoat records. Both modes record the same events
(`tests/test_recorder.py`). Opening files is still slow, about 75 microseconds more per open, because
strace must stop the process twice each time. Turncoat's own parsing takes about 11 of those and runs
alongside.

## Repeated measurements

Development set, 10 runs on an idle machine and 10 with every processor overbooked twice and constant
disk writes. Linker as of `63353a8`. Every run is counted. Lowest, median and highest:

| | Idle | Busy |
|---|---|---|
| Caused events linked | 88.9%, 88.9%, 88.9% | 88.9%, **99.9%**, 99.9% |
| Declared effects linked | 92.1%, 92.1%, 92.1% | 92.1%, 97.4%, 98.7% |
| of these, programs run | 93.3%, 93.3%, 93.3% | 93.3%, 100%, 100% |
| of these, files opened | 83.3%, 83.3%, 83.3% | 83.3%, 91.7%, 95.8% |
| of these, writes, renames, deletes, connections | 100% | 100% |
| Wrong "certain" links per run | 0, 0, 0 | 0, 0, 0 |
| Background events wrongly linked per run | 0, 0, 1 | 0, 0, 0 |

Wrong "certain" links in all 20 runs together: **0 of 18,761**.

The busy machine scores higher, and that is not a success of the linker. Load delays one of the two
identical commands by a few milliseconds, and then timing can tell them apart. When they start
together, as they always do on an idle machine, all 146 of their events are missed. The score on this
set is mostly a coin toss about one pair of commands.
