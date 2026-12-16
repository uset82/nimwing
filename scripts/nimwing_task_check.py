"""Check one candidate MCP runtime. Input requires --live and the local Windows decision."""

import argparse
import asyncio
import json
from pathlib import Path
import sys
import time
from contextlib import suppress

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check(python: Path, live: bool, plan: str, timeout: int, recover=False) -> int:
    server = StdioServerParameters(command=str(python), args=["-I", "-B", "-m", "nimwing", "mcp"])
    async with stdio_client(server) as streams, ClientSession(*streams) as client:

        async def call(name, **kwargs):
            response = await asyncio.wait_for(client.call_tool("nimwing_" + name, kwargs), 20)
            if response.isError or not response.structuredContent:
                if response.isError and response.content:
                    print(getattr(response.content[0], "text", "MCP error")[:260], flush=True)
                raise RuntimeError(f"{name} failed. Check the local task state before retrying.")
            return response.structuredContent

        await client.initialize()
        status = await call("status")
        if status.get("windows_tasks", {}).get("version") != 1 or status.get("version") != "4.2.0":
            raise RuntimeError("Select the 4.2.0 candidate runtime.")
        args = dict(device="windows", scope="desktop", task="Draw a cat in a fresh Paint window", plan=plan)
        if plan == "cat-and-note":
            args["task"] += " and describe it in a new Notepad tab"
        preview = await call("connect", mode="dry-run", **args)
        if preview.get("desktop_accessed") is not False or not preview.get("validated"):
            raise RuntimeError("Unexpected preview result.")
        print(json.dumps(preview), flush=True)
        if not live:
            return 0
        if status.get("connected") or status.get("task_busy") or status.get("task_unavailable"):
            raise RuntimeError("Desktop already in use or task status unavailable.")
        if recover:
            rows = status.get("recoverable_tasks", [])
            if len(rows) != 1:
                raise RuntimeError("Use recovery from the originating IDE when there is no unique checkpoint.")
            args["recovery_id"] = rows[0]["task_id"]
        active = await call("connect", mode="drive", **args)
        task_id = active["task_id"]
        deadline = time.monotonic() + timeout
        last = None
        try:
            while active.get("connected"):
                event = (active.get("state"), active.get("step"), active.get("reason"))
                if event != last:
                    print(*event, flush=True)
                    last = event
                if time.monotonic() > deadline:
                    raise TimeoutError("Stopping the test at the time limit.")
                await asyncio.sleep(0.4)
                active = await call("status")
                if active.get("task_id") != task_id:
                    raise RuntimeError("Task status unavailable. Check the local controls.")
            # Upper bound including status polling. Never infer visual or manual checks.
            receipt = {"ended_ns": time.monotonic_ns()}
            fields = ("state", "step", "total", "metrics", "last_verified", "pending_phase", "reason_code")
            receipt.update({key: active[key] for key in fields if key in active})
            print(json.dumps(receipt), flush=True)
            if active["state"] == "declined":
                return 2
            return 0 if active["state"] == "done" and active["step"] == preview["total"] else 1
        finally:
            if active.get("connected"):
                with suppress(Exception):
                    if (await call("status")).get("task_id") == task_id:
                        ended = await call("stop")
                        print("Stopped", not ended["connected"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument(
        "--live", action="store_true", help="Offer local review, leaving any approved work open and unsaved."
    )
    parser.add_argument("--plan", choices=["cat", "cat-and-note"], default="cat-and-note")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--recover", action="store_true", help="Review the single interrupted test with the same plan.")
    opts = parser.parse_args()
    sys.exit(asyncio.run(check(opts.python.resolve(strict=True), opts.live, opts.plan, opts.timeout, opts.recover)))
