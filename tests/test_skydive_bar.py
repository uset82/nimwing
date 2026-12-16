"""No live windows, speech, or global hotkeys are used by these tests."""

import asyncio
import gc
import time
from unittest.mock import AsyncMock, Mock

import pytest

tk = pytest.importorskip("tkinter")

from freefall import skydive_studio_bar as studio_ui  # noqa: E402
from freefall.skydive_bar import Bar, _row  # noqa: E402


class FakeDesktop:
    def __init__(self):
        self.commands = []
        self.observations = 0
        self.connection = None

    async def connect(self, app, mode):
        if app == "missing":
            raise ValueError("App is closed")
        self.connection = (app, mode)
        return dict(app=app, mode=mode, pid=123)

    async def observe(self, image=False):
        assert image is False
        self.observations += 1
        return dict(elements=[dict(n=3, role="button", title="Apply"), dict(n=4, role="field", label="Name")])

    async def status(self):
        return {"connected": self.connection is not None}

    async def command(self, text):
        self.commands.append(text)
        if text == "stale":
            raise RuntimeError("The target changed.")
        if text == "long":
            await asyncio.sleep(10)
        return {"ok": True, "message": "Completed"}

    async def stop(self):
        self.connection = None


async def transcript():
    return "click Apply"


def settle(bar, predicate=lambda b: b.pending is None):
    deadline = time.monotonic() + 4
    while not predicate(bar):
        assert time.monotonic() < deadline, f"Timed out in {bar.job}"
        bar.root.update()
        time.sleep(0.01)


@pytest.fixture(scope="module")
def tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    yield root
    root.destroy()
    del root
    gc.collect()


@pytest.fixture()
def bar(tk_root):
    # Finalize the preceding panel's Tk variables on their owning GUI thread
    # before another asyncio worker can trigger cyclic garbage collection.
    gc.collect()
    root = tk.Toplevel(tk_root)
    root.withdraw()
    panel = Bar(root, FakeDesktop(), transcript)
    yield panel
    panel.close()
    settle(panel, lambda b: b.shutdown.is_set())
    panel.worker.join(timeout=2)
    assert not panel.worker.is_alive()
    del panel, root
    gc.collect()


def test_control_listing_does_not_include_field_values():
    row = _row(dict(n=7, role="AXTextField", label="Display name", value="private text", enabled=False))
    assert row == ("#7", "textfield · disabled", "Display name")


def test_preview_voice_and_selection_only_make_drafts(bar):
    bar._pick("notepad.exe")
    bar.connect()
    settle(bar)
    assert bar.desktop.connection == ("notepad.exe", "dry-run")
    bar.open_studio()
    assert bar.studio is None and bar.create["state"] == "disabled"
    rows = bar.table.get_children()
    bar._draft(rows[1])
    assert bar.command.get() == "focus #4"
    bar.speak()
    settle(bar)
    assert bar.command.get() == "click Apply"
    assert not bar.desktop.commands
    bar.submit()
    settle(bar)
    assert bar.desktop.commands == ["click Apply"]
    assert bar.desktop.observations == 2
    assert bar.message["text"] == "Completed"
    bar.stop()
    settle(bar)
    assert not bar.connected
    assert not bar.table.get_children()


def test_open_selects_app_without_connecting(bar, monkeypatch):
    async def open_app(desktop, name):
        assert desktop is bar.desktop and name == "Notepad"
        return {"app": "Notepad.exe", "state": "restored", "connected": False}

    monkeypatch.setattr("freefall.skydive_bar.open_app", open_app)
    bar._open("Notepad")
    settle(bar)
    assert bar.target.get() == "Notepad.exe"
    assert not bar.connected and bar.desktop.connection is None


def test_recover_from_app_error_and_interrupt_command(bar):
    bar._pick("missing")
    bar.connect()
    settle(bar)
    assert not bar.connected and bar.message["text"] == "App is closed"
    bar._pick("fixture.exe")
    bar._mode("background")
    bar.connect()
    settle(bar)
    assert bar.desktop.connection == ("fixture.exe", "background")
    bar._fill("stale")
    bar.submit()
    settle(bar)
    assert not bar.table.get_children()
    assert "Refresh" in bar.empty["text"]
    bar.refresh()
    settle(bar)
    assert bar.table.get_children()
    bar._fill("long")
    bar.submit()
    bar.stop()
    settle(bar)
    assert not bar.connected and not bar.command.get()
    assert bar.desktop.connection is None


@pytest.fixture()
def studio(bar, monkeypatch, tmp_path):
    status = {"rea": {"available": True, "version": "1.2.3"}, "projects_dir": str(tmp_path)}
    monkeypatch.setattr(studio_ui, "_status", AsyncMock(return_value=status))
    bar.create.invoke()
    settle(bar, lambda b: b.studio.pending is None)
    assert "REA 1.2.3" in bar.state["text"] and "Control" in bar.create["text"]
    return bar.studio


def test_create_project_with_approved_reference_and_preview(studio, bar, tmp_path, monkeypatch):
    page = tmp_path / "index.html"
    page.write_text("<p>Example</p>")
    reference = str(tmp_path / "Example.dll")
    create = AsyncMock(
        return_value={
            "ok": True,
            "project_id": "example",
            "folder": str(tmp_path),
            "entrypoint": str(page),
            "ide_prompt": "Continue building the project",
            "evidence": {"evidence_id": "report"},
        }
    )
    preview, open_folder, copy, clear = Mock(), Mock(), Mock(), Mock()
    monkeypatch.setattr(studio_ui, "_create", create)
    monkeypatch.setattr(studio_ui.filedialog, "askopenfilename", Mock(return_value=reference))
    monkeypatch.setattr(studio_ui.webbrowser, "open_new_tab", preview)
    monkeypatch.setattr(studio_ui.os, "startfile", open_folder, raising=False)
    monkeypatch.setattr(studio, "clipboard_append", copy)
    monkeypatch.setattr(studio, "clipboard_clear", clear)
    studio.options["timer"].invoke()
    studio.title.insert(0, " My timer ")
    studio.brief.insert("1.0", "Add a break button.")
    studio.pick_file.invoke()
    assert studio.ref_path.get() == reference
    create.assert_not_called()
    studio.submit_button.invoke()
    settle(bar, lambda b: b.studio.pending is None)
    create.assert_awaited_once_with(
        title="My timer", brief="Add a break button.", template="timer", reference=reference
    )
    for action in (preview, open_folder, copy, clear):
        action.assert_not_called()
    studio.copy.invoke()
    clear.assert_called_once()
    copy.assert_called_once_with("Continue building the project")
    studio._open_folder()
    open_folder.assert_called_once_with(str(tmp_path))
    studio.preview.invoke()
    preview.assert_called_once_with(page.resolve().as_uri())
    studio.result["entrypoint"] = str(tmp_path / "test.exe")
    (tmp_path / "test.exe").touch()
    studio.preview.invoke()
    assert preview.call_count == 1
    studio.submit_button.invoke()
    assert studio.reference is None and studio.title.get() == "" and studio.brief.get("1.0", "end-1c") == ""
    bar.create.invoke()
    assert bar.studio is None and not bar.desktop.commands and not bar.connected
    assert "Disconnected" in bar.state["text"]


def test_create_retry_and_custom_without_preview(studio, bar, tmp_path, monkeypatch):
    create = AsyncMock(
        side_effect=[
            ValueError("Select a smaller reference."),
            dict(ok=True, folder=str(tmp_path), entrypoint=None, ide_prompt="A custom app", evidence=None),
        ]
    )
    monkeypatch.setattr(studio_ui, "_create", create)
    monkeypatch.setattr(studio_ui.filedialog, "askdirectory", Mock(return_value=str(tmp_path)))
    studio.submit()
    assert "name" in studio.message["text"]
    studio.title.insert(0, "Custom app")
    studio.brief.insert("1.0", "a" * 4001)
    studio.submit()
    assert "4,000" in studio.message["text"]
    create.assert_not_called()
    studio.brief.delete("1.0", "end")
    studio.brief.insert("1.0", "Build a calendar")
    studio.options["blank"].invoke()
    studio.pick_folder.invoke()
    studio.submit()
    settle(bar, lambda b: b.studio.pending is None)
    assert "smaller" in studio.message["text"] and studio.reference == str(tmp_path)
    studio.clear.invoke()
    studio.submit()
    settle(bar, lambda b: b.studio.pending is None)
    create.assert_awaited_with(title="Custom app", brief="Build a calendar", template="blank", reference=None)
    assert studio.preview is None


def test_create_cancel_and_return_to_desktop(studio, bar, monkeypatch):
    async def delayed(**kwargs):
        await asyncio.sleep(20)

    monkeypatch.setattr(studio_ui, "_create", delayed)
    studio.title.insert(0, "Local")
    studio.brief.insert("1.0", "A task board")
    studio.submit()
    assert studio.creating and bar.create["state"] == "disabled"
    job = studio.pending
    bar.stop()
    assert job.cancelled() and not studio.creating and studio.title.get() == "Local"
    bar.stop()
    assert bar.studio is None and "Studio" in bar.create["text"]


def test_studio_remains_usable_without_rea(bar, monkeypatch):
    monkeypatch.setattr(studio_ui, "_status", AsyncMock(side_effect=RuntimeError("REA unavailable")))
    bar.open_studio()
    settle(bar, lambda b: b.studio.pending is None)
    assert bar.studio.pick_file["state"] == "disabled"
    assert bar.studio.submit_button["state"] == "normal"
