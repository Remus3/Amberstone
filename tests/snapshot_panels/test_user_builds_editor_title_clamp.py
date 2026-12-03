"""
tests/snapshot_panels/test_user_builds_editor_title_clamp.py.

The User Builds editor title is at most two lines tall at every width
(session 144, lane uiux, S144-U-582; closes S144-U-579).

The editor title reads "Edit build: <label>" (web/js/main.js
_userBuildsOpenForm, S144-U-577) and a label may be MAX_LABEL_LEN (120)
characters (coaches/sr_user_builds.py; the editor's maxlength follows it,
S144-U-578). The title is upper case at 0.18em tracking
(web/css/panels/header.css .ub-form-head), so at 320 px a cap-length
label wrapped the title to about 11 lines (211 px measured), pushing the
form's first field below the fold. The full label is already the Label
field directly under the head, so the head does not need to repeat it
whole.

Rule pinned here:
- a cap-length title is clamped to two lines at 320, 480, 720, 1100 and
  1920 (1920x920 and 1920x1080): its box is at most two line-heights tall,
  it does not overflow the head, title and close stay inside the head,
  side by side with no overlap, close >= 42 x 42, text >= 16 px, no page
  overflow, zero page errors;
- the title's text is still the whole "Edit build: <label>" (the clamp is
  visual; the accessibility tree and textContent keep every character),
  and the Label field holds the whole label;
- a short title ("Add build", the fixture's shortest build "minimal") is
  never clipped by the clamp, at 320 and 1920x920; "Add build" is one line
  at both widths and "Edit build: minimal" is one line at 1920 (it wraps
  to two at 320, whole).

Synthetic builds only (RM-906); the store module is read for its constant
only.
"""
import json
from pathlib import Path

import pytest

from coaches import sr_user_builds as store
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock" / "user_builds.json"
_VIEWPORTS = [(320, 900), (480, 900), (720, 900), (1100, 900),
              (1920, 920), (1920, 1080)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]

_READY = (
    "() => document.body.dataset.view === 'user-builds'"
    " && document.querySelectorAll('#ub-build-list .ub-build-row').length"
    " > 0")


def _mock():
    return json.loads(MOCK.read_text(encoding="utf-8"))


def _cap_label():
    words = "very long lethality build label at the store cap "
    label = (words * 4)[:store.MAX_LABEL_LEN].strip()
    label = label + "x" * (store.MAX_LABEL_LEN - len(label))
    assert len(label) == store.MAX_LABEL_LEN
    return label


def _first(build):
    body = _mock()
    body["builds"] = [build] + [b for b in body["builds"]
                                if b["id"] != build["id"]]
    return body


def _open(mock_server, pw_browser, viewport, body, mode="mock"):
    """?ub_form=mock (the page's own audit hook, web/js/main.js) opens the
    editor on body["builds"][0]; mode "add" then clicks #ub-add-btn, the
    operator's own path to the Add form."""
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
    if mode == "add":
        page.click("#ub-add-btn")
        page.wait_for_function(
            "() => document.getElementById('ub-form-title').textContent"
            " === 'Add build'", timeout=5_000)
    return ctx, page, errors


_READ = r"""() => {
  const t = document.getElementById('ub-form-title');
  const head = t.closest('.ub-form-head');
  const btn = document.getElementById('ub-form-close');
  const cs = getComputedStyle(t);
  const lh = parseFloat(cs.lineHeight);
  const tr = t.getBoundingClientRect(), hr = head.getBoundingClientRect();
  const br = btn.getBoundingClientRect();
  const inside = (r) => r.left >= hr.left - 1 && r.right <= hr.right + 1
    && r.top >= hr.top - 1 && r.bottom <= hr.bottom + 1;
  return {title: t.textContent, fs: parseFloat(cs.fontSize), lh: lh,
          th: tr.height, sh: t.scrollHeight, ch: t.clientHeight,
          sw: t.scrollWidth, cw: t.clientWidth,
          tIn: inside(tr), bIn: inside(br), bw: br.width, bh: br.height,
          overlap: tr.right > br.left + 1 && tr.bottom > br.top
                   && tr.top < br.bottom,
          headOver: head.scrollWidth > head.clientWidth + 1,
          field: document.getElementById('ub-f-label').value,
          pageOver: document.documentElement.scrollWidth
                    > document.documentElement.clientWidth + 1};
}"""


@pytest.mark.parametrize("viewport", _VIEWPORTS, ids=_IDS)
def test_cap_length_title_is_at_most_two_lines(mock_server, pw_browser,
                                               viewport):
    label = _cap_label()
    body = _first(dict(_mock()["builds"][0], label=label))
    ctx, page, errors = _open(mock_server, pw_browser, viewport, body)
    try:
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert got["title"] == f"Edit build: {label}", got
    assert got["field"] == label, got
    assert got["fs"] >= 16, got
    assert got["lh"] > 0, got
    assert got["th"] <= 2 * got["lh"] + 1, got
    assert got["sw"] <= got["cw"] + 1, got
    assert got["tIn"] and got["bIn"] and not got["overlap"], got
    assert not got["headOver"] and not got["pageOver"], got
    assert got["bw"] >= 42 and got["bh"] >= 42, got
    assert not errors, errors


@pytest.mark.parametrize("viewport", [(320, 900), (1920, 920)],
                         ids=["320x900", "1920x920"])
@pytest.mark.parametrize("mode,expect", [
    ("add", "Add build"),
    ("mock", None),
], ids=["add", "short-edit"])
def test_short_title_is_one_line_and_whole(mock_server, pw_browser,
                                           viewport, mode, expect):
    body = _mock()
    short = min(body["builds"], key=lambda b: len(b["label"]))
    body = _first(short)
    if expect is None:
        expect = f"Edit build: {short['label'].strip()}"
    ctx, page, errors = _open(mock_server, pw_browser, viewport, body, mode)
    try:
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert got["title"] == expect, got
    # nothing clipped: the clamp never hides a title that fits two lines
    assert got["sh"] <= got["ch"] + 1, got
    assert got["th"] <= 2 * got["lh"] + 1, got
    if mode == "add" or viewport[0] >= 1100:
        assert got["th"] <= got["lh"] + 1, got
    assert got["tIn"] and got["bIn"] and not got["overlap"], got
    assert not errors, errors


def test_test_file_is_ascii_lf():
    raw = Path(__file__).read_bytes()
    assert all(b < 0x80 for b in raw)
    assert b"\r" not in raw
