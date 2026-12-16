"""Temporary compatibility alias forwarding to nimwing.studio_bar."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.studio_bar")

sys.modules[__name__] = _target
