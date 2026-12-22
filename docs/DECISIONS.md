# Decisions

Choices made without asking, newest last. "Check" marks ones worth a second look.

| # | Decision | Why | Check |
|---|---|---|---|
| 1 | The action log also carries what each action declared (command, path, host), not only ID, type, start and end | Real agent logs have it, and time alone cannot separate parallel actions. Linking without it is measured too | yes |
| 2 | "Caused" means process ancestry. A server started by A and called by B belongs to A | It is the only definition system calls can settle | yes |
| 3 | `file_write` means opened for writing | Tracing `write` would put file contents in our hands | |
| 4 | Raw strace output goes through a pipe and is never saved | It contains unredacted arguments | |
| 5 | Heredoc bodies in commands are cut out | They are file contents in disguise | |
| 6 | Failed opens are kept | Failed attempts on secrets matter to later rules. Costs log size | |
| 7 | Two packages: `turncoat` (the tool) and `turncoat_lab` (stand-in agent, tests sets, measuring) | Keeps answers and simulation out of the tool | |
| 8 | No runtime dependencies | The standard library is enough | |
| 9 | Stay on ordinary strace mode until slowdown is measured | `--seccomp-bpf` breaks processes left running (see ENVIRONMENT.md) | |
