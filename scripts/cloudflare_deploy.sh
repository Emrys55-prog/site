#!/bin/sh
set -eu

python -m pip install --user uv
export PATH="$HOME/.local/bin:$PATH"
uv run --locked pywrangler deploy
