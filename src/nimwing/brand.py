"""Nimwing visual identity: electric blue, violet, deep black, and winged infinity-cursor emblem."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

# Official Nimwing brand palette
BLUE = "#316BFF"
VIOLET = "#805CFF"
BLACK = "#090C14"
WHITE = "#FFFFFF"

# Secondary UI surface tones derived from the official palette
SURFACE = "#F5F7FC"
SURFACE_DARK = "#121829"
EDGE = "#D8E0F0"
EDGE_DARK = "#2B3654"
MUTED = "#596580"
MUTED_DARK = "#A9B5D1"
MINT = "#19B88B"
AMBER = "#F5B84B"
CRIMSON = "#D63A52"


def _hex_rgb(code: str) -> tuple[int, int, int]:
    code = code.lstrip("#")
    return int(code[0:2], 16), int(code[2:4], 16), int(code[4:6], 16)


def _cubic(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    steps: int = 44,
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(steps + 1):
        t = i / steps
        u = 1.0 - t
        x = (u**3) * p0[0] + 3 * (u**2) * t * p1[0] + 3 * u * (t**2) * p2[0] + (t**3) * p3[0]
        y = (u**3) * p0[1] + 3 * (u**2) * t * p1[1] + 3 * u * (t**2) * p2[1] + (t**3) * p3[1]
        pts.append((x, y))
    return pts


def _scale_pts(pts: Iterable[tuple[float, float]], scale: float, ox: float = 0.0, oy: float = 0.0):
    return [(ox + x * scale, oy + y * scale) for x, y in pts]


def _gradient(size: tuple[int, int], left: str = BLUE, right: str = VIOLET, vertical_shift: float = 0.16) -> Image.Image:
    w, h = size
    r1, g1, b1 = _hex_rgb(left)
    r2, g2, b2 = _hex_rgb(right)
    img = Image.new("RGBA", (w, h))
    px = img.load()
    denom = max(1, w - 1) + max(1, h - 1) * vertical_shift
    for y in range(h):
        yv = y * vertical_shift
        for x in range(w):
            t = min(1.0, max(0.0, (x + yv) / denom))
            px[x, y] = (
                round(r1 + (r2 - r1) * t),
                round(g1 + (g2 - g1) * t),
                round(b1 + (b2 - b1) * t),
                255,
            )
    return img


def _winged_infinity_loops() -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Return left and right swept wing-infinity loops in a 512x512 coordinate space.

    Each half-loop sweeps upward into an aerodynamic wing silhouette and returns
    smoothly through the central infinity nexus (256, 308), uniting two outstretched
    wings with a continuous double-eight / infinity ribbon.
    """
    # Left wing: swept high-left wing arc returning cleanly into the infinity nexus
    l_up = _cubic((256, 308), (196, 212), (118, 134), (48, 178), 48)
    l_tip = _cubic((48, 178), (22, 214), (44, 344), (124, 372), 44)
    l_back = _cubic((124, 372), (184, 392), (226, 352), (256, 308), 44)
    left_loop = l_up + l_tip[1:] + l_back[1:]

    # Right wing: mirrored aerodynamic sweep into violet
    r_up = _cubic((256, 308), (316, 212), (394, 134), (464, 178), 48)
    r_tip = _cubic((464, 178), (490, 214), (468, 344), (388, 372), 44)
    r_back = _cubic((388, 372), (328, 392), (286, 352), (256, 308), 44)
    right_loop = r_up + r_tip[1:] + r_back[1:]
    return left_loop, right_loop


# Well-proportioned precision desktop cursor rising cleanly out of the infinity nexus
_CURSOR_POLY = [
    (228, 114),  # crisp pointer tip
    (228, 294),  # left vertical spine
    (265, 258),  # clean inner heel
    (294, 318),  # stem right-bottom
    (320, 306),  # stem outer-bottom
    (291, 246),  # inner shoulder
    (342, 238),  # right pointer blade
]


def _draw_thick_polyline(draw: ImageDraw.ImageDraw, pts: list[tuple[float, float]], width: float, fill: int | str):
    if len(pts) < 2:
        return
    r = width / 2.0
    draw.line(pts, fill=fill, width=max(1, round(width)), joint="curve")
    for x, y in pts:
        draw.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def render_mark(size: int, *, badge: bool = True, dark_bg: bool = True) -> Image.Image:
    """Render the Nimwing winged infinity-cursor emblem at any size using 4x supersampling."""
    ss = 4 if size <= 128 else 2
    dim = max(64, size * ss)
    scale = dim / 512.0

    canvas = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
    if badge:
        bg_draw = ImageDraw.Draw(canvas)
        radius = round(116 * scale)
        bg_fill = BLACK if dark_bg else WHITE
        bg_draw.rounded_rectangle((0, 0, dim - 1, dim - 1), radius=radius, fill=bg_fill)
        if dark_bg:
            rim = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
            rim_draw = ImageDraw.Draw(rim)
            rim_draw.rounded_rectangle(
                (round(4 * scale), round(4 * scale), dim - round(5 * scale), dim - round(5 * scale)),
                radius=max(1, radius - round(4 * scale)),
                outline=(49, 107, 255, 95),
                width=max(1, round(4 * scale)),
            )
            canvas = Image.alpha_composite(canvas, rim)
            glow_mask = Image.new("L", (dim, dim), 0)
            gdraw = ImageDraw.Draw(glow_mask)
            gdraw.ellipse(
                (round(68 * scale), round(140 * scale), round(444 * scale), round(416 * scale)),
                fill=58,
            )
            glow_mask = glow_mask.filter(ImageFilter.GaussianBlur(radius=max(2, round(44 * scale))))
            glow = _gradient((dim, dim), BLUE, VIOLET)
            glow.putalpha(glow_mask)
            canvas = Image.alpha_composite(canvas, glow)
        else:
            bg_draw.rounded_rectangle(
                (round(3 * scale), round(3 * scale), dim - round(4 * scale), dim - round(4 * scale)),
                radius=max(1, radius - round(3 * scale)),
                outline=EDGE,
                width=max(1, round(3 * scale)),
            )

    # 1. Infinity-wings ribbon filled with electric blue -> violet gradient
    wing_mask = Image.new("L", (dim, dim), 0)
    wdraw = ImageDraw.Draw(wing_mask)
    left_loop, right_loop = _winged_infinity_loops()
    stroke = 38 * scale
    _draw_thick_polyline(wdraw, _scale_pts(left_loop, scale), stroke, 255)
    _draw_thick_polyline(wdraw, _scale_pts(right_loop, scale), stroke, 255)

    grad = _gradient((dim, dim), BLUE, VIOLET)
    grad.putalpha(wing_mask)
    canvas = Image.alpha_composite(canvas, grad)

    # 2. Clean cutout halo around the cursor so the pointer separates cleanly from the infinity crossing
    cursor_pts = _scale_pts(_CURSOR_POLY, scale)
    cutout_color = BLACK if dark_bg else WHITE
    if badge:
        halo = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
        hdraw = ImageDraw.Draw(halo)
        halo_w = max(2, round(22 * scale))
        hdraw.polygon(cursor_pts, fill=cutout_color)
        hdraw.line([*cursor_pts, cursor_pts[0]], fill=cutout_color, width=halo_w, joint="curve")
        for x, y in cursor_pts:
            r = halo_w / 2.0
            hdraw.ellipse((x - r, y - r, x + r, y + r), fill=cutout_color)
        canvas = Image.alpha_composite(canvas, halo)
    else:
        knock = Image.new("L", (dim, dim), 255)
        kdraw = ImageDraw.Draw(knock)
        halo_w = max(2, round(20 * scale))
        kdraw.polygon(cursor_pts, fill=0)
        kdraw.line([*cursor_pts, cursor_pts[0]], fill=0, width=halo_w, joint="curve")
        for x, y in cursor_pts:
            r = halo_w / 2.0
            kdraw.ellipse((x - r, y - r, x + r, y + r), fill=0)
        alpha = ImageChops.multiply(canvas.getchannel("A"), knock)
        canvas.putalpha(alpha)

    # 3. Crisp precision cursor body
    cursor_layer = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
    cdraw = ImageDraw.Draw(cursor_layer)
    cursor_fill = WHITE if dark_bg else BLACK
    cdraw.polygon(cursor_pts, fill=cursor_fill)
    edge_w = max(1, round(5 * scale))
    cdraw.line([*cursor_pts, cursor_pts[0]], fill=cursor_fill, width=edge_w, joint="curve")
    canvas = Image.alpha_composite(canvas, cursor_layer)

    return canvas.resize((size, size), Image.Resampling.LANCZOS)


def mark_svg(*, badge: bool = True, dark_bg: bool = True, size: int = 512) -> str:
    """Return a clean standalone SVG of the Nimwing winged infinity-cursor mark."""
    bg_fill = BLACK if dark_bg else WHITE
    cursor_fill = WHITE if dark_bg else BLACK
    halo_stroke = BLACK if dark_bg else WHITE
    bg_rect = ""
    if badge:
        rim = f'stroke="{BLUE}" stroke-opacity="0.38" stroke-width="4"' if dark_bg else f'stroke="{EDGE}" stroke-width="4"'
        glow = (
            '<ellipse cx="256" cy="280" rx="186" ry="128" fill="url(#nwGlow)" opacity="0.25"/>'
            if dark_bg
            else ""
        )
        bg_rect = (
            f'  <rect x="2" y="2" width="508" height="508" rx="114" fill="{bg_fill}" {rim}/>\n'
            f"  {glow}\n"
        )
    cursor_points = " ".join(f"{x},{y}" for x, y in _CURSOR_POLY)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="{size}" height="{size}" role="img" aria-label="Nimwing logo">
  <defs>
    <linearGradient id="nwWing" x1="8%" y1="32%" x2="92%" y2="68%">
      <stop offset="0%" stop-color="{BLUE}"/>
      <stop offset="100%" stop-color="{VIOLET}"/>
    </linearGradient>
    <radialGradient id="nwGlow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{BLUE}"/>
      <stop offset="100%" stop-color="{VIOLET}" stop-opacity="0"/>
    </radialGradient>
  </defs>
{bg_rect}  <!-- Swept two-wing infinity ribbon -->
  <path d="M 256 308 C 196 212 118 134 48 178 C 22 214 44 344 124 372 C 184 392 226 352 256 308 C 316 212 394 134 464 178 C 490 214 468 344 388 372 C 328 392 286 352 256 308 Z"
        fill="none" stroke="url(#nwWing)" stroke-width="38" stroke-linecap="round" stroke-linejoin="round"/>
  <!-- Precision cursor anchored at the infinity crossing -->
  <polygon points="{cursor_points}" fill="{halo_stroke}" stroke="{halo_stroke}" stroke-width="22" stroke-linejoin="round"/>
  <polygon points="{cursor_points}" fill="{cursor_fill}" stroke="{cursor_fill}" stroke-width="5" stroke-linejoin="round"/>
</svg>
"""


def wordmark_svg(*, dark_bg: bool = False) -> str:
    """Return a clean horizontal logo + wordmark SVG for light or dark backgrounds."""
    text_fill = WHITE if dark_bg else BLACK
    sub_fill = MUTED_DARK if dark_bg else MUTED
    badge_fill = SURFACE_DARK if dark_bg else BLACK
    cursor_points = " ".join(f"{x},{y}" for x, y in _CURSOR_POLY)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 192" width="680" height="192" role="img" aria-label="Nimwing — Your AI has hands now.">
  <defs>
    <linearGradient id="nwWingLock" x1="8%" y1="32%" x2="92%" y2="68%">
      <stop offset="0%" stop-color="{BLUE}"/>
      <stop offset="100%" stop-color="{VIOLET}"/>
    </linearGradient>
  </defs>
  <g transform="translate(18 20) scale(0.296875)">
    <rect x="2" y="2" width="508" height="508" rx="114" fill="{badge_fill}" stroke="{BLUE}" stroke-opacity="0.45" stroke-width="6"/>
    <path d="M 256 308 C 196 212 118 134 48 178 C 22 214 44 344 124 372 C 184 392 226 352 256 308 C 316 212 394 134 464 178 C 490 214 468 344 388 372 C 328 392 286 352 256 308 Z"
          fill="none" stroke="url(#nwWingLock)" stroke-width="38" stroke-linecap="round" stroke-linejoin="round"/>
    <polygon points="{cursor_points}" fill="{badge_fill}" stroke="{badge_fill}" stroke-width="22" stroke-linejoin="round"/>
    <polygon points="{cursor_points}" fill="{WHITE}" stroke="{WHITE}" stroke-width="5" stroke-linejoin="round"/>
  </g>
  <text x="198" y="106" fill="{text_fill}" font-family="'Segoe UI', Inter, system-ui, -apple-system, sans-serif" font-size="76" font-weight="700" letter-spacing="-2.4">Nimwing</text>
  <text x="202" y="154" fill="{sub_fill}" font-family="'Segoe UI', Inter, system-ui, -apple-system, sans-serif" font-size="24" font-weight="500" letter-spacing="0.2">Your AI has hands now.</text>
</svg>
"""


def _load_font(size: int, bold: bool = False):
    candidates = [
        Path("C:/Windows/Fonts") / ("segoeuib.ttf" if bold else "segoeui.ttf"),
        Path("C:/Windows/Fonts") / ("seguisb.ttf" if bold else "segoeui.ttf"),
    ]
    for path in candidates:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default(size=size)


def render_wordmark(width: int = 960, height: int = 276, *, dark_bg: bool = False) -> Image.Image:
    """Render a transparent-background PNG lockup (icon + Nimwing wordmark + tagline)."""
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    mark_size = round(height * 0.76)
    mark = render_mark(mark_size, badge=True, dark_bg=True)
    mx = round(height * 0.11)
    my = (height - mark_size) // 2
    canvas.alpha_composite(mark, (mx, my))

    draw = ImageDraw.Draw(canvas)
    tx = mx + mark_size + round(height * 0.13)
    title_font = _load_font(round(height * 0.41), bold=True)
    sub_font = _load_font(round(height * 0.14), bold=False)
    title_color = WHITE if dark_bg else BLACK
    sub_color = MUTED_DARK if dark_bg else MUTED
    draw.text((tx, round(height * 0.16)), "Nimwing", font=title_font, fill=title_color)
    draw.text((tx + 4, round(height * 0.72)), "Your AI has hands now.", font=sub_font, fill=sub_color)
    return canvas


def render_banner(width: int = 1280, height: int = 640) -> Image.Image:
    """Render the GitHub social / README dark banner (1280x640)."""
    canvas = Image.new("RGBA", (width, height), BLACK)

    # Subtle radial electric-blue & violet atmospheric glows
    left_glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(left_glow)
    ldraw.ellipse((-120, -80, 660, 620), fill=(49, 107, 255, 62))
    left_glow = left_glow.filter(ImageFilter.GaussianBlur(radius=110))
    canvas = Image.alpha_composite(canvas, left_glow)

    right_glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    rdraw = ImageDraw.Draw(right_glow)
    rdraw.ellipse((620, 40, 1420, 760), fill=(128, 92, 255, 58))
    right_glow = right_glow.filter(ImageFilter.GaussianBlur(radius=120))
    canvas = Image.alpha_composite(canvas, right_glow)

    # Minimal architectural grid lines
    grid = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grid)
    for x in range(0, width, 64):
        gdraw.line((x, 0, x, height), fill=(255, 255, 255, 9), width=1)
    for y in range(0, height, 64):
        gdraw.line((0, y, width, y), fill=(255, 255, 255, 9), width=1)
    canvas = Image.alpha_composite(canvas, grid)

    # Translucent frame & UI accents composited cleanly
    ui = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    udraw = ImageDraw.Draw(ui)
    udraw.rounded_rectangle((20, 20, width - 21, height - 21), radius=28, outline=(49, 107, 255, 95), width=2)

    tx = 424
    pill_box = (tx, 134, tx + 228, 174)
    udraw.rounded_rectangle(pill_box, radius=20, fill=(22, 34, 68, 220), outline=(92, 118, 255, 190), width=2)
    canvas = Image.alpha_composite(canvas, ui)

    # Emblem + crisp typography
    mark = render_mark(260, badge=True, dark_bg=True)
    canvas.alpha_composite(mark, (112, 184))

    draw = ImageDraw.Draw(canvas)
    title_font = _load_font(120, bold=True)
    slogan_font = _load_font(40, bold=True)
    desc_font = _load_font(23, bold=False)
    pill_font = _load_font(20, bold=True)
    tag_font = _load_font(18, bold=True)

    draw.text((tx + 24, 142), "WINDOWS · v3.0.0", font=tag_font, fill="#C4D7FF")
    draw.text((tx - 4, 182), "Nimwing", font=title_font, fill=WHITE)
    draw.text((tx, 344), "Your AI has hands now.", font=slogan_font, fill="#B6C8FF")
    draw.text(
        (tx, 412),
        "See, understand and control your Windows desktop with local safety.",
        font=desc_font,
        fill=MUTED_DARK,
    )

    # Bottom capability pills
    caps = ["Desktop Automation", "AI Agents", "Voice", "Nimwing Studio"]
    px = tx
    py = 482
    for cap in caps:
        tw = round(pill_font.getlength(cap))
        bw = tw + 32
        draw.rounded_rectangle(
            (px, py, px + bw, py + 40),
            radius=12,
            fill="#141C31",
            outline="#324066",
            width=1,
        )
        draw.text((px + 16, py + 7), cap, font=pill_font, fill=WHITE)
        px += bw + 14

    return canvas


def save_icon(target: Path, *, dark_bg: bool = True) -> None:
    """Save a multi-size Windows .ico (16, 24, 32, 48, 64, 128, 256)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    base = render_mark(256, badge=True, dark_bg=dark_bg)
    base.save(target, format="ICO", sizes=[(s, s) for s in sizes])
