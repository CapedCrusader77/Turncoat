# Review rounds

A log of finished work, kept as it was written. Some files it names have moved since: `RULES_TODO` is now
[WRITING_RULES.md](../WRITING_RULES.md), and the "morning report" was merged into [RESULTS.md](../RESULTS.md) and
[ROADMAP.md](../ROADMAP.md).

Each round starts from a fresh clone and reads the project as a skeptical security engineer would.
Ranks: **important** (wrong or misleading results, leaks, or someone hostile can break it), medium,
minor.

## Round 1: robustness against a hostile or unlucky recording

Tried: crafted arguments, killing strace, killing the recorder, impossible numbers, deep process
trees, another processor type.

| Rank | Found | Done |
|---|---|---|
| important | A 60 KB argument such as `tokentoken...` made redaction take minutes and froze the recorder. The recorded program picks its own arguments, so it could do this on purpose | Patterns rewritten to take linear time; 29 hostile patterns tested at the largest argument size Linux allows. The linker had one such pattern too (12 s), also fixed |
| important | If strace was killed part-way, the only hint was "the end of 2 processes was not seen" | A plain warning that the rest was not recorded and that this may be deliberate; tested with a program that kills its own tracer |
| important | An unclosed quote after `password=` let the secret through | Everything after it is hidden |
| medium | Killing the recorder left strace writing "Broken pipe" into the program's terminal and a folder in `/tmp` | It now stops tidily, says so, and the program carries on |
| medium | Times of `NaN` and `1e999` were accepted, and a 400-digit number crashed `link` | Refused with a line number |
| medium | On ARM, strace would have refused to start, because calls like `fork` do not exist there | Missing calls are skipped. Not tested on real ARM |
| medium | Link reasons grew with process depth: 72 MB for a chain of 2,000 | Reasons name the parent and the linked ancestor only |
| medium | The design did not say that a hostile agent can edit the recording | Added to known weaknesses, with two more |

## Round 2: wrong links

Tried: eight hand-built sessions meant to fool the linker into a confident mistake.

| Rank | Found | Done |
|---|---|---|
| important | If the agent wraps its commands and also runs the same command for itself (`git status`, say), the housekeeping process was linked as **certain** and the real one was not linked | A wrapped launch and an exact one now compete, and both stay unknown |
| important | Two hits on one target by the same thread were both called certain, though one could be housekeeping. Only hits from different threads were doubted | Any repeated hit is at most likely |
| medium | Something 1.5 ms *before* an action started could be linked to it as certain | Only 0.5 ms is allowed at that end, for rounding |
| medium | One coincidence in a session with few recognisable actions made the linker refuse everything as a clock problem | It takes two to refuse. One only removes "certain" |
| minor | A tool server that launched one command was trusted like the agent itself | The agent is the process that launches most actions |

All are kept as tests in `tests/test_linker.py`. Development numbers did not change.

## Round 3: can the measuring flatter the linker?

| Rank | Found | Done |
|---|---|---|
| medium | If the scorer had no evidence about a process it silently called it background, which could hide a miss | Such events are now counted and shown. All three test sets have none, so no published number was affected |
| minor | The report called any process other than the agent "a helper of the agent", which is a guess. Two lines of the design were out of date | Reworded |

Nothing important found.

## Round 4: is the recording complete?

Compared recordings of all three test sets with an independent source: the kernel's own feed of
process events.

| Rank | Found | Done |
|---|---|---|
| important | **Every process killed by a signal seemed never to end.** An strace option meant to hide signal lines also hid "killed by" lines. If such a process ID was reused, new activity could be credited to the old process | Only signals that cannot kill are hidden now. Tested with three kinds of kill |
| medium | A last burst of lines could be lost if strace finished at the wrong instant | One more look at the pipe before stopping |

After the fix the recordings match the kernel exactly on all three sets: 396 of 396 process starts
with the right parent, 396 of 396 programs, 398 of 398 exits with the right code. File and network
events have no such independent check.

## Round 5: a stranger's first ten minutes

Ran the tests and the README example from a fresh clone as an ordinary user, without uv.

| Rank | Found | Done |
|---|---|---|
| medium | The session folder could be opened by other users of the machine, and the agent's own log in it is not redacted | The folder is now private, and the README says which files are redacted |
| minor | Nothing tested Ctrl-C | It reaches the recorded program, the recorder finishes normally. Now tested |

Nothing important found. 258 tests pass without root; one needs root to force a process ID to be
reused, and is skipped.

## Round 6: the report, the rules and unnecessary code

| Rank | Found | Done |
|---|---|---|
| medium | A damaged `linked.json` could crash `report` with a traceback, or show an event that claims to be linked under "not linked" | It has a checksum like the recording. That replaced field-by-field checks |
| minor | IPv6 destinations were written ambiguously, as `::1:80` | Written as `[::1]:80` |

Nothing important found, and no dead code. Second round in a row, so Part 3 stops here. Part 4 comes
back to reviews at its end.

## Round 7: the new linking rules (part of Part 4)

Five more sessions built to fool the rules added in linker 5.

| Rank | Found | Done |
|---|---|---|
| medium | A program that ran 49 seconds after an action ended still counted as evidence for it | It has to start within a second of the action's window |
| minor | A long-lived shell's own file activity is linked, as "likely", to an action whose real process nobody recognised | Left as it is. This is what "likely" means, and refusing would lose most work in such shells |

Nothing important found. Housekeeping that runs a piece of a command at the same time makes both
unknown, as it should.

## Round 8: rereading the recorder, the parser and the design

| Rank | Found | Done |
|---|---|---|
| medium | With a full disk, recording ended in a traceback and strace was left writing errors into the program's terminal | One clear line, and the program carries on. Tested with a file size limit |
| medium | After moving into a folder with an odd name through `fchdir`, relative paths kept strace's escapes | Fixed and tested |
| minor | The design listed rules in the wrong order, and left out the one case where "certain" can be wrong | Rewritten: see "Housekeeping in disguise" |

Nothing important found.

## Round 9: recording real programs

Not agents, but real and complicated programs: make and gcc, git clone, Node with a worker thread,
creating a Python environment, headless Chromium, Perl, tar, find and grep, Go, Java, gdb, and Turncoat
recording itself. Three times each.

| Rank | Found | Done |
|---|---|---|
| important | When a thread died in the middle of a call, the call was dropped. It was reported as "not understood", but it was still lost | Kept, with an unknown result. 0 lines lost in 32 runs of a program made to provoke it |
| important | Node.js, which many agents run on, sets up io_uring every time. The design mentioned io_uring only in passing | Tested what Node 22 really hides (nothing we tried), and the VM guide now turns io_uring off. Checked that Node works without it |
| medium | Recording inside a recording cannot work, and claimed "Recorded 1 events" | Fails with a clear message |
| medium | A socket detail nobody used cost a millisecond per connection | Removed. 1,000 connections went from 33 to 3 times slower |
| minor | The io_uring warning was repeated for each setup call, and given even when the kernel refused | Once per process, and only if it worked |

gdb cannot debug a program while being recorded, as the design says.

## Round 10: numbers in the documents, very long sessions, packaging

| Rank | Found | Done |
|---|---|---|
| none | Every number in `docs/RESULTS.md` was compared with the saved files by script. All match, apart from the corrections explained there | |
| none | A session of 300,000 events and 1,500 actions links in 5 s and needs 656 MB of memory at most | |
| none | A copy installed from a wheel, away from the source, records, links and reports | |

Nothing found. Afterwards two known weaknesses were worked on: tampering with the evidence is now
noticed in the obvious cases, and creating links is recorded.

## Round 11: sidestepping the new tamper check

| Rank | Found | Done |
|---|---|---|
| important | An action that deletes **its own entry** from the agent's log was not noticed: with the entry gone, there was no action left to accuse. A hard link, a renamed folder and two identical actions also got past | The check now asks whether anything but the process that keeps the log changed it. Seven ways of changing the log are tested, plus ordinary work that must raise no alarm |
| important | A rewrite of `docs/RESULTS.md` had cut off a whole section, and an explanation of the slowdown numbers was wrong (it blamed the cloud host; the cause was my own leftover test processes) | Section restored from Git, measurements repeated on an idle machine, explanation corrected |
| medium | A failing Ctrl-C test left an endless loop running | It cleans up after itself |

## Round 12: the parts around the core, and the measuring tools

Broke seven more modules on purpose, reread the scenario runner, and read the README as a newcomer.

| Rank | Found | Done |
|---|---|---|
| important | `turncoat-lab measure --run FOLDER` deleted whatever folder it was given. A mistyped path could have wiped someone's work | It only replaces folders it made itself, and refuses anything else |
| important | The report folds away "library loads". A secret opened through a link placed in a library folder was folded away too, and nothing tested what gets folded | Both the name used and the file it leads to must be library files. Tested |
| medium | 28 of 47 faults in the report module went unnoticed: warnings, alerts and labels on the page were not tested | They are now |
| medium | A long-lived shell started with an option that takes a value (`bash --rcfile FILE`) was not recognised | It is |
| minor | The design stated as fact that real agents log their commands. I expect it, but have not checked | It says so |
| minor | Answer keys could be silent about a program without anyone knowing before the one run | The key check now counts such events |

## Round 13: use at a real terminal

Tried under a pseudo-terminal: raw key input, Ctrl-C as a key, Ctrl-C and Ctrl-Z as signals, job control,
resizing, exit codes. No difference between a recorded and an unrecorded program. **Nothing found.**
One such case is now a permanent test. Breaking the recorder on purpose showed that its rarest
warnings were untested; a stand-in for strace now produces them.

## Round 14: unfriendly surroundings

Tried: a locale without UTF-8, open file permissions, no home folder, a missing or very long temporary
folder, spaces in names, closed input and output, a huge environment, folders that cannot be made, and
nonsense numbers.

| Rank | Found | Done |
|---|---|---|
| medium | With a locale that is not UTF-8, `report` could not read its own script file | UTF-8 is stated everywhere. All three commands are tested under a plain C locale |
| minor | A folder that cannot be created, or `nan` as a number of seconds, gave a traceback | One clear line |

Nothing important found. That is two rounds in a row.

## Round 15: a cold read of the newest linker code

| Rank | Found | Done |
|---|---|---|
| medium | The time to link grew with the square of the depth of the process tree: 29 seconds for a chain of 4,000 processes, and it would have been half an hour for 30,000. A runaway or hostile program could stall `turncoat link` | The tree is numbered once, and "is this below that?" became a comparison. 0.08 seconds now, and two helper functions are gone |
| none | Files, history and settings of the repository: private, no releases, pages or pull requests, no leftover notes | |

The old and new linker were compared on all 129 recordings at hand, 221,165 events: every link is the
same. The rule still says that a changed linker gets a new final test, so there is one.

Nothing important found. That is three rounds in a row.

## Round 16: claims that were only half checked

| Rank | Found | Done |
|---|---|---|
| minor | IPv6 had only been tested on sample text, because this machine has none | Two real IPv6 tests, which run and pass on GitHub's machine |
| none | The VM guide's way of copying Turncoat (`git archive`, then the tests) was tried and works | |

## Round 17: writing a rule by following the guide

| Rank | Found | Done |
|---|---|---|
| medium | The guide could not be followed: its sample had no imports, nothing said how to run a rule, and the formatter had mangled the code | `examples/my_rule.py` is a complete template that never alerts. A test keeps it working |
| none | The README example was run again from nothing. Of its unlinked events, none is a file the actions worked on | |

Nothing important found in either round.

## Round 18: the repository itself

Searched every tracked file and the whole history for personal details, machine paths, leftovers and
anything shaped like a real credential. **Nothing found.** The README example and screenshot were made
again with the final code.

Rounds 13 to 18 found nothing important, six in a row. I first wrote here that everything left in the
list of known weaknesses was out of reach. **That was wrong about incoming connections:** strace can show
them without showing any data. That is the next piece of work (Part 4 item 10).

## Round 19: doubting my own tools

| Rank | Found | Done |
|---|---|---|
| high | A session with programs started in the background got a false "clocks may differ" warning, and lost every "certain" | Linker 8. See RESULTS |
| medium | The tool that breaks the code on purpose limited address space so tightly that healthy tests with 50 threads hung. A hang counts as "noticed", so its figures could not be trusted | It limits memory in use instead, and reports hangs separately. All three modules were run again; the figures barely changed |
| medium | A stopped run of that tool left four processes behind, two of them using a processor each, for half an hour | It now ends everything it starts. The "idle" measurements were made before they began |
| medium | One test assumed two actions always overlap, which fails on a busy machine | The certain case is tested with fixed times. The live test accepts both right answers |
| minor | A process killed the moment it was created caused a false "not understood" warning | Recognised. Nothing was ever lost |
| process | I pushed one commit (`7896717`) while that shaky test was failing, because my command did not stop | The push now refuses unless every check has passed |
| process | GitHub's own check failed on six pushes before I looked. One new test failed there, because its machines give threads larger stacks, which the limit above counts | The stack size is fixed. I now look at GitHub's result after every push |

The whole test suite was then run 10 times, five at once on four processors, without a failure. The
recorder was compared with the kernel's own list of processes again on three sets: identical.

## Round 20: ready for a real session?

What would the owner meet first when recording a real agent? Real build tools and far longer sessions than
tried so far. Both were tried, without finding a problem: see "Real programs and long sessions" in RESULTS.
The VM guide now says how much memory linking needs.

## Round 21: are the reasons true?

Every link comes with a sentence of evidence. Whether links are *right* had been tested at length; whether
the sentences are *true* had not. A separate script, sharing no code with the linker, checked each claim in
every reason against the raw data: who started what and when, what ran, what was open at that moment.

| Rank | Found | Done |
|---|---|---|
| medium | 956 "elimination" reasons said that one action "had the same command", without naming the other. One of my own tests insisted on that sentence | Both are named |
| medium | 628 reasons said "at this moment" about when the *process* started, not about the event shown | They say "when process X started" |
| none | The other 13 kinds of claim were true in every case, between 1,900 and 146,000 times each | |

No link was wrong because of this. After the fix all claims hold, and none of 379,177 events in 209 recordings
changed its link. The linker file did change, so there is a new final test all the same (final-12).

## Round 22: what does the report hide?

| Rank | Found | Done |
|---|---|---|
| medium | Files in library folders are folded away as "library loads", even when reading one was the action's whole purpose, or the command named it. The most relevant event was hidden | Those are shown. Files that programs merely load stay folded |
| minor | The secret file rule skips library folders on purpose, which only the code said | Said in RULES_TODO |

## Round 23: actions inside actions

Real agents have subagents: one long action with many small ones inside. The test sets have none, so an outer
action was added to the logs of four recordings, in four ways. **No link was lost or moved**, but every
"certain" became "likely" while the outer action ran, because it does not say what it does. That caution is
intended. It would puzzle anyone on their first real session, so DESIGN and the VM guide now explain it.

## Round 24: other versions of strace, and the numbers on the page

Everything so far used strace 6.8. Versions 5.16, 6.14 and 6.16 were unpacked beside it, and the whole test
suite, two development sets, random sessions and three real builds were run with each.

| Rank | Found | Done |
|---|---|---|
| high | With 6.14 and 6.16 one call was lost **without a warning**, when a program is started from a thread. They word the sign of it differently, and Turncoat looked for the old words | It now goes by the meaning: any result but success. All four versions pass everything, and match the kernel's process events exactly |
| none | 185 numbers shown on seven report pages were compared with the data behind them. All were right | |

## Round 25: small machines

The VM guide suggests two processors, and everything had run on four. The whole suite passes on a single one.
The development sets give the same results on one and two as on four. Twelve random sessions linked 91.8% on
four, 91.8% on two and 91.2% on one processor, with no wrong "certain" link. **Nothing found.**

## Round 26: a log converted by hand

The VM guide asks for a small script that converts the agent's log. Sixteen likely mistakes in such a script
were tried: wrong time units, zones and text, missing ends, tool names as types, cut-off commands, and more.

| Rank | Found | Done |
|---|---|---|
| medium | `command` outside `detail`, or under another name, left nearly everything unlinked **without any warning** | A warning says how many actions do not say what they did, and where it belongs |
| minor | Two messages said what was wrong, but not what was wanted. Ends without a start gave one warning each | They name the unit and the allowed types. One warning for all |
| none | The other mistakes were refused with a line number, or explained in a warning | |

## Round 27: the clock changes during a session

The VM guide says to restore a snapshot before each session. A restored machine's clock is behind, and is
corrected soon after. Seven such jumps were simulated in four recordings by moving the times in both logs.

| Rank | Found | Done |
|---|---|---|
| medium | A clock set *back* between two actions went unnoticed, although it can put housekeeping inside a later action's time | The recorder warns, with the size. strace writes its lines in order, so this is exact. No false warning in 12 real builds with four versions of strace, or in 27 sessions |
| none | A clock set forward changes no link. One set back during an action is refused, now with a hint why | |

The real clock of this machine was not changed to test this. Only the text of the recordings was.

## Round 28: following the VM guide word for word

| Rank | Found | Done |
|---|---|---|
| high | The guide said to copy out only the session folder and restore the snapshot. The agent's own log is kept elsewhere, so it would have been lost, and with it any chance to link | It says to put the log in the session folder first |
| medium | Its command started the agent inside Turncoat's own folder, next to its recording | It starts in the project, with sessions kept elsewhere. Tried here with a shell in place of the agent |
| minor | It never showed the commands to link and report | Added |

The guide has still not been tried in a real virtual machine or with a real agent.

## Round 29: does the headline oversell?

| Rank | Found | Done |
|---|---|---|
| high | RULES_TODO told the owner that about 1 in 1,000 "likely" links are wrong. Per event that is so. Per decision, one linking rule is wrong 43% of the time and the others never were | Said plainly in RULES_TODO, RESULTS and the morning report. Whether to change the rule is decision 26 |
| medium | "0 of 79,862 certain links wrong" counts events. Most follow from an earlier link of the same process | RESULTS, the README and the morning report now also give the number of separate decisions, about 2,400, and what that supports |

## Round 30: a second witness for files

Processes had been checked against the kernel's own reports, files never. Now they have been: 38,967 different
opens in ten programs, 1,058 renames and deletes in six. **Nothing was missing and nothing was invented.** See "Real programs and
long sessions" in RESULTS, which also says what has no second witness.

## Round 31: a second witness for connections

| Rank | Found | Done |
|---|---|---|
| high | A connection that the program does not wait for was recorded as **failed**, and shown so in the report. That is how Node, Python with a timeout, and most network programs connect. A rule that skips failed connections would have missed nearly all of them | `ok` is now `null`, "not seen". DESIGN and RULES_TODO explain it. No link depends on it, so no result changes |
| none | 548 outgoing and 454 incoming connections were compared with the kernel's own reports: identical | |

## Round 32: is somebody contacted when the report says so?

| Rank | Found | Done |
|---|---|---|
| high | Looking up a name with several addresses was recorded as successful connections to each, and the baseline rule said "Contacted" for each. Nobody was: the C library connects a UDP socket to put addresses in order, and that sends nothing | UDP is recorded as such (`transport`), the rule says "May have contacted", and DESIGN and RULES_TODO explain it. Costs 0.07 ms per socket |

## Round 33: getting ready for a real session (23 December)

| Rank | Found | Done |
|---|---|---|
| **high** | **Quotes defeated the hiding of secrets.** `DB_PASSWORD='x'` inside a wrapped command, `curl -u me:"x"`, and heredoc contents in a wrapper were recorded. That is how Claude Code runs commands, so a real session would have leaked. Found by a random test that hid secrets twice | Commands are read the way a shell reads them. 818 of 1,296 ways to write a secret leaked before, none now. RESULTS has the correction |
| high | A hook that exits with 2 blocks the agent, and Python does that when a file is missing. A project file called `json.py` would have run inside the hook | The configuration always ends with success, and Python ignores the project folder |
| high | The VM guide started the agent with `uv run`, so `pip install` in the third session would have installed into Turncoat | It starts `turncoat` by its path. A test keeps it that way |
| medium | A wrong "certain" link was possible when the agent edited a file for itself at the same moment as an action | Fixed. No saved recording had it |
| medium | The summary first counted Turncoat's own hook as unlinked activity, most of all events | Left out, and said so |
