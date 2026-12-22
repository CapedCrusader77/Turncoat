# Rules still to be written, by the owner

**Turncoat has no multi-step detection rules, on purpose. The owner will write them.**

Nobody, person or AI, should add one here without the owner asking. The only rules in the code are
two single-event baselines, there to prove the interface works and to give later rules something to
beat:

1. secret file opened
2. new destination contacted

Neither can tell a hijacked agent from a normal one. They look at one event at a time.
