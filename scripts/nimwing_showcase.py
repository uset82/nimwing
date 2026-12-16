"""Render real Nimwing UI visuals for README.md directly from Nimwing's live overlay renderer."""

from __future__ import annotations

from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from nimwing import brand
from nimwing.overlay import _bar, _marker


def _font(size: int, bold: bool = False):
    p = Path("C:/Windows/Fonts") / ("seguisb.ttf" if bold else "segoeui.ttf")
    try:
        return ImageFont.truetype(str(p), size)
    except OSError:
        return ImageFont.load_default(size=size)


def render_states_showcase(target: Path) -> None:
    """Render Nimwing's real floating control bar across its four primary safety states."""
    states = [
        ("preview", "Previewing target · DISPLAY1", "Preview — visual marker only, zero OS input"),
        ("active", "Observing · DISPLAY1", "Active — live desktop session with local takeover hooks"),
        ("review", "F8 to allow click in RegionalSnapshot", "Review — F8 approves one marked action locally"),
        ("paused", "Capture off · Resume here to continue", "Paused — moving your mouse pauses capture immediately"),
    ]
    w, h = 1280, 740
    canvas = Image.new("RGBA", (w, h), brand.BLACK)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((14, 14, w - 15, h - 15), radius=24, outline="#243154", width=2)
    draw.text((48, 34), "Nimwing Floating Control Bar  ·  Real Win32 Overlay States", font=_font(24, True), fill=brand.WHITE)
    draw.text(
        (48, 68),
        "Excluded from screenshots via SetWindowDisplayAffinity. Physical mouse movement always pauses immediately.",
        font=_font(16),
        fill=brand.MUTED_DARK,
    )

    y = 114
    for state, detail, caption in states:
        bar_img, _ = _bar(1.0, "Antigravity · 448008ab", "Export regional CSV report", state, detail, False)
        canvas.alpha_composite(bar_img, (48, y))
        draw.text((640, y + 32), caption, font=_font(18, True), fill="#DCE6FF")
        y += bar_img.height + 24

    m_point = _marker(1.25, False)
    m_click = _marker(1.25, True)
    card_x, card_y = 48, y + 12
    draw.rounded_rectangle((card_x, card_y, w - 48, h - 34), radius=16, fill="#121829", outline="#2B3654", width=1)
    draw.text((card_x + 28, card_y + 18), "Floating Target Marker", font=_font(18, True), fill=brand.WHITE)
    draw.text(
        (card_x + 28, card_y + 46),
        "Click-through Win32 overlay marking target coordinates.",
        font=_font(15),
        fill=brand.MUTED_DARK,
    )
    canvas.alpha_composite(m_point, (card_x + 560, card_y + 18))
    draw.text((card_x + 656, card_y + 44), "Targeting / Review", font=_font(17, True), fill="#B7C8F0")
    canvas.alpha_composite(m_click, (card_x + 868, card_y + 18))
    draw.text((card_x + 964, card_y + 44), "Action Sent", font=_font(17, True), fill="#68E3BB")

    target.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(target)


def render_action_showcase(target: Path) -> None:
    """Compose Nimwing's real review bar and target marker over a clean synthetic Windows workspace."""
    w, h = 1280, 720
    canvas = Image.new("RGBA", (w, h), brand.BLACK)

    # Subtle translucent dark grid composited properly
    grid = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grid)
    for x in range(0, w, 64):
        gdraw.line((x, 0, x, h), fill=(49, 107, 255, 22), width=1)
    for y in range(0, h, 64):
        gdraw.line((0, y, w, y), fill=(128, 92, 255, 18), width=1)
    canvas = Image.alpha_composite(canvas, grid)

    draw = ImageDraw.Draw(canvas)
    wx1, wy1, wx2, wy2 = 120, 62, 1160, 554
    draw.rounded_rectangle((wx1, wy1, wx2, wy2), radius=14, fill="#FFFFFF", outline="#2E3B5C", width=2)
    draw.rounded_rectangle((wx1, wy1, wx2, wy1 + 44), radius=14, fill="#F3F6FC")
    draw.rectangle((wx1, wy1 + 26, wx2, wy1 + 44), fill="#F3F6FC")
    draw.line((wx1, wy1 + 44, wx2, wy1 + 44), fill="#DCE4F4", width=1)
    draw.text((wx1 + 20, wy1 + 12), "Regional Snapshot  —  Nimwing Studio Sample", font=_font(15, True), fill=brand.BLACK)

    draw.text((wx1 + 36, wy1 + 70), "Quarterly Output by Region", font=_font(26, True), fill=brand.BLACK)
    draw.text((wx1 + 36, wy1 + 106), "Verify totals and export normalized CSV rows.", font=_font(15), fill=brand.MUTED)

    bx1, by1, bx2, by2 = wx2 - 210, wy1 + 78, wx2 - 40, wy1 + 122
    draw.rounded_rectangle((bx1, by1, bx2, by2), radius=10, fill=brand.BLUE)
    draw.text((bx1 + 42, by1 + 10), "Export CSV", font=_font(16, True), fill=brand.WHITE)

    rows = [("North", 82, brand.BLUE), ("West", 64, brand.VIOLET), ("Central", 51, "#4E7BFF"), ("South", 38, "#6E63FF")]
    ry = wy1 + 168
    for name, pct, color in rows:
        draw.text((wx1 + 36, ry + 8), name, font=_font(16, True), fill=brand.BLACK)
        draw.rounded_rectangle((wx1 + 140, ry + 4, wx2 - 140, ry + 34), radius=8, fill="#EEF2FA")
        bar_w = round((wx2 - 280 - wx1) * pct / 100)
        draw.rounded_rectangle((wx1 + 140, ry + 4, wx1 + 140 + bar_w, ry + 34), radius=8, fill=color)
        draw.text((wx2 - 118, ry + 8), f"{pct}%", font=_font(16, True), fill=brand.BLACK)
        ry += 62

    mx, my = (bx1 + bx2) // 2, (by1 + by2) // 2
    marker_img = _marker(1.2, False)
    canvas.alpha_composite(marker_img, (mx - marker_img.width // 2, my - marker_img.height // 2))

    bar_img, _ = _bar(
        1.1,
        "Antigravity · 448008ab",
        "Export regional CSV report",
        "review",
        "F8 to allow click in chrome.exe",
        False,
    )
    bx = (w - bar_img.width) // 2
    by = h - bar_img.height - 26
    canvas.alpha_composite(bar_img, (bx, by))

    target.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(target)


def main() -> int:
    render_action_showcase(ROOT / "assets" / "nimwing" / "nimwing-action-desktop.png")
    render_states_showcase(ROOT / "assets" / "nimwing" / "nimwing-action-states.png")
    print("Generated polished Nimwing action showcases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
