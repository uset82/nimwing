"""Regression checks for SkyDive's self-contained offline creations."""

from base64 import b64encode
from hashlib import sha256
from html.parser import HTMLParser

import pytest

from freefall.skydive_templates import render_app

TEMPLATES = ("board", "timer", "web")


class _Page(HTMLParser):
    def __init__(self, source: str):
        super().__init__()
        self.elements = []
        self.text = {}
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        self.current = "brief" if attributes.get("id") == "brief" else tag
        if tag == "body":
            self.storage_id = attributes.pop("data-id")
        if attributes.get("http-equiv") == "Content-Security-Policy":
            self.policy = attributes["content"]
        self.elements.append((tag, attributes))

    def handle_data(self, data):
        if data.strip():
            self.text[self.current] = self.text.get(self.current, "") + data

    def handle_endtag(self, tag):
        self.current = None


@pytest.mark.parametrize("template", TEMPLATES)
def test_user_input_only_changes_text(template):
    title = """</title><script>alert("test")</script> & 'mañana'"""
    brief = "</p><img src=x onerror=alert(1)> &amp;\n<script>exit()</script>"
    page = _Page(render_app(template, title, brief))
    baseline = _Page(render_app(template, "Library", ""))
    assert page.elements == baseline.elements
    assert page.text["title"] == page.text["h1"] == title
    assert page.text["brief"] == brief
    assert page.text["script"] == baseline.text["script"]
    assert page.text["style"] == baseline.text["style"]
    assert sum(tag == "script" for tag, attrs in page.elements) == 1
    assert all("src" not in attrs and "href" not in attrs for _, attrs in page.elements)


@pytest.mark.parametrize("template", TEMPLATES)
def test_offline_policy_matches_embedded_code(template):
    page = _Page(render_app(template, "  ", ""))
    assert page.text["title"].strip()
    assert "default-src 'none'" in page.policy
    for tag in ("style", "script"):
        digest = b64encode(sha256(page.text[tag].encode()).digest()).decode("ascii")
        assert f"{tag}-src 'sha256-{digest}'" in page.policy


def test_storage_key_is_per_project_and_survives_copy_edits():
    def key(template, title, brief=""):
        return _Page(render_app(template, title, brief)).storage_id

    assert key("board", "Library") == key("board", "Library", "New description")
    assert len({key(t, title) for t in TEMPLATES for title in ("Library", "Studio")}) == 6


def test_invalid_template_is_rejected():
    with pytest.raises(ValueError, match="board"):
        render_app("../board", "Library", "")
