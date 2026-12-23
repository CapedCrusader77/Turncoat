# Design

```
 agent (scripted stand-in today)
   |  writes its own action log            strace watches it and every child
   v                                        v
 agent.jsonl                             events.jsonl      <- recorder
        \                                 /
         +---------> linker <------------+                 <- reads these two files, nothing else
                       |
                       v
                  linked.json  --->  rules  --->  report.html
```

**The question:** for each thing that happened on the machine, which agent action caused it?

**What "caused" means here:** the action's own code did it, or a process the action started did it,
or a descendant of that process did it, however much later. If action A starts a server and action B
sends it a request, files the server then opens belong to A. Influence through sockets, pipes or
files is not traced.

**What we trust:** the harness that writes the action log, and the kernel. We do not trust the
model inside the agent. If the harness lies, Turncoat is wrong.

## Files

### Action log, `agent.jsonl`
One JSON object per line. A start and an end line per action, so a crash loses only ends.

```json
{"event":"start","action_id":"a7","type":"command","time":1797970313.1,"detail":{"command":"make test"}}
{"event":"end","action_id":"a7","time":1797970319.4,"status":"ok"}
```

`type` is one of `command`, `file_read`, `file_write`, `file_edit`, `file_delete`, `search`,
`connect`, `subagent`, `other`. A `subagent` only contains other actions and is never a cause itself. `detail` is optional and holds what the agent said it would do: `command`
(text) or `argv` (list), `path`, or `host` and `port`, plus `cwd`. It never holds file contents.
I expect real agents to log this, but have not checked. How much the linker depends on it is
measured separately, and the answer is: almost entirely.

An agent may say more, and it is kept but not used for linking. In `detail`: `tool`, `background`,
`time_limit` (seconds), and `subagent_id` with `subagent_type` for work done by a subagent. On the end
line: `duration` (seconds) and `timed_out`. Anything missing stays missing.

### Claude Code hook logs, `hooks.jsonl` (UNVERIFIED on real sessions)
Claude Code can run a program before and after each tool call. `examples/claude-code-hooks.json` makes it run
`turncoat.claude_hook`, and `turncoat import-claude` turns the result into `agent.jsonl`. Both were written
from the [official reference](https://code.claude.com/docs/en/hooks) as it was on 23 December 2026. They were tested
on made-up samples, with the stand-in agent, and with the real Claude Code program and a scripted model. **No real
session has been imported.**

The hook is given file contents, command output, prompts and the path of the whole conversation. It logs none
of that. It copies the event, IDs, tool name, command (redacted like everything else), path, the origin of a
web address, time limit, duration, and whether a command went to the background or ran out of time.

| Needed | Does the reference provide it? |
|---|---|
| Action ID | Yes, `tool_use_id` |
| Command, path | Yes for the shell, file, notebook and search tools. Not for other tools, which become `other` |
| **Start and end time** | **No.** No hook input has a time. The hook adds the moment it ran, a little after the fact |
| Duration | Optional, `duration_ms` |
| Failure | Yes, as a separate event. The exit code is only inside the error text, which is not kept |
| Refused by automatic mode | Yes, `PermissionDenied` |
| Refused by you or by a rule, or cancelled | **No event.** If its batch ended, that time is used as the latest possible end, and the import says so. Otherwise it has no end |
| Background command | That it is one: yes. **When it really ended: no** |
| Time limit | Only if the agent chose one. Ran out of time: `timedOutAfterMs`, or the words in an error |
| Subagents | Yes: `agent_id` and `agent_type` on what they do, and when they start and stop. For the built-in one that fetches web pages, start and stop are not reported |
| Commands a skill runs while it loads, files you attach with `@` | Not seen by these hooks at all |

Because Claude Code wraps shell commands in a longer one, expect most of their links to be "likely" rather
than "certain".

### Recorded events, `events.jsonl`
First line is a header, last line is a footer. No footer means the recording was cut short. The
footer holds a checksum of everything before it, which catches damage, not deliberate tampering.

| type | meaning | extra fields |
|---|---|---|
| `process_start` | a new process (threads are not processes) | `parent` |
| `exec` | a process started running a program, or tried to | `exe`, `argv` (redacted) |
| `process_exit` | it ended | `exit_code` or `signal` |
| `file_open` | opened read-only | `path`, `real_path` |
| `file_write` | **opened with write access** or truncated | `path`, `real_path` |
| `file_rename` | renamed | `path`, `to_path` |
| `file_link` | a hard or symbolic link was made | `path` (what it leads to), `to_path` (its name) |
| `file_delete` | file or empty directory removed | `path` |
| `connect` | connection attempted | `family`, `address`, `port`, and `transport` if it is `udp` |
| `listen` | a program began waiting for connections | the same, for where it waits. Port 0 means "any free one", and no address means it left the choice to the system |
| `accept` | a connection came in | the same, for who called, if the program asked |

Every event also has `seq`, `time` (seconds, wall clock), `pid`, `tid`, `ok`, `error`, and `proc`.
`tid` is the thread that made the call; for `process_start` that is a thread of the parent.
`proc` names one process *lifetime*: `812.1` is the first process seen with ID 812 and `812.2` is a
later one that reused the number.

`accept` has the time the connection arrived, not when the program began to wait for one. It belongs to
whoever started the server, whoever called. An empty wait makes no event.

`file_write` does not prove bytes were written. Seeing that would mean tracing `write`, and strace
would then hand us file contents.

Failed attempts are kept (`ok: false`) because a failed attempt on a secret is still interesting. `ok: null`
means the outcome was not seen. For a file, the process died first. For a **connection it is the usual
case**: most programs do not wait for it (`error: EINPROGRESS`), so treat it as made.

**Connecting a UDP socket sends nothing.** It only fixes where later messages go, and those are not recorded.
Looking up a name with several addresses does it once for each of them, just to put them in order.

### Links, `linked.json`
Each event gets `action_id` (or null), `status`, `rule` (a short code), and `reason` (a sentence).

**`repeated: true`** marks the one weak kind of "likely" link: the agent itself touched the file or address an
action declared, more than once, so this touch may be its own housekeeping. In the 120 random final sessions 44
of the 91 marked links were wrong, and none of the other 130,019 links.

**`triggered_by`** is a note next to the link on some `accept` events. If action A started a server and action B
connected to it, A stays the cause, and the note says that B called. It holds B's `action_id`, a `status` that is
no surer than B's own link, and a `reason`. It is only there when **every** recorded connection that could be the
one arriving belongs to B. There is no note when two actions call at once, when somebody connects who was not
recorded, when the server listens in more than one place, or when the system chose the port. What the server does
next is not marked: system calls do not tell which caller it was for.

## How the recorder works
It runs the command under `strace -f`, reading strace's output through a pipe. Raw strace text
holds unredacted arguments, so it is parsed in memory and never written to disk. The parser:

- joins `<unfinished ...>` and `<... resumed>` halves per thread;
- waits for a fork to return before deciding who a new process's parent is;
- starts a new lifetime when a process ID comes back after an exit;
- writes a path that goes through an open folder, such as `/proc/self/fd/12/notes.txt`, as the folder's own path. It
  remembers what each number was opened as, and corrects that when strace shows the real file. Closing and copying are
  not recorded, so a number that was reused can be mistaken until then. An unknown number is left as it is;
- counts lines it cannot parse and reports them. It never skips silently.

### strace behaviour that shaped the design

These were tested here, not assumed.

1. **Lines arrive out of order.** A child's first lines can appear before the line telling us
   who its parent is (`vfork( <unfinished ...>` then the child, then `<... vfork resumed>) = 647`).
2. **A thread can replace the whole process.** strace prints `<pid changed to N ...>` and
   `+++ superseded by execve in pid M +++`.
3. **Inside a PID namespace, fork returns a different number.** `--pidns-translation` adds the
   real one in a comment: `= 2 /* 752 in strace's PID NS */`.
4. **Odd file names are escaped.** Newlines, quotes, `<`, `>` and raw bytes come back as
   C escapes, so a file name cannot forge a log line.
5. **`--seccomp-bpf` is faster but unsafe to detach from.** When strace stopped early, a
   background process left behind could no longer open files (7 of 30 writes succeeded).
   In ordinary mode all 30 succeeded. Turncoat uses the fast mode, and therefore never stops strace:
   when it is done recording, it leaves strace attached and throws away what it writes.
6. **With `-o`, strace ignores SIGTERM.** Only SIGKILL stops it early. The last line can then be
   cut short.

## How linking works
Processes are visited from the top down.

1. **Inherited.** The parent process belongs to an action, so the child does too, even after the
   action has ended. Same status as the parent.
2. **Exact command.** The parent is on the agent's side (belongs to no action), and the program
   arguments equal the command of exactly one action active at that moment, and no other process
   matches that action, not even as a wrapper around its command. **certain**
3. **Elimination.** Several actions with the same command overlap, but timing leaves only one
   possible pairing. **likely**
4. **Contained command.** The arguments contain the action's command inside a wrapper such as
   `bash -c "source env; eval '...'"`. **likely**
5. **Piece of the command.** The process, or something it starts, runs one of the simple commands
   inside the action's command, and nothing else accounts for that action. This covers a command the
   agent put in a script file, and commands fed to a shell it keeps open. **likely**
6. **Fed shell.** Whatever else such a shell does belongs to the one running command that fits and
   that nothing else accounts for. A command recognised in one shell is not looked for in another.
   **likely**
7. **Exact target.** The agent process itself touched exactly the path, or address and port, that
   one active action declared. **certain**; **likely** if some other helper process did it.
   If that target was hit more than once, some of it may be housekeeping, so **likely**.
8. **Renamed onto target.** A temporary file that was then renamed onto an action's path. Same status
   as the rename.
9. **Preparation.** `/dev/null` opened by a thread whose next act is starting an action's process.
   **likely**
10. **Inside target.** A path under the directory a `search` action declared. **likely**
11. Anything else is **unknown**, with the candidates listed.

*Certain* means: given a truthful log and correct clocks, the evidence fits this action and no other
action in the log. *Likely* means the evidence points one way but another explanation exists.
*Unknown* counts as not linked. A link is never certain if its action has no end in the log, or if another
action was running that does not say what it does.

Before any of this, the linker checks the clocks. Some actions can be recognised without looking at
times, because exactly one process ran exactly that command. If at least two of those, and more than
half, ran outside their action's window, it refuses to link anything and says by how much the clocks
seem to differ. If at least a tenth did, nothing is called certain. It never corrects the clock by
itself; `--clock-offset` does that when a person asks.

An action that launches something in the background is logged as finished at once, and the real program
may start just after that. This is no clock error if the wrapper around it started during the action:
with wrong clocks, both would be late.

Many logs use coarse times. If every time in the log is a multiple of 10 ms, 0.1 s or 1 s, windows are
widened by that much and nothing is called certain.

Being the only action running is never enough for a link.

## Known weaknesses
- **A hostile agent can fight back.** The agent runs as the same user as Turncoat. Three obvious
  attempts are noticed: killing strace, changing the recording while it is being made, and anything
  except the process that keeps the agent's log changing that log, even under another name. (A Claude Code
  hook log is written by many short programs, so there only actions are watched.) What
  still works: changing files after recording ends (the checksum can be recalculated), making the
  agent itself write a false log, or attacking Turncoat itself. Copy the session folder away as soon as recording ends.
  Against a determined attacker, record from outside the machine the agent runs on.
- **Hand-offs escape.** Work given to something already running (Docker, systemd, cron, `at`, a
  language server, a tool server) is not a descendant of the action.
- **Same thing at the same time.** Two identical commands started together, or two reads of one file
  at once, cannot be told apart and stay unknown.
- **Housekeeping in disguise.** If an action never does what it declared, and the agent happens to do
  exactly that for itself while the action runs, it will be linked, wrongly, and called certain. If both do
  it, both are linked as "likely", and one is wrong. In random sessions that made 43% of such links wrong.
- **Clocks doubted for no reason.** If the agent, for itself, runs a word-for-word copy of an action's
  command just before the action runs it through a wrapper, that looks like a clock error. In 2 of 100
  random sessions, which do this on purpose, nothing was called certain because of it.
- **Shared clock assumed.** A difference that puts recognisable commands outside their windows is
  caught. A small one can hide inside long actions, and with no recognisable actions only a complete
  mismatch is caught. A clock that is set back during a recording causes a warning, not a correction.
- **io_uring hides things.** Programs can read files and use the network through it without any call
  strace can see. The recorder warns when a process sets it up. Node.js always does, and many agents
  are Node programs. With Node 22 all the file reads and writes tried here were still visible, so
  the warning means "possible", not "happened". `docs/VM_GUIDE.md` shows how to turn io_uring off.
- **Not seen at all:** UDP sent without `connect` or received (strace would hand us the data), writes
  through already-open files, permission changes, memory-mapped access after opening.
- **Two ends of one connection are joined only when there is no doubt.** See `triggered_by` above. A program
  outside the recording that connects at the same moment as an action could be mistaken for it, unless the
  numbers stop adding up. The real port behind "any free one" is not recorded.
- **One lost call.** If a program is started from a thread that is not the main one, strace's fast
  mode loses the first call the new program makes. The recording warns each time it happens.
- **strace is visible and slow.** Processes can detect it, `sudo` and other setuid programs lose
  their privileges under it, and debuggers fail.
- **Traps left in a shared shell.** If one command leaves a hook in a shell the agent keeps open, what
  the hook does later is linked, as "likely", to whichever command is running then.
- **Paths are as the process saw them.** Inside a container or `chroot`, `/etc/passwd` is a different
  file from yours.
- **Only tested on x86-64.** On ARM, strace is told to skip calls that do not exist there. Untested.
- **Redaction misses things.** It works on names and shapes, through quotes and through scripts inside
  scripts, five deep. File contents typed into a command (`echo ... > file`), a password with nothing to mark
  it, and a secret used as a folder name all get through. Recordings are private data.
- **Host names.** strace sees addresses, not names, so a named destination matches on port only.
- **Agent log detail is essential.** Without the commands, or with only IDs, types and times, almost
  nothing can be linked. One action that says nothing about itself is enough to turn every "certain"
  during it into "likely". An action that contains others, such as a subagent, would do that.
