"""The local Nimwing command bar. Only the Tk thread touches widgets.

The voice button fills a draft. Running the command always takes another
keypress or click. This surface uses the same Desktop as the MCP tools.
"""

from __future__ import annotations

import asyncio
import ctypes
import sys
import threading
import tkinter as tk
from concurrent.futures import Future
from pathlib import Path
from tkinter import ttk

from freefall.commands import element_name, element_role
from . import brand
from .open import open_app
from .test_control import run_control_test

INK, MUTED, BLUE, VIOLET = brand.BLACK, brand.MUTED, brand.BLUE, brand.VIOLET
PAPER, MIST, LINE = brand.WHITE, brand.SURFACE, brand.EDGE
RED, GREEN = brand.CRIMSON, "#088565"


def _hotkey(stop: threading.Event, toggle: threading.Event, available: threading.Event) -> None:
    """Register a single shortcut on its own message queue, without a keyboard hook."""
    from ctypes import wintypes

    user = ctypes.windll.user32
    # MOD_NOREPEAT | MOD_ALT | MOD_CONTROL, VK_SPACE
    if not user.RegisterHotKey(None, 1, 0x4003, 0x20):
        return
    try:
        available.set()
        msg = wintypes.MSG()
        while not stop.wait(0.05):
            if user.PeekMessageW(ctypes.byref(msg), None, 0x0312, 0x0312, 1):  # WM_HOTKEY
                toggle.set()
    finally:
        user.UnregisterHotKey(None, 1)


def _row(element: dict) -> tuple[str, str, str]:
    name = " ".join(element_name(element).split())[:160] or "Unnamed"
    role = element_role(element)
    if element.get("enabled") is False:
        role += " · disabled"
    return f"#{element['n']}", role, name


def _find_icon() -> Path | None:
    prefix = Path(sys.prefix).resolve()
    candidates = [prefix / "nimwing.ico", prefix.parent / "nimwing.ico", prefix / "skydive.ico"]
    if len(prefix.parents) > 1:
        candidates.insert(1, prefix.parents[1] / "nimwing.ico")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


class Bar:
    def __init__(self, root: tk.Tk | tk.Toplevel, desktop, listen):
        self.root, self.desktop, self.listen = root, desktop, listen
        self.loop = asyncio.new_event_loop()
        self.worker = threading.Thread(target=self._run_backend, name="Nimwing desktop", daemon=True)
        self.shutdown = threading.Event()
        self.toggle = threading.Event()
        self.shortcut = threading.Event()
        self.pending: Future | None = None
        self.health: Future | None = None
        self.job = ""
        self.connected = self.closing = False
        self.studio = None
        self.mode = "dry-run"
        self.scale = max(1, root.winfo_fpixels("1i") / 96)
        self._build()
        self._sync()
        self.worker.start()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", lambda _: self.stop())
        root.bind("<Control-n>", lambda _: self.open_studio())
        root.bind("<Control-m>", lambda _: self.speak())
        root.bind("<Control-r>", lambda _: self.refresh())
        root.after(40, self._tick)
        self.heartbeat = root.after(1500, self._heartbeat)
        self.target.focus_set()

    def _run_backend(self):
        try:
            self.loop.run_forever()
        finally:
            pending = asyncio.all_tasks(self.loop)
            for task in pending:
                task.cancel()
            if pending:
                self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            self.loop.run_until_complete(self.loop.shutdown_asyncgens())
            self.loop.close()

    def px(self, n: int) -> int:
        return round(n * self.scale)

    def _font(self, size=14, bold=False):
        return "Segoe UI Semibold" if bold else "Segoe UI", -self.px(size)

    def _label(self, parent, text, size=14, color=INK, bold=False, **kw):
        return tk.Label(
            parent, text=text, font=self._font(size, bold), fg=color, bg=parent["bg"], bd=0, padx=0, pady=0, **kw
        )

    def _button(self, parent, text, action, *, primary=False):
        bg, fg, hover = (BLUE, PAPER, "#2155E0") if primary else ("#E9EFFB", INK, "#DCE6F9")
        button = tk.Button(
            parent,
            text=text,
            command=action,
            font=self._font(14, True),
            fg=fg,
            bg=bg,
            activebackground=hover,
            activeforeground=fg,
            disabledforeground="#93A0BA",
            cursor="hand2",
            bd=0,
            relief="flat",
            highlightthickness=0,
            padx=self.px(13),
            pady=self.px(8),
        )
        button.bind("<Return>", lambda _: button.invoke())
        return button

    def _entry(self, parent):
        frame = tk.Frame(parent, bg=LINE, padx=1, pady=1)
        entry = tk.Entry(
            frame,
            width=4,
            bg=PAPER,
            fg=INK,
            insertbackground=BLUE,
            selectbackground=BLUE,
            font=self._font(15),
            relief="flat",
            bd=0,
            highlightthickness=self.px(8),
            highlightbackground=PAPER,
            highlightcolor=PAPER,
            disabledbackground=MIST,
            disabledforeground=MUTED,
        )
        entry.pack(fill="both", expand=True)
        entry.bind("<FocusIn>", lambda _: frame.configure(bg=BLUE))
        entry.bind("<FocusOut>", lambda _: frame.configure(bg=LINE))
        return frame, entry

    def _build(self):
        root, p = self.root, self.px
        root.title("Nimwing")
        root.configure(bg=PAPER)
        screen_w, screen_h = root.winfo_screenwidth(), root.winfo_screenheight()
        width, height = min(p(760), screen_w - p(40)), min(p(575), screen_h - p(96))
        root.minsize(min(p(610), width), min(p(470), height))
        root.geometry(f"{width}x{height}+{(screen_w - width) // 2}+{max(0, (screen_h - height) // 2 - p(24))}")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(3, weight=1)
        header = tk.Frame(root, bg=INK, padx=p(22), pady=p(13))
        header.grid(sticky="ew")
        icon = _find_icon()
        if icon:
            root.iconbitmap(str(icon))
        logo = tk.Canvas(header, width=p(34), height=p(34), bg=INK, highlightthickness=0)
        logo.pack(side="left", padx=(0, p(11)))
        from PIL import ImageTk

        self.logo = ImageTk.PhotoImage(brand.render_mark(p(34), badge=True, dark_bg=True), master=root)
        logo.create_image(0, 0, anchor="nw", image=self.logo)
        self._label(header, "Nimwing", 21, PAPER, True).pack(side="left")
        self.create = self._button(header, "+  Nimwing Studio", self.open_studio)
        self.create.configure(bg=VIOLET, fg=PAPER, activebackground="#9576FF", activeforeground=PAPER, pady=p(5))
        self.create.pack(side="left", padx=p(16))
        self.state = self._label(header, "●  Disconnected", 13, "#B7C4E0", True)
        self.state.pack(side="right")
        self.key_hint = self._label(header, "", 12, "#A8B8DC")
        self.key_hint.pack(side="right", padx=p(19))

        session = tk.Frame(root, bg=MIST, padx=p(22), pady=p(13))
        session.grid(row=1, column=0, sticky="ew")
        session.columnconfigure(0, weight=1)
        self._label(session, "Windows app", 13, bold=True).grid(row=0, column=0, sticky="w", pady=(0, p(6)))
        self._label(session, "Input mode", 13, bold=True).grid(row=0, column=1, sticky="w", padx=p(12), pady=(0, p(6)))
        target = tk.Frame(session, bg=MIST)
        target.grid(row=1, column=0, sticky="nsew")
        box, self.target = self._entry(target)
        box.pack(side="left", fill="both", expand=True)
        self.target.bind("<Return>", lambda _: self.connect())
        self.app_menu = tk.Menu(self.target, tearoff=False, font=self._font())
        self.choose = self._button(target, "Choose ▾", self.pick_app)
        self.choose.pack(side="right", fill="y")
        modes = tk.Frame(session, bg=LINE, padx=1, pady=1)
        modes.grid(row=1, column=1, sticky="ns", padx=p(12))
        self.modes = {}
        for key, caption in (("dry-run", "Preview"), ("background", "Background")):
            button = self._button(modes, caption, lambda k=key: self._mode(k))
            button.pack(side="left", fill="y")
            self.modes[key] = button
        self.link = self._button(session, "Connect", self.connect, primary=True)
        self.link.configure(width=8)
        self.link.grid(row=1, column=2, sticky="nsew")
        self.mode_hint = self._label(session, "", 13, MUTED)
        self.mode_hint.grid(row=2, column=0, columnspan=3, sticky="w", pady=(p(7), 0))

        bar = tk.Frame(root, bg=PAPER, padx=p(22), pady=p(14))
        bar.grid(row=2, column=0, sticky="ew")
        bar.columnconfigure(0, weight=1)
        self._label(bar, "Command", 14, bold=True).grid(row=0, column=0, sticky="w", pady=(0, p(6)))
        self._label(bar, "Enter to run   ·   Ctrl+M to speak", 12, MUTED).grid(
            row=0, column=0, columnspan=3, sticky="e", pady=(0, p(6))
        )
        box, self.command = self._entry(bar)
        box.grid(row=1, column=0, sticky="nsew")
        self.command.bind("<Return>", lambda _: self.submit())
        self.mic = self._button(bar, "Speak", self.speak)
        self.mic.grid(row=1, column=1, sticky="ns", padx=p(10))
        self.submit_button = self._button(bar, "Preview", self.submit, primary=True)
        self.submit_button.configure(width=8)
        self.submit_button.grid(row=1, column=2, sticky="ns")
        self._label(bar, "Try “show #2”, “click Save”, “type hello into #1” or “scroll down”.", 13, MUTED).grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(p(7), 0)
        )

        panel = tk.Frame(root, bg=PAPER, padx=p(22), pady=p(2))
        panel.grid(row=3, column=0, sticky="nsew")
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(1, weight=1)
        controls = tk.Frame(panel, bg=PAPER)
        controls.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, p(7)))
        self.count = self._label(controls, "Controls", 14, bold=True)
        self.count.pack(side="left")
        self._label(controls, "Select a row to draft a command.", 13, MUTED).pack(side="left", padx=p(12))
        self.refresh_button = self._button(controls, "Refresh", self.refresh)
        self.refresh_button.configure(pady=p(4), bg=MIST, fg=BLUE)
        self.refresh_button.pack(side="right")
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(
            "Treeview",
            font=self._font(13),
            rowheight=p(29),
            fieldbackground=PAPER,
            background=PAPER,
            borderwidth=0,
            foreground=INK,
        )
        style.map("Treeview", background=[("selected", "#DDE7FF")], foreground=[("selected", INK)])
        style.configure(
            "Treeview.Heading",
            background=MIST,
            foreground=MUTED,
            borderwidth=0,
            relief="flat",
            font=self._font(12, True),
            padding=p(5),
        )
        self.table = ttk.Treeview(panel, columns=("ID", "Role", "Name"), show="headings", selectmode="browse", height=3)
        for col, width in (("ID", 65), ("Role", 149), ("Name", 230)):
            self.table.heading(col, text=col, anchor="w")
            self.table.column(col, width=p(width), anchor="w", stretch=col == "Name")
        self.table.tag_configure("disabled", foreground=MUTED)
        self.table.grid(row=1, column=0, sticky="nsew")
        self.table.bind("<ButtonRelease-1>", lambda e: self._draft(self.table.identify_row(e.y)))
        self.table.bind("<Return>", lambda _: self._draft(self.table.focus()))
        scroll = ttk.Scrollbar(panel, orient="vertical", command=self.table.yview)
        scroll.grid(row=1, column=1, sticky="ns")
        self.table.configure(yscrollcommand=scroll.set)
        self.empty = tk.Label(
            self.table, text="Connect to an open app to see its controls.", font=self._font(), fg=MUTED, bg=PAPER
        )
        self.empty.place(relx=0.5, rely=0.60, anchor="center")
        self.message = self._label(
            root, "Choose an app or type its process name, for example notepad.", 13, MUTED, justify="left"
        )
        self.message.grid(row=4, column=0, sticky="ew", pady=(p(10), p(13)), padx=p(22))
        self.message.configure(anchor="w")
        self.message.bind("<Configure>", lambda e: self.message.configure(wraplength=max(1, e.width)))
        self.desktop_panes = (session, bar, panel, self.message)

    def open_studio(self):
        if self.connected or self.job or self.closing:
            return
        if self.studio is not None:
            self.studio.focus_input()
            return
        from .studio_bar import Studio

        self.studio = Studio(self)
        for pane in self.desktop_panes:
            pane.grid_remove()
        self.studio.grid(row=1, column=0, rowspan=4, sticky="nsew")
        self.root.title("Nimwing  ·  Studio")
        self.create.configure(text="Control an open app", command=self.leave_studio)
        self.studio.focus_input()

    def leave_studio(self):
        if self.studio is None:
            return
        if self.studio.cancel():
            return
        self.studio.destroy()
        self.studio = None
        self.root.title("Nimwing")
        self.create.configure(text="+  Nimwing Studio", command=self.open_studio)
        for pane in self.desktop_panes:
            pane.grid()
        self._sync()
        self.target.focus_set()

    def _note(self, text, color=MUTED):
        self.message.configure(text=" ".join(str(text).split())[:290], fg=color)

    def _sync(self):
        live = self.mode == "background"
        free = not self.connected and not self.job
        ready = self.connected and not self.job
        self.create.configure(state="normal" if free else "disabled")
        self.target.configure(state="normal" if free else "disabled")
        self.choose.configure(state="normal" if free else "disabled")
        for key, button in self.modes.items():
            selected = key == self.mode
            button.configure(
                state="normal" if free else "disabled",
                bg=BLUE if selected else PAPER,
                fg=PAPER if selected else MUTED,
                disabledforeground=PAPER if selected else MUTED,
            )
        self.mode_hint.configure(
            text="Background sends input to the selected app. Press Esc twice to stop."
            if live
            else "Preview reads the selected app and checks actions without sending input.",
            fg=RED if live else MUTED,
        )
        self.link.configure(
            text="Connect" if free else "Stop",
            bg=BLUE if free else RED,
            activebackground=BLUE if free else RED,
            state="disabled" if self.job == "stop" else "normal",
        )
        self.state.configure(
            text=("●  Background" if live else "●  Preview") if self.connected else "●  Disconnected",
            fg=("#FFC47C" if live else "#3BE0B0") if self.connected else "#B7C4E0",
        )
        self.command.configure(state="normal" if ready else "disabled")
        self.submit_button.configure(
            state="normal" if ready else "disabled", text="Run" if live else "Preview", bg=BLUE if ready else MIST
        )
        self.refresh_button.configure(state="normal" if ready else "disabled")
        self.mic.configure(
            state="normal" if ready or self.job == "listen" else "disabled",
            text="Cancel mic" if self.job == "listen" else "Speak",
        )

    def _mode(self, mode):
        self.mode = mode
        self._sync()

    def pick_app(self):
        self._start("apps", self.desktop.apps(), "Finding visible apps…")

    def _pick(self, name):
        self.target.delete(0, "end")
        self.target.insert(0, name)
        self.link.focus_set()
        self._note(f"Click Connect to start a session with {name}.")

    def _menu(self, apps):
        self._sync()
        self._note("Choose a visible app, open one, or run the control test.")
        menu = self.app_menu
        menu.delete(0, "end")
        menu.add_command(
            label="Test typing and clicking in a temporary window",
            command=lambda: self._start("test", run_control_test(self.desktop), "Testing in a disposable window…"),
        )
        for name in ("Notepad", "Calculator"):
            menu.add_command(label=f"Open or restore {name}", command=lambda name=name: self._open(name))
        if current := self.target.get().strip():
            menu.add_command(label="Restore the app named in the box", command=lambda: self._open(current))
        if apps:
            menu.add_separator()
        for app in sorted(set(apps), key=str.casefold):
            menu.add_command(label=app, command=lambda name=app: self._pick(name))
        menu.tk_popup(self.target.winfo_rootx(), self.target.winfo_rooty() + self.target.winfo_height())

    def _open(self, name):
        self._start("open", open_app(self.desktop, name), f"Checking {name}…")

    def _draft(self, item):
        if not item or self.job or not self.connected:
            return
        if self.table.tag_has("disabled", item):
            self._note("That control is disabled.")
            return
        number, role, _ = self.table.item(item, "values")
        verb = "focus" if role in ("field", "document", "combobox") else "click"
        self._fill(f"{verb} {number}")
        self._note("Review the command and press Enter when ready.")

    def _fill(self, text):
        self.command.configure(state="normal")
        self.command.delete(0, "end")
        self.command.insert(0, text)
        self.command.focus_set()
        self.command.icursor("end")

    def _render(self, elements, truncated=False):
        self.table.delete(*self.table.get_children())
        for el in elements:
            tags = ("disabled",) if el.get("enabled") is False else ()
            self.table.insert("", "end", values=_row(el), tags=tags)
        self.count.configure(
            text=f"Controls ({len(elements)}{'+' if truncated else ''})" if self.connected else "Controls"
        )
        self.empty.place_forget()
        if not elements:
            self.empty.configure(
                text="Select Refresh to read the app’s controls again."
                if self.connected
                else "Connect to an open app to see its controls."
            )
            self.empty.place(relx=0.5, rely=0.60, anchor="center")

    def _start(self, job, coroutine, notice=""):
        self.health = None
        self.pending = asyncio.run_coroutine_threadsafe(coroutine, self.loop)
        self.job = job
        if notice:
            self._note(notice)
        self._sync()

    def connect(self):
        if self.studio is not None:
            return
        if self.connected or self.job:
            self.stop()
            return
        app = self.target.get().strip()
        if not app:
            self.target.focus_set()
            self._note("Enter the name of a running app, such as notepad.", RED)
            return
        self._start("connect", self.desktop.connect(app, self.mode), f"Connecting to {app}…")

    def refresh(self):
        if self.connected and not self.job:
            self._start("refresh", self.desktop.observe(image=False), "Reading controls…")

    def speak(self):
        if self.job == "listen":
            self.pending.cancel()
            self.pending, self.job = None, ""
            self._sync()
            self._note("Microphone stopped.")
        elif self.connected and not self.job:
            self._start("listen", self.listen(), "Listening for one command. Pause to finish.")

    def submit(self):
        text = self.command.get().strip()
        if not self.connected or self.job:
            return
        if not text:
            self._note("Type a command, speak, or select a control.", RED)
        elif text.lower() in ("stop", "disconnect"):
            self.stop()
        elif text.lower() in ("show controls", "refresh", "observe"):
            self._fill("")
            self.refresh()
        else:
            self._start("command", self.desktop.command(text), "Checking command…")

    def stop(self):
        if self.studio is not None and not self.closing:
            self.leave_studio()
            return
        if self.job == "stop" or not (self.job or self.connected or self.closing):
            return
        if self.pending:
            self.pending.cancel()
        self._start("stop", self.desktop.stop(), "Stopping…")

    def _disconnected(self):
        self.connected = False
        self._fill("")
        self._render([])
        self._sync()
        self.target.focus_set()

    def _finish(self):
        job, future = self.job, self.pending
        self.pending, self.job = None, ""
        try:
            result = future.result()
        except Exception as exc:
            if job == "stop":
                self._disconnected()
            elif job in ("observe", "refresh", "command"):
                self._render([])
            self._sync()
            self._note(str(exc) or type(exc).__name__, RED)
            return
        if job == "apps":
            self._menu(result)
            return
        if job == "open":
            self._sync()
            self._pick(result["app"])
            return
        if job == "test":
            self._sync()
            if result["ok"]:
                self._note(
                    "Passed. Nimwing verified preview, typing and a button click, then closed the test window.", GREEN
                )
            else:
                self._note(result.get("error", "The control test failed."), RED)
            return
        if job == "stop":
            self._disconnected()
            self._note("Stopped. You can connect to another app.")
            return
        if job == "connect":
            self.connected = True
            self._note(f"Connected to {result['app']}  ·  PID {result['pid']}", GREEN)
            self._start("observe", self.desktop.observe(image=False))
            return
        self._sync()
        if job in ("observe", "refresh"):
            self._render(result["elements"], result.get("truncated", False))
            if job == "refresh":
                self._note("Controls refreshed.", GREEN)
        if job == "listen":
            self._fill(result)
            self._note("Review the transcript before pressing Enter.")
        if job == "command":
            ok = result.get("ok", False)
            self._note(result.get("message") or ("Done" if ok else "Command refused"), GREEN if ok else RED)
            self._render([])
            if ok:
                self._fill("")
                self._start("observe", self.desktop.observe(image=False))
                return
        self.command.focus_set()

    def _heartbeat(self):
        if self.connected and not self.job and self.health is None:
            self.health = asyncio.run_coroutine_threadsafe(self.desktop.status(), self.loop)
        self.heartbeat = self.root.after(1500, self._heartbeat)

    def _tick(self):
        if self.studio is not None and not self.closing:
            self.studio.tick()
        if self.pending and self.pending.done():
            self._finish()
        if self.health and self.health.done():
            health, self.health = self.health, None
            try:
                status = health.result()
                if not status["connected"]:
                    self._disconnected()
                    self._note(status.get("reason") or "Session ended. Connect to begin again.")
            except Exception:
                self.stop()
        if self.closing and not self.pending:
            self.shutdown.set()
            self.root.after_cancel(self.heartbeat)
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.root.destroy()
            return
        if self.shortcut.is_set() and not self.key_hint["text"]:
            self.key_hint.configure(text="Ctrl + Alt + Space")
        if self.toggle.is_set():
            self.toggle.clear()
            if self.root.focus_displayof() is not None and self.root.state() == "normal":
                self.root.iconify()
            else:
                self.root.deiconify()
                self.root.lift()
                if self.studio is not None:
                    self.studio.focus_input()
                else:
                    (self.command if self.connected else self.target).focus_force()
        self.root.after(40, self._tick)

    def close(self):
        self.closing = True
        if self.studio is not None:
            self.studio.cancel()
        self.stop()


def run():
    from .session import Desktop
    from .speech import listen

    if sys.platform == "win32":
        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    bar = Bar(root, Desktop(), listen)
    if sys.platform == "win32":
        threading.Thread(
            target=_hotkey, args=(bar.shutdown, bar.toggle, bar.shortcut), name="Nimwing shortcut", daemon=True
        ).start()
    root.mainloop()
    bar.worker.join()
