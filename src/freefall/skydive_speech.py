"""Temporary compatibility alias forwarding to nimwing.speech."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.speech")

sys.modules[__name__] = _target
