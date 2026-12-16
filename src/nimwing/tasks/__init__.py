"""Supervised, locally executed Windows tasks."""


def capabilities():
    return dict(
        version=1,
        device="windows",
        mode="drive",
        scope="desktop",
        apps=["paint", "notepad", "calculator"],
        recipes=["cat", "cat-and-note"],
        separate_host="If the IDE restricts child processes, run nimwing task-host in a separate Windows terminal before connecting.",
        approval="Local review of all steps. Physical takeover pauses. Resume on the bar only.",
        limits_ms={"feedback": 500, "gap": 300, "takeover": 100},
        release_verified=False,
    )
