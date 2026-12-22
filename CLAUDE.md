# Working on Turncoat

Turncoat links an AI coding agent's own action log to the processes, file accesses and
connections that happened on the machine. Read `docs/DESIGN.md` first, then `docs/STATUS.md` to
see where the work stands.

## Privacy
- This repository stays private. Check before every push: `gh api repos/{owner}/{repo} --jq .visibility`.
  If it is not `private`, do not push.
- Never change visibility, or create public repositories, gists, pages, packages, releases or
  issues elsewhere. Never upload code or results to an outside service.

## Limits
- No real AI agents, model calls, working attack payloads or real credentials. Use the scripted
  stand-in agent, fake secrets, harmless marker text and loopback connections only.
- Never record file contents, environment values or network payloads. Redact secret-looking
  command arguments. Raw strace output never touches the disk.
- No web app, database, cloud deployment, AI judge or blocking feature.
- **Do not write multi-step detection rules.** The owner writes those. See `docs/RULES_TODO.md`.

## Honesty
- Report only measured results. Never weaken a test, target or answer key to pass.
- The linker never reads answer files or scenarios. `tests/test_isolation.py` checks this.
- A final test set is run once. Never tune on it. If the linker changes afterwards, make a new
  final set and keep the old result in the report.
- Every event gets an action or `unknown`, always with a reason. Never guess silently.
- Label everything from the stand-in agent SIMULATED.

## Git
- Commit and push to the session branch after each step. Do not merge or force-push.
- Log choices in `docs/DECISIONS.md`, blockers in `docs/BLOCKERS.md`, progress in `docs/STATUS.md`.

## Commands
Python 3.12, uv, pytest, ruff, strict mypy. No runtime dependencies; think hard before adding one.

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy
```
