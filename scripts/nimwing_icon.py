"""Generate Nimwing's official visual identity assets (icons, SVG/PNG logos, favicon, banner)."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from nimwing.brand import mark_svg, render_banner, render_mark, render_wordmark, save_icon, wordmark_svg


def generate_icon(target: Path) -> None:
    save_icon(target, dark_bg=True)


def generate_all(assets_dir: Path, docs_dir: Path | None = None) -> list[Path]:
    assets_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    def write_text(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(path)

    # Standalone marks (dark & light)
    write_text(assets_dir / "nimwing-mark.svg", mark_svg(badge=True, dark_bg=True, size=512))
    write_text(assets_dir / "nimwing-mark-light.svg", mark_svg(badge=True, dark_bg=False, size=512))
    render_mark(512, badge=True, dark_bg=True).save(assets_dir / "nimwing-mark.png")
    written.append(assets_dir / "nimwing-mark.png")
    render_mark(512, badge=True, dark_bg=False).save(assets_dir / "nimwing-mark-light.png")
    written.append(assets_dir / "nimwing-mark-light.png")

    # Wordmark lockups for light and dark backgrounds
    write_text(assets_dir / "nimwing-logo-light.svg", wordmark_svg(dark_bg=False))
    write_text(assets_dir / "nimwing-logo-dark.svg", wordmark_svg(dark_bg=True))
    render_wordmark(960, 260, dark_bg=False).save(assets_dir / "nimwing-logo-light.png")
    written.append(assets_dir / "nimwing-logo-light.png")
    render_wordmark(960, 260, dark_bg=True).save(assets_dir / "nimwing-logo-dark.png")
    written.append(assets_dir / "nimwing-logo-dark.png")

    # Favicon (SVG + ICO) and Windows application ICO
    favicon_svg = mark_svg(badge=True, dark_bg=True, size=64)
    write_text(assets_dir / "favicon.svg", favicon_svg)
    save_icon(assets_dir / "favicon.ico", dark_bg=True)
    written.append(assets_dir / "favicon.ico")
    save_icon(assets_dir / "nimwing.ico", dark_bg=True)
    written.append(assets_dir / "nimwing.ico")

    if docs_dir is not None:
        write_text(docs_dir / "favicon.svg", favicon_svg)

    # GitHub social / README banner
    render_banner(1280, 640).save(assets_dir / "nimwing-banner.png")
    written.append(assets_dir / "nimwing-banner.png")
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", nargs="?", type=Path, help="Single .ico output path")
    parser.add_argument("--all", action="store_true", help="Generate the full Nimwing brand asset suite")
    args = parser.parse_args(argv)
    if args.all or args.target is None:
        files = generate_all(ROOT / "assets" / "nimwing", ROOT / "docs")
        for path in files:
            print(path.relative_to(ROOT))
        return 0
    generate_icon(args.target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
