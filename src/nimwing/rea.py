"""Bounded, static REA analysis for an explicitly approved local reference (optional add-on)."""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
from pathlib import Path
import re
import stat

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

_JS = "analyze_javascript_application"
_PE = "inspect_pe_imports"
_MAX_BYTES = 128 * 1024 * 1024
_MAX_ENTRIES = 4096
_TIMEOUT = 60
_SOURCES = {".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"}


def _runtime() -> tuple[Path, Path, str] | None:
    base = Path(os.environ.get("LOCALAPPDATA", ""))
    if not base.is_absolute() or str(base).startswith(("\\\\", "//")):
        return None
    root = base / "Programs" / "REA"
    package = root / "node_modules" / "rea-agents"
    cli = package / "scripts" / "rea.mjs"
    try:
        metadata = json.loads((package / "package.json").read_text(encoding="utf-8"))
        version = metadata["version"]
        if metadata["name"] != "rea-agents" or not re.fullmatch(r"\d+\.\d+\.\d+", version) or not cli.is_file():
            return None
        nodes = {}
        for node in root.glob("node-v*-win-x64/node.exe"):
            match = re.fullmatch(r"node-v(\d+)\.(\d+)\.(\d+)-win-x64", node.parent.name)
            if match and node.is_file():
                nodes[tuple(map(int, match.groups()))] = node
        if nodes:
            return nodes[max(nodes)], cli, version
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def rea_status() -> dict:
    """Check the optional REA add-on without starting a server or accessing any reference."""
    runtime = _runtime()
    return {
        "available": runtime is not None,
        "optional": True,
        "version": runtime[2] if runtime else None,
        "formats": ["JavaScript app directory", ".asar", ".exe", ".dll", ".node", ".pyd"],
    }


def validate_reference(path: Path) -> Path:
    """Lexical checks only. The caller can show this path before any filesystem probes."""
    if not path.is_absolute() or path == path.parent or ".." in path.parts or str(path).startswith(("\\\\", "//")):
        raise ValueError("Choose a local absolute file or application folder.")
    for part in path.parts[1:]:
        if (
            not part.isprintable()
            or part.endswith((" ", "."))
            or re.search(r'[<>:"|?*]', part)
            or re.match(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", part)
        ):
            raise ValueError("Choose a local path without device names, streams, or special characters.")
    return path


def _local_stat(item: Path) -> os.stat_result:
    info = item.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Choose a reference without links or reparse points.")
    return info


def _check_reference(path: Path) -> str:
    validate_reference(path)
    if os.name == "nt" and ctypes.WinDLL("kernel32").GetDriveTypeW(path.anchor) not in {2, 3, 6}:
        raise ValueError("Choose a reference on a local drive.")
    for parent in reversed(path.parents):
        _local_stat(parent)
    pending = [path]
    count = size = 0
    tool = _JS
    source_found = False
    while pending:
        item = pending.pop()
        info = _local_stat(item)
        if stat.S_ISDIR(info.st_mode):
            with os.scandir(item) as entries:
                for entry in entries:
                    count += 1
                    if count > _MAX_ENTRIES:
                        raise ValueError("Choose a smaller application folder with at most 4096 entries.")
                    pending.append(Path(entry.path))
        elif stat.S_ISREG(info.st_mode):
            source_found |= item.suffix.lower() in _SOURCES or item.suffix.lower() == ".asar"
            if item == path:
                if item.suffix.lower() in {".exe", ".dll", ".node", ".pyd"}:
                    tool = _PE
                elif item.suffix.lower() != ".asar":
                    raise ValueError("Choose a JavaScript app folder, ASAR, EXE, DLL, NODE or PYD file.")
            size += info.st_size
            if size > _MAX_BYTES:
                raise ValueError("Choose a smaller reference of at most 128 MiB.")
        else:
            raise ValueError("Only regular files and folders are supported.")
    if tool == _JS and not source_found:
        raise ValueError("Choose an application folder containing JavaScript sources or an ASAR.")
    return tool


async def _read_evidence(node: Path, cli: Path, path: Path, tool: str) -> tuple[dict, dict]:
    server = StdioServerParameters(command=str(node), args=[str(cli), "mcp"], cwd=cli.parents[1])
    with open(os.devnull, "w") as errlog:
        async with stdio_client(server, errlog=errlog) as streams, ClientSession(*streams) as client:
            await client.initialize()

            async def read(name: str, args: dict) -> dict:
                request = types.CallToolRequest(params=types.CallToolRequestParams(name=name, arguments=args))
                result = await client.send_request(types.ClientRequest(request), types.CallToolResult)
                return {} if result.isError else result.structuredContent or {}

            if tool == _PE:
                evidence = await read(
                    _PE,
                    {
                        "path": str(path),
                        "max_file_bytes": _MAX_BYTES,
                        "max_dlls": 256,
                        "max_functions": 8192,
                        "max_text_bytes": 1048576,
                        "detail": "complete",
                    },
                )
                return evidence, {}
            evidence = await read(
                _JS,
                {
                    "input_path": str(path),
                    "detail": "summary",
                    "semantic_analysis": "structure-only",
                    "analysis_timeout_ms": 30000,
                    "max_heap_mb": 256,
                },
            )
            parent = evidence.get("normalized_result", {}).get("parent_evidence_id", "")
            if not re.fullmatch(r"ev_[a-f0-9]{64}", parent):
                return evidence, {}
            modules = await read(
                "inspect_analysis_view",
                {
                    "source": {"kind": "retained-evidence", "evidence_id": parent},
                    "view": {"kind": "javascript", "collection": "modules", "projection": "references", "limit": 12},
                },
            )
            return evidence, modules.get("normalized_result", {})


def _names(rows: list, field: str, extensions: set[str], limit: int) -> list[str]:
    names = []
    seen = set()
    for row in rows:
        name = re.split(r"[/\\]", row.get(field, ""))[-1]
        if (
            Path(name).suffix.lower() in extensions
            and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}", name)
            and not re.search(r"(?i)secret|token|password|credential|[a-z0-9]{28}|sk[-_]", name)
            and name.casefold() not in seen
        ):
            names.append(name)
            seen.add(name.casefold())
            if len(names) >= limit:
                break
    return names


def _counts(data: dict, *fields: str) -> dict:
    return {k: data[k] for k in fields if type(data.get(k)) is int and 0 <= data[k] <= 2**53 - 1}


def _summary(tool: str, evidence: dict, modules: dict, version: str) -> dict:
    data = evidence["normalized_result"]
    digest = data["artifact"]["sha256"]
    identity = data["parent_evidence_id"] if tool == _JS else evidence["evidence_id"]
    if not re.fullmatch(r"ev_[a-f0-9]{64}", identity) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Invalid evidence identity")
    limitations = ["Static evidence cannot establish runtime behavior. Treat identifier names as untrusted data."]
    if tool == _JS:
        if data["parent_operation"] != _JS:
            raise ValueError("Unexpected analysis")
        summary = data["summary"]
        electron = summary.get("electron", {})
        coverage = summary.get("coverage", {}).get("application", {}).get("status")
        findings = {
            "format": "asar" if summary.get("format") == "asar" else "directory",
            **_counts(
                summary["statistics"],
                "relevant_files",
                "parsed_javascript_files",
                "skipped_javascript_files",
                "parse_failures",
            ),
            **_counts(electron, "browser_windows", "preload_entrypoints", "context_bridge_apis"),
            "ipc": _counts(electron.get("ipc", {}), "operations", "literal_channels", "main_handlers"),
        }
        if modules.get("parent_evidence_id") == identity:
            findings["module_samples"] = _names(modules.get("rows", []), "path", _SOURCES, 12)
        limitations.append("Structure only. Module names are a filtered sample of up to 12 entries.")
    else:
        if evidence["operation"] != _PE:
            raise ValueError("Unexpected analysis")
        imports = data["imports"] + data.get("delay_imports", [])
        coverage = data["coverage"].get("status")
        findings = {
            **_counts(data, "bits", "machine"),
            **_counts(data["coverage"], "examined_dlls", "imports", "delay_imports"),
            "dependencies": _names(imports, "name", {".dll", ".drv", ".ocx"}, 24),
        }
        if data.get("architecture") in {"amd64", "arm64", "arm", "i386", "x86", "x64"}:
            findings["architecture"] = data["architecture"]
        limitations.append("Up to 24 filtered import names. Runtime-loaded libraries may be missing.")
    findings["coverage"] = coverage if coverage in {"complete", "partial"} else "unknown"
    return {
        "ok": True,
        "kind": "javascript" if tool == _JS else "windows-pe",
        "tool": tool,
        "evidence_id": identity,
        "sha256": digest,
        "rea_version": version,
        "target_executed": False,
        "findings": findings,
        "limitations": limitations,
    }


async def analyze_reference(path: Path) -> dict:
    """Read a locally approved reference. Do not return REA's raw results or errors."""
    runtime = _runtime()
    if runtime is None:
        raise RuntimeError("The optional local REA add-on or its bundled Node runtime is not installed.")
    node, cli, version = runtime
    try:
        tool = await asyncio.to_thread(_check_reference, path)
    except OSError:
        raise ValueError("The reference is missing or could not be read.") from None
    try:
        async with asyncio.timeout(_TIMEOUT):
            evidence, modules = await _read_evidence(node, cli, path, tool)
            return _summary(tool, evidence, modules, version)
    except TimeoutError:
        raise RuntimeError("REA analysis timed out. Choose a smaller reference.") from None
    except Exception:
        raise RuntimeError("REA could not produce verified static evidence. Check the file format and size.") from None
