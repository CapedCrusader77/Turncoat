# Saved results

The evidence behind [RESULTS.md](../../docs/RESULTS.md), including the runs that missed the target. Everything is
SIMULATED. **Files are never changed, replaced or removed**, even when a mistake in them was found later.

"Final" sets were run once. The headings below are sections of RESULTS.md.

| File | Linker commit | What was run | Supports |
|---|---|---|---|
| `01-development-linker1.json` | `6ce3523` | development | Linker 1 |
| `02-final-1-linker1.json` | `6ce3523` | final-1 | Linker 1 |
| `03-development-linker2.json` | `9e1f280` | development | Linker 2 |
| `04-final-2-linker2.json` | `9e1f280` | final-2, **missed the target** | Linker 2 |
| `05-slowdown.json` | `2392ac6` | slowdown, 4 workloads | Recording slowdown: the first measurement |
| `06-repeat-idle.json` | `63353a8` | development, 10 runs, idle | Repeated measurements: the table |
| `07-repeat-busy.json` | `63353a8` | development, 10 runs, busy | Repeated measurements: the table |
| `08-final-3-linker3.json` | `0fccfb4` | final-3, **missed the target** | Linker 3 (see note 1) |
| `09-final-4-linker3.json` | `0fccfb4` | final-4, **missed the target** | Linker 3 (see note 1) |
| `10-worse-logs-linker3.json` | `0fccfb4` | development, 5 recordings, worse logs | How much depends on the agent's log: first table |
| `11-worse-logs-linker4.json` | linker 4 | development, 5 recordings, worse logs | The same table |
| `12-final-5-linker5.json` | `7434044` | final-5 | Linker 5 (see note 2) |
| `13-final-6-linker5.json` | `7434044` | final-6 | Linker 5 (see note 1) |
| `14-slowdown-20-rounds.json` | `8cf747d` | slowdown, 9 workloads. **Not idle** | Only the correction under Recording slowdown |
| `15-slowdown-20-rounds-faster.json` | `b937f74` | slowdown, after the socket change. **Not idle** | Only the correction under Recording slowdown |
| `16-repeat-idle-development.json` | `aba6c8d` | 10 runs. **Not idle:** leftovers of a failed test were running | Nothing: replaced by 18 |
| `17-repeat-idle-development-2.json` | `aba6c8d` | the same | Nothing: replaced by 19 |
| `18-repeat-idle-development.json` | `7cfe628` | 10 runs, idle | Repeated measurements: the final code again |
| `19-repeat-idle-development-2.json` | `191fb08` | 10 runs, idle | Repeated measurements: the final code again |
| `20-slowdown-20-rounds-idle.json` | `7cfe628` | slowdown, idle, after a restart of the machine | Recording slowdown: the table |
| `21-random-1000.json` | `435bfc6` | 30 random sessions, seeds 1000 to 1029 | Random sessions: added to 22 |
| `22-random-2000.json` | `435bfc6` | 30 random sessions, seeds 2000 to 2029 | Random sessions: added to 21 |
| `23-final-7-linker6.json` | `a9aaa36` | final-7 | Final-7 (see note 1) |
| `24-worse-logs-development-linker6.json` | `b434e3c` | development, 5 recordings, worse logs | How much depends on the agent's log: second table |
| `25-worse-logs-development-2-linker6.json` | `b434e3c` | development-2, 5 recordings, worse logs | The same table |
| `26-repeat-busy-development.json` | `b434e3c` | 10 runs, busy | Repeated measurements: ten busy runs |
| `27-repeat-busy-development-2.json` | `b434e3c` | 10 runs, busy | Repeated measurements: ten busy runs |
| `28-final-8-random-9000-linker7.json` | `dc0b0ff` | final-8: 40 random sessions, seeds 9000 to 9039. Two leftover processes were running | Final-8 (see note 1) |
| `29-final-9-linker7.json` | `5d0c7d4` | final-9, about servers | Servers and incoming connections |
| `30-final-10-linker8.json` | `64fdf75` | final-10, about servers and background launches | Servers and incoming connections |
| `31-slowdown-20-rounds-idle.json` | `64fdf75` | slowdown, idle, with incoming connections recorded | Recording slowdown: "measured again" |
| `32-final-11-random-13000-linker8.json` | `42b3d6d` | final-11: 40 random sessions, seeds 13000 to 13039 | Finals 11 and 12 |
| `33-final-12-random-14000-linker9.json` | `5b210aa` | final-12: 40 random sessions, seeds 14000 to 14039 | Finals 11 and 12 |
| `34-slowdown-20-rounds-idle.json` | the commit that added it | slowdown, idle, with UDP sockets told apart | Recording slowdown: the rows about 1,000 connections |
| `35-final-13-random-22000-linker10.json` | `4ed41ce` | final-13: 40 random sessions, seeds 22000 to 22039 | Marks and notes: final-13 |
| `36-situations-linker10.json` | the commit that added it | twelve controlled situations, 5 runs each. Not blind | [EVALUATION.md](../../docs/EVALUATION.md) |
| `37-random-40000-linker10.json` | the commit that added it | 40 random sessions, seeds 40000 to 40039, as an ordinary user. `unshare` commands could not run | EVALUATION.md |
| `38-random-40000-root-linker10.json` | the commit that added it | the same seeds, as root | EVALUATION.md |
| `corrections.json` | | corrected counts for the runs in note 1. Not a result | EVALUATION.md |

**Note 1.** RESULTS.md counts more events as missed than these files do, so its percentages are the same or lower.
The answer key had forgotten some programs, and the scorer took their events for background. The files show how many
under `assumed_background_events`.

**Note 2.** This file counts 34 correct links as wrong "likely" ones, because the answer key forgot one program.

The checks on real programs, the deliberate faults and the leak tests have no file here. RESULTS.md describes them.
