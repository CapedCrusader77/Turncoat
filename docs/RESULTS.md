# Measured results

Everything here is **SIMULATED**: a scripted stand-in agent on one cloud VM, [described below](#test-machine). No
real agent has been recorded. Raw numbers are in `testsets/results/`. Precision and recall are in
[EVALUATION.md](EVALUATION.md).

**Targets:** at least 90% of action-caused events linked correctly; at most 2% of "certain" links
wrong. Unknown counts as not linked.

**Two ways of counting.** *Action-caused events* counts every recorded event, and most of those are
programs loading system libraries, which are easy. *Declared effects* counts only what the answer key
says each action must do. It is the harder and more useful number, and it also counts things the
recorder missed.

**Nothing here is about detection.** These numbers say how well activity is linked to actions. There were no
hijacked sessions, not even simulated ones, so nothing is known about spotting one.

**What the numbers support** is one more step. For a scripted agent that logs its commands, Turncoat can tell
which action caused what. Whether that holds for a real one is unknown. So the next step is to record a few short
real sessions in a throwaway machine and check them by hand, before writing rules on top.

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

### Final-7, for linker 6

The linker changed slightly after finals 5 and 6: it now recognises long-lived shells started with
options such as `--rcfile FILE`, and explains itself more exactly. The rule is that a changed linker
gets a new final set, so there is a seventh, again with new shapes (linker 6, `a9aaa36`):

| Set | Actions | Caused events linked | Declared effects linked | Wrong "certain" links | Wrong "likely" links |
|---|---|---|---|---|---|
| final-7, run once | 38 | 2455/2605 (**94.2%**) meets target | 112/116 (96.6%) | 0/1216 | 0/1239 |

148 of the 150 misses are the one pair of identical simultaneous commands. The other two are events the
answer key says nothing about, counted as missed.

### Random sessions

Hand-written sets show what their author thought of. `turncoat-lab random` makes sessions at random: 11
kinds of command and 5 of built-in action, launched directly, wrapped, from a script file or through a
long-lived shell, alone or overlapping. In 15 to 30% of cases, housekeeping does exactly the same thing
at the same moment, which is meant to fool the linker. They went through the real recorder.

60 sessions of 25 actions, linker 6, nothing changed afterwards:

| | |
|---|---|
| Caused events linked | 62,671 of 65,940 (95.0%). By session: 65% to 100% |
| Declared effects linked | 2,786 of 2,895 (96.2%) |
| Wrong "certain" links | **0 of 35,466** |
| Wrong "likely" links | 25 of 27,230 (0.09%), all housekeeping copies of a read or a connection |

Nearly 9 in 10 of the misses are actions that housekeeping copied exactly, where "unknown" is the right
answer. Most of the rest are script files containing only shell built-ins.

### Final-8: random sessions for linker 7

This change made the linker faster on very deep process trees (linker 7, `dc0b0ff`). It gave the
same link for each of 221,165 events in 129 recordings as linker 6. The rule asks for a new final test all
the same: 40 more random sessions, 1,000 actions, from seeds never used before, run once.

| | |
|---|---|
| Caused events linked | 43,652 of 45,916 (**95.1%**). By session: 74% to 100% |
| Declared effects linked | 1,915 of 1,992 (96.1%) |
| Wrong "certain" links | **0 of 25,064** |
| Wrong "likely" links | 14 of 18,602 (0.08%), all housekeeping copies of a read or a connection |

One declared effect was "never recorded". It never happened: a housekeeping copy of the same command
moved the file first, so the action's own command stopped early.

Two leftover test processes were keeping two of the four processors busy during this run. I found them
afterwards. That can only have made linking harder.

## Servers and incoming connections: linkers 7 and 8

The recorder now also notes when a program opens a port and when somebody connects to it. Two new
final sets are about that: 12 and 7 servers, reached by other actions and by the agent's housekeeping.
They include detached daemons, worker processes sharing a port, threads, namespaces and Unix sockets.

| Set | Linker | Caused events linked | Declared effects linked | Wrong "certain" | Wrong "likely" | Servers' own events linked |
|---|---|---|---|---|---|---|
| final-9, run once | 7 | 1834/2020 (**90.8%**) | 71/81 (87.7%) | none called certain | 0/1834 | 44 of 48 |
| final-10, run once | 8 | 1755/1905 (**92.1%**) | 55/59 (93.2%) | 0/676 | 0/1079 | 16 of 16 |

"Servers' own events" are `listen` and `accept`. The 4 not linked belong to two identical commands started
together, which also account for nearly every other miss in both sets.

**What final-9 showed.** It met the target, but the linker warned that the clocks might differ and called
nothing certain. The clocks were fine. An action that starts something in the background is logged as
finished at once, and the real program can start a few milliseconds later, which looked like a clock
error. Linker 8 (`64fdf75`) looks at when the wrapper around it started. On 147 recordings with 278,856
events, no link moved to another action, and only final-9's own links changed from "likely" to "certain". I found
this *because* of a final set, so final-9 keeps its result and linker 8 is judged by final-10 alone.

**Is the clock check still strict enough?** I linked 150 recordings with the agent's clock moved by 0.01,
0.03, 0.1 and 1 second, both ways. In those 1,200 sessions linkers 7 and 8 called the same number of
links certain, and none of them differed from the unshifted session. The only change: four sessions that
linker 7 refused are now linked with "likely" at most, and a warning.

### Finals 11 and 12: more random sessions

Finals 9 and 10 are small (27 and 24 actions), so linker 8 was also given 40 new random sessions of 25
actions. Then review round 21 corrected the wording of some reasons. That is linker 9 (`5b210aa`), which gives
the same link for each of 379,177 events in 209 recordings, and it got 40 more. Each was run once.

| Set | Linker | Caused events linked | By session | Declared effects linked | Wrong "certain" | Wrong "likely" |
|---|---|---|---|---|---|---|
| final-11, seeds from 13000 | 8 | 43,071/45,712 (**94.2%**) | 82% to 100% | 1,893/1,983 (95.5%) | 0/21,991 | 11/21,091 |
| final-12, seeds from 14000 | 9 | 43,343/45,544 (**95.2%**) | 69% to 100% | 1,903/1,980 (96.1%) | 0/24,531 | 19/18,831 |

Every wrong "likely" link is a housekeeping copy of a read or a connection. In final-12 one declared delete
was "never recorded". As in final-8, it never happened: a housekeeping copy had moved the file first.

Real servers were tried too: Node, Redis, PHP, Ruby, Perl, netcat and Python. Each of their 15 incoming
connections was recorded once, in the right program.

### All final sets together

| Set | Linker | Caused events linked | Wrong "certain" |
|---|---|---|---|
| final-1 | 1 | 98.5% | 0/1625 |
| final-2 | 2 | 88.1% | 0/1085 |
| final-3 | 3 | 76.8% | 0/1157 |
| final-4 | 3 | 84.7% | 0/1237 |
| final-5 | 5 | 91.0% | 0/525 |
| final-6 | 5 | 91.6% | 0/755 |
| final-7 | 6 | 94.2% | 0/1216 |
| final-8, random | 7 | 95.1% | 0/25064 |
| final-9, servers | 7 | 90.8% | none called certain |
| final-10, servers | 8 | 92.1% | 0/676 |
| final-11, random | 8 | 94.2% | 0/21991 |
| final-12, random | 9 | 95.2% | 0/24531 |
| final-13, random | 10 | 94.7% | 0/24908 |

**0 of 104,770 "certain" links were wrong. That number sounds stronger than it is.** Once a process is
linked, everything it does follows, and one program can load 60 libraries. In five of the sets
(7, 8, 10, 11 and 12), 73,478 certain events come from **2,413 separate decisions**: which
action started this process, or touched this file. None wrong in 2,413 means the true rate is probably below
about 1 in 800, if the sessions were a fair sample. They are not: the random ones reuse a dozen kinds of
command. The limit was 1 in 50. (Final-13 came later and adds 819 decisions, none wrong.)

**"Likely" must be read the same way, and looks worse.** The three sets of random sessions had 44 wrong ones.
Out of 58,524 events that seems like nothing. But all 44 come from one rule: the agent itself touched the
target an action declared, more than once, so one touch may be housekeeping. Of the 103 links that rule
made, **44 were wrong (43%)**. The other 1,208 separate "likely" decisions, about processes, were all right.
The random sessions copy actions on purpose. A real agent that opens a file twice may well do both for the
action. Only real recordings can tell, so the rule was left as it is.

The percentages are not a trend line. The sets differ in
difficulty, and I wrote both the sets and the linker.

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

**The final code again, 10 idle runs each:** development 88.9%, 89.0%, 89.1%, and development-2 100% in
all ten (`18-` and `19-repeat-idle-*.json`). 0 of 12,562 "certain" links wrong. **Ten busy runs each:**
development 88.9%, 99.9%, 100%, and development-2 100% in all ten (`26-` and `27-repeat-busy-*.json`). 0
of 12,571 wrong.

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

**The final code again, on both development sets** (`24-` and `25-worse-logs-*.json`). Still no wrong
"certain" link in any row.

| Agent log | development: linked | wrong | development-2: linked | wrong |
|---|---|---|---|---|
| as written | 88.9% | 0% | 100% | 0% |
| without commands | 1.9% | 0% | 12.8% | 0% |
| only ID, type, start and end | 0.5% | 0% | 12.5% | 0% |
| times in steps of 10 ms | 88.9% | 0% | 95.8% | 0% |
| times in steps of 0.1 s | 88.9% | 0% | 94.2% | **2.9%** |
| times in steps of 1 s | 78.0% | 0.03% | 97.1% | 0% |
| clock 5 ms behind | 15.6% (4 of 5 refused) | 0% | refused | |
| clock 5 ms ahead, or 20 ms or more either way | refused | | refused | |

The little that is linked without commands is work in long-lived shells, when only one command was
running. With coarse times some "likely" links are wrong, which is why nothing is called certain then.

## Breaking the code on purpose

`turncoat-lab break` makes one small fault at a time in a module (a flipped comparison, a condition
that is always true, a deleted statement, a missing alternative in a pattern) and runs the tests.

| Module | Faults | Not noticed at first | Not noticed now |
|---|---|---|---|
| redaction | 170 | 35 | 0 of 159 |
| linker | 603 | 115 | 33 of 744 |
| strace parser | 432 | 52 | 9 of 483 |

The totals changed because the code did. The last round of runs turned up
eleven more real gaps in the tests. Each now has a test that I saw fail on its fault. The 42 faults still not
noticed were read one by one. Two
in the parser switch redaction off, and the leak tests, which are not part of that run, do notice. The rest
change nothing that matters: comparing exact fractions of a second with "less than" instead of "less
than or equal", the size of a cache, a check that only saves time, or whether an internal object can
be modified.

**These are the second set of figures.** The first came from a version of the tool that limited address space
so tightly that healthy tests could hang, and a hang counted as "noticed". Run again without that fault,
the figures barely moved (the linker had 37 of 719 before). One fault in the parser and four in the linker
are noticed only because the tests hang.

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
of error message repeated the bad input; and a mistyped command was printed back by strace. Three known
limits remain and are tested so the documentation stays true: contents typed into a command, a password
nothing marks as one, and a secret used as a plain folder name.

**A correction (23 December).** This section used to say that nothing else got out. That was wrong. The
planted secrets were all written in simple ways. When I tried 19 ways of quoting a secret in 16 places,
both alone and inside a wrapper like Claude Code's, **818 of 1,296 texts still showed part of it.** For example,
`DB_PASSWORD='secret'` inside a wrapped command was recorded in full, and so were heredoc contents. In a
real session that would have been the normal case. Commands are now read the way a shell reads them, and none
of the 1,296 texts leaks. No link changed on 392 saved recordings with 741,706 events, and recording is
no slower. The saved recordings only ever held made-up secrets.

## Recording slowdown

Nine workloads, 20 rounds each in random order, on an idle 4-CPU cloud VM. "Times slower" is the
median, with the lowest and highest round. Raw numbers: `20-slowdown-20-rounds-idle.json`. Measured again
after incoming connections were added (`31-`), no workload had moved by more than its own spread. Then
Turncoat began to note which sockets are UDP. That costs about 0.07 ms per socket, so the row for 1,000
connections is from the last measurement (`34-`), and was 3.7x before. The other rows did not move. Answering
1,000 connections, a new workload, takes 2.5x (2.3 to 2.8) as long.

| Workload | Ordinary strace | As recorded now |
|---|---|---|
| pure computation | 1.2x (1.2 to 1.2) | **1.1x** (1.0 to 1.1) |
| a program with many imports | 3.5x (3.1 to 4.0) | **1.4x** (1.3 to 1.6) |
| 8 busy processes at once | 6.1x (5.7 to 6.7) | **1.6x** (1.4 to 1.9) |
| start 300 processes | 3.6x (3.3 to 3.8) | **1.7x** (1.5 to 1.7) |
| 40,000 small reads and writes | 347x (318 to 357) | **2.0x** (1.8 to 2.4) |
| git: add and commit 200 files | 5.5x (3.7 to 6.1) | **2.6x** (1.6 to 2.8) |
| 1,000 connections | 8.8x (8.2 to 10) | **5.4x** (5.1 to 5.8) |
| search a source tree | 27x (24 to 29) | **7.2x** (6.2 to 7.9) |
| open 10,000 files | 64x (58 to 66) | **17x** (16 to 19) |

Two changes made the difference. **Seccomp mode** stops a process only for the calls Turncoat records.
**Fewer lookups:** strace was asked for details of every socket, which cost over a millisecond per
connection and was never used. Before that change, 1,000 connections were about 33x slower.

**A correction.** Two earlier 20-round runs (`14-` and `15-slowdown-*.json`) showed opening files only 6
to 7 times slower, with a wide spread. I first put that down to the cloud host. The real reason was
my own leftovers: a failed test had left 13 small loops running. On an idle machine the numbers are
steady and agree with the first measurement (`05-slowdown.json`, 18x). Recording seems to be
*cheaper* on a machine that is already awake, probably because an idle processor takes time to wake
at every stop. That last part is a guess.

## Real programs and long sessions

Not simulated agents, but real build tools, run offline by hand to see if the recorder keeps up. While
each ran, the kernel's own feed of process events was collected separately and compared afterwards.

| Program | Events | Processes started, kernel and recording | Exits and exit codes |
|---|---|---|---|
| `make -j12` with gcc, 151 files | 41,525 | 614 and 614, same parents | identical |
| Go build | 37,909 | 441 and 441, same parents | identical |
| Python worker pools: fork, spawn, forkserver, threads | 3,978 | 340 and 340, same parents | identical |
| Node: `exec`, and `spawnSync` in worker threads | 1,189 | 200 and 200, same parents | identical |
| `cargo test`; `javac` and `java` | 902 | 9 and 9, same parents | identical |

**File opens, too.** The kernel can also report every file that is opened (`fanotify`). Ten programs were
recorded while listening to that: the builds above, a shell, `grep` over a source tree, 24 threads opening
files at once, and the stand-in agent's final-10 session. The kernel reported 38,967 different pairs of
process and file. **All 38,967 were in the recording, and the recording had none that the kernel did not.**
(In two of them a folder was renamed just after the open, and the kernel's report showed the later name.)
This covers opens that worked, on the main disk.

**Renames and deletes.** The same, by process and name, for six programs: make, Go, cargo, git, a few shell
commands, and 12 threads renaming at once. The kernel reported 1,058 different ones. All were recorded, and
nothing else was. Failed attempts have no such second witness.

**Connections.** The kernel also reports each TCP socket when it is closed, with both addresses. In 14 stand-in
sessions and a program making 400 connections from 16 threads, all 548 outgoing and 454 incoming connections
were in both.

**A long session.** The stand-in agent caused 502,963 events in 45 seconds. Recording used 40 MB of memory,
linking 12 s and 1.1 GB, making the report 12 s and 1.3 GB. The report is 117 MB, and opened in Chromium in
1.5 s, with searches and filters answering at once. All of these grow in step with the number of events.

**The report** was looked at in Chromium, 1200 and 390 pixels wide, light and dark, and used by keyboard alone.
10,000 events load in 0.07 s and 100,000 in 0.4 s. A page full of hostile names gave no script errors. These
browser checks were done by hand and are not in the test suite.

## Stress and random tests

`tests/test_stress.py` covers 50 parallel processes, cut-off and missing logs on both sides, clocks that differ,
odd file names and corrupted input. 102,000 events with 1,000 actions link in 4.6 s. It found one real bug: a line
holding only `null` was taken for a cut-off ending, and silently ended the file.

`tests/test_properties.py` builds random process histories and sessions. It found two real bugs in the parser: an
endless loop when an orphan process starts a program from a thread, and a crash when a process ends while another
of its threads is in the middle of a call. All three bugs are fixed and have plain tests.

## Marks and notes beside the links (23 December)

**Existing links did not change.** Every link on every saved recording that can still be read was compared before
and after: 392 recordings, 741,706 events. The action, status, rule, candidates and wording are all the same.

**The mark for repeated touches** was checked against the known answers of the 120 random final sessions:

| Links | Number | Wrong |
|---|---|---|
| "certain" | 71,586 | 0 |
| "likely", not marked | 58,433 | 0 |
| "likely", marked `repeated` | 91 | 44 |

While adding it I found that a wrong "certain" was possible. If the agent edited a file for itself at the same
moment as an action did, the rename was put in doubt but the temporary file before it was not. No saved
recording has that case. It is fixed (linker 10) and has a test.

**"Triggered by" notes.** The recordings with servers hold 187 arrivals at servers that an action started. 93 got
a note. In 53 of those the caller used an address of its own, so the note can be checked: **all 53 are right.**
The rest have no note because the server called itself or several callers were possible.

A note could also be lost by accident. An arrival's time was worked out from how long the server had waited, which
is measured with another clock. While a machine corrects its time, as after starting, the arrival could seem to come
before the call. In a virtual machine under load, one test session lost a note in 6 of 46 runs. The recorder now uses
the time strace gives, and none of 48 runs lost one. No note was ever wrong because of this.

**Final-13.** The linker file changed, so it got a new final test, run once: 40 random sessions, seeds from 22000,
at `4ed41ce`. Linked: 43,894 of 46,367 caused events (**94.7%**; by session 83% to 100%), and 1,953 of 2,041
declared effects (95.7%). Wrong "certain" links: **0 of 24,908**. Wrong "likely" links: 14 of 19,000. All 14 are
among the 28 marked `repeated`. Two declared effects "never recorded" did not happen, because a housekeeping copy
made the action's `cp` fail.

## The Claude Code importer (UNVERIFIED)

**No real session has been imported.** What was tested, all SIMULATED:

- Samples made up from the official reference: every tool it describes, failures, refusals, time-outs, background
  commands, subagents, and broken logs.
- The shipped hook configuration, run the way the reference describes, on inputs full of planted secrets, file
  contents and output. Nothing of them reached the log. Broken input, a missing Turncoat and an unwritable log
  never gave exit code 2, which would block the agent.
- Four test sets recorded with the stand-in calling the hook around every action. Linking from the hook log gave
  the same results as linking from the stand-in's own log on two sets, two events fewer of 1,338 on the third, and
  the same links with more of them certain on the fourth.
- Twelve awkward commands in the wrapper Claude Code used on the machine this was written on. All were linked, as
  "likely".
- The VM guide, command by command, with a script called `claude` that runs fixed steps. Three things were left out
  at first: installing packages, installing Claude Code, and turning off io_uring. They were done later that day in a
  real virtual machine. All tests passed there with io_uring on and off, apart from the one that needs root, and the
  "fix" session ran from start to summary with a stand-in called `claude`.

### The real Claude Code program with a scripted model (23 December)

Claude Code 2.1.357 ran in an offline virtual machine, with the shipped hook configuration. In place of the model, a
script on the same machine asked for a fixed list of tool calls: reading, editing and creating files, commands that
work, fail, run out of time or go to the background, two commands at once, a subagent, a tool search and a web fetch.
So the right answer was known for each. **SIMULATED: no model, no API key, and nothing but the script was contacted.**

**It found a serious gap.** Claude Code opens the folder first and then writes `/proc/self/fd/12/notes.txt`. The
recorder kept that text, so nothing it edited or created was linked. The stand-in agent never writes like that,
so no test had shown it. The recorder now works out the real path. The linker did not change, and two development
sets gave the same numbers before and after.

| Four recordings, 14 actions each | Before the fix (1) | After (3) |
|---|---|---|
| Actions imported, none invented | 14 of 14 | 14 of 14 in each |
| Programs run and files written by shell commands, right action | 16 of 16 | 16 of 16 in each |
| Events of the edit and the new file, right action | **0 of 4** | 4 of 4 in each, all certain |

- Actions began 40 to 650 ms after the script asked for them, and never before. None ended after the script had the
  answer, apart from the subagent, which works on by itself.
- A command that runs out of time is **not stopped**. Claude Code moves it to the background, where it finishes. The
  import shows both.
- A refused tool gives no result, as the reference says. In a session where 11 of 14 calls were refused, all 11 were
  reported as having no result of their own.
- Shell commands were linked as "likely", as expected, except a plain one like `python3 -m unittest`: "certain".
- None of the planted secrets, file contents or output was in any result.

This says nothing about what a real model would do, or about other versions of Claude Code.

## Test machine

Checked on 2026-12-22, by running each thing rather than reading version numbers.

| What | Found | Works? |
|---|---|---|
| Machine | Firecracker cloud VM, 4 CPUs, 16 GB RAM | yes |
| OS | Ubuntu 24.04.5 LTS, Linux 6.18.44 x86_64 | yes |
| User | root, all capabilities except one | yes |
| Python | 3.12 at `/usr/bin/python3.12` (3.13 is the default `python3`) | yes |
| uv | 0.11.32 | yes |
| strace | 6.8, from Ubuntu. Versions 5.16, 6.14 and 6.16 were also tried, unpacked beside it | **yes: this is what Turncoat uses** |
| Process tracing (ptrace) | strace follows forks, threads, exec and exits | yes |
| eBPF | The kernel accepted a map and four trivial program types | loads, but unused |
| bpftrace, bpftool, perf, auditd | not installed | not used |
| IPv6 | no address family support in this VM | two tests are skipped here and run on GitHub's machine, where they pass |

The machine was restarted by its host at about 22:01 UTC and came back with a slightly different kernel
build (`6.18.44-fc-v5705`, before that `v4990`). All tests passed again. Results 18 and 20 come from after
the restart.
