"""
tests/snapshot_panels/test_tft_last_match_merged_view.py
S144-U-384 (s144 uiux): the TFT Post Game Review has a merged-record
?ui_mock=1 fixture, so a fixture view finally draws trait tiers.

WHY. web/data/ui_mock/last_match_tft.json (RM-952) is the end-of-game-only
record RC served for the game: no level, gold, rounds or set number, and
active null on every trait. So every fixture view of the card (the view,
contrast and fit tests) saw the "Traits (unit counts)" list with no chip
active or inactive - the accent border and the faint text that tell a live
trait from a dead one were drawn by no fixture and pinned by no test
(S144-U-381 FUTURE (2)). S144-U-381 reached them only by page.route.

?ui_mock=1&mode=tft_merged now loads web/data/ui_mock/last_match_tft_merged.json:
the SAME game, built by _build_tft_last_match(tft.tft_placement.merge(eog,
history)) from RC's stored end-of-game and match-history records (game_id
blanked; the payload carries no player name, puuid or match id). The history
record adds set_number 18, level 9, gold_left 2, last_round 33, a level per
lobby row and the trait tiers: 8 active, 5 inactive.

MEASURED headless at 1920x920 over six themes: no page error, the card ends
at y=907 of 920, no horizontal overflow; active chip text 14.66 - 15.69:1
and its --accent border 6.99 - 10.12:1 on the chip's resolved surface (the
opaque background under it, alpha folded), inactive chip text (--text-faint)
4.92 - 5.11:1 on the same; active vs inactive text 2.98 - 3.08:1
apart. No defect found; this file pins the state the stock fixture cannot
show.
"""
import json
from collections import Counter
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _ratio

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_STOCK = _MOCK / "last_match_tft.json"
_MERGED = _MOCK / "last_match_tft_merged.json"

_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]
_AA = 4.5
# WCAG 1.4.11: a graphical part that identifies a state reaches 3:1.
_NON_TEXT = 3.0
_SHEET = "*, *::before, *::after { transition: none !important; }"

# (name, units, active) in the record's own order.
_TRAITS = [
    ("Lunar", 3, True), ("Flora Fatalis", 2, True), ("Blossom", 3, True),
    ("Executioner", 2, True), ("Spellweaver", 2, True), ("Vanguard", 2, True),
    ("Attuned", 1, True), ("Emerald Aspect", 1, True), ("Brawler", 1, False),
    ("Defender", 1, False), ("Hunter", 1, False), ("Rapidfire", 1, False),
    ("Ravager", 1, False),
]
_FACTS = [
    ["Final HP", "0"], ["Level", "9"], ["Gold left", "2"],
    # S144-U-448: last_round 33 is the stage-round 6-1, not "33".
    ["Last round", "6-1"], ["Duration", "36:09"],
]

_READ = """async () => {
  await document.fonts.ready;
""" + _HELPERS + """
  const host = document.getElementById('lm-tft');
  const txt = (el) => (el ? el.textContent.trim() : null);
  const chips = [...host.querySelectorAll('[data-list="traits"] > .lm-tft-trait')];
  const chip = (c) => {
    const cs = getComputedStyle(c);
    const s = surface(c);
    const r = c.getBoundingClientRect();
    return {
      text: txt(c), act: c.dataset.active, label: c.getAttribute('aria-label'),
      fg: s ? over(rgba(cs.color), s) : null,
      border: s ? over(rgba(cs.borderTopColor), s) : null,
      bg: s,
      accent: s ? over(rgba(cs.getPropertyValue('--accent').trim()), s) : null,
      faint: s ? over(rgba(cs.getPropertyValue('--text-faint').trim()), s) : null,
      size: parseFloat(cs.fontSize),
      shown: c.checkVisibility() && r.width > 0 && r.height > 0,
      right: r.right,
    };
  };
  const boxes = [...host.querySelectorAll('*')]
    .filter((e) => [...e.childNodes].some(
      (n) => n.nodeType === 3 && n.textContent.trim()))
    .filter((e) => e.checkVisibility())
    .filter((e) => getComputedStyle(e).display !== 'inline')
    .map((e) => [e.className || e.tagName, e.scrollWidth - e.clientWidth]);
  const rows = host.querySelectorAll('.lm-tft-lobby > li');
  return {
    theme: document.documentElement.dataset.theme || 'hextech',
    sub: txt(host.querySelector('.lm-tft-sub')),
    heads: [...host.querySelectorAll('.lm-tft-section h3')].map(txt),
    facts: [...host.querySelectorAll('.lm-tft-fact')].map((f) => [
      txt(f.querySelector('.lm-tft-fact-label')),
      txt(f.querySelector('.lm-tft-fact-value'))]),
    hidden: host.querySelectorAll('.lm-tft-sr').length,
    chips: chips.map(chip),
    lobby: [...rows].map((li) => [li.dataset.local, txt(li)]),
    lastRowBottom: rows.length ? rows[rows.length - 1].getBoundingClientRect().bottom : null,
    hostRight: host.getBoundingClientRect().right,
    cut: boxes.filter((b) => b[1] > 0),
    boxes: boxes.length,
    vh: window.innerHeight,
    pageOverflow: document.documentElement.scrollWidth - window.innerWidth,
  };
}"""


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _render(mock_server, pw_browser, viewport, theme=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport=viewport)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    q = "/?ui_mock=1&mode=tft_merged" + (f"&theme={theme}" if theme else "")
    try:
        page.goto(mock_server.url + q + "#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => { const h = document.getElementById('lm-tft');"
            " return !!(h && !h.hidden && h.querySelector('.lm-tft-place')"
            " && h.querySelector('.lm-tft-lobby > li')); })()",
            timeout=10_000,
        )
        page.add_style_tag(content=_SHEET)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got


# -- the fixture itself ----------------------------------------------------

def test_the_merged_fixture_is_the_stock_game_with_its_history_record():
    stock, merged = _load(_STOCK)["match"], _load(_MERGED)["match"]
    # Same game: merge keeps the end-of-game boards, so board and lobby
    # units are identical, and the trait set is the same (it only adds tiers).
    assert merged["board"] == stock["board"]
    assert [p["units"] for p in merged["lobby"]] == [p["units"] for p in stock["lobby"]]
    key = lambda t: (t["name"], t["id"], t["units"])  # noqa: E731
    assert Counter(map(key, merged["traits"])) == Counter(map(key, stock["traits"]))
    for k in ("placement", "lobby_size", "hp_final", "duration_s", "queue_id",
              "set_core_name"):
        assert merged[k] == stock[k], k
    assert stock["sources"] == ["eog"] and merged["sources"] == ["eog", "history"]
    # What the history record adds, and only as merge() derives it.
    assert merged["set_number"] == 18 and stock["set_number"] is None
    for k in ("level", "gold_left", "last_round"):
        assert isinstance(merged[k], int) and stock[k] is None, k
    local = [p for p in merged["lobby"] if p["is_local"]]
    assert len(local) == 1 and local[0]["placement"] == merged["placement"]
    assert local[0]["level"] == merged["level"]
    assert all(isinstance(p["level"], int) for p in merged["lobby"])
    for t in merged["traits"]:
        assert isinstance(t["tier"], int) and t["active"] is (t["tier"] > 0), t
    assert [(t["name"], t["units"], t["active"]) for t in merged["traits"]] == _TRAITS
    # RM-906: no real id in a tracked fixture.
    assert merged["game_id"] is None and merged["id"] is None
    assert all(set(p) == {"placement", "is_local", "level", "units"}
               for p in merged["lobby"])


# -- the rendered card -----------------------------------------------------

@pytest.fixture(scope="module")
def measured():
    return {}


def _measure(mock_server, pw_browser, theme):
    """The 1920x920 render at a boot-stamped theme; also the entry
    tests/snapshot_panels/test_theme_swap_reads_settled.py runs through its
    settle probe (S144-U-387)."""
    return _render(mock_server, pw_browser, {"width": 1920, "height": 920}, theme)


def _get(measured, mock_server, pw_browser, theme):
    if theme not in measured:
        measured[theme] = _measure(mock_server, pw_browser, theme)
    return measured[theme]


def test_tft_merged_mode_renders_the_merged_record(measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, "hextech")
    assert got["sub"] == "TFT - Set 18"
    # Tiers known: the heading drops "(unit counts)".
    assert got["heads"] == ["Final board", "Traits", "Augments", "HP curve", "Lobby"]
    assert got["facts"] == _FACTS
    assert got["hidden"] == 0, "every fact is recorded: no 'not recorded' words"
    assert [(c["text"], c["act"]) for c in got["chips"]] == [
        (f"{n} {u}", "1" if a else "0") for n, u, a in _TRAITS]
    assert all(c["label"] and c["label"].startswith(c["text"].rsplit(" ", 1)[0] + ", ")
               for c in got["chips"]), [c["label"] for c in got["chips"]]
    levels = [p["level"] for p in _load(_MERGED)["match"]["lobby"]]
    assert len(got["lobby"]) == 8
    for (_local, text), lvl in zip(got["lobby"], levels):
        assert f" - L{lvl} - " in text, text
    assert [loc for loc, _ in got["lobby"]].count("1") == 1


@pytest.mark.parametrize("theme", _THEMES)
def test_active_and_inactive_chips_are_drawn_apart_in_every_theme(
        measured, mock_server, pw_browser, theme):
    got = _get(measured, mock_server, pw_browser, theme)
    assert got["theme"] == theme, f"booted on {got['theme']}, not {theme}"
    chips = got["chips"]
    act = [c for c in chips if c["act"] == "1"]
    ina = [c for c in chips if c["act"] == "0"]
    assert len(act) == 8 and len(ina) == 5
    for c in chips:
        assert c["fg"] and c["bg"], f"no opaque surface under {c['text']}"
        assert c["size"] >= 16, (c["text"], c["size"])
        r = _ratio(c["fg"], c["bg"])
        assert r >= _AA, (theme, c["text"], round(r, 2))
    for c in act:
        # The state is the --accent border; it identifies the state, so it
        # reaches the 3:1 non-text floor on the chip's resolved surface.
        assert c["border"] == c["accent"], (theme, c["text"])
        assert _ratio(c["border"], c["bg"]) >= _NON_TEXT, (theme, c["text"])
        assert c["fg"] != c["faint"], (theme, c["text"])
    for c in ina:
        assert c["fg"] == c["faint"], (theme, c["text"])
        assert c["border"] != c["accent"], (theme, c["text"])
    # Live and dead text read apart, not as one shade (measured 2.98 - 3.08).
    assert _ratio(act[0]["fg"], ina[0]["fg"]) >= 2.5, theme


@pytest.mark.parametrize("theme", _THEMES)
def test_the_merged_card_reads_whole_at_the_920_baseline(
        measured, mock_server, pw_browser, theme):
    got = _get(measured, mock_server, pw_browser, theme)
    assert got["vh"] == 920
    assert got["boxes"] >= 40, got["boxes"]
    assert not got["cut"], (theme, got["cut"])
    assert got["lastRowBottom"] <= got["vh"], (theme, got["lastRowBottom"])
    assert got["pageOverflow"] <= 0, got["pageOverflow"]


def test_the_merged_card_fits_the_923_companion_window(mock_server, pw_browser):
    got = _render(mock_server, pw_browser, {"width": 923, "height": 1280})
    assert got["boxes"] >= 40, got["boxes"]
    assert not got["cut"], got["cut"]
    assert got["pageOverflow"] <= 0, got["pageOverflow"]
    assert len(got["chips"]) == 13
    assert all(c["shown"] and c["right"] <= got["hostRight"] + 0.5
               for c in got["chips"]), got["chips"]
