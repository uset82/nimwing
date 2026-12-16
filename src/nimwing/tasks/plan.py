"""A bounded Windows task. Only typed steps are executable, never the user's prose."""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
import json
import re

from freefall.decide.local import normalize, strip_marks
from freefall.safety.gate import DENY_TEXT, WINDOWS_DENY_TEXT

from ..mobile.policy import _CREDENTIAL, _words

MAX_STROKES = 64
MAX_POINTS_PER_STROKE = 128
MAX_POINTS = 2048
MAX_TEXT = 160
_ACTIONS = {"paint": "stroke", "notepad": "type", "calculator": "calculate"}
MAX_STEPS = len(_ACTIONS) + MAX_STROKES + 2  # One open per app, plus the work.

# Defense in depth. Keep input confined to a verified blank Notepad document
# even for content that passes these heuristics. Never echo rejected input.
_SECRET = re.compile(
    r"\b(?:bearer|secret|token|apikey|accesskey|privatekey|passwords?|authorization)\b"
    r"|\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|akia)[a-z0-9_-]{8,}"
    r"|\b[a-z0-9_-]{32,}\b|(?:\d[ -]?){13,}"
)
_LOCATION = re.compile(
    r"[/\\@]|\b[a-z][a-z0-9+.-]*:(?=\S)|\bwww\.|\w\.[^\W\d_]{2,}\b"
    r"|\b(?:\d{1,3}\.){3}\d{1,3}\b|%[a-z_]\w*%"
)
_SHELL = re.compile(
    r"\b(?:cmd|pwsh|powershell|cscript|wscript|mshta|bash|rundll32)\b"
    r"|^(?:echo|python\d*|node|curl|wget|start-process|invoke-\w+)\s"
)


@dataclass(frozen=True, slots=True)
class Plan:
    """Immutable approval snapshot. Accessors return detached JSON objects."""

    apps: tuple[str, ...]
    revision: str
    _encoded: bytes = field(repr=False)

    def payload(self) -> dict:
        return json.loads(self._encoded)

    @property
    def steps(self) -> tuple[dict, ...]:
        return tuple(self.payload()["steps"])

    def step_id(self, index: int) -> str:
        """Bind a zero-based operation to its exact plan, including order and repeats."""
        if type(index) is not int or not 0 <= index < len(self.steps):
            raise ValueError("Invalid task step index.")
        return sha256(f"{self.revision}:{index}".encode("ascii")).hexdigest()


def _text(value: object) -> str:
    if type(value) is not str or not 1 <= len(value) <= MAX_TEXT or not value.isprintable():
        raise ValueError(f"Use one printable line of 1 to {MAX_TEXT} characters.")
    folded = strip_marks(normalize(value)).strip()
    if (
        not folded
        or any(pattern.search(folded) for pattern in (_SECRET, _LOCATION, _SHELL, DENY_TEXT, WINDOWS_DENY_TEXT))
        or _CREDENTIAL.search(_words(folded))
    ):
        raise ValueError("Use plain note text without credentials, commands, paths or links.")
    return value


def _stroke(points: object) -> list[list[float]]:
    if type(points) is not list or not 2 <= len(points) <= MAX_POINTS_PER_STROKE:
        raise ValueError(f"A stroke requires 2 to {MAX_POINTS_PER_STROKE} points.")
    path = []
    for point in points:
        if type(point) is not list or len(point) != 2:
            raise ValueError("Each point must be a pair of canvas fractions.")
        if not all(type(n) in (int, float) and 0 <= n <= 1 for n in point):
            raise ValueError("Use finite canvas fractions from 0 to 1.")
        # Canonicalize integer endpoints and negative zero, never round a coordinate.
        pair = [float(n) if n else 0.0 for n in point]
        if path and path[-1] == pair:
            raise ValueError("Consecutive stroke points must differ.")
        path.append(pair)
    return path


def parse_plan(raw: dict) -> Plan:
    """Validate untrusted JSON before approval, and again at the controller boundary."""
    if type(raw) is not dict or raw.keys() != {"version", "steps"}:
        raise ValueError("A task plan requires only version and steps.")
    if type(raw["version"]) is not int or raw["version"] != 1:
        raise ValueError("Unsupported task plan version.")
    if type(raw["steps"]) is not list or not 1 <= len(raw["steps"]) <= MAX_STEPS:
        raise ValueError(f"Use a nonempty list of at most {MAX_STEPS} steps.")

    apps: list[str] = []
    steps: list[dict] = []
    app = ""
    actions = total_points = 0
    for step in raw["steps"]:
        if type(step) is not dict or type(step.get("op")) is not str:
            raise ValueError("Each step requires an operation.")
        op = step["op"]
        if op == "open":
            if app and not actions:
                raise ValueError("Each opened app must have work to perform.")
            if step.keys() != {"op", "app"} or type(step["app"]) is not str or step["app"] not in _ACTIONS:
                raise ValueError("Open only paint, notepad or calculator by name.")
            app = step["app"]
            if app in apps:
                raise ValueError("Open each app only once in a task.")
            apps.append(app)
            steps.append({"op": op, "app": app})
            actions = 0
            continue
        if not app or op != _ACTIONS[app]:
            raise ValueError("This step requires its matching app to be open.")
        actions += 1
        if op == "stroke":
            if step.keys() != {"op", "points"} or actions > MAX_STROKES:
                raise ValueError(f"Use at most {MAX_STROKES} strokes containing only points.")
            path = _stroke(step["points"])
            total_points += len(path)
            if total_points > MAX_POINTS:
                raise ValueError(f"Drawing exceeds {MAX_POINTS} points.")
            steps.append({"op": op, "points": path})
        elif op == "type":
            if step.keys() != {"op", "text"} or actions > 1:
                raise ValueError("Use just one type step with text for a fresh note.")
            steps.append({"op": op, "text": _text(step["text"])})
        else:
            expression = step.get("expression")
            if (
                step.keys() != {"op", "expression"}
                or actions > 1
                or type(expression) is not str
                or not re.fullmatch(r"[0-9]{1,4}\*[0-9]{1,4}", expression)
            ):
                raise ValueError("Use one multiplication such as 125*48 with 1 to 4 digits per operand.")
            steps.append({"op": op, "expression": expression})
    if not actions:
        raise ValueError("Each opened app must have work to perform.")

    encoded = json.dumps(
        {"version": 1, "steps": steps}, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    return Plan(tuple(apps), sha256(encoded).hexdigest(), encoded)


# Hand-drawn polylines on a 100 by 100 square. Keep paths in the same order as
# the visible task progress, with each lift of the pen creating a new step.
_CAT = (
    (
        (21, 30),
        (19, 11),
        (20, 9),
        (22, 10),
        (34, 18),
        (41, 17),
        (47, 17),
        (53, 18),
        (65, 10),
        (67, 9),
        (68, 11),
        (66, 30),
    ),
    (
        (66, 30),
        (69, 35),
        (70, 39),
        (69, 43),
        (66, 47),
        (62, 50),
        (54, 52),
        (44, 53),
        (34, 52),
        (26, 50),
        (21, 47),
        (18, 43),
        (17, 39),
        (18, 35),
        (21, 30),
    ),
    ((25, 23), (24, 17), (30, 21)),
    ((57, 21), (63, 17), (62, 23)),
    ((29, 34), (31, 32), (33, 31), (35, 32), (37, 34)),
    ((50, 34), (52, 32), (54, 31), (56, 32), (58, 34)),
    ((41, 37), (44, 36), (47, 37), (44, 40), (41, 37)),
    ((38, 41), (40, 43), (42, 43), (44, 40), (46, 43), (48, 43), (50, 41)),
    ((29, 39), (10, 36)),
    ((29, 42), (11, 46)),
    ((58, 39), (77, 36)),
    ((58, 42), (76, 46)),
    (
        (30, 51),
        (25, 58),
        (21, 67),
        (20, 76),
        (21, 83),
        (24, 87),
        (31, 89),
        (57, 89),
        (63, 88),
        (67, 84),
        (68, 78),
        (67, 69),
        (64, 61),
        (57, 52),
    ),
    (
        (35, 67),
        (35, 81),
        (31, 83),
        (31, 87),
        (34, 89),
        (40, 89),
        (44, 86),
        (44, 74),
        (44, 86),
        (48, 89),
        (54, 89),
        (57, 87),
        (57, 83),
        (53, 81),
        (53, 67),
    ),
    (
        (67, 83),
        (72, 81),
        (74, 77),
        (74, 66),
        (76, 60),
        (80, 57),
        (85, 57),
        (89, 60),
        (90, 64),
        (88, 67),
        (85, 67),
        (83, 63),
        (81, 64),
        (80, 69),
        (81, 78),
        (79, 85),
        (75, 88),
        (68, 90),
        (61, 89),
    ),
)


def cat_plan() -> dict:
    """Return an editable example. It requires the same validation and approval as any drawing."""
    return {
        "version": 1,
        "steps": [
            {"op": "open", "app": "paint"},
            *({"op": "stroke", "points": [[x / 100, y / 100] for x, y in path]} for path in _CAT),
            {"op": "open", "app": "notepad"},
            {"op": "type", "text": "A smiling cat sits with pointed ears, four whiskers and a curled tail."},
        ],
    }
