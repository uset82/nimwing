"""Temporary compatibility alias forwarding to nimwing.test_control."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.test_control")

sys.modules[__name__] = _target
