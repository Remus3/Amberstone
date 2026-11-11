"""
tests/snapshot_panels/test_user_builds_label_whole_text.py
S144-U-307 (s144 uiux): every User Builds row (#ub-build-list, rendered by
web/js/main.js _userBuildsFetchAndRender, styled in
web/css/panels/header.css) shows its whole build label (.ub-build-label)
and its whole sub-line (.ub-build-sub: role, keystone, spells, item count)
at every window size, wrapping inside the row instead of ellipsising.

MEASURED headless before the fix (/?ui_mock=1#user-builds, the shipped
fixture web/data/ui_mock/user_builds.json):
- 1920x920, 1366x768 and 1280x720 cut nothing;
- the fixture's long label (81 characters) was cut by 76 px at 1100x800,
  253 px at the 923x1280 companion, 456 px at 720x900, 535 px at 480x800;
- at 720x900 its sub-line was cut by 18 px; at 480x800 and under EVERY
  sub-line was cut (60 - 97 px at 480, 180 - 217 at 360, 220 - 257 at
  320), so the spells and the item count were the part lost;
- at 360x740 and 320x640 the ordinary labels ("lethality 3-item rush",
  "AS bruiser into tanks", "burst rocket - W max") were cut by 3 - 54 px.
Neither span carries a title or a data-tt, so the cut text could not be
read at all, and the label is the operator's own name for the build: two
builds sharing a prefix read the same.

RULING: both lines wrap (white-space normal, overflow-wrap anywhere,
min-width 0), the S144-U-300 / S144-U-305 / S144-U-306 precedent. The
label keeps 22 px / 800 and the sub-line 18 px; a wrapped row grows
taller, never wider. At the 1920x920 baseline every label and sub-line
stays on one line, so the baseline layout is unchanged.

Second half, found by this pin: .ub-build-list is a flex column capped at
720 px with overflow-y auto, and .ub-build-row's explicit min-height (the
42 px floor) replaces a flex item's auto minimum, so once the rows
outgrew the cap they SHRANK below their own text instead of the list
scrolling (measured with the wrap alone: at 360x740 and 320x640 the
wrapped sub-lines ran out of the bottom of their rows). The row now
carries flex-shrink 0; the list scrolls.

Contract pinned here, at 1920x920, 1100x800, 923x1280, 720x900, 480x800,
360x740 and 320x640:
- every label and sub-line shows its whole text (scrollWidth and
  scrollHeight within the client box) and sits inside its row;
- no row scrolls sideways;
- anti-vacuity: the five fixture rows render with the fixture's own
  labels; type sizes kept; at 1920x920 every label and sub-line is one
  line; both lines keep a column at least 150 px wide (the
  S144-U-196 narrow floor), an ordinary label never takes more than 2
  lines, the 81-character one never more than 8 and a sub-line never
  more than 4 (a word-wrapped block, not a letter column).
"""
import json
import pathlib

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VPS = [(1920, 920), (1100, 800), (923, 1280), (720, 900), (480, 800),
        (360, 740), (320, 640)]
_IDS = [f"{w}x{h}" for w, h in _VPS]
_FIXTURE = pathlib.Path(__file__).resolve().parents[2] / "web" / "data" \
    / "ui_mock" / "user_builds.json"
_LABELS = [b["label"] for b in
           json.loads(_FIXTURE.read_text(encoding="utf-8"))["builds"]]
_LONG = max(_LABELS, key=len)

_SETTLE = (
    "document.fonts.ready.then(() => new Promise((ok) =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok))))"
)

_READ = """() => Array.from(
  document.querySelectorAll('#ub-build-list .ub-build-row')).map((li) => {
  const lr = li.getBoundingClientRect();
  const one = (sel) => {
    const n = li.querySelector(sel);
    const cs = getComputedStyle(n);
    const range = document.createRange();
    range.selectNodeContents(n);
    const lines = new Set(Array.from(range.getClientRects())
      .filter((r) => r.width > 0).map((r) => Math.round(r.top)));
    const r = n.getBoundingClientRect();
    return {
      text: n.textContent, sw: n.scrollWidth, cw: n.clientWidth,
      sh: n.scrollHeight, ch: n.clientHeight, lines: lines.size,
      fs: parseFloat(cs.fontSize), fw: parseInt(cs.fontWeight, 10),
      inRow: r.left >= lr.left - 1 && r.right <= lr.right + 1
        && r.top >= lr.top - 1 && r.bottom <= lr.bottom + 1,
    };
  };
  return {lab: one('.ub-build-label'), sub: one('.ub-build-sub'),
          rowSw: li.scrollWidth, rowCw: li.clientWidth};
})"""


def _read(pw_browser, url, size):
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": size[0], "height": size[1]},
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(url + "/?ui_mock=1#user-builds",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.querySelectorAll('#ub-build-list .ub-build-row')"
            ".length >= 5",
            timeout=10_000,
        )
        page.evaluate(_SETTLE)
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, f"page errors at {size}: {errors[:3]}"
    return got


@pytest.fixture(scope="module")
def shots(mock_server, pw_browser):
    mock_server._store["data"] = {}
    return {s: _read(pw_browser, mock_server.url, s) for s in _VPS}


@pytest.mark.parametrize("size", _VPS, ids=_IDS)
def test_every_label_and_sub_line_shows_whole(shots, size):
    rows = shots[size]
    assert [r["lab"]["text"] for r in rows] == _LABELS, rows
    for r in rows:
        for part in ("lab", "sub"):
            p = r[part]
            assert p["text"].strip(), (size, part, r)
            assert p["sw"] <= p["cw"] + 1, (size, part, p)
            assert p["sh"] <= p["ch"] + 1, (size, part, p)
            assert p["inRow"], (size, part, p)
        assert r["rowSw"] <= r["rowCw"] + 1, (size, r)


@pytest.mark.parametrize("size", _VPS, ids=_IDS)
def test_type_is_kept(shots, size):
    for r in shots[size]:
        assert (r["lab"]["fs"], r["lab"]["fw"]) == (22, 800), (size, r)
        assert r["sub"]["fs"] == 18, (size, r)


@pytest.mark.parametrize("size", _VPS, ids=_IDS)
def test_wrap_is_a_few_lines_not_a_letter_column(shots, size):
    for r in shots[size]:
        cap = 8 if r["lab"]["text"] == _LONG else 2
        assert r["lab"]["lines"] <= cap, (size, r)
        assert r["lab"]["cw"] >= 150 and r["sub"]["cw"] >= 150, (size, r)
        assert r["sub"]["lines"] <= 4, (size, r)


def test_baseline_keeps_one_line_each(shots):
    for r in shots[(1920, 920)]:
        assert r["lab"]["lines"] == 1 and r["sub"]["lines"] == 1, r
