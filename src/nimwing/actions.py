"""One Windows action at a time. The desktop bar and MCP use the same parser and gate."""

from __future__ import annotations

import re
from dataclasses import dataclass

from freefall import commands, instant
from freefall.elements import ElementTable
from freefall.safety.gate import SafetyGate, Verdict

_NUMBER_WORDS = "zero one two three four five six seven eight nine ten eleven twelve".split()
_ALLOWED = {"el_press", "el_type", "el_focus", "press", "type", "click", "double", "scroll"}


def _target(ref: str, table: ElementTable) -> str:
    name = ref.strip().casefold()
    quoted = name.startswith('"') and name.endswith('"')
    if quoted:
        name = name[1:-1]
    else:
        if re.fullmatch(r"#\d{1,6}", name):
            return name
        name = re.sub(r"^(number|element|button|field)\s+(?=#?\d+\b)", "", name)
    matches = [n for n, el in table.elements.items() if name and name == commands.element_name(el).casefold()]
    if not quoted:
        number = str(_NUMBER_WORDS.index(name)) if name in _NUMBER_WORDS else name.lstrip("#")
        if re.fullmatch(r"\d{1,6}", number):
            if matches and matches != [int(number)]:
                raise ValueError("Ambiguous control. Use #N for a number or quote the label.")
            return "#" + number
    if not matches:
        raise ValueError("No matching control. Check the current list and use its #number.")
    if len(matches) != 1:
        raise ValueError("More than one matching control. Use its #number.")
    return f"#{matches[0]}"


def _shortcuts(text: str, table: ElementTable) -> str:
    """Common spoken forms plus the existing Freefall command language."""
    text = text.strip()
    if not text or len(text) > 4200 or not text.isprintable():
        raise ValueError("Use one line of printable text.")
    if m := re.fullmatch(r"(?:show\s+(?:me\s+)?|point\s+to\s+)(.+)", text, re.I):
        return f"show {_target(m[1], table)}"
    if m := re.fullmatch(r"""type\s+("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^#'"].*?)\s+into\s+(.+)""", text, re.I):
        return f"type {_target(m[2], table)} {commands.quote(commands._unquote(m[1]))}"
    if m := re.fullmatch(r"(click|focus)\s+(.+)", text, re.I):
        if not re.match(r"^-?\d+[\s,]+-?\d+", m[2]):
            return f"{m[1].lower()} {_target(m[2], table)}"
    if re.match(r"^press\s+(?:#|button |number |element )", text, re.I):
        return f"press {_target(text.split(maxsplit=1)[1], table)}"
    if re.match(r"^(scroll|page)\s+", text, re.I):
        intent = instant.match(text, platform="windows")
        if intent and intent.kind == "scroll":
            return instant.plan(intent, table.width, table.height)[0]
    verb = text.split(maxsplit=1)[0]
    return verb.lower() + text[len(verb) :]


@dataclass(frozen=True)
class Action:
    line: str
    description: str
    verdict: Verdict


async def prepare(text: str, table: ElementTable) -> Action:
    line = _shortcuts(text, table)
    if line.startswith("show #"):
        n = int(line[6:])
        if n not in table.elements:
            raise ValueError("Unknown control. Check the current list.")
        return Action(line, f"control #{n}", Verdict("allow", "Visual highlight without input."))
    cmd = commands.parse_line(line, width=table.width, height=table.height, elements=table)
    if isinstance(cmd, commands.Rejected):
        raise ValueError(cmd.reason)
    if not isinstance(cmd, commands.Command) or cmd.verb not in _ALLOWED:
        raise ValueError('Use click #N, focus #N, type #N "text", press KEY, click X Y, double X Y, or scroll down.')
    a = cmd.args
    if cmd.verb == "press":
        if len(a["keys"]) != 1 or a["keys"][0] in commands.MODIFIERS or len(line.split()) != 2 or "," in line:
            raise ValueError("Background mode supports one key at a time, without modifiers.")
        line = "press " + a["keys"][0]
    elif cmd.verb == "type":
        line = "type " + commands.quote(a["text"])
    elif cmd.verb.startswith("el_"):
        line = cmd.raw
    else:
        line = commands.format_command(cmd)
    if "text" in a and not a["text"].isprintable():
        raise ValueError("Type one line of printable text. Send navigation keys separately.")
    if cmd.verb == "scroll" and max(abs(a["dx"]), abs(a["dy"])) > 8000:
        raise ValueError("Scroll distances are limited to 8000 pixels per request.")
    under = []
    if "x" in a:
        under = [
            el
            for el in table.elements.values()
            if (el["x"] <= a["x"] < el["x"] + el["w"] and el["y"] <= a["y"] < el["y"] + el["h"])
        ]
    verdict = await SafetyGate(platform="windows").assess(cmd, targets=under)
    if verdict.action == "allow" and (
        cmd.verb in {"click", "double", "type"}
        or (cmd.verb == "press" and a["keys"][0] in {"delete", "forwarddelete", "return", "space"})
    ):
        verdict = Verdict("confirm", "This action depends on the current focus or pixel location.")
    if verdict.action == "deny":
        raise ValueError("Action refused by Nimwing's safety rules. " + verdict.reason)
    desc = line
    if el := commands.command_element(cmd):
        desc += "  ·  " + commands.element_describe(el)
    return Action(line, desc, verdict)
