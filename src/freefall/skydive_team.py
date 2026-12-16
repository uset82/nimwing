"""Temporary compatibility alias forwarding to nimwing.team."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.team")

sys.modules[__name__] = _target
