"""Local permission dialog. Only the person at the keyboard can grant access."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tkinter as tk

from . import brand


def _bring_to_front(app: str, hwnd: int, pid: int, start_time: int) -> bytes:
    """Launch from the user's click so Windows can grant normal foreground rights."""
    from .session import _FLAGS, worker_path

    failure = "Windows did not confirm focus. Select the intended window on the taskbar and observe again."
    try:
        proc = subprocess.run(
            [str(worker_path()), "--front", app, str(hwnd), str(pid), str(start_time)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=_FLAGS,
            timeout=3,
        )
        response = json.loads(proc.stdout)
        if isinstance(response, dict):
            if (
                proc.returncode == 0
                and response.get("ok") is True
                and response.get("foreground") is True
                and response.get("pid") == pid
            ):
                return b"foreground"
            if response.get("error"):
                failure = str(response["error"])[:500]
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        pass
    return b"front-error:" + failure.encode("utf-8")


def _icon_path() -> Path | None:
    prefix = Path(sys.prefix).resolve()
    candidates = [prefix / "nimwing.ico", prefix.parent / "nimwing.ico", prefix / "skydive.ico"]
    if len(prefix.parents) > 1:
        candidates.insert(1, prefix.parents[1] / "nimwing.ico")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def main() -> None:
    details = json.loads(sys.stdin.buffer.readline().decode("utf-8"))
    root = tk.Tk()
    root.withdraw()
    root.title("Nimwing  ·  Review request")
    icon = _icon_path()
    if icon:
        root.iconbitmap(str(icon))
    root.resizable(False, False)
    root.attributes("-topmost", True)
    root.configure(bg=brand.WHITE)
    body = tk.Frame(root, bg=brand.WHITE, padx=28, pady=24)
    body.pack(fill="both", expand=True)

    # Brand header with Nimwing emblem (replaces the legacy parachute)
    eyebrow = tk.Frame(body, bg=brand.WHITE)
    eyebrow.pack(anchor="w", pady=(0, 10))
    try:
        from PIL import ImageTk

        mark_img = ImageTk.PhotoImage(brand.render_mark(24, badge=True, dark_bg=True), master=root)
        mark_lbl = tk.Label(eyebrow, image=mark_img, bg=brand.WHITE, bd=0)
        mark_lbl.image = mark_img
        mark_lbl.pack(side="left", padx=(0, 8))
    except Exception:
        pass
    tk.Label(
        eyebrow,
        text="NIMWING   /   WINDOWS",
        bg=brand.WHITE,
        fg=brand.BLUE,
        font=("Segoe UI", 10, "bold"),
    ).pack(side="left")

    def label(text, size, color, bold=False):
        tk.Label(
            body,
            text=text,
            bg=brand.WHITE,
            fg=color,
            font=("Segoe UI", size, "bold" if bold else "normal"),
            wraplength=425,
            justify="left",
        ).pack(anchor="w", pady=(0, 10))

    label(details["title"], 16, brand.BLACK, True)
    label(details["body"], 11, "#3B4662")
    if details.get("action"):
        text = tk.Text(
            body,
            width=48,
            height=6,
            wrap="char",
            padx=10,
            pady=8,
            borderwidth=0,
            bg="#EFF3FF",
            font=("Consolas", 10),
            fg=brand.BLACK,
        )
        text.insert("end", details["action"])
        text.config(state="disabled")
        text.pack(fill="x")
    label("Esc cancels. This request expires in 45 seconds.", 9, brand.MUTED)
    result = b""

    def accept():
        nonlocal result
        front = details.get("front")
        result = _bring_to_front(*front) if front else b"yes"
        root.destroy()

    row = tk.Frame(body, bg=brand.WHITE)
    row.pack(fill="x", pady=(8, 0))
    for caption, fn, fg, bg in [
        (details["accept"], accept, brand.WHITE, brand.BLUE),
        ("Cancel", root.destroy, brand.BLACK, "#EBF0FB"),
    ]:
        tk.Button(
            row,
            text=caption,
            command=fn,
            relief="flat",
            fg=fg,
            bg=bg,
            padx=16,
            pady=7,
            cursor="hand2",
            font=("Segoe UI", 10, "bold"),
        ).pack(side="right", padx=(12, 0))
    root.bind("<Escape>", lambda _event: root.destroy())
    root.after(45000, root.destroy)
    root.update_idletasks()
    root.geometry(
        f"+{max(0, (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2)}"
        f"+{max(0, (root.winfo_screenheight() - root.winfo_reqheight()) // 2)}"
    )
    root.deiconify()
    root.lift()
    root.mainloop()
    if result:
        sys.stdout.buffer.write(result + b"\n")


if __name__ == "__main__":
    main()
