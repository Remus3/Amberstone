"""
tests/snapshot_panels/test_user_builds_form_caps_are_the_store_caps.py.

The User Builds editor lets the operator type exactly what the store keeps
(session 144, lane uiux, S144-U-578).

coaches/sr_user_builds.py bounds a saved build's label at MAX_LABEL_LEN
(120) and its notes at MAX_NOTES_LEN (2000) (`_normalize_record`), but the
editor in web/index.html capped the label input #ub-f-label at
maxlength 64 and the notes input #ub-f-notes at maxlength 200. A build
whose label is 65-120 characters (the ?ui_mock=1 fixture carries a
79-character one) loads into the editor whole - a script-set value is not
held to maxlength - but the moment the operator deletes one character it
can never be typed back: the input refuses every key while its value is at
or over 64. The same holds for notes over 200.

Rule pinned here:
- the editor's maxlength on #ub-f-label and #ub-f-notes is the store's
  MAX_LABEL_LEN and MAX_NOTES_LEN (one cap each side, read from the store
  module, never restated);
- opening the fixture's 79-character build and retyping its last character
  gives back the stored label exactly;
- typing past the cap stops at the cap, and what the field holds is what
  `_normalize_record` stores, unchanged;
- a label at the cap draws in its row and in the editor title with no
  overflow, title and close inside the head, text >= 16 px, zero page
  errors, at 1920x920 and 1920x1080.

Synthetic builds only (RM-906); the store module is read for its constants
and its normaliser, never for the real data/daemon_slayer/user_builds.json.
"""
import json
import re
from pathlib import Path

import pytest

from coaches import sr_user_builds as store
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
INDEX = ROOT / "web" / "index.html"
MOCK = ROOT / "web" / "data" / "ui_mock" / "user_builds.json"
_VIEWPORTS = [(1920, 920), (1920, 1080)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]


def _mock():
    return json.loads(MOCK.read_text(encoding="utf-8"))


def _maxlength(el_id):
    html = INDEX.read_text(encoding="utf-8")
    tags = re.findall(r"<input\b[^>]*\bid=\"" + re.escape(el_id) + r"\"[^>]*>",
                      html)
    assert len(tags) == 1, (el_id, tags)
    m = re.search(r"\bmaxlength=\"(\d+)\"", tags[0])
    assert m, tags[0]
    return int(m.group(1))


def _stored(field, value):
    rec = store._normalize_record({field: value, "items": ["Opportunity"]},
                                  build_id="0a1b2c3d", now=1, created=True)
    return rec[field]


def test_editor_maxlength_is_the_store_cap():
    assert _maxlength("ub-f-label") == store.MAX_LABEL_LEN
    assert _maxlength("ub-f-notes") == store.MAX_NOTES_LEN


def test_premise_fixture_carries_a_label_over_the_old_cap():
    long = [b for b in _mock()["builds"] if len(b["label"]) > 64]
    assert long, "fixture lost its long label; the retype case needs one"
    assert all(len(b["label"]) <= store.MAX_LABEL_LEN for b in long)


_READY = (
    "() => document.body.dataset.view === 'user-builds'"
    " && document.querySelectorAll('#ub-build-list .ub-build-row').length"
    " > 0")


def _open_editor(mock_server, pw_browser, viewport, body):
    """Open the editor on body["builds"][0] through ?ub_form=mock (the
    page's own audit hook, web/js/main.js), body served as the fixture.
    Clicking a mock row's Edit needs a typed champion; the hook sets one."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        viewport={"width": viewport[0], "height": viewport[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.route("**/data/ui_mock/user_builds.json",
               lambda r: r.fulfill(status=200,
                                   content_type="application/json",
                                   body=json.dumps(body)))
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


def _first(build):
    body = _mock()
    body["builds"] = [build] + [b for b in body["builds"]
                                if b["id"] != build["id"]]
    return body


def test_long_stored_label_retypes_to_itself(mock_server, pw_browser):
    build = next(b for b in _mock()["builds"] if len(b["label"]) > 64)
    label = build["label"]
    ctx, page, errors = _open_editor(mock_server, pw_browser, (1920, 920),
                                     _first(build))
    try:
        field = page.locator("#ub-f-label")
        assert field.input_value() == label
        field.focus()
        page.keyboard.press("End")
        page.keyboard.press("Backspace")
        assert field.input_value() == label[:-1]
        page.keyboard.type(label[-1])
        got = field.input_value()
    finally:
        ctx.close()
    assert got == label
    assert _stored("label", got) == label
    assert not errors, errors


@pytest.mark.parametrize("el_id,field,cap", [
    ("ub-f-label", "label", store.MAX_LABEL_LEN),
    ("ub-f-notes", "notes", store.MAX_NOTES_LEN),
], ids=["label", "notes"])
def test_typing_stops_at_the_store_cap(mock_server, pw_browser,
                                       el_id, field, cap):
    ctx, page, errors = _open_editor(mock_server, pw_browser, (1920, 920),
                                     _mock())
    try:
        page.evaluate(
            "([id, n]) => { document.getElementById(id).value ="
            " 'b'.repeat(n); }", [el_id, cap - 2])
        loc = page.locator("#" + el_id)
        loc.focus()
        page.keyboard.press("End")
        page.keyboard.type("xyzw")
        got = loc.input_value()
    finally:
        ctx.close()
    assert got == "b" * (cap - 2) + "xy"
    assert len(got) == cap
    assert _stored(field, got) == got
    assert not errors, errors


_READ = r"""() => {
  const li = document.querySelector('#ub-build-list .ub-build-row');
  const lab = li.querySelector('.ub-build-label');
  const t = document.getElementById('ub-form-title');
  const head = t.closest('.ub-form-head');
  const btn = document.getElementById('ub-form-close');
  const tr = t.getBoundingClientRect(), hr = head.getBoundingClientRect();
  const br = btn.getBoundingClientRect();
  const inside = (r) => r.left >= hr.left - 1 && r.right <= hr.right + 1
    && r.top >= hr.top - 1 && r.bottom <= hr.bottom + 1;
  return {lab: lab.textContent, labFs: parseFloat(getComputedStyle(lab).fontSize),
          labOver: lab.scrollWidth > lab.clientWidth + 1,
          rowOver: li.scrollWidth > li.clientWidth + 1,
          title: t.textContent, titleFs: parseFloat(getComputedStyle(t).fontSize),
          tIn: inside(tr), bIn: inside(br), bw: br.width, bh: br.height,
          overlap: tr.right > br.left + 1 && tr.bottom > br.top
                   && tr.top < br.bottom,
          headOver: head.scrollWidth > head.clientWidth + 1,
          field: document.getElementById('ub-f-label').value,
          pageOver: document.documentElement.scrollWidth
                    > document.documentElement.clientWidth + 1};
}"""


@pytest.mark.parametrize("viewport", _VIEWPORTS, ids=_IDS)
def test_label_at_the_cap_draws_in_row_and_title(mock_server, pw_browser,
                                                 viewport):
    words = "very long lethality build label at the store cap "
    label = (words * 4)[:store.MAX_LABEL_LEN].strip()
    label = label + "x" * (store.MAX_LABEL_LEN - len(label))
    assert len(label) == store.MAX_LABEL_LEN
    body = _first(dict(_mock()["builds"][0], label=label))
    ctx, page, errors = _open_editor(mock_server, pw_browser, viewport, body)
    try:
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert got["lab"] == label
    assert got["field"] == label
    assert got["title"] == f"Edit build: {label}"
    assert got["labFs"] >= 16 and got["titleFs"] >= 16, got
    assert not got["labOver"] and not got["rowOver"], got
    assert got["tIn"] and got["bIn"] and not got["overlap"], got
    assert not got["headOver"] and not got["pageOver"], got
    assert got["bw"] >= 42 and got["bh"] >= 42, got
    assert not errors, errors


def test_test_file_is_ascii_lf():
    raw = Path(__file__).read_bytes()
    assert all(b < 0x80 for b in raw)
    assert b"\r" not in raw
