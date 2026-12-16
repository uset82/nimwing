"""Offline regression probe for docs/tiptour.md. Synthetic UIA and an in-memory input log only."""

from dataclasses import dataclass, replace
from types import SimpleNamespace
from unittest.mock import Mock

from nimwing.tasks.windows import Blocked, Windows


@dataclass(frozen=True)
class Button:
    runtime_id: int
    left: int
    CurrentIsOffscreen: bool = False
    CurrentIsEnabled: bool = True
    CurrentControlType: int = 50000
    CurrentAutomationId: str = "AddButton"
    CurrentProcessId: int = 13

    def GetRuntimeId(self):
        return (self.CurrentProcessId, self.runtime_id)

    @property
    def CurrentBoundingRectangle(self):
        return SimpleNamespace(left=self.left, right=self.left + 32, top=10, bottom=42)


def array(rows):
    return SimpleNamespace(Length=len(rows), GetElement=rows.__getitem__)


def synthetic_adapter(initial, refreshed, *, covered=False):
    # Skip the production constructor entirely. No COM, capture, input helper or real app.
    adapter = Windows.__new__(Windows)
    adapter.hwnd, adapter.editor, adapter.pid = 11, 12, 13
    adapter.app, adapter.tab_window, adapter.settle = "notepad", None, 0
    adapter.cancelled = lambda: False
    adapter.elements = {}
    adapter.root, adapter.ui, adapter.gui, adapter.w = Mock(), Mock(), Mock(), Mock()
    adapter.ui.ElementFromHandle.return_value = adapter.root
    adapter.root.CurrentProcessId = adapter.pid
    adapter.root.FindAll.side_effect = [array([initial]), array(refreshed)]
    adapter.ui.ControlViewWalker.GetParentElement.return_value = Button(10, 0, CurrentControlType=50018)
    adapter.ui.ElementFromPoint.return_value = refreshed[0] if refreshed else None
    adapter.ui.CompareElements.side_effect = lambda a, b: a.GetRuntimeId() == b.GetRuntimeId()
    adapter.gui.GetForegroundWindow.return_value = adapter.hwnd
    adapter.gui.GetWindowRect.return_value = (0, 0, 800, 600)
    adapter.w._identity.return_value = adapter.pid
    adapter.w.ensure_active.return_value = None

    def window(point, **kwargs):
        hwnd = 99 if point is not None and covered else adapter.hwnd
        return {"hwnd": hwnd}, adapter.editor, {}

    adapter.w.window = window
    return adapter


def probe(initial, refreshed, *, covered=False):
    adapter = synthetic_adapter(initial, refreshed, covered=covered)
    sent = []

    def dispatch(action):
        # Use the real adapter guard at the handoff to the simulated input helper.
        adapter.recheck_click(action)
        sent.append(action)

    adapter.send = dispatch
    try:
        adapter._blank_tab({adapter.editor})
    except Blocked:
        pass
    if len(sent) > 1:
        raise AssertionError("More than one request for a new tab")
    return "request" if sent else "hold"


def scenarios():
    button = Button(1, 100)
    second = Button(2, 180)
    disabled = replace(button, CurrentIsEnabled=False)
    return [
        ("stable", button, [button], False, "request"),
        ("hidden duplicate", button, [button, replace(second, CurrentIsOffscreen=True)], False, "request"),
        ("visible duplicate", button, [button, second], False, "hold"),
        ("replaced at same position", button, [replace(button, runtime_id=2)], False, "hold"),
        ("moved", button, [replace(button, left=135)], False, "hold"),
        ("disappeared", button, [], False, "hold"),
        ("stale enabled flag", button, [disabled], False, "hold"),
        ("already disabled", disabled, [disabled], False, "hold"),
        ("covered by another window", button, [button], True, "hold"),
    ]


def main():
    print("Synthetic New tab control       Expected  Adapter")
    for label, previous, current, covered, expected in scenarios():
        result = probe(previous, current, covered=covered)
        print(f"{label:31} {expected:9} {result}")
        if result != expected:
            raise AssertionError(label)


if __name__ == "__main__":
    main()
