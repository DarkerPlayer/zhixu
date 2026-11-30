from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}


class WorkbenchHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.nodes = []
        self.ids = {}
        self.stack = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.nodes.append((tag, attrs, tuple(self.stack)))
        if "id" in attrs:
            assert attrs["id"] not in self.ids
            self.ids[attrs["id"]] = (tag, attrs)
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.stack:
            while self.stack.pop() != tag:
                pass


def workbench():
    page = WorkbenchHTML()
    page.feed((ROOT / "packages/web-ui/index.html").read_text(encoding="utf-8"))
    return page


def test_views_landmarks_actions_and_accessible_status():
    page = workbench()
    ids = page.ids
    assert ids["main"][0] == "main" and ids["main"][1]["tabindex"] == "-1"
    assert any(tag == "a" and attrs.get("href") == "#main" for tag, attrs, _ in page.nodes)
    routes = {
        attrs["href"] for tag, attrs, parents in page.nodes if tag == "a" and "nav" in parents
    }
    assert routes == {"#today", "#library", "#review"}
    for view in ("today", "library", "review"):
        tag, attrs = ids[view]
        assert tag == "section" and "data-view" in attrs
        assert ids[attrs["aria-labelledby"]][0] == "h1"
    assert "weekly-insight" in ids
    for dialog in ("commands", "activity", "detail"):
        tag, attrs = ids[dialog]
        assert tag == "dialog"
        assert ids[attrs["aria-labelledby"]][0] == "h2"
    for status in ("notice", "search-status", "session-status", "download-status"):
        assert ids[status][1]["role"] == "status"
        assert ids[status][1]["aria-live"] == "polite"
    for form in ("import-note", "import-file", "search"):
        assert ids[form][0] == "form"
    for action in ("commands", "jobs", "pick"):
        assert any(
            tag == "button" and attrs.get("type") == "button" and attrs.get("data-action") == action
            for tag, attrs, _ in page.nodes
        )


def test_note_starts_read_only_before_draft_recovery():
    assert "readonly" in workbench().ids["note"][1]
