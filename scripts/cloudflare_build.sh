#!/bin/sh
set -eu

python -m pip install --user uv
export PATH="$HOME/.local/bin:$PATH"
uv sync --locked
uv run python scripts/build_cloudflare_assets.py
