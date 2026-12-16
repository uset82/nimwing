"""Register or migrate the local Nimwing 4.2.0 stdio MCP server across Windows AI clients.

Supports Codex, Claude Code, DeepSeek Harness, WorkBuddy AI, and Antigravity.
Replaces any matching legacy `skydive` server entry in-place so no client ever
ends up with duplicate servers, creates byte-exact backups for rollback, and
verifies all 15 `nimwing_*` tools and version 4.2.0 over a real stdio handshake.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
import re
import secrets
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

ARGS = ["-I", "-m", "nimwing", "mcp"]
VERSION = "4.2.0"
TOOLS = {
    "nimwing_status",
    "nimwing_demo",
    "nimwing_test_control",
    "nimwing_open",
    "nimwing_apps",
    "nimwing_connect",
    "nimwing_observe",
    "nimwing_act",
    "nimwing_stop",
    "nimwing_rea",
    "nimwing_create",
    "nimwing_build",
    "nimwing_verify",
    "nimwing_team",
    "nimwing_voice",
}
PRIMARY = {
    "Codex": ".codex/config.toml",
    "Claude Code": ".claude.json",
    "DeepSeek Harness": ".dsh/cordis.patch.yml",
    "WorkBuddy AI": ".workbuddy-ai/mcp.json",
    "Antigravity": ".gemini/config/mcp_config.json",
}
OPTIONAL = {
    "Antigravity IDE": ".gemini/antigravity-ide/mcp_config.json",
    "Antigravity Legacy": ".gemini/antigravity/mcp_config.json",
}
PROFILES = {**PRIMARY, **OPTIONAL}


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
        raise SetupError("A different or disabled nimwing entry already exists. Review it before continuing.")


def _needs_command_normalization(row, launch) -> bool:
    if (
        not isinstance(row, dict)
        or row.get("disabled")
        or row.get("enabled") is False
        or "url" in row
        or row.get("type", "stdio") != "stdio"
    ):
        return False
    cmd = row.get("command")
    if not isinstance(cmd, str) or cmd == launch["command"]:
        return False
    if os.path.normcase(os.path.normpath(cmd)) != os.path.normcase(launch["command"]):
        return False
    return all(row.get(k) == v for k, v in launch.items() if k != "command")


def _is_legacy_skydive(row) -> bool:
    if not isinstance(row, dict):
        return False
    args = row.get("args")
    return isinstance(args, list) and "freefall.skydive" in args and "mcp" in args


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


def _remove_json_member(text, target_key, expected_check):
    if not text:
        return text
    settings = json.loads(text, object_pairs_hook=_distinct)
    servers = settings.get("mcpServers", {})
    if not isinstance(servers, dict):
        raise SetupError("Expected an mcpServers object.")
    if target_key not in servers:
        return text
    if not expected_check(servers[target_key]):
        raise SetupError(f"The {target_key} entry differs from the expected launcher. No automatic edit is safe.")
    for key, _, start, _ in _members(text, text.index("{"), settings):
        if key == "mcpServers":
            previous_end = None
            for name, first, _, end in _members(text, start, servers):
                if name == target_key:
                    if previous_end is not None:
                        first = previous_end
                    elif len(servers) > 1:
                        end = text.index(",", end) + 1
                    result = text[:first] + text[end:]
                    del servers[name]
                    if json.loads(result, object_pairs_hook=_distinct) != settings:
                        raise SetupError(f"Unexpected change outside the {target_key} entry.")
                    return result
                previous_end = end
    raise SetupError(f"Could not locate the {target_key} entry.")


def _remove_json(text, launch):
    return _remove_json_member(text, "nimwing", lambda row: row == launch)


def _json(text, launch):
    text = text or "{}"
    settings = json.loads(text, object_pairs_hook=_distinct)
    servers = settings.get("mcpServers", {})
    if not isinstance(servers, dict):
        raise SetupError("Expected an mcpServers object.")
    # Replace legacy `skydive` server cleanly so no client ends up with duplicate servers.
    if "skydive" in servers:
        if not _is_legacy_skydive(servers["skydive"]):
            raise SetupError("A custom skydive entry exists. Review it before migrating to Nimwing.")
        text = _remove_json_member(text, "skydive", _is_legacy_skydive)
        settings = json.loads(text, object_pairs_hook=_distinct)
        servers = settings.get("mcpServers", {})
    if "nimwing" in servers:
        if _needs_command_normalization(servers["nimwing"], launch):
            # Replace just the path. Preserve custom timeouts, environment and tool selections.
            start, obj = text.index("{"), settings
            for field in ("mcpServers", "nimwing", "command"):
                start, end = next((i, j) for k, _, i, j in _members(text, start, obj) if k == field)
                obj = obj[field]
            return text[:start] + json.dumps(launch["command"], ensure_ascii=False) + text[end:]
        _matches(servers["nimwing"], launch)
        return text

    if "mcpServers" in settings:
        end = next(end for key, _, _, end in _members(text, text.index("{"), settings) if key == "mcpServers")
        parent, member, value, indent = servers, "nimwing", launch, "    "
    else:
        end = len(text.rstrip())
        parent, member, value, indent = settings, "mcpServers", {"nimwing": launch}, "  "
    pos = len(text[: end - 1].rstrip())
    body = json.dumps(value, indent=2, ensure_ascii=False).replace("\n", "\n" + indent)
    comma = "," if parent else ""
    tail = "" if "\n" in text[pos : end - 1] else "\n" + indent[:-2]
    return text[:pos] + f'{comma}\n{indent}"{member}": {body}{tail}' + text[pos:]


def _strip_toml_section(text: str, section_name: str) -> str:
    """Remove one exact [mcp_servers.<section_name>] table block while preserving surrounding comments."""
    header = re.compile(rf"(?m)^\[{re.escape(section_name)}\]\s*$")
    match = header.search(text)
    if not match:
        return text
    next_table = re.compile(r"(?m)^\[").search(text, match.end())
    end = next_table.start() if next_table else len(text)
    before = text[: match.start()].rstrip("\n")
    after = text[end:].lstrip("\n")
    if before and after:
        return before + "\n\n" + after
    return (before + "\n" if before else "") + after


def _toml(text, launch):
    parsed = tomllib.loads(text) if text.strip() else {}
    servers = parsed.get("mcp_servers", {})
    if not isinstance(servers, dict):
        raise SetupError("Expected an mcp_servers table.")
    if "skydive" in servers:
        if not _is_legacy_skydive(servers["skydive"]):
            raise SetupError("A custom skydive TOML entry exists. Review it before migrating to Nimwing.")
        text = _strip_toml_section(text, "mcp_servers.skydive")
        parsed = tomllib.loads(text) if text.strip() else {}
        servers = parsed.get("mcp_servers", {})
        if "skydive" in servers:
            raise SetupError("Could not cleanly replace legacy skydive TOML entry.")
    if "nimwing" in servers:
        if _needs_command_normalization(servers["nimwing"], launch):
            header = re.search(r"(?m)^\[mcp_servers\.nimwing\][ \t]*(?:#.*)?$", text)
            if header:
                value = re.compile(r"""(?m)^[ \t]*command[ \t]*=[ \t]*("(?:[^"\\\n]|\\.)*"|'[^'\n]*')""")
                match = value.search(text, header.end())
                if match:
                    result = (
                        text[: match.start(1)]
                        + json.dumps(launch["command"], ensure_ascii=False)
                        + text[match.end(1) :]
                    )
                    servers["nimwing"]["command"] = launch["command"]
                    if tomllib.loads(result) == parsed:
                        return result
            raise SetupError("Could not cleanly normalize existing nimwing TOML entry.")
        _matches(servers["nimwing"], launch)
        return text
    prefix = ""
    if text:
        prefix = "\n" if text.endswith("\n") else "\n\n"
    return (
        text
        + prefix
        + (
            "[mcp_servers.nimwing]\n"
            f"command = {json.dumps(launch['command'], ensure_ascii=False)}\n"
            f"args = {json.dumps(launch['args'])}\n"
            "startup_timeout_sec = 30\n"
            "tool_timeout_sec = 180\n"
        )
    )


def _yaml(text, launch):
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
    wanted = {"serverName": "nimwing", "transport": "stdio", **launch}

    # Check existing nimwing / legacy skydive entries
    found_nimwing = False
    has_legacy = False
    for patch in patches:
        if not isinstance(patch, dict):
            continue
        for entry in patch.get("insert", []):
            if not isinstance(entry, dict):
                continue
            cfg = entry.get("config")
            is_nimwing = (isinstance(cfg, dict) and cfg.get("serverName") == "nimwing") or entry.get(
                "id"
            ) == "nimwing-mcp"
            is_skydive = (isinstance(cfg, dict) and cfg.get("serverName") == "skydive") or entry.get(
                "id"
            ) == "skydive-mcp"
            if is_nimwing:
                if found_nimwing or entry.get("name") != name or entry.get("disabled"):
                    raise SetupError("Conflicting Nimwing Cordis patch.")
                if _needs_command_normalization(cfg, wanted):
                    entry["config"] = cfg = {**cfg, "command": wanted["command"]}
                    has_legacy = True
                _matches(cfg, wanted)
                found_nimwing = True
            elif is_skydive:
                if entry.get("name") != name or not _is_legacy_skydive(cfg):
                    raise SetupError("Conflicting legacy SkyDive Cordis patch.")
                has_legacy = True

    if found_nimwing and not has_legacy:
        return text

    if has_legacy:
        cleaned = []
        for patch in patches:
            if not isinstance(patch, dict) or "insert" not in patch:
                cleaned.append(patch)
                continue
            kept = []
            for entry in patch.get("insert", []):
                cfg = entry.get("config") if isinstance(entry, dict) else None
                is_skydive = isinstance(entry, dict) and (
                    (isinstance(cfg, dict) and cfg.get("serverName") == "skydive") or entry.get("id") == "skydive-mcp"
                )
                if not is_skydive:
                    kept.append(entry)
            if kept:
                updated = dict(patch)
                updated["insert"] = kept
                cleaned.append(updated)
        if not found_nimwing:
            cleaned.append(
                {
                    "insert": [
                        {
                            "id": "nimwing-mcp",
                            "name": name,
                            "config": {**wanted, "toolCallTimeoutMs": 180000},
                        }
                    ]
                }
            )
        # Preserve leading comment header if present
        leading_comments = []
        for line in text.splitlines():
            if line.lstrip().startswith("#") or not line.strip():
                leading_comments.append(line)
            else:
                break
        header = ("\n".join(leading_comments).rstrip() + "\n") if leading_comments else ""
        return header + yaml.safe_dump(cleaned, sort_keys=False, allow_unicode=True)

    if text.strip() == "[]":
        text = ""
    entry = {"id": "nimwing-mcp", "name": name, "config": {**wanted, "toolCallTimeoutMs": 180000}}
    return (
        text
        + ("\n" if text and not text.endswith("\n") else "")
        + yaml.safe_dump([{"insert": [entry]}], sort_keys=False, allow_unicode=True)
    )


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
    python = Path(os.path.normpath(python))
    if not python.is_absolute() or not python.is_file():
        raise SetupError("--python must name an existing absolute Python executable.")
    launch = {"command": str(python), "args": ARGS}
    registrations = []
    selected = tuple(dict.fromkeys(clients or PRIMARY))
    if unregister and not all(client in PROFILES for client in selected):
        raise SetupError("Unknown Nimwing profile.")
    for client in selected:
        if client not in PROFILES:
            raise SetupError("Unknown Nimwing profile.")
        path = home / PROFILES[client]
        if unregister and not path.exists():
            continue
        if not path.parent.is_dir():
            raise SetupError(f"Missing {client} profile folder at {path.parent}")
        before = _read(path)
        raw = before or b""
        edit = {".json": _json, ".toml": _toml, ".yml": _yaml}[path.suffix]
        if unregister:
            if path.suffix != ".json":
                raise SetupError("Use --rollback with a backup manifest to restore TOML or YAML profiles.")
            edit = _remove_json
        try:
            encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
            text = raw.decode(encoding).replace("\r\n", "\n")
            result = edit(text, launch)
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
    fd, name = tempfile.mkstemp(prefix=path.name + ".nimwing-", suffix=suffix, dir=path.parent)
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


def apply(registrations, *, manifest_dir: Path | None = None) -> Path | None:
    written = []
    backups: list[dict[str, str | None]] = []
    try:
        for entry in registrations:
            if not entry.changed:
                continue
            backup_path = None
            if entry.before is not None:
                backup = _stage(entry.path, entry.before, ".bak")
                backup_path = str(backup)
                print(f"{entry.client} backup  {backup}")
            _publish(entry.path, entry.before, entry.after)
            written.append(entry)
            backups.append({"client": entry.client, "path": str(entry.path), "backup": backup_path})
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
    if backups and manifest_dir is not None:
        manifest_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(4)
        manifest = manifest_dir / f"clients-backup-{stamp}.json"
        manifest.write_text(json.dumps({"format": 1, "entries": backups}, indent=2) + "\n", encoding="utf-8")
        return manifest
    return None


def rollback(manifest_path: Path) -> int:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = data.get("entries", [])
    if not isinstance(entries, list):
        raise SetupError("Invalid client backup manifest.")
    restored = 0
    for row in entries:
        target = Path(row["path"])
        backup = Path(row["backup"]) if row.get("backup") else None
        if backup is None:
            if target.exists():
                target.unlink()
                restored += 1
        else:
            if not backup.is_file():
                raise SetupError(f"Missing backup file for {row.get('client', target.name)}.")
            current = _read(target)
            _publish(target, current, backup.read_bytes())
            restored += 1
    return restored


def _validate_probe(names, status):
    if not TOOLS.issubset(names):
        raise SetupError("Missing Nimwing tools: " + ", ".join(sorted(TOOLS - names)))
    if not isinstance(status, dict) or status.get("version") != VERSION:
        raise SetupError(f"Expected Nimwing {VERSION} from nimwing_status.")
    return len(names)


async def probe(python: Path, *, verify_mobile=False):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    server = StdioServerParameters(command=str(python), args=ARGS)
    schemas = {}
    async with asyncio.timeout(45):
        with open(os.devnull, "w") as errlog:
            async with stdio_client(server, errlog=errlog) as streams, ClientSession(*streams) as client:
                await client.initialize()
                page = await client.list_tools()
                while True:
                    schemas.update((tool.name, tool.inputSchema if verify_mobile else None) for tool in page.tools)
                    if not page.nextCursor:
                        break
                    page = await client.list_tools(cursor=page.nextCursor)
                status = await client.call_tool("nimwing_status", {})
                report = None if status.isError else status.structuredContent
                count = _validate_probe(set(schemas), report)
                if verify_mobile:
                    if sys.platform == "win32":
                        host = report.get("task_host", {})
                        if (
                            host.get("storage") != "user_profile"
                            or type(host.get("ready")) is not bool
                            or not {"mode", "state", "supervisor_state"} <= host.keys()
                        ):
                            raise SetupError("Missing Windows task host diagnostics.")
                    if not {"android", "iphone"} <= report.get("mobile", {}).keys():
                        raise SetupError("Missing mobile capabilities in nimwing_status.")
                    fields = schemas["nimwing_connect"].get("properties", {})
                    if (
                        report.get("windows_tasks", {}).get("version") != 1
                        or not {"plan", "recovery_id"} <= fields.keys()
                    ):
                        raise SetupError("Windows task support is unavailable.")
                    preview = await client.call_tool(
                        "nimwing_connect", {"scope": "desktop", "mode": "dry-run", "plan": "cat-and-note"}
                    )
                    details = preview.structuredContent or {}
                    if preview.isError or details.get("total") != 18 or details.get("desktop_accessed") is not False:
                        raise SetupError("Windows task preview failed.")
                    if not {"device", "device_id", "transport"} <= fields.keys():
                        raise SetupError("Missing phone options in nimwing_connect.")
                    # An impossible combination must be rejected by routing before consent or device I/O.
                    result = await client.call_tool("nimwing_connect", {"device": "iphone", "transport": "adb"})
                    if not result.isError or not any(
                        "Unsupported transport" in getattr(block, "text", "") for block in result.content
                    ):
                        raise SetupError("Expected iPhone over ADB to be rejected by the mobile router.")
    return count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--python", type=Path, help="Absolute path to the installed Nimwing Python")
    parser.add_argument("--client", action="append", choices=tuple(PROFILES), help="Select a profile, repeatable")
    parser.add_argument("--unregister", action="store_true", help="Remove only the matching Nimwing JSON registration")
    parser.add_argument("--rollback", type=Path, help="Restore client configs from a clients-backup-*.json manifest")
    parser.add_argument("--backup-dir", type=Path, help="Directory to store a client rollback manifest")
    parser.add_argument("--apply", action="store_true", help="Back up and update changed configurations")
    parser.add_argument("--verify", action="store_true", help="Validate registrations and query the shared launcher")
    args = parser.parse_args(argv)
    try:
        if args.rollback:
            count = rollback(args.rollback)
            print(f"Restored {count} client configuration(s). Reload affected IDEs.")
            return 0
        if not args.python:
            raise SetupError("--python is required unless --rollback is used.")
        python_path = Path(os.path.normpath(args.python))
        registrations = plan(Path.home(), python_path, args.client, unregister=args.unregister)
        for entry in registrations:
            status = (
                ("remove" if entry.changed else "absent")
                if args.unregister
                else ("update" if entry.changed else "ready")
            )
            print(f"{entry.client}  {status}  {entry.path}")
        if args.verify:
            if not args.apply and any(r.changed for r in registrations):
                raise SetupError("Nimwing registration incomplete. Use --apply --verify.")
            if not args.unregister:
                count = asyncio.run(probe(python_path))
                print(f"Nimwing {VERSION} stdio handshake succeeded. Found {count} tools.")
        if args.apply:
            manifest = apply(registrations, manifest_dir=args.backup_dir)
            if manifest:
                print(f"Rollback manifest  {manifest}")
            if args.unregister:
                print("Selected Nimwing entries removed or already absent. Reload affected clients.")
            else:
                print("Registrations saved and checked. Reload the clients and review any first-use trust prompt.")
        elif not args.verify:
            print("Dry run. Use --apply --verify to save and check the selected changes.")
        return 0
    except SetupError as exc:
        print(exc, file=sys.stderr)
    except Exception as exc:
        print(
            f"Nimwing setup failed ({type(exc).__name__}). Check profile access and the Python install.",
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
