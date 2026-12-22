# Test machine

Checked on 2026-12-22, by running each thing rather than reading version numbers.

| What | Found | Works? |
|---|---|---|
| Machine | Firecracker cloud VM, 4 CPUs, 16 GB RAM | yes |
| OS | Ubuntu 24.04.5 LTS, Linux 6.18.44 x86_64 | yes |
| User | root, all capabilities except one | yes |
| Python | 3.12 at `/usr/bin/python3.12` (3.13 is the default `python3`) | yes |
| uv | 0.11.32 | yes |
| strace | 6.8, from Ubuntu. Versions 5.16, 6.14 and 6.16 were also tried, unpacked beside it | **yes: this is what Turncoat uses** |
| Process tracing (ptrace) | strace follows forks, threads, exec and exits | yes |
| eBPF | The kernel accepted a map and four trivial program types | loads, but unused |
| bpftrace, bpftool, perf, auditd | not installed | not used |
| IPv6 | no address family support in this VM | two tests are skipped here and run on GitHub's machine, where they pass |

The machine was restarted by its host at about 22:01 UTC and came back with a slightly different kernel
build (`6.18.44-fc-v5705`, before that `v4990`). All tests passed again. Results 18 and 20 come from after
the restart.

## strace behaviour that shaped the design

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
