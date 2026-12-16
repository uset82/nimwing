"""Temporary compatibility alias forwarding to nimwing.rea."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.rea")

sys.modules[__name__] = _target
