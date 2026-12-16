"""Temporary compatibility alias forwarding to nimwing.session."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.session")

sys.modules[__name__] = _target
