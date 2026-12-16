r"""Exercise all four Studio tools on a disposable JavaScript reference and chart viewer.

From the checkout, use a SkyDive Python and a Python with Playwright and Chrome:
    .venv\Scripts\python.exe -I scripts\skydive_studio_check.py --browser-python C:\Python313\python.exe

Append --sample to save the verified viewer as a new SkyDive Studio project.
No screen capture, real desktop input, model, or network requests. Requires local REA.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

# The viewer is test code supplied by the client. REA only reads the separate static reference.
_VIEWER = Path(__file__).with_name("skydive_chart.html").read_text(encoding="utf8")
_BROKEN = _VIEWER.replace("...rows]", "...rows.slice(1)]")
_SAMPLES = {"regular": [["North", 14], ["South", 7]], "unseen": [['Trøndelag, "mid"', 0], ["Vestland", 17]]}


def measure():
    """Run only the known test viewer. Save and reopen its actual downloads."""
    from playwright.sync_api import sync_playwright

    page_path = Path(json.load(sys.stdin))
    if page_path.read_text(encoding="utf8") not in (_VIEWER, _BROKEN):
        raise ValueError("Refusing to open an unexpected test artifact")
    measured = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            context = browser.new_context(offline=True, accept_downloads=True, service_workers="block")
            page = context.new_page()
            page.set_default_timeout(5000)
            page.route(
                "**/*", lambda route: route.continue_() if route.request.url == page_path.as_uri() else route.abort()
            )
            page.goto(page_path.as_uri())
            for width in (1190, 360):
                page.set_viewport_size({"width": width, "height": 800})
                if page.evaluate("document.documentElement.scrollWidth > window.innerWidth"):
                    raise RuntimeError("The viewer overflows the viewport")
            page.locator("#sort").click()
            page.locator("#shares").click()
            if "%" not in page.locator(".number").first.text_content():
                raise RuntimeError("Share mode did not render")
            page.locator("#add").click()
            page.locator("#reset").click()
            if page.locator(".row").count() != 6:
                raise RuntimeError("Reset did not restore sample data")
            for i in range(6, 2, -1):
                page.get_by_label(f"Remove region {i}", exact=True).click()
            for key, points in _SAMPLES.items():
                for number, (name, count) in enumerate(points, 1):
                    page.get_by_label(f"Region {number}", exact=True).fill(name)
                    page.get_by_label(f"Count {number}", exact=True).fill(str(count))
                values = page.locator(".number").all_text_contents()
                if values != [str(point[1]) for point in points]:
                    raise RuntimeError("The viewer rendered the wrong chart")
                with page.expect_download() as download:
                    page.get_by_role("button", name="Export CSV").click()
                with download.value.path().open(encoding="utf8", newline="") as file:
                    measured[key] = list(csv.reader(file))
        finally:
            browser.close()
    print(json.dumps(measured))


async def exercise(temp: Path, browser_python: Path, save_sample: bool = False) -> dict:
    from mcp.shared.memory import create_connected_server_and_client_session

    from freefall import skydive_studio
    from freefall.skydive_session import Desktop
    from freefall.skydive import build

    sample = temp / "sample"
    sample.mkdir()
    source = "export const annual = points => points.map(([region,total]) => ({region,total}));"
    (sample / "chart.js").write_text(source, encoding="utf8")
    cases = [
        {
            "id": "regular",
            "split": "baseline",
            "evidence": "Sample chart",
            "expected": [["Region", "Count"], ["North", "14"], ["South", "7"]],
        },
        {
            "id": "unseen",
            "split": "holdout",
            "evidence": "CSV escaping and zero",
            "expected": [["Region", "Count"], ['Trøndelag, "mid"', "0"], ["Vestland", "17"]],
        },
    ]
    server = build(Desktop())
    destination = skydive_studio.projects_dir()
    with patch.object(skydive_studio, "projects_dir", return_value=temp / "projects") as location:
        async with create_connected_server_and_client_session(server) as client:

            async def call(name, **args):
                result = await client.call_tool("skydive_" + name, args)
                if result.isError or not result.structuredContent:
                    raise RuntimeError(f"{name} failed. {result.content}")
                return result.structuredContent

            evidence = await call("rea", reference=str(sample))
            if evidence["target_executed"] or evidence["findings"].get("parsed_javascript_files") != 1:
                raise RuntimeError("Unexpected REA result")
            p = await call(
                "create",
                title="Sample chart",
                brief="Display a chart and export rows as CSV.",
                evidence_id=evidence["evidence_id"],
                cases=cases,
                inputs=_SAMPLES,
            )
            if p["evidence"] != evidence or (sample / "chart.js").read_text(encoding="utf8") != source:
                raise RuntimeError("Unexpected evidence or source change")
            key = p["project_id"]

            async def verify(html):
                revision = await call("build", project_id=key, files={"index.html": html})
                process = await asyncio.to_thread(
                    subprocess.run,
                    [str(browser_python), "-P", str(Path(__file__).resolve()), "--measure"],
                    input=json.dumps(revision["entrypoint"]),
                    capture_output=True,
                    text=True,
                    timeout=45,
                )
                if process.returncode:
                    raise RuntimeError(process.stderr)
                return await call(
                    "verify", project_id=key, revision=revision["revision"], actual=json.loads(process.stdout)
                )

            good = await verify(_VIEWER)
            broken = await verify(_BROKEN)
            if not good["ok"] or broken["ok"] or broken["behavior"] != "fail" or not broken["integrity_match"]:
                raise RuntimeError("The behavior comparison did not distinguish the defective revision")
            if good["revision"] == broken["revision"]:
                raise RuntimeError("Revisions must be distinct")
            published = {}
            if save_sample:
                location.return_value = destination
                saved = await call(
                    "create",
                    title="Regional snapshot",
                    brief="Edit region counts, compare shares and export a CSV from the offline viewer.",
                    evidence_id=evidence["evidence_id"],
                    cases=cases,
                    inputs=_SAMPLES,
                )
                key = saved["project_id"]
                tested = await verify(_VIEWER)
                if not tested["ok"]:
                    raise RuntimeError("The saved sample did not pass verification")
                folder = Path(saved["folder"])
                entrypoint = folder / "build" / tested["revision"] / "index.html"
                published = {
                    "folder": str(folder),
                    "entrypoint": str(entrypoint),
                    "revision": tested["revision"],
                    "project_id": key,
                }
                with (folder / "verification.json").open("x", encoding="utf8") as output:
                    json.dump(tested, output, indent=2)
            return {
                **published,
                "ok": True,
                "rea_version": evidence["rea_version"],
                "evidence_id": evidence["evidence_id"],
                "target_executed": evidence["target_executed"],
                "baseline": good["comparison"]["baseline"]["status"],
                "holdout": good["comparison"]["holdout"]["status"],
                "defect_detected": True,
                "desktop_accessed": False,
                "transport": "in-memory MCP",
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", action="store_true", help="Save the verified viewer under SkyDive Studio.")
    parser.add_argument("--measure", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--browser-python", type=Path, default=Path(sys.executable))
    args = parser.parse_args()
    if args.measure:
        measure()
        return
    with tempfile.TemporaryDirectory(prefix="skydive-chart-") as root:
        result = asyncio.run(exercise(Path(root), args.browser_python.resolve(strict=True), args.sample))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
