"""Register the local SkyDive stdio server with selected Windows agents.

Run with Python 3.11+, PyYAML, and (for verification) mcp. The target Python
must already have freefall.skydive installed. Example in PowerShell:

    python scripts/skydive_clients.py --python (Resolve-Path .venv/Scripts/python.exe)

Use --client repeatedly to choose profiles, for example --client "Antigravity".
The default remains Codex, Claude Code, DeepSeek Harness and WorkBuddy AI.
Add --apply to save changes and --verify to check the launcher version and tools.
Use --unregister --client "Antigravity" --apply for targeted recovery.
No agent is restarted or trusted by this script.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

ARGS = ["-I", "-m", "freefall.skydive", "mcp"]
VERSION = "2.2.0"
TOOLS = {
    "skydive_status",
    "skydive_demo",
    "skydive_test_control",
    "skydive_open",
    "skydive_apps",
    "skydive_connect",
    "skydive_observe",
    "skydive_act",
    "skydive_stop",
    "skydive_rea",
    "skydive_create",
    "skydive_build",
    "skydive_verify",
    "skydive_team",
    "skydive_voice",
}
ANTIGRAVITY = {
    "Antigravity": ".gemini/config/mcp_config.json",
    "Antigravity IDE": ".gemini/antigravity-ide/mcp_config.json",
    "Antigravity Legacy": ".gemini/antigravity/mcp_config.json",
}
FILES = {
    "Codex": ".codex/config.toml",
    "Claude Code": ".claude.json",
    "DeepSeek Harness": ".dsh/cordis.patch.yml",
    "WorkBuddy AI": ".workbuddy-ai/mcp.json",
}
PROFILES = {**FILES, **ANTIGRAVITY}


class SetupError(Exception):
    """Safe to print. Never include config values or parser exception text."""


def _matches(row, launch):
    if (
        not isinstance(row, dict)
        or any(row.get(k) != v for k, v in launch.items())
        or row.get("disabled")
        or row.get("enabled") is False
        or "url" in row
        or row.get("type", "stdio") != "stdio"
    ):
        raise SetupError("A different or disabled skydive entry already exists. Review it before continuing.")


def _distinct(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SetupError("Duplicate JSON key. No automatic edit is safe.")
        result[key] = value
    return result


def _members(text, start, obj):
    """Yield each member's key, key offset and value span in a validated JSON object."""
    decoder = json.JSONDecoder()
    end = start + 1
    for key in obj:
        key_start = text.index('"', end)
        _, key_end = decoder.raw_decode(text, key_start)
        value_start = text.index(":", key_end) + 1
        while text[value_start].isspace():
            value_start += 1
        _, end = decoder.raw_decode(text, value_start)
        yield key, key_start, value_start, end


def _remove_json(text, launch):
    if not text:
        return text
    settings = json.loads(text, object_pairs_hook=_distinct)
    servers = settings.get("mcpServers", {})
    if not isinstance(servers, dict):
        raise SetupError("Expected an mcpServers object.")
    if "skydive" not in servers:
        return text
    if servers["skydive"] != launch:
        raise SetupError("The skydive entry differs from the installed launcher. No automatic removal is safe.")
    for key, _, start, _ in _members(text, text.index("{"), settings):
        if key == "mcpServers":
            previous_end = None
            for name, first, _, end in _members(text, start, servers):
                if name == "skydive":
                    if previous_end is not None:
                        first = previous_end  # Include the preceding comma.
                    elif len(servers) > 1:
                        end = text.index(",", end) + 1
                    result = text[:first] + text[end:]
                    del servers[name]
                    if json.loads(result, object_pairs_hook=_distinct) != settings:
                        raise SetupError("Unexpected change outside the SkyDive entry.")
                    return result
                previous_end = end
    raise SetupError("Could not locate the SkyDive entry.")


def _json(text, launch):
    text = text or "{}"
    settings = json.loads(text, object_pairs_hook=_distinct)
    servers = settings.get("mcpServers", {})
    if not isinstance(servers, dict):
        raise SetupError("Expected an mcpServers object.")
    if "skydive" in servers:
        _matches(servers["skydive"], launch)
        return text

    # Claude's global file can include per-project mcpServers, long strings,
    # and escaped data. Walk only the top level and splice one JSON member.
    # Re-encoding the whole account file could normalize unrelated values.
    if "mcpServers" in settings:
        end = next(end for key, _, _, end in _members(text, text.index("{"), settings) if key == "mcpServers")
        parent, member, value, indent = servers, "skydive", launch, "    "
    else:
        end = len(text.rstrip())
        parent, member, value, indent = settings, "mcpServers", {"skydive": launch}, "  "
    pos = len(text[: end - 1].rstrip())
    body = json.dumps(value, indent=2, ensure_ascii=False).replace("\n", "\n" + indent)
    comma = "," if parent else ""
    tail = "" if "\n" in text[pos : end - 1] else "\n" + indent[:-2]
    return text[:pos] + f'{comma}\n{indent}"{member}": {body}{tail}' + text[pos:]


def _toml(text, launch):
    servers = tomllib.loads(text).get("mcp_servers", {})
    if "skydive" in servers:
        _matches(servers["skydive"], launch)
        return text
    return (
        text
        + ("\n" if text else "")
        + (
            "[mcp_servers.skydive]\n"
            f"command = {json.dumps(launch['command'], ensure_ascii=False)}\n"
            f"args = {json.dumps(launch['args'])}\n"
            "startup_timeout_sec = 30\n"
            "tool_timeout_sec = 180\n"
        )
    )


def _yaml(text, launch):
    # A Cordis home patch is a sequence. Append a separate insert so comments
    # and unrelated profile settings survive byte for byte.
    try:
        import yaml
    except ModuleNotFoundError:
        raise SetupError("Run the installer with a Python that has PyYAML installed.") from None
    try:
        patches = yaml.safe_load(text)
    except yaml.YAMLError:
        raise SetupError("Cannot safely parse the Cordis patch. Check its YAML syntax.") from None
    if patches is None:
        patches = []
    if not isinstance(patches, list):
        raise SetupError("Expected a Cordis patch sequence.")
    name = "@deepseek-ai/dsh-mcp-client"
    wanted = {"serverName": "skydive", "transport": "stdio", **launch}
    found = False
    for patch in patches:
        for entry in patch.get("insert", []):
            cfg = entry.get("config")
            named = isinstance(cfg, dict) and cfg.get("serverName") == "skydive"
            if not named and entry.get("id") != "skydive-mcp":
                continue
            if found or entry.get("name") != name or entry.get("disabled"):
                raise SetupError("Conflicting SkyDive Cordis patch.")
            _matches(cfg, wanted)
            found = True
    if found:
        return text
    if text.strip() == "[]":
        text = ""
    entry = {"id": "skydive-mcp", "name": name, "config": {**wanted, "toolCallTimeoutMs": 180000}}
    return text + ("\n" if text else "") + yaml.safe_dump([{"insert": [entry]}], sort_keys=False, allow_unicode=True)


def _read(path):
    if path.is_symlink():
        raise SetupError(f"Refusing to replace a symlink at {path}")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


@dataclass
class Registration:
    client: str
    path: Path
    before: bytes | None
    after: bytes

    @property
    def changed(self):
        return self.before != self.after


def plan(home: Path, python: Path, clients=None, *, unregister=False) -> list[Registration]:
    if not python.is_absolute() or not python.is_file():
        raise SetupError("--python must name an existing absolute Python executable.")
    launch = {"command": str(python), "args": ARGS}
    registrations = []
    selected = tuple(dict.fromkeys(clients or FILES))
    if unregister and not all(client in ANTIGRAVITY for client in selected):
        raise SetupError("Use --unregister only with explicitly selected Antigravity profiles.")
    for client in selected:
        if client not in PROFILES:
            raise SetupError("Unknown SkyDive profile.")
        path = home / PROFILES[client]
        if unregister and not path.exists():
            continue
        if not path.parent.is_dir():
            raise SetupError(f"Missing {client} profile folder at {path.parent}")
        before = _read(path)
        raw = before or b""
        edit = {".json": _json, ".toml": _toml, ".yml": _yaml}[path.suffix]
        if unregister:
            edit = _remove_json
        try:
            encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
            text = raw.decode(encoding).replace("\r\n", "\n")
            result = edit(text, launch)
            # Validate the entire proposed document before touching any client.
            if text == result:
                after = raw
            elif edit(result, launch) != result:
                raise SetupError("The new registration did not validate.")
            else:
                if b"\r\n" in raw:
                    result = result.replace("\n", "\r\n")
                after = result.encode(encoding)
        except SetupError as exc:
            raise SetupError(f"{client}: {exc}") from None
        except (ValueError, AttributeError, TypeError, IndexError):
            raise SetupError(f"Cannot safely parse or merge {path}. Check its syntax and server settings.") from None
        registrations.append(Registration(client, path, before, after))
    return registrations


def _stage(path: Path, data: bytes, suffix: str) -> Path:
    fd, name = tempfile.mkstemp(prefix=path.name + ".skydive-", suffix=suffix, dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return Path(name)


def _publish(path, expected, data):
    tmp = _stage(path, data, ".tmp") if data is not None else None
    try:
        if _read(path) != expected:
            raise SetupError(f"Concurrent edit detected at {path}. Retry after the client finishes saving.")
        if tmp is None:
            path.unlink()
        else:
            os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def apply(registrations):
    written = []
    try:
        for entry in registrations:
            if not entry.changed:
                continue
            if entry.before is not None:
                backup = _stage(entry.path, entry.before, ".bak")
                print(f"{entry.client} backup  {backup}")
            _publish(entry.path, entry.before, entry.after)
            written.append(entry)
        for entry in registrations:
            if _read(entry.path) != entry.after:
                raise SetupError(f"Readback failed for {entry.client}.")
    except BaseException:
        for entry in reversed(written):
            try:
                _publish(entry.path, entry.after, entry.before)
            except (OSError, SetupError):
                print(f"Check {entry.path} manually. Rollback could not safely restore this file.", file=sys.stderr)
        raise


def _validate_probe(names, status):
    if not TOOLS.issubset(names):
        raise SetupError("Missing SkyDive tools: " + ", ".join(sorted(TOOLS - names)))
    if not isinstance(status, dict) or status.get("version") != VERSION:
        raise SetupError(f"Expected SkyDive {VERSION} from skydive_status.")
    return len(names)


async def probe(python: Path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    # Only invoke the requested, validated launcher. Do not start other MCPs,
    # copy credentials into the child, or connect to any desktop window.
    server = StdioServerParameters(command=str(python), args=ARGS)
    names = set()
    async with asyncio.timeout(45):
        with open(os.devnull, "w") as errlog:
            async with stdio_client(server, errlog=errlog) as streams, ClientSession(*streams) as client:
                await client.initialize()
                page = await client.list_tools()
                while True:
                    names.update(tool.name for tool in page.tools)
                    if not page.nextCursor:
                        break
                    page = await client.list_tools(cursor=page.nextCursor)
                status = await client.call_tool("skydive_status", {})
    return _validate_probe(names, None if status.isError else status.structuredContent)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--python", required=True, type=Path, help="Absolute path to the installed SkyDive Python")
    parser.add_argument("--client", action="append", choices=tuple(PROFILES), help="Select a profile, repeatable")
    parser.add_argument("--unregister", action="store_true", help="Remove only the matching Antigravity registration")
    parser.add_argument("--apply", action="store_true", help="Back up and update changed configurations")
    parser.add_argument("--verify", action="store_true", help="Validate registrations and query the shared launcher")
    args = parser.parse_args(argv)
    try:
        registrations = plan(Path.home(), args.python, args.client, unregister=args.unregister)
        for entry in registrations:
            status = (
                ("remove" if entry.changed else "absent") if args.unregister else ("add" if entry.changed else "ready")
            )
            print(f"{entry.client}  {status}  {entry.path}")
        if args.verify:
            if not args.apply and any(r.changed for r in registrations):
                raise SetupError("SkyDive registration incomplete. Use --apply --verify.")
            # Probe once before writing. Every document must contain these
            # exact args and executable, including on the idempotent path.
            if not args.unregister:
                count = asyncio.run(probe(args.python))
                print(f"SkyDive {VERSION} stdio handshake succeeded. Found {count} tools.")
        if args.apply:
            apply(registrations)
            if args.unregister:
                print("Selected SkyDive entries removed or already absent. Reload affected clients.")
            else:
                print("Registrations saved and checked. Reload the clients and review any first-use trust prompt.")
        elif not args.verify:
            print("Dry run. Use --apply --verify to save and check the selected changes.")
        return 0
    except SetupError as exc:
        print(exc, file=sys.stderr)
    except Exception as exc:
        # Parser and SDK exception text can contain credentials or server output.
        print(
            f"SkyDive setup failed ({type(exc).__name__}). Check profile access and the Python install.",
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
