"""Offline UI Automation regression tests. No real windows, COM, or input helper."""

from dataclasses import replace
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

from nimwing.tasks.bridge import expand
from nimwing.tasks.controller import Controller
from nimwing.tasks.windows import Blocked, Moved

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    from nimwing_target_probe import Button, array, probe, scenarios, synthetic_adapter
finally:
    sys.path.pop(0)


@pytest.mark.parametrize("label,initial,fresh,covered,expected", scenarios(), ids=[s[0] for s in scenarios()])
def test_new_tab_probe(label, initial, fresh, covered, expected):
    assert probe(initial, fresh, covered=covered) == expected, label


def _controller(adapter):
    controller = Controller("a" * 32, expand("cat-and-note"), Mock(record=None))
    controller.input = Mock()
    controller.bar = Mock()
    controller.metrics = Mock()
    controller.adapter = adapter
    adapter.send = controller.dispatch
    return controller


@pytest.mark.parametrize(
    "change",
    [
        {"CurrentProcessId": 999},
        {"CurrentAutomationId": "RemoveButton"},
        {"CurrentControlType": 50002},
        {"runtime_id": 999},
        {"CurrentIsOffscreen": True},
    ],
)
def test_recheck_after_overlay_blocks_substituted_control(change):
    initial = Button(1, 10)
    adapter = synthetic_adapter(initial, [replace(initial, **change)])
    controller = _controller(adapter)
    with pytest.raises(Blocked):
        adapter._blank_tab({adapter.editor})
    controller.bar.update.assert_called_once()
    controller.input.send.assert_not_called()
    assert adapter.tab_window is None
    assert adapter._selection is None


def test_only_presentation_time_identity_preserving_move_allows_new_measurement():
    previous = Button(1, 10)
    fresh = replace(previous, left=40)
    adapter = synthetic_adapter(previous, [fresh])
    controller = _controller(adapter)
    existing = {adapter.editor}
    with pytest.raises(Moved):
        adapter._blank_tab(existing)
    controller.input.send.assert_not_called()
    adapter.root.FindAll.side_effect = [array([fresh]), array([fresh])]
    assert not adapter._blank_tab(existing)
    controller.input.send.assert_called_once()
    assert controller.input.send.call_args.args[0]["x"] == 56
    assert not adapter._blank_tab(existing)
    controller.input.send.assert_called_once()


def test_new_tab_never_repeated_after_uncertain_reply_or_during_inspection():
    initial = Button(1, 10)
    adapter = synthetic_adapter(initial, [initial])
    controller = _controller(adapter)
    controller.input.send.side_effect = TimeoutError()
    existing = {adapter.editor}
    adapter.launch_read_only = True
    assert not adapter._blank_tab(existing)
    controller.input.send.assert_not_called()
    adapter.launch_read_only = False
    with pytest.raises(TimeoutError):
        adapter._blank_tab(existing)
    assert not adapter._blank_tab(existing)
    controller.input.send.assert_called_once()
    adapter.launch_read_only = True
    adapter.editor += 1
    adapter.gui.GetWindowText.return_value = "Uten navn - Notepad"
    adapter._length = Mock(return_value=0)
    assert adapter._blank_tab(existing)
    controller.input.send.assert_called_once()


@pytest.mark.parametrize("parent", [None, Button(9, 1), Button(10, 1, CurrentControlType=50018, CurrentProcessId=999)])
def test_add_button_requires_real_tab_parent_in_approved_app(parent):
    tab = Button(1, 100)
    adapter = synthetic_adapter(tab, [tab])
    adapter.ui.ControlViewWalker.GetParentElement.return_value = parent
    controller = _controller(adapter)
    with pytest.raises(Blocked):
        adapter._blank_tab({adapter.editor})
    controller.input.send.assert_not_called()


@pytest.mark.parametrize(
    "app,name",
    [
        ("paint", "PencilTool"),
        ("calculator", "num0Button"),
        ("calculator", "multiplyButton"),
        ("calculator", "equalButton"),
    ],
)
@pytest.mark.parametrize("case", ["stable", "duplicate", "reparented", "covered", "icon", "text", "foreign icon"])
def test_tool_and_key_targets(app, name, case):
    initial = Button(1, -80, CurrentAutomationId=name)
    other = replace(initial, runtime_id=2)
    adapter = synthetic_adapter(initial, [initial, other] if case == "duplicate" else [initial])
    adapter.app = app
    adapter.gui.GetWindowRect.return_value = (-160, 0, 640, 600)
    adapter.gui.GetWindowText.return_value = "Untitled - Paint"
    adapter.bound = "same"
    adapter._identity = Mock(return_value=adapter.bound)
    adapter._pencil_selected = Mock(return_value=False)
    controller = _controller(adapter)
    parent = Button(4, -100, CurrentControlType=50026)
    parents = [parent, replace(parent, runtime_id=77) if case == "reparented" else parent]
    if case == "covered":
        adapter.ui.ElementFromPoint.return_value = other
    elif case in ("icon", "text", "foreign icon"):
        adapter.ui.ElementFromPoint.return_value = replace(other, CurrentControlType=50020 if case == "text" else 50006)
        parents.append(other if case == "foreign icon" else initial)
    adapter.ui.ControlViewWalker.GetParentElement.side_effect = parents
    if case in ("stable", "icon", "text"):
        adapter._click(name)
        controller.input.send.assert_called_once()
        assert controller.input.send.call_args.args[0]["x"] == -64
        point = adapter.ui.ElementFromPoint.call_args.args[0]
        assert (point.x, point.y) == (-64, 26)
    else:
        with pytest.raises(Blocked):
            adapter._click(name)
        controller.input.send.assert_not_called()
    adapter.root.FindFirst.assert_not_called()


def test_changed_or_wrong_tool_not_clicked():
    pencil = Button(1, 20, CurrentAutomationId="PencilTool")
    adapter = synthetic_adapter(pencil, [pencil])
    controller = _controller(adapter)
    with pytest.raises(Blocked):
        adapter._click("PencilTool")
    adapter.app = "paint"
    adapter.gui.GetWindowText.return_value = "Untitled - Paint"
    adapter.bound = "same"
    adapter._identity = Mock(return_value=adapter.bound)
    adapter._pencil_selected = Mock(return_value=True)
    with pytest.raises(Moved):
        adapter._click("PencilTool")
    controller.input.send.assert_not_called()
