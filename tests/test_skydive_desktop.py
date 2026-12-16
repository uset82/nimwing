"""Opt-in Windows test. Open and touch only the compiled Freefall test fixture."""

import asyncio
import base64
import io
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import AsyncMock

from PIL import Image
import pytest

from freefall.skydive import Desktop, open_app, run_control_test


@pytest.mark.skipif(
    sys.platform != "win32" or os.getenv("SKYDIVE_TEST_DESKTOP") != "1",
    reason="needs a local Windows desktop and the Win32 fixture",
)
def test_private_session():
    asyncio.run(_exercise())


@pytest.mark.skipif(
    sys.platform != "win32" or os.getenv("SKYDIVE_TEST_DESKTOP") != "1",
    reason="needs a local Windows desktop and the Win32 fixture",
)
def test_minimized_fixture_and_control_test():
    asyncio.run(_exercise_restore())
    result = asyncio.run(run_control_test(Desktop()))
    assert result["ok"] and result["click_verified"] and result["closed"], result


async def _exercise_restore():
    fixture = Path(__file__).resolve().parents[1] / "clients/target/debug/freefall-fixture.exe"
    target = await asyncio.create_subprocess_exec(
        str(fixture), "--minimized", stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW
    )
    d = Desktop()
    d._prompt = AsyncMock()
    try:
        assert await asyncio.wait_for(target.stdout.readline(), 8) == f"ready pid={target.pid}\n".encode()
        assert fixture.name not in await d.apps()
        with pytest.raises(RuntimeError, match="minimized"):
            await d.connect(fixture.name)
        opened = await open_app(d, fixture.name)
        d._prompt.assert_awaited_once()
        assert opened == dict(ok=True, state="restored", app=fixture.name, connected=False)
        ready = await d.connect(fixture.name, single_window=True)
        assert ready["pid"] == target.pid and ready["windows_at_connect"] == 1
        view = await d.observe()
        assert view["single_window"]
        field = next(e for e in view["elements"] if e["role"] == "field")
        highlighted = await d.act(view["observation"], f"show #{field['n']}")
        assert highlighted["via"] == "highlight"
        assert (await d.observe())["elements"] == view["elements"]
        # A second instance uses exactly the same screen positions. It
        # must never get the outline meant for the first process.
        cover = await asyncio.create_subprocess_exec(
            str(fixture), "--cover", stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW
        )
        try:
            assert await asyncio.wait_for(cover.stdout.readline(), 8) == f"ready pid={cover.pid}\n".encode()
            with pytest.raises(RuntimeError, match="exactly one"):
                await d._utility("--front-target", fixture.name)
            obs = await d.observe()
            assert obs["pid"] == target.pid
            result = await d.act(obs["observation"], f"show #{field['n']}")
            assert result["via"] == "highlight-preview"
            assert "jpeg" not in result and "fixture-secret" not in str(result)
            assert (await d.observe())["elements"] == obs["elements"]
        finally:
            if cover.returncode is None:
                cover.terminate()
                await cover.wait()
        await d.stop()
        # Only this test process can be selected. A stale approval cannot
        # raise a different window, even if the executable and pid match.
        details = await d._utility("--front-target", fixture.name)
        assert details["pid"] == target.pid
        args = ["--front", fixture.name, str(details["hwnd"]), str(target.pid)]
        with pytest.raises(RuntimeError, match="changed"):
            await d._utility(*args, str(details["start_time"] + 1))
    finally:
        await d.stop()
        if target.returncode is None:
            target.terminate()
            await target.wait()


async def _exercise():
    root = Path(__file__).resolve().parents[1]
    fixture = root / "clients/target/debug/freefall-fixture.exe"
    target = await asyncio.create_subprocess_exec(
        str(fixture), stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW
    )
    view, controller = Desktop(), Desktop()
    try:
        assert await asyncio.wait_for(target.stdout.readline(), 8) == f"ready pid={target.pid}\n".encode()
        assert fixture.name in await view.apps()
        ready = await view.connect(fixture.name)
        assert ready["pid"] == target.pid
        with pytest.raises(RuntimeError, match="Another SkyDive"):
            await controller.connect(fixture.name)
        obs = await view.observe(image=True)
        assert "fixture-secret" not in str(obs)
        im = Image.open(io.BytesIO(base64.b64decode(obs["jpeg"])))
        assert im.format == "JPEG" and im.size == (obs["width"], obs["height"])
        assert im.width < 1000 and im.height < 600
        (field,) = [el for el in obs["elements"] if el["role"] == "field"]
        assert (await view.act(obs["observation"], f'type #{field["n"]} "Preview"'))["via"] == "dry-run"
        await view.stop()
        assert (await controller.connect(fixture.stem, "background"))["pid"] == target.pid
        obs = await controller.observe()
        assert "Preview" not in str(obs) and "jpeg" not in obs
        assert (await controller.act(obs["observation"], f'type #{field["n"]} "SkyDive"'))["ok"]
        obs = await controller.observe()
        assert "SkyDive" in str(obs) and "fixture-secret" not in str(obs)
        assert (await controller.act(obs["observation"], "click Press me"))["ok"]
        assert (await asyncio.wait_for(target.stdout.readline(), 5)).strip() == b"pressed name=SkyDive"
        target.terminate()
        await target.wait()
        with pytest.raises(RuntimeError):
            await controller.observe()
    finally:
        await view.stop()
        await controller.stop()
        if target.returncode is None:
            target.terminate()
            await target.wait()
