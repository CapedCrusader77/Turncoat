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

## Linker 3 (`0fccfb4`)

Changed since linker 2: the clock check, and the fixes from review rounds 1 to 4, which made it more
careful. Two new final sets, with shapes the owner chose: wrapped commands, long-lived shells, PID
namespaces and many threads. Each was run once and nothing was tuned afterwards.

| Set | Actions | Caused events linked | Declared effects linked | Wrong "certain" links | Background left alone |
|---|---|---|---|---|---|
| development | 40 | 1190/1338 (88.9%) **misses target** | 70/76 (92.1%) | 0/938 | 4505/4505 |
| final-3, run once | 36 | 1782/2320 (**76.8%**) **misses target** | 75/93 (80.6%) | 0/1157 | 466/466 |
| final-4, run once | 37 | 1740/2055 (**84.7%**) **misses target** | 74/87 (85.1%) | 0/1237 | 341/341 |

**These two rows are lower than the saved result files say** (79.1% and 86.1%). The answer keys forgot
to mention two programs, so the scorer took 99 missed events for background. The new counter for
"assumed background" exposed it. One more event was linked correctly but scored as wrong. The table has
the corrected numbers, and the files are left as they were.

Not completely blind: checking the answer key of final-3, before linking, exposed a recorder bug with
programs started from a thread (action H25). That was fixed before the run.

Where the 853 missed events went:

| Cause | Events | |
|---|---|---|
| Twins: identical commands started together | 292 | Impossible from this evidence |
| Several commands fed to long-lived shells at once, or within a millisecond | 344 | The log and the shell do not say which is which |
| The agent put the command in a script file and ran that | 158 | The arguments no longer show the command |
| The agent ran the same command for itself at the same time | 59 | Correctly left undecided |

What worked: PID namespaces, programs with up to 64 threads, and every wrapper that kept the command
in its arguments. Most work in long-lived shells was linked too, as "likely".

## Linker 5, and why

Finals 3 and 4 showed that wrapped commands and long-lived shells were weak. Tuning on them is not
allowed, so a **second development set** was written with the same kinds of shapes and other
commands. To be open about it: I had seen the final results when I wrote it, so the choice of what to
work on came from them. No case was copied.

Both linkers on the same recordings:

| Set | Linker 4 | Linker 5 |
|---|---|---|
| development | 1190/1338 (88.9%) | 1191/1338 (89.0%) |
| development-2 | 829/1412 (58.7%) | 1412/1412 (100%) |

No wrong "certain" link in either. What changed:

- **Pieces of a command.** If the log says `sort f | uniq > g`, a process that runs `sort f` is
  recognised by that, when nothing else accounts for the action. This covers commands put in script
  files, pipelines, and shells the agent feeds commands to.
- **Which shell.** A command recognised in one long-lived shell is no longer looked for in another.
- **Tighter windows.** An action's window stays open one log step after its end, not two milliseconds.

100% on a development set only says that the linker can do what it was built to do. The real test is two
more final sets, written with new shapes of the same kinds and run once, after the linker (`7434044`)
was committed:

| Set | Actions | Caused events linked | Declared effects linked | Wrong "certain" links | Wrong "likely" links |
|---|---|---|---|---|---|
| final-5, run once | 34 | 1873/2058 (**91.0%**) meets target | 91/96 (94.8%) | 0/525 | 0/1382 |
| final-6, run once | 34 | 2024/2209 (**91.6%**) meets target | 85/93 (91.4%) | 0/755 | 0/1269 |

**Both meet both targets, narrowly.** Each set has one pair of identical simultaneous commands, which
alone costs about 7 points. The other misses are a stretch of one pipeline in a long-lived shell (37
events), one of two identical commands fed to a shell one after the other (35), and a read
overlapping an edit of the same file (2).

About those numbers: the answer key of final-5 forgot one program, `sort`. The saved file therefore
counts 34 correct links as wrong "likely" ones. Counting them properly gives 91.2%; the table keeps
the lower figure. In final-6, two missed events were first taken for background, and the table counts
them as missed.

Most links in these sets are "likely", not "certain". That is by design: a wrapped or fed command never
proves itself completely.

### All final sets together

| Set | Linker | Caused events linked | Wrong "certain" |
|---|---|---|---|
| final-1 | 1 | 98.5% | 0/1625 |
| final-2 | 2 | 88.1% | 0/1085 |
| final-3 | 3 | 76.8% | 0/1157 |
| final-4 | 3 | 84.7% | 0/1237 |
| final-5 | 5 | 91.0% | 0/525 |
| final-6 | 5 | 91.6% | 0/755 |

**0 of 6,384 "certain" links were wrong.** The percentages are not a trend line. The sets differ in
difficulty, and I wrote both the sets and the linker.

## How much depends on the agent's log

Five recordings of the development set (6,690 caused events, 22,665 background events), linked with
worse and worse logs. No wrong "certain" link in any row.

| Agent log | Linker 3: linked | Background wrongly linked | Linker 4: linked | Background wrongly linked |
|---|---|---|---|---|
| as written | 88.9% | 0 | 88.9% | 0 |
| without commands | 59.2% | **6,944** | 1.3% | 0 |
| without paths and destinations | 87.6% | 0 | 87.6% | 0 |
| only ID, type, start and end | 57.9% | **6,944** | **0%** | 0 |
| times in steps of 10 ms | 84.6% | 0 | 88.9% | 7 |
| times in steps of 0.1 s | refused | 0 | 87.9% | 18 |
| times in steps of 1 s | refused | 0 | 76.0% | 52 |
| clock 1 ms behind | 88.9% | 0 | 88.9% | 0 |
| clock 1 ms ahead | 75.5% | 0 | 78.1% | 2 |
| clock 5 ms behind | 85.7% | 0 | 86.9% | 0 |
| clock 5 ms ahead | refused | 0 | refused | 0 |
| clock off by 20 ms or more, either way | refused | 0 | refused | 0 |

**The linker needs the commands.** With only IDs, types and times it can link nothing safely. Linker 3
tried, by linking to whichever action was the only one running, and called that "likely". It was wrong
more often than right, so linker 4 no longer does it. The earlier, higher number was worse, not better.

Linker 4 also recognises logs with coarse times, widens the windows to match, and calls nothing
certain. Raw numbers: `10-worse-logs-linker3.json` and `11-worse-logs-linker4.json`.

## Breaking the code on purpose

`turncoat-lab break` makes one small fault at a time in a module (a flipped comparison, a condition
that is always true, a deleted statement, a missing alternative in a pattern) and runs the tests.

| Module | Faults | Not noticed at first | Not noticed now |
|---|---|---|---|
| redaction | 170 | 35 | 0 of 159 |
| linker | 603 | 115 | 35 of 697 |
| strace parser | 432 | 52 | 11 of 393 |

The totals changed because the code did. The 46 faults still not noticed were read one by one. They
change nothing that matters: comparing exact fractions of a second with "less than" instead of "less
than or equal", the size of a cache, a check that only saves time, or whether an internal object can
be modified.

One run of this tool reported "0 of 393 not noticed" for the parser. That was false: a test was failing
for another reason, so every fault looked noticed. The tool now refuses to start unless the tests
pass on the unbroken code.

What this found besides missing tests: an attached password such as `-pX` could hide the argument after
it, and several lines that did nothing and were deleted. One broken parser grew to a gigabyte within
seconds, so the tool now limits memory.

## Trying to leak secrets

`tests/test_leaks.py` plants 21 different fake secrets (in arguments, file contents, environment,
network traffic, standard input, the agent's log and file names), runs everything, and searches the
events, links, report and terminal output. It also feeds broken logs that contain a secret and reads
the error messages.

Found and fixed: a recognisable token used as a file name was recorded as part of the path; several kinds
of error message repeated the bad input; and a mistyped command was printed back by strace. Nothing else
got out. Three known limits remain and are tested so the documentation stays true: contents typed
into a command, a password nothing marks as one, and a secret used as a plain folder name.

## Recording slowdown

Nine workloads, 20 rounds each in random order, on a quiet 4-CPU cloud VM. "Times slower" is the
median, with the lowest and highest round. Raw numbers: `15-slowdown-20-rounds-faster.json`.

| Workload | Ordinary strace | As recorded now |
|---|---|---|
| pure computation | 1.1x (1.0 to 1.1) | **1.1x** (1.0 to 1.1) |
| 8 busy processes at once | 4.9x (4.6 to 5.5) | **1.5x** (1.3 to 1.8) |
| a program with many imports | 2.7x (1.5 to 3.6) | **1.5x** (1.2 to 2.2) |
| start 300 processes | 3.2x (2.9 to 3.5) | **1.7x** (1.5 to 1.9) |
| git: add and commit 200 files | 4.3x (2.6 to 6.7) | **1.8x** (1.4 to 2.9) |
| 40,000 small reads and writes | 38x (32 to 40) | **2.0x** (1.8 to 2.4) |
| 1,000 connections | 5.9x (2.0 to 9.4) | **3.0x** (1.5 to 4.6) |
| search a source tree | 6.7x (4.1 to 20) | **3.0x** (2.9 to 8.2) |
| open 10,000 files | 12x (8.5 to 46) | **6.0x** (4.6 to 21) |

Two changes made the difference. **Seccomp mode** stops a process only for the calls Turncoat records.
**Fewer lookups:** strace was asked for details of every socket, which cost over a millisecond per
connection and was never used. Before that change 1,000 connections were 33x slower
(`14-slowdown-20-rounds.json`).

**These numbers vary from day to day, or hour to hour.** A first measurement with 10 rounds
(`05-slowdown.json`) gave a steady 18x for opening files and 401x for small reads and writes under
ordinary strace. The same programs an hour later gave 6x and 38x, with a wide spread. Nothing in
Turncoat explains that; stopping and resuming a process costs different amounts depending on how
the cloud host schedules the two. Treat "file-heavy work is 5 to 20 times slower" as the honest summary.
