"""Temporary compatibility alias forwarding to nimwing.screen."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.screen")

sys.modules[__name__] = _target
