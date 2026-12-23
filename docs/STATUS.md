# Status

Resume here. Order of work is in the owner's brief: Part 1 core, Part 2 improvements, Part 3
reviews, Part 4 extended work.

**Extended work clock:** started **2026-12-22 20:22:28 UTC** (from `date`). Keep working until at least 4 hours
after that, unless nothing useful is left; then stop and say so. Do not stop at the first morning
report. *Work ended at 00:22:41 UTC on 2026-12-23, just over 4 hours.*

## Part 1
- [x] 1 Test the machine
- [x] 2 Rules and design
- [x] 3 Stand-in agent
- [x] 4 Recorder
- [x] 5 Linker
- [x] 6 Measure: development 84.4% (misses the 90% target), final-1 98.5% (meets it). See `docs/RESULTS.md`
- [x] 7 Commands
- [x] 8 Rule interface and two baseline rules
- [x] 9 GitHub Actions (first run passed)

## Part 2
Each item gets its "done" line here before work on it starts.

- [x] **1 Study every development linking mistake.** Done when: every wrong or unknown link in the
  development set is traced to a cause and listed in `docs/RESULTS.md`; each cause is either fixed in
  general form with its own test, or explained as impossible from the evidence; the new linker is
  committed; a new final set at least as hard as development is written after that and run once; the
  old result is still shown.
  *Result: no wrong "certain" links, but final-2 links 88.1% and the target is 90%.*
- [x] **2 Stress it.** Done when: tests cover 10,000+ events, 50 parallel processes, truncated and
  missing logs on both sides, clocks that differ, odd file names and corrupted input; each either
  gives correct links, or a warning or error a person can act on; none produces a wrong "certain"
  link; large inputs finish in seconds.
  *Result: `tests/test_stress.py`. Found and fixed one real bug: a line holding only `null` was taken
  for a cut-off ending and silently ended the file. 102,000 events with 1,000 actions link in 4.6 s.*
- [x] **3 Property-based tests.** Done when: Hypothesis builds random process histories, renders them
  as interleaved strace text and the parser recovers them exactly; random text never crashes the
  parser or redaction; random sessions with known answers never get a wrong "certain" link; links do
  not depend on event order or on shifting both clocks together; any failure found is kept as a plain
  test.
  *Result: `tests/test_properties.py`. Found two real parser bugs, both fixed and kept as plain tests:
  an endless loop when an orphan process execs from a thread, and a crash when a process ends while
  another of its threads is in the middle of a call.*
- [x] **4 Recording slowdown.** Done when: at least four kinds of workload are timed plain, with
  ordinary strace and with any improvement, at least 10 rounds each in mixed order; medians and
  ranges are in `docs/RESULTS.md`; an improvement is adopted only if it records the same events and
  processes left behind still work afterwards.
  *Result: switched to seccomp mode. File-heavy work went from 66 to 18 times slower, small reads and
  writes from 401 to 2.1 times. Later, longer measurements are in `docs/RESULTS.md`.*
- **5 and 6 are not built.** They were skipped under the owner's rule, because final-2 missed the target. On
  23 December the owner looked at it again and decided: **build only item 7**, with the additions below. So
  there are no simulated off-task sessions and no evaluator, and nothing is measured about detection.
- [x] **7 Importer for Claude Code hook logs, and getting ready for a real session.** See the next section.
- [x] **8 Improve the report.** Done when: it has text search, filters by status, kind and action, a
  process tree, and works by keyboard alone; it reads well at 390 pixels wide and in dark mode; a
  10,000-event session stays quick; hostile names stay harmless; all checked by looking at
  screenshots.
  *Result: checked in Chromium at 1200 and 390 pixels, light and dark, by keyboard. 10,000 events load
  in 0.07 s and 100,000 in 0.4 s. No script errors on the hostile page. The browser checks were done by
  hand and are not in the test suite.*
- [x] **9 README.** Done when: a stranger with Linux, uv and strace can go from clone to report by
  copying commands; the example is real and its output is pasted from a run; limits come before the
  instructions.
- [x] **10 Virtual machine guide.** Done when: it covers isolation, accounts, keys, snapshots,
  recording, checking by hand and clean-up, and says that none of it has been tried with a real agent.

## Item 7 and six additions, 23 December: what "done" means
1. [x] **Importer.** It follows the current official hook reference, with the date it was read. Action IDs,
   commands, paths, start and end times, failures, background commands and subagents survive. A field the
   reference does not provide is reported as missing, never made up. A broken log is refused with a line
   number. It is marked UNVERIFIED on real sessions wherever it is mentioned.
2. [x] **Hook configuration.** A ready file to copy. What it saves holds no file contents, no command
   output and no recognisable secret, which a test checks by planting fake ones. A mistake in the set-up
   can never block or change what the agent does.
3. [x] **"Triggered by" notes.** When action B contacts a server that action A started, A stays the cause
   and a separate note names B, only where the evidence singles out one connection. No existing link
   changes, shown on every saved recording that can still be read.
4. [x] **Repeated touches are marked** in the data as well as in words, so a rule can skip them. Tested, and
   counted on the saved recordings.
5. [x] **VM guide** for three short harmless sessions, model access without the owner's main account, a
   spending limit, revoking access, and a check for timeouts caused by slow recording.
6. [x] **A command that sums up a session:** events linked, unknowns by reason, fields the log lacks, and how
   much recording slowed things down, as far as that can be known.

No real agent is run. No multi-step rule is written. At the end: everything from a fresh clone, push, stop.
*Done. The guide was rehearsed command by command with a stand-in called `claude`. Three things were left out:
installing packages, installing Claude Code, and turning off io_uring.*

## Part 3
Review rounds from a fresh clone, logged in `docs/REVIEWS.md`. Rounds 5 and 6 found nothing important,
so Part 3 ended there. More rounds follow under Part 4 item 8.

## Part 4: what "done" means
1. [x] **Repeat the linking measurements.** At least 10 recordings of the development set on an idle
   machine and 10 on a machine kept busy by a CPU and disk load. Report minimum, median and maximum
   for links correct and for wrong "certain" links, by event type. Every run is counted, including bad ones.
2. [x] **Two more final sets.** *Finals 3 and 4 missed the target, finals 5 and 6 (with linker 5) met
   it.* Both contain wrapped commands, long-lived shells, PID namespaces and
   many threads, in shapes not used before. Linker commit noted first, each set run once, results
   files never overwritten, all results in the report, nothing tuned afterwards.
3. [x] **Dependence on the agent log.** The same recordings linked with: no commands or paths; times
   rounded to 10 ms, 100 ms and 1 s; clocks wrong by several amounts both ways. A table of correct,
   unknown, wrong and wrong-"certain" for each.
4. [x] **More property-test examples.** At least 50 times the normal number of examples per property.
   Every failure found becomes a plain, permanent test. If none are found, say so.
5. [x] **Break the code on purpose.** A list of small deliberate faults in the linker, parser and
   redaction, each run against the tests. Every fault is either caught, or gets a new test, or is
   shown to change nothing.
6. [x] **Secret leaks.** Planted fake secrets in many forms, searched for in events, links, report,
   terminal output and error messages. Every leak fixed or written down as a known limit, with a test.
7. [x] **Slowdown again.** At least 5 kinds of workload and at least 20 paired runs each, reported as
   median with spread.
9. [x] **Tampering, the first known weakness.** (Chosen once items 1 to 7 were done.) Done when: a
   recording changed, replaced or deleted while it is being made is reported; an action that writes
   to, renames or deletes the agent's log or the recording is named in a warning, or if it removed
   itself from the log, its program is; ordinary logging
   by the agent raises none; the design says what still gets past.
8. [x] **More review rounds** from a fresh clone, a different area each round. *Rounds 13 to 18 found
   nothing important. Round 19 did, by doubting my own tools. Rounds 20 to 32 looked at what the owner
   will meet next: real build tools, long sessions, other versions of strace, converting a log, the VM
   guide, how strong the claims are. Most found something.*
10. [x] **Incoming connections, the next weakness that strace can reach.** (Chosen at 22:36 UTC, after I
    had wrongly written that nothing was left.) Done when: a program that opens a port or accepts a
    connection is recorded, with the address, no data, and the time the connection arrived rather than
    when the wait began; refused and empty waits make no event; this holds on real programs, not only
    on typed-in strace text; the linker file is unchanged, so earlier final results stand; the
    development sets give the same links as before; the slowdown is measured again; a new final set
    about servers, written after the code is frozen, is run once and reported whatever it says.
    *Result: done. Final-9 met the target but raised a false clock warning, so the linker did change after
    all (linker 8), and final-10 was written for it: 92.1%, no wrong link.*

At the end: rerun everything from a fresh clone, update `docs/MORNING_REPORT.md` with actual start
and end times, commit, push, stop. *Done.*

## Where to resume
Everything asked for is finished. Part 2 items 5 and 6 are not built, by the owner's decision (28). The other open questions are in `docs/MORNING_REPORT.md` under "Decide first". The most
valuable next step is a few short recordings of a real agent, following `docs/VM_GUIDE.md`.
