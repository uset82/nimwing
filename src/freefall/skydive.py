"""Temporary compatibility alias forwarding to nimwing.cli."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.cli")

if __name__ == "__main__":
    _target.compat_main()
else:
    sys.modules[__name__] = _target
