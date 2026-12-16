"""Temporary compatibility alias forwarding to nimwing.prompt."""

from __future__ import annotations

import importlib
import sys

_target = importlib.import_module("nimwing.prompt")

if __name__ == "__main__":
    _target.main()
else:
    sys.modules[__name__] = _target
