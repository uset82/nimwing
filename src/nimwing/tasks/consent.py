"""Review the immutable task locally. No server operation can approve or resume."""

import queue
import time


def ask(plan, goal, client, recovery, cancelled, verified=0):
    import tkinter as tk
    from .. import brand, native_win32 as win
    from ..native import _Listener

    choices = queue.SimpleQueue()
    strokes = [s["points"] for s in plan.steps if s["op"] == "stroke"]
    text = next((s["text"] for s in plan.steps if s["op"] == "type"), "")
    calc = next((s["expression"] for s in plan.steps if s["op"] == "calculate"), "")
    root = tk.Tk()
    root.withdraw()
    root.title("Nimwing  ·  Review Windows task")
    root.attributes("-topmost", True)
    root.configure(bg=brand.WHITE)
    root.resizable(False, False)
    body = tk.Frame(root, bg=brand.WHITE, padx=24, pady=18)
    body.pack(fill="both", expand=True)
    result = None

    def label(value, bold=False):
        tk.Label(
            body,
            text=value,
            anchor="w",
            bg=brand.WHITE,
            fg=brand.BLACK,
            justify="left",
            wraplength=475,
            font=("Segoe UI", 11, "bold" if bold else "normal"),
        ).pack(fill="x", pady=3)

    label(("Recover" if recovery else "Allow") + " one task  ·  " + client, True)
    label(goal)
    label(" → ".join(app.title() for app in plan.apps), True)
    if recovery:
        label(
            f"{verified} of {len(plan.steps)} steps already verified. Only unfinished work will be checked or performed."
        )
    if strokes:
        label(f"Paint  ·  {len(strokes)} strokes on one canvas")
        canvas = tk.Canvas(body, width=182, height=182, bg=brand.WHITE, highlightthickness=0)
        canvas.pack()
        for path in strokes:
            canvas.create_line(*[8 + x * 166 for point in path for x in point], width=2, fill=brand.BLACK)
    if text:
        label("New Notepad document · open a blank tab if needed", True)
        label(text)
    if calc:
        label("Calculator  ·  " + calc)
    label(
        "Nimwing checks the visible apps locally and can finish these steps even if your IDE closes. It keeps local progress for recovery."
    )
    label("Move your mouse to pause. Use Resume on the bar or double Esc to stop.", True)
    row = tk.Frame(body, bg=brand.WHITE)
    row.pack(fill="x", pady=(8, 0))
    button = tk.Button(
        row,
        text="Recover task" if recovery else "Allow task",
        bg=brand.BLUE,
        fg=brand.WHITE,
        font=("Segoe UI", 11, "bold"),
        padx=14,
        pady=6,
        relief="flat",
    )
    button.pack(side="right")
    tk.Button(row, text="Cancel", command=root.destroy, padx=14, pady=6, relief="flat").pack(side="right", padx=12)

    class Physical(_Listener):
        def mouse(self, injected, tag, msg=None, point=None):
            if not injected and msg in (0x201, 0x202):
                choices.put((msg, point, time.monotonic_ns()))

    def approve(event):
        nonlocal result
        if cancelled() or not button.winfo_containing(event.x_root, event.y_root) == button:
            return
        clicks = []
        while not choices.empty():
            clicks.append(choices.get())
        if len(clicks) < 2 or [c[0] for c in clicks[-2:]] != [0x201, 0x202]:
            return
        if time.monotonic_ns() - clicks[-1][2] > 500_000_000:
            return
        if any(root.winfo_containing(*pt) != button for _, pt, _ in clicks[-2:]):
            return
        result = clicks[-1][2]
        root.destroy()

    button.bind("<ButtonRelease-1>", approve)
    root.bind("<Escape>", lambda _: root.destroy())

    def check():
        if cancelled():
            root.destroy()
        else:
            root.after(50, check)

    watch = win.Watch(Physical(lambda: None, lambda: None, None))
    try:
        watch.start()
        root.update_idletasks()
        root.geometry(
            f"+{max(0, (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2)}+{max(0, (root.winfo_screenheight() - root.winfo_reqheight()) // 2)}"
        )
        root.after(60000, root.destroy)
        root.after(50, check)
        root.deiconify()
        root.lift()
        root.mainloop()
    finally:
        watch.close()
    return result
