"""Verify synthetic artwork with and without speculative geometry. No Windows input or capture."""

from concurrent.futures import Future
import threading
from unittest.mock import Mock

from PIL import Image, ImageDraw
import pytest

from nimwing.tasks import prefetch
from nimwing.tasks.plan import cat_plan
from nimwing.tasks.windows import Blocked, Moved, Windows, compare, fitted

SIZE = (240, 240)
STEP = {"op": "stroke", "points": [[0.2, 0.3], [0.45, 0.6], [0.8, 0.45]]}
PATHS = [STEP["points"]]
COORDS = (tuple(fitted(STEP["points"], SIZE)),)
CONTEXT = ("document", 12, (240, 30, 50), 10, 20)


def canvas():
    image = Image.new("RGB", SIZE, "white")
    ImageDraw.Draw(image).line(COORDS[0], fill="black")
    return image


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("NIMWING_EXPERIMENTAL_PREFETCH", raising=False)
    pool = Mock()
    monkeypatch.setattr(prefetch, "ThreadPoolExecutor", pool)
    assert prefetch.start(CONTEXT, SIZE, COORDS) is None
    pool.assert_not_called()


def test_mask_does_not_replace_pixel_verification(monkeypatch):
    monkeypatch.setenv("NIMWING_EXPERIMENTAL_PREFETCH", "1")
    pending = prefetch.start(CONTEXT, SIZE, COORDS)
    expected = pending[1].result(timeout=3)
    assert prefetch.take(pending, CONTEXT, SIZE, COORDS) is expected
    monkeypatch.setattr(prefetch, "mask", Mock(side_effect=AssertionError("expected prepared mask")))
    image = canvas()
    assert compare(image, PATHS, pending=pending, context=CONTEXT)
    image.putpixel((1, 1), (0, 0, 0))
    assert not compare(image, PATHS, pending=pending, context=CONTEXT)
    assert not compare(Image.new("RGB", SIZE, "white"), PATHS, pending=pending, context=CONTEXT)


def test_prefetched_cat_requires_all_fifteen_strokes(monkeypatch):
    monkeypatch.setenv("NIMWING_EXPERIMENTAL_PREFETCH", "1")
    size = (620, 620)
    paths = [s["points"] for s in cat_plan()["steps"] if s["op"] == "stroke"]
    coords = tuple(tuple(fitted(p, size)) for p in paths)
    pending = prefetch.start(CONTEXT, size, coords)
    pending[1].result(timeout=3)
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    for path in coords[:-1]:
        draw.line(path, fill="black")
    assert not compare(image, paths, pending=pending, context=CONTEXT)
    draw.line(coords[-1], fill="black")
    assert compare(image, paths, pending=pending, context=CONTEXT)


def test_long_custom_path_falls_back_to_per_stroke_sampling():
    size = (620, 620)
    path = tuple(fitted([[0, 0], [1, 1]] * 64, size))
    expected, samples = prefetch._prepare(size, (path,))
    assert expected.size == size and samples is None


@pytest.mark.parametrize("state", ["pending", "failed", "cancelled", "document", "origin", "geometry", "paths", "size"])
def test_stale_or_unavailable_prefetch_recomputes_from_fresh_canvas(monkeypatch, state):
    future = Future()
    context, size, coords = CONTEXT, SIZE, COORDS
    if state == "failed":
        future.set_exception(RuntimeError("preparation failed"))
    elif state == "cancelled":
        future.cancel()
    elif state == "pending":
        future.result = Mock(side_effect=AssertionError("must not wait"))
    else:
        future.set_result(("stale", "must not use"))
        if state == "document":
            context = ("other", *CONTEXT[1:])
        elif state == "origin":
            context = (*CONTEXT[:-1], 42)
        elif state == "geometry":
            context = (*CONTEXT[:2], (240, 40, 60), *CONTEXT[3:])
        elif state == "paths":
            coords = (((20, 20), (30, 30)),)
        else:
            size = (241, 241)
    fallback = Mock(wraps=prefetch.mask)
    monkeypatch.setattr(prefetch, "mask", fallback)
    assert compare(canvas(), PATHS, pending=((context, size, coords), future), context=CONTEXT)
    fallback.assert_called_once_with(SIZE, COORDS)


def adapter():
    w = Windows.__new__(Windows)
    w.bound, w.hwnd, w.base, _, _ = CONTEXT
    w.paths = []
    w.gui, w.w = Mock(), Mock()
    w.w.window.return_value = ({"hwnd": w.hwnd},)
    w._pencil = lambda: True
    w._check, w.send = Mock(), Mock()
    w._canvas = Mock(side_effect=[(Image.new("RGB", SIZE, "white"), 10, 20), (canvas(), 10, 20)])
    w.cancelled = lambda: False
    return w


def test_prefetch_overlaps_dispatch_and_only_handles_pure_geometry(monkeypatch):
    monkeypatch.setenv("NIMWING_EXPERIMENTAL_PREFETCH", "1")
    w = adapter()
    main = threading.get_ident()
    preparing, sent = threading.Event(), threading.Event()
    recorded = []
    prepare = prefetch._prepare

    def compute(size, points):
        recorded.append((threading.get_ident(), size, points))
        preparing.set()
        sent.wait(3)
        return prepare(size, points)

    def send(action):
        assert threading.get_ident() == main
        assert action["op"] == "stroke" and preparing.wait(3)
        sent.set()

    monkeypatch.setattr(prefetch, "_prepare", compute)
    w.send.side_effect = send
    verify = Mock()
    w.perform(STEP, verify)
    assert len(recorded) == 1 and recorded[0][0] != main and recorded[0][1:] == (SIZE, COORDS)
    w.send.assert_called_once()
    verify.assert_called_once()
    assert w._canvas.call_count == 2


def test_cancellation_or_focus_loss_never_reuses_prepared_work(monkeypatch):
    w = adapter()
    w._canvas.side_effect = [
        (Image.new("RGB", SIZE, "white"), 10, 20),
        Moved("focus changed"),
        (canvas(), 10, 20),
    ]
    monkeypatch.setattr(prefetch, "start", Mock(return_value=object()))
    take = Mock(wraps=prefetch.take)
    monkeypatch.setattr(prefetch, "take", take)
    w.perform(STEP, Mock())
    assert take.call_args.args[0] is None
    assert w._canvas.call_count == 3
    w.send.assert_called_once()
    w = adapter()
    w.cancelled = lambda: True
    with pytest.raises(Blocked):
        w.inspect(STEP, object())
    assert take.call_count == 1
