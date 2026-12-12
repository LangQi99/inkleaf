#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
export UV_NATIVE_TLS=true
if [[ ! -x .venv/bin/python || ! -e .cache/ck.pth || ! -e .cache/content.npz || ! -e .cache/structure.json ]]; then
  uv sync --frozen --no-dev
  .venv/bin/python -m inkleaf.assets
fi
exec .venv/bin/python -m inkleaf serve --open --port 0
