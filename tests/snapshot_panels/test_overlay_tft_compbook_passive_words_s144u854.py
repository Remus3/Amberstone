"""
tests/snapshot_panels/test_overlay_tft_compbook_passive_words_s144u854.py
S144-U-854 (s144 uiux): the in-game TFT Comp Book PASSIVE pick card and
PASSIVE brief rows say each comp's source in words to a screen reader,
"from past lobbies", never the badge code. The ACTIVE rows got their
words in S144-U-853; this is the PASSIVE half of that row.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft&overlay=1,
1920x1080, the overlay PASSIVE, web/data/ui_mock/tft_compbook.json), from
the planner widget's accessibility tree (Playwright aria_snapshot):
  - the brief read "Comp Book - 7 comps PINNED Ahri line (own games)
    OWN-HISTORY INFERRED KDA 4 + Arcanist 2 CLUSTER Bodyguard 4 + ...";
  - the pick card read "Bodyguard 4 + Arcanist 2 CLUSTER 9 games, avg
    place 3.9 ..." and "KDA 6 UNTESTED INFERRED Carry ...".
The badges are plain spans (not focus stops), so browse mode reads their
text, the code. The INFERRED badge's aria-label never reached the tree:
a name on a generic span is not read.

THE FIX. Both badges are aria-hidden (the eye still reads the code) and a
1x1 clipped words span says "<source in words>[, inferred]" with the
ACTIVE rows' own glosses (overlay_tft_comps.js SOURCE_WORDS, the dashboard
twin's tft_comps.js SOURCE_GLOSS). On the card it sits between the label
and the sample (the ACTIVE row name's order); on a brief row it follows
the label.

WHAT IS MEASURED (headless Chromium, the painted PASSIVE card and brief):
  - the planner's accessibility tree holds each painted comp's source
    words and "inferred" exactly for the inferred comps, and no source
    code and no INFERRED badge text (anchor: every source is painted
    across the runs, so the words loop is not vacuous);
  - the visible badges still read the code (the eye's text is unchanged);
  - each words span is out of flow and clipped (1x1, position absolute),
    so it moves no painted box.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_BOOK = json.loads((_REPO / "web/data/ui_mock/tft_compbook.json").read_text(encoding="utf-8"))
_PLANNER = ".ovx-widget[data-ovx-id='w-tft-planner']"

# source code -> the words a screen reader hears (S144-U-853 SOURCE_WORDS)
_WORDS = {
    "PINNED": "pinned by you",
    "OWN-HISTORY": "from your own games",
    "CLUSTER": "from past lobbies",
    "UNTESTED": "from set data, not played yet",
}
_CODE = re.compile(r"\b(PINNED|OWN-HISTORY|CLUSTER|UNTESTED|INFERRED)\b")
_COMPS = {c["comp_id"]: c for c in _BOOK["book"]["comps"]}
# one pick per source, an inferred one among them; None = the brief
_PICKS = ["op-ahri-line", "c-5d21e8a0b4", "l-a41c09d7e2", "s-7c5e90b2f1", None]

# Anchors: the picks cover every source and both inferred states.
assert {_COMPS[p]["source_label"] for p in _PICKS if p} == set(_WORDS)
assert {bool(_COMPS[p].get("inferred")) for p in _PICKS if p} == {True, False}

_READ = """(sel) => {
  const w = document.querySelector(sel);
  const vis = (e) => !!e.offsetParent;
  const shown = (scope) => [...scope.querySelectorAll('.ovc-badge')].filter(vis)
    .map((b) => ({text: b.textContent, src: b.getAttribute('data-src'),
      inf: b.classList.contains('ovc-inf')}));
  const card = w.querySelector('.ovc-card');
  const out = {card: null, brief: [], sr: []};
  if (vis(card)) {
    out.card = {label: card.querySelector('.ovc-label').textContent, badges: shown(card)};
  }
  for (const row of w.querySelectorAll('.ovc-brief-row')) {
    if (!vis(row)) continue;
    out.brief.push({label: row.querySelector('.ovc-label').textContent, badges: shown(row)});
  }
  for (const s of w.querySelectorAll('.ovc-sr')) {
    const cs = getComputedStyle(s), r = s.getBoundingClientRect();
    if (s.closest('[hidden]')) continue;
    out.sr.push({rest: s.classList.contains('ovc-rest'), text: s.textContent, pos: cs.position, w: r.width, h: r.height});
  }
  return out;
}"""


def _paint(mock_server, pw_browser, pick):
    book = json.loads(json.dumps(_BOOK))
    book["book"]["selected_comp_id"] = pick
    errors: list[str] = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 1080})
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route(
            "**/data/ui_mock/tft_compbook.json",
            lambda route: route.fulfill(status=200, content_type="application/json",
                                        body=json.dumps(book)),
        )
        page.goto(mock_server.url + "/?ui_mock=1&mode=tft&overlay=1",
                  wait_until="domcontentloaded", timeout=15_000)
        want = ".ovc-card" if pick else ".ovc-brief-row"
        page.wait_for_function(
            "([sel, want]) => { const w = document.querySelector(sel);"
            " const n = w && !w.hidden && w.querySelector(want);"
            " return !!n && !!n.offsetParent; }",
            arg=[_PLANNER, want], timeout=10_000)
        page.wait_for_timeout(120)
        got = page.evaluate(_READ, _PLANNER)
        got["ax"] = page.locator(_PLANNER).aria_snapshot()
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    return {p: _paint(mock_server, pw_browser, p) for p in _PICKS}


def _shown_comps(got):
    """(label, source code, inferred) for every comp the surface paints."""
    out = []
    for slot in ([got["card"]] if got["card"] else []) + got["brief"]:
        src = [b["src"] for b in slot["badges"] if not b["inf"]]
        inf = any(b["inf"] for b in slot["badges"])
        assert len(src) == 1, slot
        out.append((slot["label"], src[0], inf))
    return out


def test_every_source_is_painted_passive(painted):
    seen = {src for got in painted.values() for _, src, _ in _shown_comps(got)}
    assert seen == set(_WORDS), seen
    assert painted[None]["card"] is None and len(painted[None]["brief"]) == 3
    for p in _PICKS[:-1]:
        assert painted[p]["card"] and painted[p]["card"]["label"] == _COMPS[p]["label"]


@pytest.mark.parametrize("pick", _PICKS, ids=[p or "brief" for p in _PICKS])
def test_screen_reader_hears_words_not_the_code(pick, painted):
    got = painted[pick]
    ax = got["ax"]
    assert not _CODE.search(ax), ax
    for label, src, _inf in _shown_comps(got):
        assert label in ax, (label, ax)
        assert _WORDS[src] in ax, (src, ax)
    infs = [inf for _, _, inf in _shown_comps(got)]
    assert ax.count("inferred") == sum(infs), ax


@pytest.mark.parametrize("pick", _PICKS, ids=[p or "brief" for p in _PICKS])
def test_eye_still_reads_the_code_and_words_move_no_box(pick, painted):
    got = painted[pick]
    comps = _shown_comps(got)
    for slot in ([got["card"]] if got["card"] else []) + got["brief"]:
        for b in slot["badges"]:
            assert b["text"] == ("INFERRED" if b["inf"] else b["src"]), b
    # S144-U-1017: a name line that drops names speaks them from its own span
    words = [s for s in got["sr"] if not s["rest"]]
    assert len(words) == len(comps), got["sr"]
    for (_, src, inf), s in zip(comps, words):
        assert s["text"] == _WORDS[src] + (", inferred" if inf else ""), s
    for s in got["sr"]:
        assert s["pos"] == "absolute" and s["w"] <= 1 and s["h"] <= 1, s
