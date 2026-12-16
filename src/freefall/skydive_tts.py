"""Temporary compatibility alias forwarding to nimwing.tts."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.tts")

sys.modules[__name__] = _target
