"""Temporary compatibility alias forwarding to nimwing.templates."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.templates")

sys.modules[__name__] = _target
