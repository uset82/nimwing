"""Temporary compatibility alias forwarding to nimwing.studio_mcp."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.studio_mcp")

sys.modules[__name__] = _target
