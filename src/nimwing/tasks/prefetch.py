"""Optional Paint verification work. The worker receives only approved pixel paths and size."""

from concurrent.futures import ThreadPoolExecutor
import math
import os

from PIL import Image, ImageDraw


def mask(size, paths):
    wanted = Image.new("L", size)
    draw = ImageDraw.Draw(wanted)
    for pts in paths:
        draw.line(pts, 255, width=11, joint="curve")
        for x, y in pts:
            draw.ellipse((x - 5, y - 5, x + 5, y + 5), 255)
    return wanted


def samples(coords):
    points = []
    for (x, y), (u, v) in zip(coords, coords[1:]):
        count = max(1, math.ceil(math.hypot(u - x, v - y) / 3))
        points.extend((round(x + (u - x) * i / count), round(y + (v - y) * i / count)) for i in range(count + 1))
    return points


def _prepare(size, paths):
    expected = mask(size, paths)
    # Bound extra memory for custom drawings. Large paths keep the streaming verifier.
    prepared = []
    count = 0
    for path in paths:
        points = samples(path)
        count += len(points)
        if count > 8192:
            return expected, None
        prepared.append(points)
    return expected, prepared


def start(context, size, paths):
    if os.environ.get("NIMWING_EXPERIMENTAL_PREFETCH") != "1":
        return None
    # Freeze the geometry before the worker sees it. No references to the adapter,
    # screenshot or input helper are submitted. Each attempt owns a single job.
    points = tuple(paths)
    try:
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nimwing-paint")
        try:
            future = pool.submit(_prepare, size, points)
        finally:
            pool.shutdown(wait=False)
    except RuntimeError:
        return None
    return (context, size, points), future


def take(pending, context, size, paths):
    """Never wait for preparation. A miss always uses the ordinary fresh verifier."""
    if pending is not None:
        key, future = pending
        if key == (context, size, paths) and future.done():
            try:
                return future.result()
            except Exception:
                pass
    return None
