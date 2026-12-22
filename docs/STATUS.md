# Status

Resume here. Order of work is in the owner's brief: Part 1 core, Part 2 improvements, Part 3
reviews, Part 4 extended work.

**Extended work clock:** started **2026-12-22 20:22:28 UTC** (from `date`). Keep working until at least 4 hours
after that, unless nothing useful is left; then stop and say so. Do not stop at the first morning
report.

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
- [ ] **5, 6, 7 are skipped for now** under the owner's rule, because final-2 misses the target. They
  come back only if both of the next two final sets (Part 4 item 2) meet both targets. Fixed on
  2026-12-22 before those sets were written.
- [ ] **2 Stress it.** Done when: tests cover 10,000+ events, 50 parallel processes, truncated and
  missing logs on both sides, clocks that differ, odd file names and corrupted input; each either
  gives correct links, or a warning or error a person can act on; none produces a wrong "certain"
  link; large inputs finish in seconds.

## Part 3
Review rounds from a fresh clone, logged in `docs/REVIEWS.md`, until two in a row find nothing
important.

## Part 4: what "done" means
1. **Repeat the linking measurements.** At least 10 recordings of the development set on an idle
   machine and 10 on a machine kept busy by a CPU and disk load. Report minimum, median and maximum
   for links correct and for wrong "certain" links, by event type. Every run is counted, including bad ones.
2. **Two more final sets.** Both contain wrapped commands, long-lived shells, PID namespaces and
   many threads, in shapes not used before. Linker commit noted first, each set run once, results
   files never overwritten, all results in the report, nothing tuned afterwards.
3. **Dependence on the agent log.** The same recordings linked with: no commands or paths; times
   rounded to 10 ms, 100 ms and 1 s; clocks wrong by several amounts both ways. A table of correct,
   unknown, wrong and wrong-"certain" for each.
4. **More property-test examples.** At least 50 times the normal number of examples per property.
   Every failure found becomes a plain, permanent test. If none are found, say so.
5. **Break the code on purpose.** A list of small deliberate faults in the linker, parser and
   redaction, each run against the tests. Every fault is either caught, or gets a new test, or is
   shown to change nothing.
6. **Secret leaks.** Planted fake secrets in many forms, searched for in events, links, report,
   terminal output and error messages. Every leak fixed or written down as a known limit, with a test.
7. **Slowdown again.** At least 5 kinds of workload and at least 20 paired runs each, reported as
   median with spread.
8. **More review rounds** from a fresh clone, a different area each round, until the time is up.

At the end: rerun everything from a fresh clone, update `docs/MORNING_REPORT.md` with actual start
and end times, commit, push, stop.
