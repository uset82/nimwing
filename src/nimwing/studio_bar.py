"""Local project creation in Nimwing Studio. Only Tk reads form values."""

from __future__ import annotations

import asyncio
import os
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog

from PIL import Image, ImageDraw, ImageTk

from .bar import BLUE, GREEN, INK, LINE, MIST, MUTED, PAPER, RED, VIOLET

STARTERS = {
    "board": ("Task board", "Create a working board with columns for tasks. Customize it later in your IDE."),
    "timer": ("Focus timer", "Create a working timer for focus sessions. Customize it later in your IDE."),
    "web": ("Landing page", "Create a web page you can preview offline. Customize it later in your IDE."),
    "blank": ("Custom", "Save your idea and get a prompt to build the app in your IDE."),
}


def _illustration(kind, parent, px):
    size = (px(80), px(34))
    image = Image.new("RGBA", (size[0] * 2, size[1] * 2))
    draw = ImageDraw.Draw(image)

    def area(*points):
        return tuple(px(n) * 2 for n in points)

    def box(x, y, width, height, color):
        draw.rounded_rectangle(area(x, y, x + width, y + height), radius=px(2) * 2, fill=color)

    if kind == "board":
        for x, tint, color in [(10, "#DCE7FF", BLUE), (31, "#EAE3FF", VIOLET), (52, "#D2F4EA", GREEN)]:
            box(x, 2, 18, 29, tint)
            box(x + 3, 5, 12, 3, color)
            box(x + 3, 11, 12, 7 if x != 31 else 13, PAPER)
            if x == 10:
                box(x + 3, 21, 12, 6, PAPER)
    elif kind == "timer":
        draw.ellipse(area(25, 2, 55, 32), fill="#DCE7FF")
        draw.arc(area(25, 2, 55, 32), -90, 152, fill=BLUE, width=px(4) * 2)
        draw.line(area(40, 9, 40, 17, 46, 20), fill=INK, width=px(2) * 2)
    elif kind == "web":
        box(11, 1, 58, 31, "#DCE7FF")
        box(14, 4, 52, 4, BLUE)
        box(15, 13, 20, 3, INK)
        box(15, 19, 16, 2, MUTED)
        box(15, 24, 11, 4, BLUE)
        box(40, 11, 25, 18, VIOLET)
        draw.ellipse(area(53, 14, 61, 22), fill="#FFFFFF")
    else:
        box(23, 2, 34, 30, "#DCE7FF")
        box(27, 6, 26, 22, PAPER)
        draw.line(area(34, 17, 46, 17), fill=BLUE, width=px(2) * 2)
        draw.line(area(40, 11, 40, 23), fill=BLUE, width=px(2) * 2)
    return ImageTk.PhotoImage(image.resize(size, Image.Resampling.LANCZOS), master=parent)


async def _status():
    from .studio import studio_status

    return await asyncio.to_thread(studio_status)


async def _create(**kwargs):
    from .studio import create_project

    return await create_project(**kwargs)


class Studio(tk.Frame):
    def __init__(self, bar):
        super().__init__(bar.root, bg=PAPER)
        self.bar = bar
        self.reference = None
        self.result = None
        self.rea = False
        self.template = tk.StringVar(self, value="board")
        self.location = ""
        self._build()
        self.bar.state.configure(text="Checking REA…", fg="#B7C4E0")
        self.creating = False
        self.pending = asyncio.run_coroutine_threadsafe(_status(), bar.loop)
        self._sync()

    def _build(self):
        p, button, label = self.bar.px, self.bar._button, self.bar._label
        self.footer = tk.Frame(self, bg=MIST, padx=p(22), pady=p(12))
        self.footer.pack(side="bottom", fill="x")
        self.submit_button = button(self.footer, "Create project", self.submit, primary=True)
        self.submit_button.pack(side="right")
        self.message = label(self.footer, "", 13, MUTED, anchor="w", justify="left", wraplength=p(382))
        self.message.pack(side="left", expand=True, fill="x", padx=(0, p(10)))
        self.form = tk.Frame(self, bg=PAPER, padx=p(22), pady=p(12))
        self.form.pack(fill="both", expand=True)
        self.form.columnconfigure(0, weight=1)
        self.form.rowconfigure(6, weight=1)
        label(self.form, "What would you like to create?", 19, bold=True).grid(row=0, sticky="w", pady=(0, p(7)))
        choices = tk.Frame(self.form, bg=PAPER)
        choices.grid(row=1, sticky="ew")
        self.options = {}
        for col, (key, (text, _)) in enumerate(STARTERS.items()):
            choices.columnconfigure(col, weight=1, uniform="card")
            image = _illustration(key, choices, p)
            option = tk.Radiobutton(
                choices,
                text=text,
                image=image,
                compound="top",
                value=key,
                variable=self.template,
                font=self.bar._font(13, True),
                bg=MIST,
                selectcolor="#E8EEFF",
                fg=INK,
                activebackground="#DFE8FF",
                activeforeground=BLUE,
                bd=0,
                highlightthickness=p(2),
                highlightcolor=BLUE,
                cursor="hand2",
                indicatoron=False,
                relief="flat",
                overrelief="flat",
                pady=p(4),
                command=self._sync,
                takefocus=True,
            )
            option.image = image
            option.grid(row=0, column=col, sticky="ew", padx=(p(8 if col else 0), 0))
            self.options[key] = option
        self.hint = label(self.form, "", 13, MUTED, anchor="w", justify="left", wraplength=p(550))
        self.hint.grid(row=2, sticky="ew", pady=(p(5), p(10)))
        label(self.form, "Project name", 14, bold=True).grid(row=3, sticky="w", pady=(0, p(4)))
        frame, self.title = self.bar._entry(self.form)
        frame.grid(row=4, sticky="ew")
        label(self.form, "Describe your idea", 14, bold=True).grid(row=5, sticky="w", pady=(p(9), p(4)))
        label(self.form, "Nimwing includes this in a prompt for your IDE.", 12, MUTED).grid(
            row=5, column=0, sticky="e", pady=(p(9), p(4))
        )
        self.brief = tk.Text(
            self.form,
            width=1,
            height=2,
            wrap="word",
            font=self.bar._font(14),
            relief="flat",
            bd=0,
            padx=p(8),
            pady=p(5),
            bg=PAPER,
            fg=INK,
            insertbackground=BLUE,
            highlightthickness=1,
            highlightcolor=BLUE,
            highlightbackground=LINE,
            undo=True,
        )
        self.brief.grid(row=6, sticky="nsew")
        self.brief.bind("<Tab>", lambda _: self._advance())
        self.brief.bind("<Control-Return>", lambda _: self._submit_key())
        self.title.bind("<Return>", lambda _: self.brief.focus_set())
        refs = tk.Frame(self.form, bg=PAPER)
        refs.grid(row=7, sticky="ew", pady=(p(10), 0))
        refs.columnconfigure(0, weight=1)
        self.ref_label = label(refs, "REA reference  ·  Optional", 14, bold=True)
        self.ref_label.grid(row=0, column=0, sticky="w")
        self.ref_value = tk.StringVar(self)
        self.ref_path = tk.Entry(
            refs,
            width=1,
            textvariable=self.ref_value,
            state="readonly",
            readonlybackground=PAPER,
            fg=MUTED,
            font=self.bar._font(12),
            bd=0,
            relief="flat",
            highlightthickness=0,
        )
        self.ref_path.grid(row=1, column=0, sticky="ew")
        self.pick_file = button(refs, "File…", lambda: self._browse(False))
        self.pick_folder = button(refs, "JS folder…", lambda: self._browse(True))
        self.clear = button(refs, "Remove", lambda: self._select(None))
        for col, btn in enumerate([self.pick_file, self.pick_folder, self.clear], 1):
            btn.grid(row=0, column=col, rowspan=2, padx=(p(6), 0))

    def _advance(self):
        self.brief.tk_focusNext().focus_set()
        return "break"

    def _submit_key(self):
        self.submit()
        return "break"

    def focus_input(self):
        (self.copy if self.result else self.title).focus_set()

    def _sync(self):
        busy = self.pending is not None
        state = "disabled" if busy else "normal"
        for key, widget in self.options.items():
            selected = key == self.template.get()
            widget.configure(state=state, fg=BLUE if selected else INK, highlightbackground=BLUE if selected else MIST)
        self.hint.configure(text=STARTERS[self.template.get()][1])
        for entry in (self.title, self.brief):
            entry.configure(state="disabled" if self.creating else "normal")
        for widget in (self.pick_file, self.pick_folder, self.clear):
            widget.configure(state=state if self.rea else "disabled")
        if self.reference:
            self.clear.grid()
            self.ref_label.configure(text="REA reference  ·  Read-only")
            self.ref_value.set(self.reference)
            self.ref_path.xview_moveto(1)
        else:
            self.clear.grid_remove()
            self.ref_label.configure(text="REA reference  ·  Optional")
            self.ref_value.set(
                "Analyze a local app or JavaScript folder without running it."
                if self.rea
                else "Create without a reference."
            )
        self.submit_button.configure(
            state="normal" if self.creating else state,
            text="Cancel" if self.creating else "Analyze and create" if self.reference else "Create project",
            command=self.cancel if self.creating else self.submit,
            bg=RED if self.creating else BLUE,
        )
        self.bar.create.configure(state="disabled" if self.creating else "normal")
        self.message.configure(text=self.location, fg=MUTED)

    def _browse(self, folder):
        if self.pending or not self.rea:
            return
        opts = {"parent": self.bar.root, "title": "Choose a local REA reference"}
        if folder:
            choice = filedialog.askdirectory(**opts, mustexist=True)
        else:
            choice = filedialog.askopenfilename(
                **opts, filetypes=[("Windows app or Electron package", "*.exe *.dll *.asar *.node *.pyd")]
            )
        if choice:
            self._select(str(Path(choice)))

    def _select(self, path):
        self.reference = path
        self._sync()

    def submit(self):
        if self.pending or self.result:
            return
        title, brief = self.title.get().strip(), self.brief.get("1.0", "end-1c").strip()
        if not 1 <= len(title) <= 100 or not title.isprintable():
            self.message.configure(text="Use a single line of 1 to 100 characters for the name.", fg=RED)
            self.title.focus_set()
            return
        if not 1 <= len(brief) <= 4000:
            self.message.configure(text="Add a short brief of 1 to 4,000 characters.", fg=RED)
            self.brief.focus_set()
            return
        job = _create(title=title, brief=brief, template=self.template.get(), reference=self.reference)
        self.pending = asyncio.run_coroutine_threadsafe(job, self.bar.loop)
        self.creating = True
        self._sync()
        self.message.configure(text="Analyzing your reference locally…" if self.reference else "Creating project…")

    def cancel(self):
        if self.pending:
            if self.creating and self.pending.done():
                self.tick()
                return True
            self.pending.cancel()
            self.pending = None
            if self.creating:
                self.creating = False
                self._sync()
                self.message.configure(text="Canceled. Check your projects folder for any files already written.")
                return True
        return False

    def tick(self):
        if not self.pending or not self.pending.done():
            return
        job, creating = self.pending, self.creating
        self.pending, self.creating = None, False
        try:
            result = job.result()
        except Exception as exc:
            if not creating:
                self.bar.state.configure(text="REA unavailable", fg="#FFC47C")
            self._sync()
            self.message.configure(text=" ".join(str(exc).split())[:170] or "Unable to complete this step.", fg=RED)
            return
        if creating:
            self.result = result
            self.bar.create.configure(state="normal")
            self._success()
            return
        rea = result["rea"]
        self.rea = bool(rea["available"])
        self.location = "Save in " + str(result["projects_dir"])
        self.bar.state.configure(
            text=f"●  REA {rea.get('version') or 'ready'}" if self.rea else "●  REA optional",
            fg="#3BE0B0" if self.rea else "#B7C4E0",
        )
        self._sync()

    def _success(self):
        p, button, label = self.bar.px, self.bar._button, self.bar._label
        self.form.pack_forget()
        self.submit_button.configure(text="New project", command=self.reset, state="normal", bg=BLUE)
        self.message.configure(text="Project saved locally.", fg=GREEN)
        self.done = tk.Frame(self, bg=PAPER, padx=p(22), pady=p(20))
        self.done.pack(fill="both", expand=True)
        label(self.done, "✓   Project created", 14, GREEN, True).pack(anchor="w")
        label(self.done, self.title.get().strip(), 22, bold=True, wraplength=p(540), justify="left").pack(anchor="w")
        label(self.done, self.result["folder"], 13, MUTED, wraplength=p(540), justify="left").pack(anchor="w")
        if self.result.get("evidence"):
            label(self.done, "REA findings saved with your project.", 13, GREEN).pack(anchor="w")
        row = tk.Frame(self.done, bg=PAPER)
        row.pack(fill="x", pady=p(14))
        self.copy = button(row, "Copy IDE prompt", self._copy, primary=True)
        self.copy.pack(side="left")
        button(row, "Open folder", self._open_folder).pack(side="left", padx=p(8))
        self.preview = None
        if self.template.get() != "blank" and self.result.get("entrypoint"):
            self.preview = button(row, "Preview app", self._preview)
            self.preview.pack(side="left")
        label(self.done, "Paste this prompt in your IDE to continue building.", 14, bold=True).pack(anchor="w")
        prompt = tk.Text(
            self.done,
            bg=MIST,
            fg=INK,
            font=self.bar._font(14),
            width=1,
            height=2,
            wrap="word",
            relief="flat",
            bd=0,
            padx=p(12),
            pady=p(10),
        )
        prompt.insert("end", self.result["ide_prompt"])
        prompt.configure(state="disabled")
        prompt.pack(fill="both", expand=True, pady=(p(8), 0))
        self.focus_input()

    def _copy(self):
        try:
            self.clipboard_clear()
            self.clipboard_append(self.result["ide_prompt"])
        except tk.TclError:
            self.message.configure(text="Clipboard unavailable. Select the prompt to copy it manually.", fg=RED)
            return
        self.message.configure(text="IDE prompt copied.", fg=GREEN)

    def _open_folder(self):
        path = Path(self.result["folder"])
        try:
            if not path.is_absolute() or not path.is_dir():
                raise OSError
            os.startfile(str(path))
        except OSError:
            self.message.configure(text="Could not open the project folder.", fg=RED)

    def _preview(self):
        try:
            folder = Path(self.result["folder"]).resolve(strict=True)
            page = Path(self.result["entrypoint"]).resolve(strict=True)
            if (
                self.template.get() != "blank"
                and page.is_relative_to(folder)
                and page.is_file()
                and page.suffix == ".html"
            ):
                if webbrowser.open_new_tab(page.as_uri()):
                    return
        except (OSError, RuntimeError, webbrowser.Error):
            pass
        self.message.configure(text="Could not open the local HTML preview.", fg=RED)

    def reset(self):
        self.done.destroy()
        self.result = None
        self.form.pack(fill="both", expand=True)
        self.title.configure(state="normal")
        self.brief.configure(state="normal")
        self.title.delete(0, "end")
        self.brief.delete("1.0", "end")
        self.brief.edit_reset()
        self.template.set("board")
        self._select(None)
        self.focus_input()
