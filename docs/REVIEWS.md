# Review rounds

Each round starts from a fresh clone and reads the project as a skeptical security engineer would.
Ranks: **important** (wrong or misleading results, leaks, or someone hostile can break it), medium,
minor.

## Round 1: robustness against a hostile or unlucky recording

Tried: crafted arguments, killing strace, killing the recorder, impossible numbers, deep process
trees, another processor type.

| Rank | Found | Done |
|---|---|---|
| important | A 60 KB argument such as `tokentoken...` made redaction take minutes and froze the recorder. The recorded program picks its own arguments, so it could do this on purpose | Patterns rewritten to take linear time; 29 hostile patterns tested at the largest argument size Linux allows. The linker had one such pattern too (12 s), also fixed |
| important | If strace was killed part-way, the only hint was "the end of 2 processes was not seen" | A plain warning that the rest was not recorded and that this may be deliberate; tested with a program that kills its own tracer |
| important | An unclosed quote after `password=` let the secret through | Everything after it is hidden |
| medium | Killing the recorder left strace writing "Broken pipe" into the program's terminal and a folder in `/tmp` | It now stops tidily, says so, and the program carries on |
| medium | Times of `NaN` and `1e999` were accepted, and a 400-digit number crashed `link` | Refused with a line number |
| medium | On ARM, strace would have refused to start, because calls like `fork` do not exist there | Missing calls are skipped. Not tested on real ARM |
| medium | Link reasons grew with process depth: 72 MB for a chain of 2,000 | Reasons name the parent and the linked ancestor only |
| medium | The design did not say that a hostile agent can edit the recording | Added to known weaknesses, with two more |
