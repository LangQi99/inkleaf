"""Opt-in notebook writer. Keep source documents and personal outlines outside Git."""

from inkleaf.assets import ROOT

LOCAL = ROOT / "local" / "ink-study"
INDEX = ROOT / "data" / "notebook-index.json"
PROFILE = ROOT / "models" / "notebook.json"
