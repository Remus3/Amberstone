"""
tests/snapshot_panels/test_user_builds_items_cap_is_the_store_cap.py.

The User Builds editor says what the store will keep of the items list
(session 144, lane uiux, S144-U-581, closes S144-U-580).

coaches/sr_user_builds.py `_normalize_record` keeps the first MAX_ITEMS
(32) items of a build and cuts each item name to MAX_ITEM_NAME_LEN (64)
characters, silently. The editor's items textarea #ub-f-items had no cap
and its label said nothing of one, so a 33rd item, or a 65th character of
a name, was dropped with the save reported "Saved" - the operator could
not see the build they saved was not the build they typed.

Rule pinned here:
- the textarea carries the store's caps as data-max-items and
  data-max-item-len (read from the store module, never restated), and
  its label names the item cap;
- Save over the item cap, or with a name over the name cap, sends nothing
  and says which cap, with the count / line, in the form status, the
  form staying open with the operator's text unchanged;
- a list exactly at both caps saves, and the body it posts is what
  `_normalize_record` keeps, unchanged;
- the status is a polite live region (role status) and the refusal draws
  inside the form, text >= 16 px, no overflow, zero page errors, at
  1920x920 and 1920x1080.

Synthetic item lists only (RM-906); the store module is read for its
constants and its normaliser, never for the real user_builds.json.
"""
import json
import re
from pathlib import Path

import pytest

from coaches import sr_user_builds as store
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
INDEX = ROOT / "web" / "index.html"
_VIEWPORTS = [(1920, 920), (1920, 1080)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]


def _textarea_tag():
    html = INDEX.read_text(encoding="utf-8")
    tags = re.findall(r"<textarea\b[^>]*\bid=\"ub-f-items\"[^>]*>", html)
    assert len(tags) == 1, tags
    return tags[0]


def _attr(tag, name):
    m = re.search(r"\b" + re.escape(name) + r"=\"(\d+)\"", tag)
    assert m, (name, tag)
    return int(m.group(1))


def test_textarea_carries_the_store_caps():
    tag = _textarea_tag()
    assert _attr(tag, "data-max-items") == store.MAX_ITEMS
    assert _attr(tag, "data-max-item-len") == store.MAX_ITEM_NAME_LEN


def test_items_label_names_the_item_cap():
    html = INDEX.read_text(encoding="utf-8")
    m = re.search(r"<span>(Items \([^<]*\))</span>\s*<textarea\b[^>]*"
                  r"id=\"ub-f-items\"", html)
    assert m, "items label span not found before #ub-f-items"
    assert f"up to {store.MAX_ITEMS}" in m.group(1), m.group(1)


def test_status_is_a_live_region():
    html = INDEX.read_text(encoding="utf-8")
    tags = re.findall(r"<div\b[^>]*\bid=\"ub-form-status\"[^>]*>", html)
    assert len(tags) == 1, tags
    assert 'role="status"' in tags[0], tags[0]


_READY = (
    "() => document.body.dataset.view === 'user-builds'"
    " && document.querySelectorAll('#ub-build-list .ub-build-row').length"
    " > 0")


def _open_editor(mock_server, pw_browser, viewport, posts):
    """Open the editor through ?ub_form=mock (the page's own audit hook,
    web/js/main.js, which also sets the champion Save needs); every POST
    to the user-builds route is recorded and answered ok."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        viewport={"width": viewport[0], "height": viewport[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)

    def _route(r):
        if r.request.method == "POST":
            posts.append(json.loads(r.request.post_data or "{}"))
            r.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True}))
        else:
            r.continue_()
    page.route("**/api/sr-draft/user-builds*", _route)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1&ub_form=mock#user-builds",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(_READY, timeout=12_000)
    page.wait_for_function(
        "() => !document.getElementById('ub-form-pane').hidden"
        " && document.getElementById('ub-f-label').value",
        timeout=12_000)
    return ctx, page, errors


def _names(n, length):
    out = []
    for i in range(n):
        stem = f"Item {i + 1:02d} "
        out.append((stem + "z" * length)[:length])
    return out


def _save_with(page, items_text):
    page.evaluate(
        "(t) => { document.getElementById('ub-f-items').value = t; }",
        items_text)
    page.locator("#ub-form-save").click()
    page.wait_for_function(
        "() => { const s = document.getElementById('ub-form-status');"
        " return !s.hidden && !/[.][.][.]$/.test(s.textContent); }",
        timeout=8_000)


_READ = r"""() => {
  const s = document.getElementById('ub-form-status');
  const pane = document.getElementById('ub-form-pane');
  const sr = s.getBoundingClientRect(), pr = pane.getBoundingClientRect();
  return {hidden: s.hidden, text: s.textContent, cls: s.className,
          fs: parseFloat(getComputedStyle(s).fontSize),
          over: s.scrollWidth > s.clientWidth + 1,
          inPane: sr.left >= pr.left - 1 && sr.right <= pr.right + 1,
          paneHidden: pane.hidden,
          items: document.getElementById('ub-f-items').value,
          pageOver: document.documentElement.scrollWidth
                    > document.documentElement.clientWidth + 1};
}"""


@pytest.mark.parametrize("viewport", _VIEWPORTS, ids=_IDS)
def test_save_over_the_item_cap_is_refused(mock_server, pw_browser,
                                           viewport):
    posts: list = []
    ctx, page, errors = _open_editor(mock_server, pw_browser, viewport,
                                     posts)
    text = "\n".join(_names(store.MAX_ITEMS + 1, 20))
    try:
        _save_with(page, text)
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert posts == []
    assert not got["hidden"] and "error" in got["cls"].split(), got
    assert got["text"] == (f"Too many items: {store.MAX_ITEMS + 1} listed;"
                           f" a build keeps at most {store.MAX_ITEMS}."), got
    assert not got["paneHidden"] and got["items"] == text
    assert got["fs"] >= 16 and got["inPane"], got
    assert not got["over"] and not got["pageOver"], got
    assert not errors, errors


@pytest.mark.parametrize("viewport", _VIEWPORTS, ids=_IDS)
def test_save_with_a_name_over_the_cap_is_refused(mock_server, pw_browser,
                                                  viewport):
    posts: list = []
    ctx, page, errors = _open_editor(mock_server, pw_browser, viewport,
                                     posts)
    names = _names(4, 20)
    names[2] = _names(1, store.MAX_ITEM_NAME_LEN + 1)[0]
    text = "\n".join(names)
    try:
        _save_with(page, text)
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert posts == []
    assert not got["hidden"] and "error" in got["cls"].split(), got
    assert got["text"] == (
        f"Item 3 is {store.MAX_ITEM_NAME_LEN + 1} characters; an item name"
        f" keeps at most {store.MAX_ITEM_NAME_LEN}."), got
    assert not got["paneHidden"] and got["items"] == text
    assert got["fs"] >= 16 and got["inPane"], got
    assert not got["over"] and not got["pageOver"], got
    assert not errors, errors


def test_a_list_at_both_caps_saves_whole(mock_server, pw_browser):
    posts: list = []
    ctx, page, errors = _open_editor(mock_server, pw_browser, (1920, 920),
                                     posts)
    names = _names(store.MAX_ITEMS, store.MAX_ITEM_NAME_LEN)
    try:
        # blank lines and edge spaces are not items (the form trims them)
        _save_with(page, "\n\n".join("  " + n + " " for n in names))
    finally:
        ctx.close()
    assert len(posts) == 1, posts
    body = posts[0]
    build = body.get("patch") or body.get("build")
    assert build["items"] == names
    rec = store._normalize_record(build, build_id="0a1b2c3d", now=1,
                                  created=True)
    assert rec["items"] == names
    assert not errors, errors


def test_name_cap_counts_characters_not_utf16_units(mock_server,
                                                    pw_browser):
    """The store counts code points (Python len); a name of 64 astral
    characters is 128 UTF-16 units and is still within the cap."""
    posts: list = []
    ctx, page, errors = _open_editor(mock_server, pw_browser, (1920, 920),
                                     posts)
    name = "\U0001F525" * store.MAX_ITEM_NAME_LEN
    try:
        _save_with(page, name)
    finally:
        ctx.close()
    assert len(posts) == 1, posts
    build = posts[0].get("patch") or posts[0].get("build")
    assert build["items"] == [name]
    assert store._normalize_record(build, build_id="0a1b2c3d", now=1,
                                   created=True)["items"] == [name]
    assert not errors, errors


def test_test_file_is_ascii_lf():
    raw = Path(__file__).read_bytes()
    assert all(b < 0x80 for b in raw)
    assert b"\r" not in raw
