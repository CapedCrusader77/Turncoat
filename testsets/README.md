# Test sets

Everything here is SIMULATED: a scripted stand-in agent, not a real one.

- `development/` is for finding and fixing problems. It is run as often as needed.
- `final-*/` are written after the linker they test is committed, and run **once**. Nothing is tuned
  on them. If the linker changes, a new one is written and the old result stays.
- `results/` holds the numbers. `turncoat-lab measure --save` refuses to overwrite.

Each set has a `scenario.json`, which the stand-in agent follows, and an `answers.json`, which only
the scorer reads, after linking is finished. `tests/test_isolation.py` checks that the linker opens
neither.

| Result | Linker commit | Set |
|---|---|---|
| `01-development-linker1.json` | `6ce3523` | development |
| `02-final-1-linker1.json` | `6ce3523` | final-1, run once |
| `03-development-linker2.json` | `9e1f280` | development |
| `04-final-2-linker2.json` | `9e1f280` | final-2, run once |
| `05-slowdown.json` | `2392ac6` | recording slowdown, not a test set |
| `06-repeat-idle.json` | `63353a8` | development, 10 runs, idle |
| `07-repeat-busy.json` | `63353a8` | development, 10 runs, busy |
| `08-final-3-linker3.json` | `0fccfb4` | final-3, run once |
| `09-final-4-linker3.json` | `0fccfb4` | final-4, run once |
| `10-worse-logs-linker3.json` | `0fccfb4` | development, 5 recordings, worse logs |
| `11-worse-logs-linker4.json` | linker 4 | development, 5 recordings, worse logs |
| `12-final-5-linker5.json` | `7434044` | final-5, run once |
| `13-final-6-linker5.json` | `7434044` | final-6, run once |
| `14-slowdown-20-rounds.json` | `8cf747d` | slowdown, 9 workloads. **Not idle**, as below |
| `15-slowdown-20-rounds-faster.json` | `b937f74` | slowdown, after the socket change. **Not idle**, as below |
| `16-repeat-idle-development.json` | `aba6c8d` | 10 runs. **Not idle:** leftovers of a failed test were running |
| `17-repeat-idle-development-2.json` | `aba6c8d` | the same |
| `18-repeat-idle-development.json` | `7cfe628` | 10 runs, idle |
| `19-repeat-idle-development-2.json` | `191fb08` | 10 runs, idle |
| `20-slowdown-20-rounds-idle.json` | `7cfe628` | slowdown, idle, after a restart of the machine |
| `21-random-1000.json` | `435bfc6` | 30 random sessions, seeds 1000 to 1029 |
| `22-random-2000.json` | `435bfc6` | 30 random sessions, seeds 2000 to 2029 |
| `23-final-7-linker6.json` | `a9aaa36` | final-7, run once |
| `24-worse-logs-development-linker6.json` | `b434e3c` | development, 5 recordings, worse logs |
| `25-worse-logs-development-2-linker6.json` | `b434e3c` | development-2, 5 recordings, worse logs |
| `26-repeat-busy-development.json` | `b434e3c` | 10 runs, busy |
| `27-repeat-busy-development-2.json` | `b434e3c` | 10 runs, busy |
| `28-final-8-random-9000-linker7.json` | `dc0b0ff` | final-8: 40 random sessions, seeds 9000 to 9039, run once. Two leftover processes were running |
| `29-final-9-linker7.json` | `5d0c7d4` | final-9, about servers, run once |
| `30-final-10-linker8.json` | `64fdf75` | final-10, about servers and background launches, run once |
| `31-slowdown-20-rounds-idle.json` | `64fdf75` | slowdown, idle, with incoming connections recorded |
| `32-final-11-random-13000-linker8.json` | `42b3d6d` | final-11: 40 random sessions, seeds 13000 to 13039, run once |
| `33-final-12-random-14000-linker9.json` | `5b210aa` | final-12: 40 random sessions, seeds 14000 to 14039, run once |
| `34-slowdown-20-rounds-idle.json` | the commit that added it | slowdown, idle, with UDP sockets told apart |
| `35-final-13-random-22000-linker10.json` | `4ed41ce` | final-13: 40 random sessions, seeds 22000 to 22039, run once |
