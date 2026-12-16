"""Tests for Nimwing brand palette, generated assets, and English public README integrity."""

from __future__ import annotations

from pathlib import Path
import re

from nimwing import APP_NAME, SLOGAN, VERSION, brand

ROOT = Path(__file__).resolve().parents[1]


def test_brand_constants_and_pythagorean_identity():
    assert APP_NAME == "Nimwing"
    assert SLOGAN == "Your AI has hands now."
    assert VERSION == "3.0.0"
    assert brand.BLUE == "#316BFF"
    assert brand.VIOLET == "#805CFF"
    assert brand.BLACK == "#090C14"
    assert brand.WHITE == "#FFFFFF"

    table = {chr(ord("A") + i): (i % 9) + 1 for i in range(26)}
    name_sum = sum(table[c] for c in APP_NAME.upper() if c in table)
    slogan_sum = sum(table[c] for c in SLOGAN.upper() if c in table)
    assert name_sum == 44 and sum(map(int, str(name_sum))) == 8
    assert slogan_sum == 80 and sum(map(int, str(slogan_sum))) == 8


def test_brand_assets_and_svg_generation(tmp_path):
    svg = brand.mark_svg(badge=True, dark_bg=True)
    assert brand.BLUE in svg and brand.VIOLET in svg and brand.BLACK in svg
    assert "<polygon" in svg and "<path" in svg

    ico = tmp_path / "nimwing.ico"
    brand.save_icon(ico)
    assert ico.is_file() and ico.stat().st_size > 1000

    required_assets = [
        "assets/nimwing/nimwing-logo-light.svg",
        "assets/nimwing/nimwing-logo-dark.svg",
        "assets/nimwing/nimwing-logo-light.png",
        "assets/nimwing/nimwing-logo-dark.png",
        "assets/nimwing/nimwing-mark.svg",
        "assets/nimwing/nimwing-mark.png",
        "assets/nimwing/favicon.svg",
        "assets/nimwing/favicon.ico",
        "assets/nimwing/nimwing.ico",
        "assets/nimwing/nimwing-banner.png",
        "assets/nimwing/nimwing-action-desktop.png",
        "assets/nimwing/nimwing-action-states.png",
    ]
    for rel in required_assets:
        path = ROOT / rel
        assert path.is_file() and path.stat().st_size > 200, f"Missing brand asset: {rel}"


def test_public_readme_english_opening_sections_and_links():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert readme.startswith("# Nimwing\n\n### Your AI has hands now.\n")
    for required in (
        "Give your AI assistant the ability to see, understand and interact with your Windows desktop.",
        "Type what you want. Watch your AI work. Take control whenever you need to.",
        "**Desktop Automation · AI Agents · Voice · Software Creation**",
        "## What is Nimwing?",
        "## See it in action",
        "## Features",
        "## Supported AI clients",
        "## Quick Start",
        "## Real-world examples",
        "## AI Voice & Free Models",
        "## Nimwing Studio",
        "## Privacy & Safety",
        "## Contributing, Roadmap, Credits & License",
    ):
        assert required in readme, f"Missing README block: {required}"

    # Ensure inherited macOS installer, commercial Freefall claims, and removed sections stay out of README
    for forbidden in (
        "Freefall-macOS.dmg",
        "brew install --cask",
        "macOS 14",
        "The #1 open-source alternative",
        "## Why Nimwing?",
        "Pythagorean numerology",
    ):
        assert forbidden not in readme, f"Forbidden inherited text found in README: {forbidden}"

    # Verify every local markdown link and HTML srcset/src resolves inside the repository
    local_refs = set(re.findall(r"(?:src|srcset)=\"([^\"]+)\"", readme))
    local_refs.update(re.findall(r"\]\(([^)#]+)(?:#[^)]+)?\)", readme))
    for ref in local_refs:
        if ref.startswith(("http://", "https://", "mailto:")):
            continue
        assert (ROOT / ref).exists(), f"Broken local README link or asset: {ref}"
