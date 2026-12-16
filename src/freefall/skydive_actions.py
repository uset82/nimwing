"""Temporary compatibility alias forwarding to nimwing.actions."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.actions")

sys.modules[__name__] = _target
