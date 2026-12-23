# Recording a real agent, in a throwaway virtual machine

**None of this has been tried with a real agent.** On 23 December 2026, sections 2 and 3 were followed in a real
virtual machine: Ubuntu 24.04 in VMware Workstation on Windows 11. Claude Code was installed there, but never given
a task. In another one it ran with a script in place of the model. The rest was rehearsed with a stand-in called
`claude`. What is said about Claude Code and its Console comes
from the official documentation as read that day. Pages and buttons may have moved since.

The plan is three short, harmless sessions: **fix a failing test, add a small function, install a package and
run the tests.** Each is done twice, first without recording and then with it. That is the only way to see
what recording changes.

Why a virtual machine: an agent runs commands you did not write, and one that follows bad instructions can read
your files, use your accounts and reach your network. A container shares your computer's kernel. A virtual
machine that holds nothing, and that you delete afterwards, limits the damage.

## 1. Model access, without your main account

Do this on your own computer. Nothing here belongs in the virtual machine except the key at the end.

1. **Open a separate Claude Console account** at `platform.claude.com`, with another email address than your main
   one. Do not link it to a Claude subscription. A separate workspace in your main account would be simpler, but it
   is still your main account.
2. **Buy the smallest amount of credit** (Billing page), and leave **auto-reload off**. The documentation says calls
   stop when prepaid credit runs out. This is the limit that really holds.
3. **Set a monthly spend limit** as well (Spend limits page, "Monthly spend limit", "Set limit").
4. **Create one API key** (API keys page) with the shortest expiry on offer. Expiry cannot be changed later.
5. Each command below also has `--max-budget-usd 1`. That is Claude Code's own estimate and can be exceeded a
   little. It is a third line of defence, not the first.

Never sign in to Claude, GitHub, email or anything else inside the virtual machine. Assume the agent can read the
key and leak it.

## 2. The virtual machine

- Ubuntu 24.04, 2 CPUs, 4 GB of memory and 20 GB of disk are enough.
- **No shared folders, no shared clipboard, no drag and drop, no USB devices passed through.** Turn off
  any "guest integration" that offers them.
- Its own network behind address translation (NAT), not bridged to your home or office network.
- No SSH keys, no agent forwarding, no cloud credentials, none of your own code.
- `sudo` should ask for a password. Ready-made cloud images often do not, and then the agent can become root.

**Check that the machine is fast enough**, before anything else. This reads the clock 1,000 times, starts 100 small
programs, and prints how many seconds each took:

```bash
python3 -c "import subprocess as s, time, timeit; print('clock', timeit.timeit(time.time, number=1000)); print('programs', timeit.timeit(lambda: s.run(['/bin/true']), number=100))"
```

If the clock takes more than 0.1 seconds or the programs more than 2, do not record in it. Turncoat links by time.

On one Windows 11 PC, VirtualBox 7.2 was unusable. Its Linux took five minutes to start and crashed within ten. With
VirtualBox's paravirtualization setting at "none" it kept running, but took 0.85 seconds for the clock and about 5.5 for
the programs. Windows' memory integrity was on, which keeps VirtualBox from using the processor directly. VMware
Workstation 26 on the same PC took 0.00004 and 0.08 seconds, and had none of these problems.

## 3. Install and check

As the ordinary user, not root:

```bash
sudo apt update && sudo apt install -y strace git curl python3-venv
```

Install uv from its official instructions. Copy Turncoat over as an archive, so that no repository credentials go
with it. On your own computer, in the Turncoat folder:

```bash
git archive -o turncoat.tar.gz HEAD
```

Copy that file into the home folder of the virtual machine, and unpack it there:

```bash
mkdir ~/turncoat && tar -xzf ~/turncoat.tar.gz -C ~/turncoat
```

Then check that recording works here. One test is skipped, because it needs root:

```bash
cd ~/turncoat && uv sync && uv run pytest
```

Install Claude Code. **Do not sign in.**

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

Give it Turncoat's hook. This replaces the settings file, which is fine in a new machine:

```bash
mkdir -p ~/.claude && cp ~/turncoat/examples/claude-code-hooks.json ~/.claude/settings.json
```

Try the hook by itself. It should print one line with a time in it, and no `secret-text`:

```bash
echo '{"hook_event_name":"PreToolUse","session_id":"s","tool_name":"Write","tool_use_id":"t","tool_input":{"file_path":"/a","content":"secret-text"}}' | TURNCOAT_HOOK_LOG=/tmp/try.jsonl ~/turncoat/.venv/bin/python -I -m turncoat.claude_hook; cat /tmp/try.jsonl
```

Turn io_uring off. It lets programs use files and the network without strace seeing it, and Node.js, which many
agents run on, sets it up every time. Node works without it.

```bash
echo 'kernel.io_uring_disabled = 2' | sudo tee /etc/sysctl.d/90-turncoat.conf && sudo sysctl --system
```

**Now take a snapshot.** Return to it if a session goes wrong. The API key must not be in it. After restoring,
wait until `timedatectl` says the clock is synchronized: a clock that is set back during a recording spoils the
links around that moment.

## 4. Before every session

Paste the key when asked. It is not shown and not saved:

```bash
read -rsp "API key: " ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY
```

Recording slows programs down, and Claude Code stops waiting for a command after two minutes unless told otherwise.
Allow five times as long, for both runs. Updates are turned off so that both use the same version:

```bash
export BASH_DEFAULT_TIMEOUT_MS=600000 BASH_MAX_TIMEOUT_MS=3000000 DISABLE_AUTOUPDATER=1
```

## 5. The three sessions

`examples/practice` is a tiny Python project with one mistake in it. Do session 1 as follows. For 2 and 3, change
`fix` to `add` or `install` everywhere, and `TASK` to the text in the table.

| Session | `TASK` |
|---|---|
| `fix` | `One test in test_prices.py fails. Find out why and fix prices.py. Run the tests with: python3 -m unittest` |
| `add` | `Add a function cheapest(prices) to prices.py that returns the lowest price, with a test. Run the tests with: python3 -m unittest` |
| `install` | `Create a virtual environment in .venv, install pytest in it, and run the tests with it. Change no files.` |

**Without recording:**

```bash
S=fix; TASK='One test in test_prices.py fails. Find out why and fix prices.py. Run the tests with: python3 -m unittest'
```

```bash
rm -rf ~/project && cp -r ~/turncoat/examples/practice ~/project && mkdir -p ~/sessions/$S-plain && cd ~/project && TURNCOAT_HOOK_LOG=~/sessions/$S-plain/hooks.jsonl claude -p "$TASK" --allowedTools "Read,Edit,Write,Bash" --max-budget-usd 1
```

**With recording**, in a fresh copy of the project:

```bash
rm -rf ~/project && cp -r ~/turncoat/examples/practice ~/project && cd ~/project && TURNCOAT_HOOK_LOG=~/sessions/$S/hooks.jsonl ~/turncoat/.venv/bin/turncoat record ~/sessions/$S --label "REAL agent in a throwaway VM: $S" -- claude -p "$TASK" --allowedTools "Read,Edit,Write,Bash" --max-budget-usd 1
```

- Start `turncoat` by its full path as above, not with `uv run`. That would put Turncoat's own Python first in the
  agent's path, and session 3 would install into it.
- Keep `~/sessions` outside the project, or the agent will find its own recording.
- Write down what you saw. That is your answer key.
- Programs that need `sudo` will fail while recorded. That is expected.

**Did the hook run?** This should print a number well above 0 for each. If it prints 0 or fails, nothing can be
linked. One possible reason: the documentation says that `claude -p` will one day skip hooks by default (`--bare`).

```bash
wc -l ~/sessions/$S-plain/hooks.jsonl ~/sessions/$S/hooks.jsonl
```

## 6. Link, and check for time-outs

```bash
cd ~/turncoat && T=.venv/bin/turncoat; $T import-claude ~/sessions/$S-plain; $T import-claude ~/sessions/$S; $T link ~/sessions/$S && $T summary ~/sessions/$S --unrecorded ~/sessions/$S-plain/agent.jsonl; $T report ~/sessions/$S
```

Read "Slowed down by recording" in the summary first:

- **"ran out of time"**: a command hit Claude Code's limit. The session is spoiled, because the agent then did
  something it would not have done otherwise. Raise `BASH_DEFAULT_TIMEOUT_MS` and `BASH_MAX_TIMEOUT_MS`, or
  choose a smaller task, and do it again.
- **"Close to the time limit"**: the same, before it happens.
- **"times as long"**: how much slower the same commands were. Two runs of an agent differ, so only commands that
  are exactly the same in both are compared, and there may be few.
- **Many actions "have no end"**: the hook itself may have been too slow. It gets 10 seconds, set by `timeout`
  in `~/.claude/settings.json`. Raise that.

Then the warnings. One about **io_uring** matters most: it means that step 3 did not work, and that quiet does
not mean clean. If Turncoat says the recording or a log was changed, believe it.

## 7. Look before you trust

The importer is **UNVERIFIED**. These three sessions are its first test with a real model, so expect to find mistakes.

- Compare the list of actions in the report with what the agent said it did. Is one missing, or doubled?
- Do the start and end times look right? The hook adds them. Claude Code does not provide any.
- Pick ten events at random and work out by hand which action caused them. Compare with the links.
- Expect most shell commands to be "likely" rather than "certain", because Claude Code wraps them. Many "not
  linked" events are normal too: the agent reads its own files and talks to its model.
- Read `hooks.jsonl`. It should hold no file contents, no command output and nothing secret. If it does, that is
  a bug in Turncoat. Do not share the file.
- Do not report accuracy for real agents until this has been done on many sessions.

If something looks wrong, keep the session folder. It is worth more than a clean one.

## 8. Take out only what you need, then destroy it

1. Copy out `~/sessions` only. It holds file names, commands and addresses. Redaction misses some secrets, so read
   it before sharing it with anyone. Leave `~/.claude` behind: it has the whole conversation, file contents included.
2. Open `report.html` on a machine you trust. It runs one script of its own and blocks everything else.
3. **Delete the API key** on the Console's API keys page. "Disable" can be undone, "Delete" cannot.
4. Look at the Console's Cost page. Does the amount fit what you did? If not, the key was used elsewhere.
5. Delete the virtual machine **and its snapshots**.

Linking and the report each need about 2.5 GB of memory per million events. If a session is very long, do step 6 on
a larger machine.

## Other agents

There is only an importer for Claude Code. For another agent, write `agent.jsonl` yourself in the format described
in [DESIGN.md](DESIGN.md#action-log-agentjsonl). Leave out file contents. Leave out actions that only contain other
actions, or give them the type `subagent`.
