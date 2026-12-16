"""Temporary compatibility alias forwarding to nimwing.key."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.key")

sys.modules[__name__] = _target
