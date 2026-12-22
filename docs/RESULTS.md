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
