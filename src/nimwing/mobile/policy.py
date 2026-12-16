"""Validate one mobile observation and resolve one command without doing any I/O."""

from __future__ import annotations

import json
import re
import unicodedata

from PIL import Image

from .contract import Action, Control, Frame

# Only the controls published in an observation may be selected by ID or name.
# Safety, coordinate hit testing and focus checks still use the entire frame.
MAX_CONTROLS = 512

# These are additional refusal signals alongside the adapter's native flags.
# Check names, roles and resource IDs before the host releases even a screenshot.
_CREDENTIAL = re.compile(
    r"\b(?:pass ?(?:words?|code|phrase|key)|passwd|pwd|pin|pinentry|secure ?text ?field|credentials?|user ?name|"
    r"otp|totp|2fa|mfa|(?:one time|verification|security|recovery|auth|authentication|pairing|login) ?code|"
    r"enter (?:your )?code|api key|private key|secret key|seed phrase|access token|auth token|cvv|cvc|card number|"
    r"contrasena|clave|credenciales|nombre de usuario|codigo de (?:acceso|seguridad|verificacion|autenticacion|un solo uso)|"
    r"passord|brukernavn|pinkode|engangskode|sikkerhetskode|bekreftelseskode|verifiseringskode|adgangskode|"
    r"(?:skriv|tast) inn (?:din )?kode(?:n)?)\b"
)
_SECURITY = re.compile(
    r"\b(?:key ?guard|lock ?screen|unlock|swipe up to open|face id|touch id|fingerprint|biometrics?|"
    r"security (?:check|prompt|alert|approval)|verify (?:your identity|it s you)|usb debugging|"
    r"permissions?|allow|approve|authorize|grant|trust|start (?:recording|casting|now)|"
    r"pantalla de bloqueo|desbloquear|huella digital|depuracion usb|permisos?|permitir|aprobar|autorizar|"
    r"confiar|iniciar ahora|desliza hacia arriba para abrir|laseskjerm|las opp|sveip opp for a apne|"
    r"fingeravtrykk|usb feilsoking|tillat(?:else|elser)?|godkjenn|stol pa|start na)\b"
)
_SYSTEM_APPS = {
    "com.android.permissioncontroller",
    "com.google.android.permissioncontroller",
    "com.android.packageinstaller",
    "com.google.android.packageinstaller",
    "com.android.systemui",
    "com.apple.coreauthui",
    "com.apple.localauthenticationui",
}
_APP_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]*(?:\.[A-Za-z][A-Za-z0-9_-]*)+")


def _words(value: str) -> str:
    # Keep the original tokens too, so irregular case never hides a match.
    value = unicodedata.normalize("NFKD", value).replace("ø", "o").replace("Ø", "O")
    value = "".join(c for c in value if unicodedata.category(c) not in {"Mn", "Cf"})
    split = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", value)
    return re.sub(r"[^a-z0-9]+", " ", (value + " " + split).casefold())


def check_frame(frame: Frame) -> None:
    """Reject unreadable or sensitive frames before observation and before action."""
    if not isinstance(frame, Frame) or frame.protected is not False:
        raise ValueError("Protected phone screen. Continue manually on the device.")
    image = frame.image
    try:
        if not isinstance(image, Image.Image) or image.mode != "RGB" or min(image.size) < 2 or image.getbbox() is None:
            raise ValueError
    except (ValueError, OSError):
        raise ValueError("No usable phone screenshot. Check the device and observe again.") from None
    if not isinstance(frame.app, str) or not isinstance(frame.controls, list):
        raise ValueError("Invalid device observation.")
    if frame.app.casefold() in _SYSTEM_APPS:
        raise ValueError("System screen. Continue manually on the device.")
    for c in frame.controls:
        if not (
            isinstance(c, Control)
            and all(isinstance(s, str) for s in (c.role, c.name, c.id))
            and all(type(v) is bool for v in (c.enabled, c.focused, c.editable, c.sensitive))
            and all(type(n) is int for n in (c.x, c.y, c.w, c.h))
            and 0 <= c.x < c.x + c.w <= image.width
            and 0 <= c.y < c.y + c.h <= image.height
        ):
            raise ValueError("Invalid phone control. Observe again.")
        if c.sensitive:
            raise ValueError("Sensitive field. Continue manually on the device.")
    # OCR may supply separate rectangles for each word in a prompt.
    names = " ".join(c.name for c in frame.controls)
    identifiers = " ".join(f"{c.role} {c.id}" for c in frame.controls)
    for value in (frame.app, identifiers, names):
        words = _words(value)
        if _CREDENTIAL.search(words) or _SECURITY.search(words):
            raise ValueError("Credentials or security prompt. Continue manually on the device.")


def _at(frame: Frame, x: int, y: int) -> Control | None:
    if not (0 <= x < frame.image.width and 0 <= y < frame.image.height):
        raise ValueError("Coordinates outside the phone screenshot.")
    hits = [c for c in frame.controls if c.x <= x < c.x + c.w and c.y <= y < c.y + c.h]
    if any(not c.enabled for c in hits):
        raise ValueError("Disabled phone control.")
    return min(hits, key=lambda c: c.w * c.h, default=None)


def _quoted(arg: str) -> str:
    try:
        text = json.loads(arg) if arg.startswith('"') else None
    except ValueError:
        text = None
    if not isinstance(text, str) or not text or not text.isprintable():
        raise ValueError("Use one double-quoted, printable string.")
    return text


def _target(frame: Frame, arg: str) -> Control:
    if arg.startswith("#"):
        if not re.fullmatch(r"#[1-9][0-9]*", arg) or int(arg[1:]) > min(MAX_CONTROLS, len(frame.controls)):
            raise ValueError("Unknown control. Use a current #number.")
        return frame.controls[int(arg[1:]) - 1]
    name = (_quoted(arg) if arg.startswith('"') else arg).casefold()
    matches = []
    for n, c in enumerate(frame.controls, 1):
        if c.name.strip().casefold() == name:
            if n > MAX_CONTROLS:
                raise ValueError("Control list truncated. Use a current #number or screenshot coordinates.")
            matches.append(c)
    if not matches:
        raise ValueError("No matching control. Use a current #number.")
    # A button and its nested text often expose the same label. Only collapse
    # a chain of enclosing rectangles, never adjacent or overlapping buttons.
    matches.sort(key=lambda c: c.w * c.h)
    for inner, outer in zip(matches, matches[1:]):
        if not (
            outer.x <= inner.x
            and outer.y <= inner.y
            and inner.x + inner.w <= outer.x + outer.w
            and inner.y + inner.h <= outer.y + outer.h
        ):
            raise ValueError("Ambiguous control label. Use a current #number.")
    return matches[0]


def _gesture(frame: Frame, verb: str, arg: str) -> Action:
    direction = arg.lower()
    if verb != "drag" and direction in {"up", "down", "left", "right"}:
        w, h = frame.image.size
        x, y, tx, ty = w // 2, h // 4, w // 2, 3 * h // 4
        if direction in {"left", "right"}:
            x, y, tx, ty = w // 4, h // 2, 3 * w // 4, h // 2
        # Swipe names finger travel. Scroll names the viewport's movement.
        if (direction in {"up", "left"}) != (verb == "scroll"):
            x, y, tx, ty = tx, ty, x, y
    elif verb != "scroll" and re.fullmatch(r"[0-9]+ +[0-9]+ +[0-9]+ +[0-9]+", arg):
        x, y, tx, ty = map(int, arg.split())
    else:
        raise ValueError("Use scroll or swipe with a direction, or swipe or drag with four coordinates.")
    if (x, y) == (tx, ty):
        raise ValueError("Gesture endpoints must be different.")
    _at(frame, x, y)
    _at(frame, tx, ty)
    return Action("drag" if verb == "drag" else "swipe", x, y, tx, ty)


def prepare(command: str, frame: Frame) -> tuple[Action, Control | None]:
    """Resolve only the given frame. The host owns approval, freshness and dispatch."""
    check_frame(frame)
    if not isinstance(command, str) or len(command) > 512 or not command.isprintable():
        raise ValueError("Use one printable phone command.")
    verb, _, arg = command.strip().partition(" ")
    verb, arg = verb.lower(), arg.lstrip()
    if verb in {"home", "back"} and not arg:
        return Action(verb), None
    if verb == "open":
        if arg.lower() == "calculator":
            arg = "calculator"
        elif len(arg) > 255 or not _APP_ID.fullmatch(arg) or arg.casefold() in _SYSTEM_APPS:
            raise ValueError("Use open calculator or a literal app identifier.")
        return Action("open", text=arg), None
    if verb == "type":
        text = _quoted(arg)
        if len(text) > 40:
            raise ValueError("Type at most 40 printable characters.")
        focus = [c for c in frame.controls if c.focused]
        if len(focus) != 1 or not focus[0].editable or not focus[0].enabled:
            raise ValueError("Typing needs one verified, focused, editable field.")
        return Action("type", text=text), focus[0]
    if verb in {"scroll", "swipe", "drag"}:
        return _gesture(frame, verb, arg), None
    if verb == "point" and arg.lower().startswith("to "):
        verb, arg = "show", arg[3:].lstrip()
    if verb in {"show", "click", "tap", "double"} and arg:
        if re.fullmatch(r"[0-9]+ +[0-9]+", arg):
            x, y = map(int, arg.split())
            target = _at(frame, x, y)
        else:
            target = _target(frame, arg)
            x, y = target.x + target.w // 2, target.y + target.h // 2
            _at(frame, x, y)
        return Action("tap" if verb == "click" else verb, x, y), target
    raise ValueError("Use one phone command with the required arguments.")
