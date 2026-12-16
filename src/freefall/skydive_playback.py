"""Temporary compatibility alias forwarding to nimwing.playback."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.playback")

sys.modules[__name__] = _target
