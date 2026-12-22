"""
tests/snapshot_panels/test_build_recipe_pip_s144u603.py
S144-U-603 (s144 uiux): the Daemon Slayer row's recipe count reads at the
type floor, clear of the build-plan state band.

THE DEFECT. web/js/panels/active_match.js _dsIcon (WP-B3) paints the count
of a planned item's owned recipe components ("1/2") as .bm-pip in the
icon's top-right corner, and a 14 px conic ring (.bm-ring) at the icon's
bottom centre. .bm-pip was `font-size: 9px` (web/css/panels/build_module.css),
under --fs-xs (web/css/tokens.css, 16 px) with no documented exception
(S144-U-602 FUTURE (b)), on a 0.75 black backing that holds --text-faint at
under 4.5:1 over a white icon pixel. The count lands on exactly the icons a
state band also marks (a partial item is one with components owned), and the
S144-U-602 band is centred on the 44 px icon (y 10-34), so a 16 px count in
the corner (y 0-20) would cover the band word's right end, and the ring
(y 28-42) already sits on the band's lower edge.

THE FIX. A cell with a count is laid out in two rows inside the 44 px icon:
the state band on the top row and the progress row (ring left, count right)
on the bottom row. The count reads at --fs-xs in the ring's cyan on a 0.8
backing; the icon's accessible name carries "<n> of <m> components owned".
A cell with no count keeps the centred band (S144-U-602).

Headless: the sr ui_mock fixture with the active player owning B. F. Sword
(1038) and Last Whisper (3035) next to their real inventory, the DDragon
recipes of the five coach picks (data/meta/ddragon_items.json `from`), and
/api/build-plan live[] marking the picks next / swap / partial / future.
Expected counts: Infinity Edge 1/3 (next), Phantom Dancer none (swap), Lord
Dominik's Regards 1/2 (partial), Bloodthirster 1/3 (future), Rapid
Firecannon none.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._repaint_clock import RepaintClock
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_overlay_build_grown_fit import (
    _BUILD_PLAN,
    _DS_PREVIEW,
)

_REPO = Path(__file__).resolve().parents[2]
_JS = _REPO / "web" / "js" / "panels" / "active_match.js"
_FIXTURE = _REPO / "web" / "data" / "ui_mock" / "active_match_sr.json"
_SHEET = "*, *::before, *::after { transition: none !important; }"

# The sr fixture's coach picks are 3031, 3046, 3036, 3072, 3094 (none owned).
_PLAN = dict(_BUILD_PLAN)
_PLAN["live"] = [
    {"item_id": "3031", "item_name": "", "state": "next", "order_idx": 3,
     "component_pips": 0},
    {"item_id": "3046", "item_name": "", "state": "swap", "order_idx": 4,
     "component_pips": 0, "swap_from": "3006"},
    {"item_id": "3036", "item_name": "", "state": "partial", "order_idx": 5,
     "component_pips": 0},
    {"item_id": "3072", "item_name": "", "state": "future", "order_idx": 6,
     "component_pips": 0},
]

# DDragon `from` of the picks and the two owned components (real recipes,
# data/meta/ddragon_items.json).
_ITEMS = {"type": "item", "data": {
    "3031": {"name": "Infinity Edge", "from": ["1038", "1037", "1018"]},
    "3046": {"name": "Phantom Dancer", "from": ["1042", "3086", "1042"]},
    "3036": {"name": "Lord Dominik's Regards", "from": ["3035", "6670"]},
    "3072": {"name": "Bloodthirster", "from": ["1038", "1037", "1053"]},
    "3094": {"name": "Rapid Firecannon", "from": ["3086", "3144"]},
    "1038": {"name": "B. F. Sword"},
    "3035": {"name": "Last Whisper", "from": ["1036", "1036"]},
}}

# (band word, count, accessible-name count) per cell.
_EXPECT = [("NEXT", "1/3", "1 of 3 components owned"),
           ("SWAP", None, None),
           ("PART", "1/2", "1 of 2 components owned"),
           (None, "1/3", "1 of 3 components owned"),
           (None, None, None)]


def _fixture_body():
    # Every inventory channel of the fixture gains the two components: the
    # server id list (owned_item_ids, the one _amLiveclientOwnedIds reads
    # first), the name lists and the raw allPlayers row.
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    lc = data["liveclient"]
    added = (("1038", "B. F. Sword"), ("3035", "Last Whisper"))
    lc["owned_item_ids"] = list(lc["owned_item_ids"]) + [i for i, _n in added]
    lc["owned_items"] = list(lc["owned_items"]) + [n for _i, n in added]
    data["coach"]["items"] = list(data["coach"]["items"]) + [
        n for _i, n in added]
    me = lc["activePlayer"]["summonerName"]
    player = next(p for p in lc["allPlayers"] if p["summonerName"] == me)
    slot = max((i.get("slot", 0) for i in player["items"]), default=-1)
    for n, (iid, _name) in enumerate(added):
        player["items"].append({"itemID": int(iid), "slot": slot + 1 + n})
    return json.dumps(data)


# (surface, viewport, query)
_CASES = [
    ("dash", (1920, 920), "/?ui_mock=1&mode=sr#active-match"),
    ("dash", (923, 1280), "/?ui_mock=1&mode=sr#active-match"),
    ("overlay", (1920, 1080), "/?ui_mock=1&mode=sr&overlay=1"),
    ("overlay", (2560, 1440), "/?ui_mock=1&mode=sr&overlay=1&ovscale=1.333"),
]
_IDS = [f"{s}-{v[0]}x{v[1]}" for s, v, _ in _CASES]

_READ = """() => {
  const fsxs = parseFloat(getComputedStyle(document.documentElement)
    .getPropertyValue('--fs-xs')) || 0;
  const box = (r) => ({left: r.left, right: r.right, top: r.top,
                       bottom: r.bottom, width: r.width, height: r.height});
  const strip = document.querySelector('#am-build-body .bm-live .bm-strip');
  if (!strip) return null;
  const txt = (el) => {
    const rg = document.createRange();
    rg.selectNodeContents(el);
    return box(rg.getBoundingClientRect());
  };
  const cells = [...strip.children].map((c) => {
    const icon = c.querySelector('img');
    const band = c.querySelector('.bm-state');
    const pip = c.querySelector('.bm-pip');
    const ring = c.querySelector('.bm-ring');
    const out = {box: box(c.getBoundingClientRect()),
                 icon: icon ? box(icon.getBoundingClientRect()) : null,
                 aria: c.getAttribute('aria-label') || '',
                 band: null, pip: null, ring: null};
    if (band) {
      out.band = {box: box(band.getBoundingClientRect()), text_box: txt(band),
                  text: (band.textContent || '').trim(),
                  sw: band.scrollWidth, cw: band.clientWidth};
    }
    if (pip) {
      const cs = getComputedStyle(pip);
      out.pip = {box: box(pip.getBoundingClientRect()), text_box: txt(pip),
                 text: (pip.textContent || '').trim(),
                 inline: pip.getAttribute('style') || '',
                 fs: parseFloat(cs.fontSize), color: cs.color,
                 bg: cs.backgroundColor, ws: cs.whiteSpace,
                 pe: cs.pointerEvents, sw: pip.scrollWidth,
                 cw: pip.clientWidth};
    }
    if (ring) out.ring = {box: box(ring.getBoundingClientRect())};
    return out;
  });
  return {fsxs: fsxs, dropped: strip.hasAttribute('data-ovx-dropped'),
          cells: cells};
}"""


def _fulfil_with(body, status=200, ctype="application/json"):
    # Playwright calls a route handler with (route, request).
    def handler(route, _request):
        route.fulfill(status=status, content_type=ctype, body=body)
    return handler


@pytest.fixture(scope="module")
def measured():
    return {}


def _measure(mock_server, pw_browser, case):
    _surface, vp, query = case
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    clock = RepaintClock(page)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    # String-glob matchers, one call each (RM-1506).
    page.route("**/api/ds-preview", _fulfil_with(json.dumps(_DS_PREVIEW)))
    page.route("**/api/build-plan", _fulfil_with(json.dumps(_PLAN)))
    page.route("**/api/dictionary/items", _fulfil_with(json.dumps(_ITEMS)))
    page.route("**/data/ui_mock/active_match_sr.json*",
               _fulfil_with(_fixture_body()))
    try:
        page.goto(mock_server.url + query, wait_until="domcontentloaded",
                  timeout=15_000)
        # The plan and the recipes land asynchronously; wait for the SWAP
        # band and all three counts.
        clock.wait(
            """() => {
              const s = document.querySelector(
                '#am-build-body .bm-live .bm-strip');
              if (!s) return false;
              const kids = [...s.querySelectorAll(':scope > * > *')];
              return kids.some((k) => (k.textContent || '').trim() === 'SWAP')
                && s.querySelectorAll('.bm-pip').length >= 3;
            }""",
            timeout=20_000)
        page.add_style_tag(content=_SHEET)
        # The overlay layout observer re-places the field 150 ms after a render.
        page.wait_for_timeout(500)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got, "no Daemon Slayer row rendered"
    return got


def _get(measured, mock_server, pw_browser, case):
    # A failed measurement is kept too, so a red case costs one page load,
    # not one wait per test.
    if case not in measured:
        try:
            measured[case] = _measure(mock_server, pw_browser, case)
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[case] = exc
    if isinstance(measured[case], Exception):
        raise measured[case]
    return measured[case]


def _counted(got):
    out = [c for c in got["cells"] if c["pip"]]
    # Never vacuous: three cells carry a count, two of them under a band.
    assert len(out) == 3, got["cells"]
    assert sum(1 for c in out if c["band"]) == 2, got["cells"]
    return out


def _overlap(a, b, slack=0.5):
    return (min(a["right"], b["right"]) - max(a["left"], b["left"]) > slack
            and min(a["bottom"], b["bottom"]) - max(a["top"], b["top"])
            > slack)


def _rgba(s):
    nums = s[s.index("(") + 1:s.index(")")].replace("/", ",").split(",")
    vals = [float(v) for v in nums if v.strip()]
    if len(vals) == 3:
        vals.append(1.0)
    return vals


def _lum(rgb):
    def ch(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_premise_counts_and_bands_land_on_the_expected_cells(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    assert not got["dropped"], "the Daemon Slayer row was dropped"
    assert len(got["cells"]) == 5, got["cells"]
    bands = [c["band"]["text"] if c["band"] else None for c in got["cells"]]
    pips = [c["pip"]["text"] if c["pip"] else None for c in got["cells"]]
    rings = [bool(c["ring"]) for c in got["cells"]]
    assert bands == [b for b, _p, _a in _EXPECT], bands
    assert pips == [p for _b, p, _a in _EXPECT], pips
    assert rings == [p is not None for _b, p, _a in _EXPECT], rings


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_recipe_count_reads_at_the_type_floor(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    assert got["fsxs"] >= 16, got["fsxs"]
    for c in _counted(got):
        pip = c["pip"]
        assert "font-size" not in pip["inline"], pip["inline"]
        assert pip["fs"] >= got["fsxs"] - 0.01, (
            f"{case[0]} {case[1]}: {pip['text']} computes {pip['fs']}px"
            f" under --fs-xs {got['fsxs']}px")
        assert pip["ws"] == "nowrap", pip
        assert pip["sw"] <= pip["cw"], pip
        assert pip["pe"] == "none", pip


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_count_and_ring_sit_on_the_icon_inside_the_cell(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c in _counted(got):
        cell, icon = c["box"], c["icon"]
        for part in (c["pip"]["box"], c["ring"]["box"]):
            assert part["left"] >= cell["left"] - 0.5, (part, cell)
            assert part["right"] <= cell["right"] + 0.5, (part, cell)
            # On the icon, off the +Ndps line under it.
            assert part["top"] >= icon["top"] - 0.5, (part, icon)
            assert part["bottom"] <= icon["bottom"] + 0.5, (part, icon)
        assert not _overlap(c["pip"]["box"], c["ring"]["box"]), c


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_count_and_ring_leave_the_state_band_whole(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c in _counted(got):
        band = c["band"]
        if not band:
            continue
        assert band["sw"] <= band["cw"], band
        # Neither the count nor the ring paints over the band (its backing
        # spans the cell, so this also keeps the band word clear).
        assert not _overlap(c["pip"]["box"], band["box"]), (c["pip"], band)
        assert not _overlap(c["ring"]["box"], band["box"]), (c["ring"], band)
        # The band stays on the icon.
        assert band["box"]["top"] >= c["icon"]["top"] - 0.5, (band, c)
        assert band["box"]["bottom"] <= c["icon"]["bottom"] + 0.5, (band, c)


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_count_ink_holds_aa_over_a_white_icon_pixel(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c in _counted(got):
        pip = c["pip"]
        fg = _rgba(pip["color"])
        bg = _rgba(pip["bg"])
        assert fg[3] == 1.0, pip
        a = bg[3]
        comp = [bg[i] * a + 255 * (1 - a) for i in range(3)]
        lf, lb = _lum(fg), _lum(comp)
        ratio = (max(lf, lb) + 0.05) / (min(lf, lb) + 0.05)
        assert ratio >= 4.5, (
            f"{pip['text']} {pip['color']} on {pip['bg']} over white:"
            f" {ratio:.2f}:1")


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_accessible_name_carries_the_count(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c, (_b, _p, words) in zip(got["cells"], _EXPECT):
        if words:
            assert words in c["aria"], c["aria"]
        else:
            assert "components owned" not in c["aria"], c["aria"]


def test_source_no_sub_floor_recipe_count():
    css = (_REPO / "web" / "css" / "panels" / "build_module.css").read_text(
        encoding="utf-8")
    start = css.index(".bm-pip {")
    rule = css[start:css.index("}", start)]
    assert "9px" not in rule, rule
    assert "var(--fs-xs)" in rule, rule
