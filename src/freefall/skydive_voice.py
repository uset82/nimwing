"""Temporary compatibility alias forwarding to nimwing.voice."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.voice")

sys.modules[__name__] = _target
