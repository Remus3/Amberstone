"""
tests/snapshot_panels/test_home_recent_card_names_whole.py
S144-U-310 (s144 uiux): the Home RECENT card (#home-recent-list
.home-recent-card, built by web/js/main.js _homeRenderRecent, styled in
web/css/panels/home.css) shows the whole champion name and the whole meta
line at every window size.

MEASURED headless before the fix (/?ui_mock=1&mode=sr#home): the one-row
card holds 6 + 44 + 200 + 116 + 44 px of fixed tracks plus five gaps, so its
name column is the card width minus 484 px. Above 1200 wide Home is two
columns and the card is 484 - 783 px, so the name column was 0 px at 1201 and
1240 (every champion name and mode label invisible), 43 px at 1280 (the
fixture's "Kai'Sa" cut 28 px, "RANKED SOLO" 66 px) and 129 px at 1366;
long rows were cut up to 1440 and again at 721 - 850. The card title carries
the meta (HOME round-2 M4) but never the champion name, so a cut name could
not be read at all. Per-size widths: the S144-U-310 ruling in
docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md.

RULING: under a 760 px card (container query on the list) the card takes the
two-row layout the 720 px block already used (name + meta beside the
portrait, grade on the right; items and KDA on a second row), and the name
and meta wrap there. At 760 px and up (1920, 1536, the 923 companion) the
authored one-row card is unchanged.

The "long" state is synthetic: three rows with the longest strings the
builder writes (dashboard/builders_home.py: mode + mode_subtype, two-digit
minutes, a CS rate) and two long champion display names. No game data.

S144-U-1051: the same holds with the reader's own wider text spacing (WCAG
1.4.12). There the one-row card's meta line wraps instead of ending in "...",
and a long KDA no longer runs into the grade badge.
"""
import json
import sys
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_user_builds_names_whole_s144u1050 import _SPACING

_VPS = [(1920, 920), (1680, 900), (1536, 864), (1440, 900), (1366, 768),
        (1280, 720), (1240, 800), (1201, 800), (1100, 800), (923, 1280),
        (850, 900), (721, 900), (720, 900), (440, 800), (380, 800)]
_IDS = [f"{w}x{h}" for w, h in _VPS]
_STATES = ["served", "long"]
_SHEET = ("*, *::before, *::after { transition: none !important;"
          " animation: none !important; }")
_TWO_ROW_BELOW = 760

_HOME = json.loads((Path(__file__).resolve().parents[2]
                    / "web" / "data" / "ui_mock" / "home.json").read_text(encoding="utf-8"))
_LONG = dict(_HOME)
_LONG["recent"] = [
    {"champion": "Nunu & Willump", "mode": "ARAM", "mode_subtype": "Mayhem",
     "kda": "14/11/20", "grade": "S",
     "items": [3094, 3006, 3144, 3072, 3046, 3158],
     "timestamp": "2026-01-01 21:42:10", "duration_s": 1925, "cs": 212,
     "cs_per_min": 6.6, "win": True},
    {"champion": "Aurelion Sol", "mode": "Ranked Solo", "mode_subtype": None,
     "kda": "9/4/11", "grade": "A", "items": [3006],
     "timestamp": "2026-01-01 20:55:00", "duration_s": 2410, "cs": 260,
     "cs_per_min": 6.5, "win": False},
    {"champion": "Kai'Sa", "mode": "Arena", "mode_subtype": None,
     "kda": "4/3/13", "grade": "B", "items": [],
     "timestamp": "2026-01-01 20:18:00", "duration_s": 1200, "cs": 0,
     "cs_per_min": 0.0, "win": None},
]

_READ = """() => {
  const box = (e) => e.getBoundingClientRect();
  const root = getComputedStyle(document.documentElement);
  const tok = (n) => parseFloat(root.getPropertyValue(n));
  const part = (e) => {
    const r = box(e);
    return {text: e.textContent, cutX: e.scrollWidth - e.clientWidth,
            cutY: e.scrollHeight - e.clientHeight,
            left: r.left, right: r.right, top: r.top, bottom: r.bottom,
            w: r.width, h: r.height,
            fs: parseFloat(getComputedStyle(e).fontSize)};
  };
  const cards = [...document.querySelectorAll(
    '#home-recent-list .home-recent-card')].map((c) => ({
      card: part(c),
      champ: part(c.querySelector('.home-recent-champ')),
      meta: part(c.querySelector('.home-recent-meta')),
      img: part(c.querySelector('.home-recent-img')),
      items: part(c.querySelector('.home-recent-items')),
      kda: part(c.querySelector('.home-recent-kda')),
      grade: part(c.querySelector('.home-recent-grade-badge')),
    }));
  return {cards, hit: tok('--hit-min'), fsMd: tok('--fs-md'),
          fsSm: tok('--fs-sm'),
          pageOverflow: document.documentElement.scrollWidth - innerWidth};
}"""


def _measure(mock_server, pw_browser, vp, state, spacing=""):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if state == "long":
        page.route("**/data/ui_mock/home.json", lambda r: r.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(_LONG)))
    want = _LONG["recent"][0]["champion"] if state == "long" else (
        _HOME["recent"][0]["champion"])
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(want) => { const c = document.querySelector("
            "'#home-recent-list .home-recent-champ');"
            " return !!c && c.textContent === want; }",
            arg=want, timeout=10_000)
        page.add_style_tag(content=_SHEET + spacing)
        page.evaluate("() => document.fonts.ready")
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, vp, state, spacing=""):
    key = (vp, state, spacing)
    if key not in measured:
        measured[key] = _measure(mock_server, pw_browser, vp, state, spacing)
    return measured[key]


def _inside(inner, outer):
    return (inner["left"] >= outer["left"] - 0.5
            and inner["right"] <= outer["right"] + 0.5
            and inner["top"] >= outer["top"] - 0.5
            and inner["bottom"] <= outer["bottom"] + 0.5)


@pytest.mark.parametrize("state", _STATES)
@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_recent_card_name_and_meta_are_whole(measured, mock_server,
                                             pw_browser, vp, state):
    got = _get(measured, mock_server, pw_browser, vp, state)
    # Anchor: three cards painted with the expected names (an empty read
    # would pass every loop below).
    names = [c["champ"]["text"] for c in got["cards"]]
    src = _LONG if state == "long" else _HOME
    assert names == [r["champion"] for r in src["recent"][:3]], names
    for c in got["cards"]:
        for key in ("champ", "meta"):
            p = c[key]
            if key == "meta" and not p["text"]:
                continue
            assert p["w"] > 0 and p["h"] > 0, (vp, state, key, p)
            assert p["cutX"] <= 0 and p["cutY"] <= 0, (vp, state, key, p)
            assert _inside(p, c["card"]), (vp, state, key, p, c["card"])
    assert got["pageOverflow"] <= 0, got["pageOverflow"]


@pytest.mark.parametrize("state", _STATES)
@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_recent_card_layout_follows_its_width(measured, mock_server,
                                              pw_browser, vp, state):
    # STRUCTURE / HIT-TARGETS / TYPOGRAPHY: one row at a 760 px card and
    # up, two rows under it (items and KDA below the name block, the grade
    # beside the name); every card keeps the --hit-min floor; the name and
    # meta stay on their --fs-md / --fs-sm tokens.
    got = _get(measured, mock_server, pw_browser, vp, state)
    assert got["cards"], (vp, state)
    for c in got["cards"]:
        card, champ, meta = c["card"], c["champ"], c["meta"]
        name_bottom = max(champ["bottom"], meta["bottom"])
        if card["w"] >= _TWO_ROW_BELOW:
            assert c["kda"]["top"] < name_bottom, (vp, state, c)
            assert champ["right"] <= c["items"]["left"] + 0.5, (vp, state)
        else:
            assert c["kda"]["top"] >= name_bottom - 0.5, (vp, state, c)
            assert c["items"]["top"] >= name_bottom - 0.5, (vp, state, c)
            assert c["grade"]["top"] < name_bottom, (vp, state, c)
            assert champ["right"] <= c["grade"]["left"] + 0.5, (vp, state)
        assert champ["left"] >= c["img"]["right"], (vp, state, c)
        assert card["h"] >= got["hit"] - 0.5, (vp, state, card)
        assert champ["fs"] == got["fsMd"], (champ["fs"], got["fsMd"])
        assert meta["fs"] == got["fsSm"], (meta["fs"], got["fsSm"])
    # The authored desktop and companion cards are untouched: one row,
    # 65 px tall with the served fixture on Windows. S144-U-658: the served
    # rows now carry the builder's duration_s / cs / cs_per_min, so the meta
    # line joins "ARAM Classic", "20m" and "1.5/min" with U+00B7 dots; the
    # RM-1078 stub font maps only U+0020..U+007E, so the host's fallback face
    # draws the dots and sets the line (22 -> 24 px on Windows, the card
    # 63 -> 65). As with RM-1657, only Windows pins the number; every host
    # pins one height for all three cards.
    if state == "served" and vp in ((1920, 920), (1536, 864), (923, 1280)):
        hs = [round(c["card"]["h"]) for c in got["cards"]]
        assert len(set(hs)) == 1, (vp, hs)
        if sys.platform == "win32":
            assert hs == [65] * 3, (vp, [c["card"]["h"] for c in got["cards"]])


@pytest.mark.parametrize("state", _STATES)
@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_recent_card_is_whole_with_wide_text_spacing(measured, mock_server,
                                                     pw_browser, vp, state):
    got = _get(measured, mock_server, pw_browser, vp, state, _SPACING)
    src = _LONG if state == "long" else _HOME
    assert [c["champ"]["text"] for c in got["cards"]] == [
        r["champion"] for r in src["recent"][:3]]
    bad = []
    for c in got["cards"]:
        parts = [k for k in ("img", "champ", "meta", "items", "kda", "grade")
                 if c[k]["w"] > 0]
        assert {"champ", "meta", "kda", "grade"} <= set(parts), c
        for i, k in enumerate(parts):
            p = c[k]
            if k in ("champ", "meta", "kda", "grade") and (
                    p["cutX"] > 0 or p["cutY"] > 0):
                bad.append((c["champ"]["text"], k, "cut", p["cutX"], p["cutY"]))
            if not _inside(p, c["card"]):
                bad.append((c["champ"]["text"], k, "leaves the card"))
            for o in parts[i + 1:]:
                q = c[o]
                if (p["left"] < q["right"] - 0.5 and q["left"] < p["right"] - 0.5
                        and p["top"] < q["bottom"] - 0.5
                        and q["top"] < p["bottom"] - 0.5):
                    bad.append((c["champ"]["text"], k, "over", o))
    assert not bad, bad


@pytest.mark.parametrize("state", _STATES)
@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_one_row_card_keeps_a_one_line_meta(measured, mock_server,
                                            pw_browser, vp, state):
    # HOME round-2 (M4): the one-row card's meta is one line at normal spacing.
    got = _get(measured, mock_server, pw_browser, vp, state)
    for c in got["cards"]:
        if c["card"]["w"] >= _TWO_ROW_BELOW:
            assert c["meta"]["h"] < 2 * c["meta"]["fs"], (vp, state, c["meta"])
