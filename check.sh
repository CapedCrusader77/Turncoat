#!/bin/sh
# Everything CI checks, in one go.
set -e
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest "$@"
