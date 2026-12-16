"""Temporary compatibility alias forwarding to nimwing.native."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.native")

sys.modules[__name__] = _target
