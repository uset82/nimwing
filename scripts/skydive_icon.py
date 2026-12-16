"""Compatibility wrapper forwarding legacy icon generation to Nimwing's brand renderer."""

from pathlib import Path
import sys

from nimwing_icon import generate_icon as generate


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
