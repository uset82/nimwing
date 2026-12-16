"""Temporary compatibility alias forwarding to nimwing.open."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.open")

sys.modules[__name__] = _target
