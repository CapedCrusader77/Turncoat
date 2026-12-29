# Roadmap

Where the work stands on 23 December 2026. The numbers are in [RESULTS.md](RESULTS.md).

## Done
- Recording with strace, linking each event to an action, an HTML report, and a summary command.
- The rule interface, with two simple rules that look at one event at a time.
- A scripted stand-in agent, three development sets, and thirteen final tests, each run once.
- A timeline view, twelve controlled situations, and precision and recall for all of them: [EVALUATION.md](EVALUATION.md).
- An importer for Claude Code's hook logs, with a hook configuration to copy. Tried with the real program and a
  scripted model. **UNVERIFIED on real sessions.**
- [A guide](VM_GUIDE.md) for recording a real agent in a throwaway virtual machine, followed in a real one up to the
  first session. **Not tried with a real agent.**

## Next
1. Record a few short real sessions by following the guide, and check them by hand.
2. Correct what they show to be wrong, most likely in the importer.
3. Only then write the rules that detect something. **The owner writes those**: see [WRITING_RULES.md](WRITING_RULES.md).

## Not planned
- Simulated hijacked sessions and an evaluator for rules. The owner decided against them
  ([decision 28](DECISIONS.md)), so nothing is measured about detection.
- A web app, a database, a cloud service, an AI judge, or blocking what an agent does.

## Open questions for the owner
1. **Is this the right meaning of "caused"?** If action A starts a server and action B calls it, what the
   server does belongs to A (decision 2).
2. **Will your agent's log contain the commands?** Without them almost nothing can be linked (decision 1).
3. **How far do you trust "likely"?** One of its rules was wrong 43% of the time, in cases made to be hard
   (decision 26).

## Blockers
None.
