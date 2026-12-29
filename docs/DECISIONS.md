# Decisions

Choices made without asking, newest last. "Check" marks ones worth a second look.

| # | Decision | Why | Check |
|---|---|---|---|
| 1 | The action log also carries what each action declared (command, path, host), not only ID, type, start and end | I expect real agent logs to have it (not checked), and time alone cannot separate parallel actions. Linking without it is measured too, and does not work | yes |
| 2 | "Caused" means process ancestry. A server started by A and called by B belongs to A | It is the only definition system calls can settle | yes |
| 3 | `file_write` means opened for writing | Tracing `write` would put file contents in our hands | |
| 4 | Raw strace output goes through a pipe and is never saved | It contains unredacted arguments | |
| 5 | Heredoc bodies in commands are cut out | They are file contents in disguise | |
| 6 | Failed opens are kept | Failed attempts on secrets matter to later rules. Costs log size | |
| 7 | Two packages: `turncoat` (the tool) and `turncoat_lab` (stand-in agent, tests sets, measuring) | Keeps answers and simulation out of the tool | |
| 8 | No runtime dependencies | The standard library is enough | |
| 9 | ~~Stay on ordinary strace mode until slowdown is measured~~ Replaced by 15 | `--seccomp-bpf` breaks processes left running (see DESIGN.md) | |
| 10 | Answer keys are checked with a command that never runs the linker | Typing mistakes in a key should not use up the one final run | |
| 11 | The report labels files that programs load at start-up as library loads and folds them away | They are most events and rarely matter. They stay one click away. Not folded: a file the action declared, or one named on the command line | |
| 12 | Baseline rules report once per file and action, or once per destination | Repeats add noise, not information | |
| 13 | **Items 5 to 7 of Part 2 skipped for now** | Final-1 met the targets, but final-2, which is harder and newer, links 88.1%. The brief says to skip them if the target is still missed. The kinder reading was available; I took the strict one. They return only if both next final sets meet both targets | **yes** |
| 14 | The linker was not changed in response to final-2 | Its misses have been seen now, so fixing them would be tuning on a final set. A fix needs the same cause to show up in development | yes |
| 15 | Use strace's seccomp mode. After recording ends, strace stays attached to processes left behind, with its output discarded | Up to 200 times less slowdown, and leftover processes keep working. The cost is one idle strace per recording until those processes end | yes |
| 16 | Refuse to link when the clocks clearly differ; never correct them silently | A wrong correction would create confident wrong links | |
| 17 | The recording has a checksum | One flipped digit could otherwise move a link. It is not protection against tampering | |
| 18 | Final-3 and final-4 are reported with corrected numbers, lower than their saved files | The answer keys had two gaps that hid 99 misses. The files stay as they were run | |
| 19 | Items 5 to 7 stay skipped | Both new final sets miss the 90% target, which was the condition written down beforehand | **yes** |
| 20 | A second development set, and linker 5 | Wrapped commands and long-lived shells were the largest weakness. I had seen finals 3 and 4 when choosing this, and say so in the results. Finals 5 and 6 were written after the linker was frozen | yes |
| 21 | **Items 5 to 7 still skipped, although finals 5 and 6 meet the target** | The condition for bringing them back was fixed in advance and was not met. Changing it afterwards would defeat its purpose. It is your decision now | **yes** |
| 22 | When a saved result and a corrected one differ, the lower one is the headline | Answer keys have had gaps in both directions | |
| 23 | Record `listen` and `accept`, with the same `connect` fields | Incoming connections were the largest listed blind spot strace could still reach without showing data. The linker needed no change: it goes by who started the server | |
| 24 | UDP without `connect` stays unrecorded | strace shows those calls only together with the data being sent. Your rule is never to *record* payloads; I read it strictly and do not let them reach Turncoat at all, not even to be thrown away. It would also be slow | yes |
| 25 | Linker 8: a background launch no longer looks like a clock error | Found in final-9, which is not how I want to find things: development-3 did not show it in 12 runs. So final-9 keeps its result, and linker 8 is judged only by a new set, final-10. On 147 earlier recordings no link moves to another action | yes |
| 26 | When the agent itself touches a declared target twice, both touches stay "likely" | In simulated sessions 43% of these were wrong. "Unknown" would be safer, but if a real edit opens its file twice, both belong to the action. Decide after the first real recordings. Since 23 December they are marked `repeated`, so a rule can skip them | **yes** |
| 27 | Trace `socket` to tell UDP from other connections | Otherwise every name lookup looks like contact with every address of that host. A program that does nothing but connect is now 5.4 times slower while recorded, instead of 3.7 | |
| 28 | Only item 7 is built, with six additions. Items 5 and 6 are not | The owner's decision on 23 December | |
| 29 | A small helper makes the hook log, instead of a one-line shell command | Hook inputs have no time and do hold file contents. A one-liner would save everything first | |
| 30 | The hook configuration ends in `\|\| true` and runs Python with `-I` | Exit code 2 blocks the agent's tool, and Python uses 2 when a file is missing. Without `-I`, a file called `json.py` in the project would run inside the hook | |
| 31 | Subagent calls get their own action type, `subagent`, that is never a cause | As `other` they would turn every "certain" during them into "likely". What subagents do is logged separately, with their ID | |
| 32 | "Triggered by" is worked out after linking, in its own module | That way it cannot change a link. A note is left out whenever two callers are possible, even if one is more likely | |
| 33 | Notes are only for servers an action started, and only on the arrival | You asked for A and B to be actions. For the agent's own servers the cause is unknown anyway. Marking what the server does next would be a guess | yes |
| 34 | The guide uses `claude -p` with a budget, not an interactive session | One command per session can be repeated exactly, with and without recording. Hooks run there without a dialog, as the documentation stands today | |
| 35 | The guide asks for a separate Console account, not a separate workspace | A workspace with its own limit would be less work, but it is still your main account, which you did not want | |
| 36 | `.gitattributes` keeps Linux line endings everywhere | Git on Windows converts them, also in `git archive`, which the VM guide uses. `check.sh` does not run with Windows endings | |
| 37 | One short roadmap replaces the status, blocker and morning report files, and the review log is kept in `docs/history` | A newcomer could not tell which file was current. What only those files said was moved first, mostly to RESULTS.md | |
| 38 | Apache-2.0 license | The owner's choice on 23 December. It lets others use the code, and includes a patent grant | |
| 39 | The repository may be public, so the rule in CLAUDE.md is now to check every push for private details | The owner's decision on 23 December. The old rule forbade pushing to a public repository | |
| 40 | GitHub also checks pull requests | Once the repository is public, other people's changes would otherwise not be tested | |
| 41 | Paths through an open folder are resolved in the recorder, not the linker | The recorder already turns relative paths into full ones. The linker stays as it was tested | |
| 42 | The real Claude Code program may run with a scripted model, offline and without a key | The owner agreed on 23 December. It is still no real agent, and it found what the stand-in could not | |
| 43 | The report opens on a timeline of claims and activity; "By action" is one click away | The owner asked to see what happened over time. Long runs of reads that nothing accounts for are folded; programs, writes, deletes and connections never | yes |
| 44 | Precision and recall are counted over events, and worked out from saved results. Where an answer key was short, the corrected figure is in `corrections.json` | Saved result files are never changed, and no final test is run again | |
