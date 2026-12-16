"""Temporary compatibility alias forwarding to nimwing.native_win32."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.native_win32")

sys.modules[__name__] = _target
