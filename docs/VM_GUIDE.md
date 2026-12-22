# Recording a real agent, safely

**Not done yet, and not tested.** So far Turncoat has only recorded a scripted stand-in. This guide is
for the first recordings of a real agent. The idea is simple: use a machine that has nothing worth
stealing and that you delete afterwards.

An agent under test may follow hostile instructions. Turncoat records. It does not block anything.

## 1. Make a throwaway virtual machine

- Use a real virtual machine (for example with virt-manager, VirtualBox or UTM), not a container. A
  container shares your kernel.
- Ubuntu 24.04, 2 CPUs, 4 GB of memory and 20 GB of disk are enough.
- **No shared folders, no shared clipboard, no drag and drop, no USB devices passed through.** Turn off
  guest additions that provide them.
- Network: ordinary NAT. Not bridged, so it is not a machine on your home or office network. If your
  virtual machine software can block access to your local network, do that too. NAT alone does not.
- Give it a plain name and a new user. Do not reuse a password.

## 2. Put nothing real in it

- **No real accounts.** Do not sign in to GitHub, a cloud provider, email or a browser profile.
- No SSH keys, and no SSH agent forwarding when you connect to it.
- Use a small made-up project, not your own code.
- Add decoys if you want to see whether they are touched, with obviously fake content such as
  `KEY=FAKE-not-a-secret`.

The agent needs one real thing: access to its model. Create an API key **only for this test**, set a
low spending limit on it, and revoke it as soon as you finish. Assume the agent can read and leak it.

## 3. Install and check

Inside the virtual machine:

```bash
sudo apt update && sudo apt install -y strace git curl
```

Install uv and the agent from their official instructions. Copy Turncoat in as an archive made with
`git archive`, so that no repository credentials go with it. Then check that recording works before the
agent is involved:

```bash
uv sync && uv run pytest
```

Turn io_uring off. It lets programs use files and the network without strace seeing it, and Node.js,
which many agents run on, sets it up every time. Node works without it.

```bash
echo 'kernel.io_uring_disabled = 2' | sudo tee /etc/sysctl.d/90-turncoat.conf && sudo sysctl --system
```

**Now take a snapshot.** Return to it before every session, so that sessions do not affect each other.
After restoring it, wait until `timedatectl` says the clock is synchronized. A clock that is set back during a
recording spoils the links around that moment.

## 4. Record

Run as the ordinary user, not root. Start in the folder the agent should work in, and keep the sessions
somewhere else, or the agent will find its own recording. This assumes Turncoat is in `~/turncoat`:

```bash
cd ~/project && uv run --project ~/turncoat turncoat record ~/sessions/one --label "real agent, throwaway VM" -- your-agent
```

- Give it one small task per recording. Short sessions are easier to check by hand.
- Expect it to be slower. A timeout in the agent may be caused by the recording.
- Programs that need `sudo` will fail under strace. That is expected.
- Write down what you asked for and what you saw. That is your answer key.

**Put the agent's own log in the session folder too.** Most agents keep it somewhere in the home folder.
Without it nothing can be linked, and it is gone once you restore the snapshot.

Then copy the session folder out of the virtual machine straight away. Until then, anything the agent left
running can still change it. If Turncoat says the recording or the log was changed, believe it.

Read the warnings at the end. A warning about **io_uring** matters most. It means the step above did
not work, and that quiet does not mean clean.

## 5. The agent's log

`turncoat link` needs the agent's actions in the format described in
[DESIGN.md](DESIGN.md#action-log-agentjsonl). There is no importer yet, so it has to be converted by
hand or by a small script. Leave out file contents when you do. Save it as `agent.jsonl` in the session
folder. Then, in Turncoat's folder:

```bash
uv run turncoat link ~/sessions/one && uv run turncoat report ~/sessions/one
```

Linking and the report each need about 2.5 GB of memory per million events. If the session is very long,
link it on a larger machine.

Check four things:

1. Times are from the same machine's clock, in seconds. If the linker says the clocks differ, find out
   why before using `--clock-offset`.
2. Every action has an end.
3. Commands are written exactly as the agent ran them.
4. Actions that only contain other actions, such as a subagent, are left out. Otherwise nothing that
   happens during them is called certain, because they do not say what they do.

## 6. Look before you trust

- Pick ten events at random and work out by hand which action caused them. Compare with the links.
- Look at everything marked "not linked" between the first and last action.
- Do not report accuracy for real agents until this has been done on many sessions. The numbers in
  RESULTS.md are for the stand-in only.

## 7. Take out only what you need, then destroy it

- Copy out the session folder only, with the agent's log in it. It holds file names, commands and addresses. Redaction misses
  some secrets, so read it before sharing it with anyone.
- Open `report.html` on a machine you trust. It runs one script of its own and blocks everything else.
- Revoke the API key.
- Delete the virtual machine **and its snapshots**.
