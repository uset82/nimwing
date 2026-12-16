"""Temporary compatibility alias forwarding to nimwing.bar."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.bar")

if __name__ == "__main__":
    _target.run()
else:
    sys.modules[__name__] = _target
