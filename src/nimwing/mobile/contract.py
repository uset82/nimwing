"""Device adapters only translate commands. Session policy and consent live in the host."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Protocol

from PIL import Image


@dataclass(frozen=True)
class Control:
    role: str
    name: str
    x: int
    y: int
    w: int
    h: int
    id: str = ""
    focused: bool = False
    sensitive: bool = False
    editable: bool = False
    enabled: bool = True


@dataclass
class Frame:
    image: Image.Image  # RGB, native screenshot pixels, no letterbox
    controls: list[Control]
    app: str  # foreground app identifier, empty if unavailable
    orientation: str = ""
    protected: bool = False


@dataclass(frozen=True)
class Action:
    kind: str  # tap, double, swipe, drag, type, home, back, open, show
    x: int = 0
    y: int = 0
    to_x: int = 0
    to_y: int = 0
    text: str = field(default="", repr=False)  # type or open only


class Adapter(Protocol):
    before_input: Callable[[], None]

    async def start(self) -> dict:
        """Return safe metadata including actions (list of supported action kinds)."""
        ...

    async def capture(self) -> Frame: ...
    def validate(self, action: Action, frame: Frame) -> None:
        """Reject known unsupported actions without touching hardware, including for previews."""
        ...

    async def send(self, action: Action) -> None:
        """Dispatch once. Raise on any failure or uncertain delivery."""
        ...

    async def close(self) -> None: ...
