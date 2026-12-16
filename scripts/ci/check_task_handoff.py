"""Two real Windows stdio handoffs with isolated records and a decline-only review fixture.

Run with the staged Python. Exercises the restricted-client path without registering
an IDE, displaying a review, accepting a plan or accessing the user's desktop.
"""

import asyncio
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import Mock, patch

from nimwing.tasks import ipc, journal, supervisor


def isolate(root):
    if not root.name.startswith("nimwing-handoff-") or not root.is_dir():
        raise ValueError("Expected a temporary test directory.")
    ipc.folder = journal.folder = journal._legacy_folder = lambda: root
    ipc._spawn = Mock(side_effect=AssertionError("Unexpected direct host launch"))
    if ipc._locator().parent != root:
        raise RuntimeError("Cannot isolate task records.")


def fixture():
    from nimwing.tasks import host

    def decline(*args):
        time.sleep(0.4)
        return None

    # The real input helper remains dormant. There is no positive decision path.
    host.ask = decline
    host.Overlay = Mock(return_value=Mock(capture_excluded=True))
    host.Windows = Mock(side_effect=lambda *args: object())
    host.Ownership = Mock()
    host.main(wait=True, timeout=30, supervised=True)


async def check(root):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    script = str(Path(__file__).resolve())
    isolate(root)
    proc = subprocess.Popen

    def worker(args, **kwargs):
        if args[1:] != ["-I", "-B", "-m", "nimwing.tasks.host", "--supervised"]:
            raise RuntimeError("Review the changed worker invocation.")
        return proc([args[0], "-I", "-B", script, "fixture", str(root)], **kwargs)

    def tick():
        with patch.object(supervisor.subprocess, "Popen", worker):
            controller.tick()
        if controller.state == "fault" or controller.failures:
            raise RuntimeError("Supervisor failed during the handoff check.")

    controller = supervisor.Supervisor()
    params = StdioServerParameters(command=sys.executable, args=["-I", "-B", script, "client", str(root)])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def call(name, **kwargs):
            res = await client.call_tool(name, kwargs)
            if res.isError or not res.structuredContent:
                raise RuntimeError(f"Isolated {name} failed.")
            return res.structuredContent

        keys = set()
        tasks = set()
        try:
            with patch.object(supervisor.subprocess, "Popen", worker):
                controller.start()
            for index in range(3):
                async with asyncio.timeout(20):
                    while True:
                        tick()
                        if controller.state == "waiting":
                            ready = (await call("nimwing_status"))["task_host"]
                            if ready["ready"] and ready["mode"] == "supervised":
                                break
                        await asyncio.sleep(0.05)
                locator = ipc.waiting_client()
                # A Windows venv may create a redirector PID. Packaged Python has no redirector.
                if (
                    not locator
                    or locator.row["key"] in keys
                    or (sys.prefix == sys.base_prefix and controller.worker.proc.pid != locator.row["pid"])
                ):
                    raise RuntimeError("Expected a new, local, authenticated worker.")
                keys.add(locator.row["key"])
                if index == 2:
                    break
                result = await call(
                    "nimwing_connect",
                    device="windows",
                    scope="desktop",
                    mode="drive",
                    task="Decline-only handoff fixture",
                    plan="cat-and-note",
                )
                task_id = result["task_id"]
                if task_id in tasks:
                    raise RuntimeError("Repeated task ID.")
                tasks.add(task_id)
                async with asyncio.timeout(15):
                    while result["connected"]:
                        await asyncio.sleep(0.05)
                        tick()
                        result = await call("nimwing_status")
                if (
                    result.get("task_id") != task_id
                    or result.get("state") != "declined"
                    or result["step"] != 0
                    or result["metrics"]["events"]
                ):
                    raise RuntimeError("Unexpected outcome in decline-only fixture.")
                print(f"Request {index + 1} declined, no approval or input.")
        finally:
            controller.stop_accepting()
            try:
                async with asyncio.timeout(15):
                    while not controller.exit_ready():
                        controller.tick()
                        await asyncio.sleep(0.05)
            finally:
                controller.close()
        if ipc.waiting_status()["ready"] or list(root.glob("*.checkpoint")):
            raise RuntimeError("Host did not clean up.")
        print("Two handoffs, three separate listeners and clean shutdown passed.")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        with tempfile.TemporaryDirectory(prefix="nimwing-handoff-") as folder:
            asyncio.run(check(Path(folder)))
    elif len(sys.argv) == 3 and sys.argv[1] == "fixture":
        isolate(Path(sys.argv[2]))
        fixture()
    elif len(sys.argv) == 3 and sys.argv[1] == "client":
        from nimwing.cli import build

        isolate(Path(sys.argv[2]))
        build().run(transport="stdio")
    else:
        raise SystemExit("Run this check without arguments.")
