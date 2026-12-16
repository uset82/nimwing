"""Route new task requests to an independently supervised Windows process."""

import asyncio
import os
import secrets
import time

from . import ipc
from .journal import valid_id, pending_tasks
from .plan import parse_plan, cat_plan


def expand(plan):
    if plan in ("cat", "cat-and-note"):
        data = cat_plan()
        if plan == "cat":
            data["steps"] = data["steps"][:-2]
        return parse_plan(data)
    return parse_plan(plan)


def _result(current):
    return {
        **current,
        "device": "windows",
        "scope": "desktop",
        "mode": "drive",
        "simulated": False,
        "session_id": current["task_id"][:8],
        "local_task": True,
    }


def _query(stop=False):
    client = ipc.discover()
    if client is None:
        return None
    try:
        return _result(client.call({"op": "stop" if stop else "status"}))
    except (OSError, RuntimeError):
        # Never issue another action on a failed transport.
        final = ipc.discover()
        if final and final.receipt_only:
            return _result(final.call({"op": "status"}))
        raise RuntimeError("Task connection unavailable. Check the local bar before retrying.") from None


class Bridge:
    def __init__(self):
        self.starting = asyncio.Lock()
        self.cancel_start = False
        self.unconfirmed = None

    async def status(self):
        if os.name != "nt":
            return {}
        try:
            result = await asyncio.to_thread(_query) or {}
            if self.unconfirmed:
                if result.get("task_id") == self.unconfirmed:
                    self.unconfirmed = None
                else:
                    return {"connected": False, **result, "handoff_unconfirmed": True}
            return result
        except ipc.Busy:
            return {"connected": False, "task_busy": True}
        except Exception:
            return {"connected": False, "task_unavailable": True}

    async def recoveries(self):
        if os.name != "nt":
            return []
        try:
            return await asyncio.to_thread(pending_tasks)
        except Exception:
            return []

    async def start(self, goal, client, raw, recovery_id):
        if os.name != "nt":
            raise RuntimeError("Windows is required.")
        if not goal.strip() or len(goal) > 130 or not goal.isprintable():
            raise ValueError("Describe the Windows task in 1 to 130 printable characters.")
        if recovery_id and not valid_id(recovery_id):
            raise ValueError("Invalid recovery ID.")
        plan = expand(raw)
        payload = dict(
            task_id=recovery_id or secrets.token_hex(16),
            client=client or "IDE",
            goal=goal,
            plan=plan.payload(),
            recovery=bool(recovery_id),
        )
        if self.starting.locked():
            raise RuntimeError("A task is already starting.")
        async with self.starting:
            self.cancel_start = False
            current = await self.status()
            if current.get("handoff_unconfirmed"):
                raise ipc.HandoffUnconfirmed(
                    "Check the local controls before reconnecting the IDE. Do not repeat the task."
                )
            if current.get("connected") or current.get("task_busy") or current.get("task_unavailable"):
                raise RuntimeError("A Windows task may be running. Check its status before continuing.")
            if self.cancel_start:
                raise RuntimeError("Task stopped before launch.")
            self.unconfirmed = None
            try:
                proc = await asyncio.to_thread(ipc.launch, payload, lambda: self.cancel_start)
            except ipc.HandoffUnconfirmed:
                self.unconfirmed = payload["task_id"]
                raise
            if self.cancel_start:
                await asyncio.to_thread(proc.call, {"op": "stop"})
            result = await self.status()
            if result.get("task_id") != payload["task_id"]:
                self.unconfirmed = payload["task_id"]
                raise ipc.HandoffUnconfirmed(
                    "Task startup is unconfirmed. Check the local controls. Do not repeat the task."
                )
            return {**result, "revision": plan.revision}

    async def stop(self):
        self.cancel_start = True
        try:
            result = await asyncio.to_thread(_query, True)
        except ipc.Busy:
            raise RuntimeError("A different IDE owns this task. Stop it on the local bar.") from None
        if result and result["connected"]:
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                await asyncio.sleep(0.05)
                current = await self.status()
                if current.get("task_id") == result["task_id"] and not current["connected"]:
                    return current
            raise RuntimeError("Stop requested. Check the local bar for completion.")
        return result
