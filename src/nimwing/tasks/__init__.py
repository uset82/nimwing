"""Supervised, locally executed Windows tasks."""


def capabilities():
    return dict(
        version=1,
        device="windows",
        mode="drive",
        scope="desktop",
        apps=["paint", "notepad", "calculator"],
        recipes=["cat", "cat-and-note"],
        separate_host="For restricted IDEs, open Nimwing Task Host in Start and check task_host.ready. The standalone nimwing task-host command also accepts one request.",
        approval="Local review of all steps. Physical takeover pauses. Resume on the bar only.",
        limits_ms={"feedback": 500, "gap": 300, "takeover": 100},
        release_verified=False,
    )
