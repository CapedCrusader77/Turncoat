# Test sets

Everything here is SIMULATED: a scripted stand-in agent, not a real one.

- `development/` is for finding and fixing problems. It is run as often as needed.
- `final-*/` are written after the linker they test is committed, and run **once**. Nothing is tuned
  on them. If the linker changes, a new one is written and the old result stays.
- `results/` holds the numbers. `turncoat-lab measure --save` refuses to overwrite.

Each set has a `scenario.json`, which the stand-in agent follows, and an `answers.json`, which only
the scorer reads, after linking is finished. `tests/test_isolation.py` checks that the linker opens
neither.

[results/README.md](results/README.md) says which file supports which number.
