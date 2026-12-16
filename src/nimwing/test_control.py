"""A real Windows control test confined to a new, disposable test window."""

from __future__ import annotations

import asyncio
import subprocess

import anyio

from .session import Desktop, Ownership, _FLAGS, _terminate, fixture_path


class _TestLease(Ownership):
    """Keep the Windows lease across the switch from preview to background."""

    def __enter__(self):
        super().take()
        return self

    def __exit__(self, *_):
        super().release()

    def take(self):
        if not self.handle:
            raise RuntimeError("The test lease expired.")

    def release(self):
        pass


async def _exercise(host, epoch, controller, target, name, result):
    def check_target():
        if host.epoch != epoch or target.returncode is not None:
            raise RuntimeError("The test stopped or its window closed.")
        if controller.session.get("pid") != target.pid:
            raise RuntimeError("Nimwing could not confirm the new test window's process.")

    async def read(expected):
        check_target()
        view = await controller.observe(image=False)
        fields = [el for el in view["elements"] if el["role"] == "field"]
        if len(fields) != 1 or fields[0].get("value", "") != expected:
            raise RuntimeError("The test field did not match its expected state.")
        return view["observation"], fields[0]["n"]

    if await asyncio.wait_for(target.stdout.readline(), 8) != f"ready pid={target.pid}\n".encode():
        raise RuntimeError("The test window did not start correctly.")
    for mode in ("dry-run", "background"):
        if host.epoch != epoch:
            raise RuntimeError("Test stopped.")
        ready = await controller.connect(name, mode)
        if ready["pid"] != target.pid or ready["mode"] != mode:
            raise RuntimeError("Nimwing did not bind to the expected test window.")
        token, field = await read("")
        check_target()
        action = await controller.act(token, f'type #{field} "Nimwing"')
        if mode == "dry-run":
            if action["via"] != "dry-run":
                raise RuntimeError("The worker did not report a preview.")
            await read("")
            result["preview_verified"] = True
            await controller.stop()
            continue
        token, _ = await read("Nimwing")
        result["typing_verified"] = True
        check_target()
        await controller.act(token, "click Press me")
        if await asyncio.wait_for(target.stdout.readline(), 5) != b"pressed name=Nimwing\n":
            raise RuntimeError("The test window did not confirm the button press.")
        check_target()
        result["click_verified"] = True


async def run_control_test(desktop: Desktop) -> dict:
    """Run a fixed sequence. No caller-supplied executable, text or coordinates."""
    result = dict(
        ok=False, simulated=False, preview_verified=False, typing_verified=False, click_verified=False, closed=False
    )
    try:
        async with desktop._serial() as epoch:
            if desktop.simulated:
                raise RuntimeError("The control test requires a real Windows desktop.")
            if desktop.proc or desktop.session:
                raise RuntimeError("Stop the current Nimwing session before running the control test.")
            fixture = fixture_path()
            with _TestLease() as lease:
                if desktop.from_ide:
                    await desktop._prompt(
                        "Run the Nimwing control test?",
                        "Nimwing will open a temporary test window, preview typing Nimwing, then enter it in the "
                        "Name field, press its test button and close the window. No screenshots or files are saved. "
                        "Press Esc twice to stop during the test.",
                        "Run test",
                    )
                if desktop.epoch != epoch:
                    raise RuntimeError("Test stopped.")
                controller = Desktop()
                controller.owner = lease
                target = await asyncio.create_subprocess_exec(
                    str(fixture),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    creationflags=_FLAGS,
                )
                try:
                    async with asyncio.timeout(25):
                        await _exercise(desktop, epoch, controller, target, fixture.name, result)
                finally:
                    with anyio.CancelScope(shield=True):
                        try:
                            await controller.stop()
                        finally:
                            await _terminate(target)
                            result["closed"] = target.returncode is not None
                result["ok"] = result["closed"]
    except TimeoutError:
        result["error"] = "The control test timed out."
    except (RuntimeError, OSError, ValueError) as exc:
        result["error"] = str(exc)
    return result
