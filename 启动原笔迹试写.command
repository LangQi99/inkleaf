#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
export UV_NATIVE_TLS=true
if curl --max-time 1 --silent --fail http://127.0.0.1:8766/notebook | grep -q inkleaf-notebook; then
  open http://127.0.0.1:8766
  exit 0
fi
uv sync --frozen --extra notebook --extra ocr --inexact
.venv/bin/python -m inkleaf.assets
exec .venv/bin/python -m inkleaf.notebook serve --open
