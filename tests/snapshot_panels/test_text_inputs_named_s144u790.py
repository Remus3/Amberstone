"""
tests/snapshot_panels/test_text_inputs_named_s144u790.py
Every form control in web/index.html has a programmatic label; none is named
by its placeholder alone (s144 lane uiux, S144-U-790).

Measured before the fix (headless Chromium, /?ui_mock=1, 1920x920, the
accessibility tree read over CDP): three text inputs carried no label,
aria-label or aria-labelledby, so Chromium fell back to the placeholder for
the accessible name:
  - Lobby "My Top 8" #lv-top8-search-input - "Search summoner profile...";
  - User Builds #ub-champion-input - "Champion (e.g. Tristana)", an example
    value standing in for the field's name;
  - the Agent 7 prompt #input-text - its whole usage sentence.
A placeholder vanishes as soon as the field holds text, so a sighted reader
loses the field's purpose mid-entry (WCAG 3.3.2 Labels or Instructions), and
the placeholder is a hint, not a name (WCAG 1.3.1 / 4.1.2). Every other
control in web/index.html already has a label (label[for], a wrapping
<label>, aria-label or aria-labelledby).

Contract pinned here:
  - static: every <input> (bar hidden / button / submit / reset / image),
    <select> and <textarea> in web/index.html carries aria-label,
    aria-labelledby, an id named by a label[for], or a wrapping <label>;
  - rendered: on /?ui_mock=1#lobby and /?ui_mock=1#user-builds the two
    on-screen inputs are named by their aria-label in Chromium's
    accessibility tree (the name is not the placeholder), and each keeps its
    placeholder as the visible hint;
  - #input-text (#input-bar is display: none on every view since 2026-04-25
    and stays wired) is held by the static half.
"""
from html.parser import HTMLParser
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_INDEX = Path(__file__).resolve().parents[2] / "web" / "index.html"

_LABELS = {
    "lv-top8-search-input": "Search a summoner to add to My Top 8",
    "ub-champion-input": "Champion to show saved builds for",
    "input-text": "Ask Agent 7",
}

_UNNAMED_TYPES = {"hidden", "button", "submit", "reset", "image"}


class _Controls(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.label_depth = 0
        self.label_for: set[str] = set()
        self.controls: list[tuple[int, str, dict]] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "label":
            self.label_depth += 1
            if a.get("for"):
                self.label_for.add(a["for"])
            return
        if tag in ("input", "select", "textarea"):
            if tag == "input" and (a.get("type") or "text").lower() in _UNNAMED_TYPES:
                return
            a["_in_label"] = self.label_depth > 0
            self.controls.append((self.getpos()[0], tag, a))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag == "label":
            self.label_depth -= 1

    def handle_endtag(self, tag):
        if tag == "label" and self.label_depth > 0:
            self.label_depth -= 1


def _parse() -> _Controls:
    p = _Controls()
    p.feed(_INDEX.read_text(encoding="utf-8"))
    p.close()
    return p


def _named(a: dict, label_for: set) -> bool:
    if (a.get("aria-label") or "").strip():
        return True
    if (a.get("aria-labelledby") or "").strip():
        return True
    if a.get("_in_label"):
        return True
    return bool(a.get("id")) and a["id"] in label_for


def test_index_html_holds_controls_to_check():
    # An empty enumeration would pass the sweep below vacuously.
    p = _parse()
    ids = {a.get("id") for _, _, a in p.controls}
    assert len(p.controls) >= 10, len(p.controls)
    assert set(_LABELS) <= ids, set(_LABELS) - ids


def test_every_index_html_control_has_a_programmatic_label():
    p = _parse()
    bare = [
        f"line {line}: <{tag} id={a.get('id')!r} placeholder={a.get('placeholder')!r}>"
        for line, tag, a in p.controls
        if not _named(a, p.label_for)
    ]
    assert bare == [], "\n".join(bare)


@pytest.mark.parametrize("el_id", sorted(_LABELS))
def test_placeholder_input_label_text(el_id):
    p = _parse()
    found = [a for _, _, a in p.controls if a.get("id") == el_id]
    assert len(found) == 1, found
    a = found[0]
    assert a.get("aria-label") == _LABELS[el_id]
    # The visible hint stays: the label is added, the placeholder is kept.
    assert (a.get("placeholder") or "").strip()
    assert a["aria-label"] != a["placeholder"]


# The User Builds input names a <datalist>, so Chromium maps it to combobox.
_RENDERED = [
    ("lobby", "lv-top8-search-input", "textbox",
     "(() => { const q = document.querySelector('#lv-queue-name');"
     " const t = q ? q.textContent.trim() : '';"
     " return t !== '' && t !== '-'; })()"),
    ("user-builds", "ub-champion-input", "combobox",
     "(() => { const i = document.getElementById('ub-champion-input');"
     " return !!i && i.getClientRects().length > 0; })()"),
]


def _ax_name(ctx, page, el_id: str) -> dict:
    cdp = ctx.new_cdp_session(page)
    try:
        root = cdp.send("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
        nid = cdp.send("DOM.querySelector",
                       {"nodeId": root, "selector": "#" + el_id})["nodeId"]
        assert nid, el_id
        nodes = cdp.send("Accessibility.getPartialAXTree",
                         {"nodeId": nid, "fetchRelatives": False})["nodes"]
        node = nodes[0]
        return {
            "role": (node.get("role") or {}).get("value", ""),
            "name": (node.get("name") or {}).get("value", ""),
            "ignored": node.get("ignored", False),
        }
    finally:
        cdp.detach()


@pytest.mark.parametrize(("view", "el_id", "role", "ready"), _RENDERED,
                         ids=[r[0] for r in _RENDERED])
def test_rendered_input_is_named_by_its_label_not_its_placeholder(
        view, el_id, role, ready, mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1#{view}",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(ready, timeout=10_000)
        el = page.locator("#" + el_id)
        assert el.is_visible(), el_id
        placeholder = el.get_attribute("placeholder") or ""
        assert placeholder.strip(), el_id
        ax = _ax_name(ctx, page, el_id)
        assert not ax["ignored"], ax
        assert ax["role"] == role, ax
        assert ax["name"] == _LABELS[el_id], ax
        assert ax["name"] != placeholder, ax
        assert errors == [], errors
    finally:
        ctx.close()
