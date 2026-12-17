"""
tests/snapshot_panels/test_lobby_top8_card_width_reflow_s144u804.py
A MY TOP 8 row cuts no rank, games or role value, and no ui_mock fixture
name, at any desktop window size; when the MY TOP 8 card itself is too
narrow for the one-line row it takes the two-line row the 840 px reflow
already uses (session 144, lane uiux, S144-U-804).

MEASURED at HEAD in headless Chromium, /?ui_mock=1#lobby (the lobby.json
fixture: 7 MY TOP 8 rows). The Lobby is two columns above 1200 px, so the
MY TOP 8 list is 882 px wide at 1920x920 but 722 at 1600x900, 584 at
1440x900, 510 at 1366x768 and 424 at 1280x720, while the row kept its one
nine-track line (fr tracks with no minimum) and its cells clip:
- the rank pill (141 px for "PLATINUM II 77 LP") was cut in a 126 px rank
  cell at 1600x900 and a 90 px one at 1440x900, with no ellipsis and no
  title, so "PLATINUM II 7" read as a different rank;
- at 1366x768 "142 G" sat in a 35 px games cell and "FILL" in a 29 px
  role cell; at 1280x720 every games, role and rank value was cut and so
  was every name but one (CarryHarder 56 of 89 px);
- 1920x920, 1100x800 and 900x800 cut nothing (one column below 1200).
The 840 px reflow (RM-1776, test_lobby_mains_top8_narrow_reflow.py) is a
VIEWPORT query, so it never saw a narrow CARD in a wide window.

Rule pinned here, by layout value (a grep sees none):
- the enumeration is anchored: 7 filled rows each with a name, games,
  role, rank and tag, so an empty list cannot pass;
- no games, role or rank content (the pill, or the unranked line) leaves
  its cell, and no row scrolls sideways;
- every fixture name shows whole; a 16-character name keeps at least 6em
  or its whole text, the tag text at least 4em or its whole text;
- where the list is narrower than the one-line row needs, the row is two
  lines: name, games, role and rank on the first, the tag and the dot,
  invite, reorder and remove controls on the second, at the row's right
  edge; the search row's add button stays under the invite buttons;
- the centre of every name, games, role and rank cell belongs to that
  cell (no control band covers it), and every invite / up / down /
  remove control owns its own centre;
- at 1920x920 the row stays one 30 px line (S144-U-801's pitch).
Synthetic Riot IDs only (RM-906).
"""
import copy
import json
import pathlib

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VPS = [(1920, 920), (1600, 900), (1440, 900), (1366, 768), (1280, 720),
        (1100, 800), (842, 900)]
_IDS = [f"{w}x{h}" for w, h in _VPS]
_FIXTURE = pathlib.Path(__file__).resolve().parents[2] / "web" / "data" \
    / "ui_mock" / "lobby.json"
_FIXTURE_NAMES = ["FrenLuvr", "Brawler", "SmurfLord", "WardBot",
                  "CarryHarder", "SkillIssue", "NoobieMcGee"]
_LONG_NAME = "WWWWWWWWWWWWWWWW"

_SETTLE = (
    "document.fonts.ready.then(() => new Promise((ok) =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok))))"
)

_READ_JS = r"""
() => {
  const box = (el) => {
    const r = el.getBoundingClientRect();
    return {l: r.left, r: r.right, t: r.top, b: r.bottom,
            w: r.width, h: r.height};
  };
  const contentBox = (el) => {
    const range = document.createRange();
    range.selectNodeContents(el);
    const rs = Array.from(range.getClientRects()).filter((x) => x.width > 0);
    if (!rs.length) return null;
    return {l: Math.min(...rs.map((x) => x.left)),
            r: Math.max(...rs.map((x) => x.right))};
  };
  const owns = (el, x, y) => {
    const h = document.elementFromPoint(x, y);
    return !!(h && (h === el || el.contains(h)));
  };
  const ownsCentre = (el) => {
    const r = el.getBoundingClientRect();
    return owns(el, r.left + r.width / 2, r.top + r.height / 2);
  };
  const list = document.getElementById("lv-top8-list");
  const rows = [];
  list.querySelectorAll(".lv-top8-row:not(.is-placeholder)").forEach((li) => {
    // elementFromPoint sees only the viewport: bring the row into it
    // first, then read every box of this row at that one scroll.
    li.scrollIntoView({block: "center", inline: "nearest"});
    const cs = getComputedStyle(li);
    const pl = parseFloat(cs.paddingLeft) + parseFloat(cs.borderLeftWidth);
    const pr = parseFloat(cs.paddingRight) + parseFloat(cs.borderRightWidth);
    const lr = li.getBoundingClientRect();
    const cells = {};
    for (const k of ["name", "games", "role", "rank", "tag"]) {
      const el = li.querySelector(".lv-top8-" + k);
      if (!el) { cells[k] = null; continue; }
      const inner = k === "tag" ? el.querySelector(".lv-top8-tag-text") : el;
      const fs = parseFloat(getComputedStyle(inner).fontSize);
      cells[k] = Object.assign(box(el), {
        text: el.textContent.trim(),
        sw: inner.scrollWidth, cw: inner.clientWidth, em: fs,
        content: contentBox(el), ownsCentre: ownsCentre(el),
      });
    }
    const ctl = {
      dot: li.querySelector(".lv-top8-dot"),
      invite: li.querySelector('.lv-member-action[data-action="invite"]'),
      up: li.querySelector('.lv-top8-reorder-btn[data-action="up"]'),
      down: li.querySelector('.lv-top8-reorder-btn[data-action="down"]'),
      remove: li.querySelector('.lv-member-action[data-action="remove"]'),
    };
    const ctlBox = {};
    for (const [k, el] of Object.entries(ctl)) {
      ctlBox[k] = el ? Object.assign(box(el), {
        ownsCentre: k === "dot" ? null : ownsCentre(el),
      }) : null;
    }
    rows.push({
      cells, ctl: ctlBox,
      row: box(li), innerR: lr.right - pr, innerL: lr.left + pl,
      sw: li.scrollWidth, cw: li.clientWidth,
    });
  });
  // the add button is compared on x only, so its scroll does not matter
  const add = document.getElementById("lv-top8-search-add");
  return {listW: list.getBoundingClientRect().width, rows,
          add: add ? box(add) : null};
}
"""


def _payload(long):
    fx = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    if long:
        fx = copy.deepcopy(fx)
        top8 = fx["top8"]
        top8[2]["rank"] = {"tier": "GRANDMASTER", "division": "I", "lp": 1034}
        top8[4]["riot_id"] = _LONG_NAME + "#NA1"
        top8[4]["summoner_name"] = _LONG_NAME
    return fx


def _read(pw_browser, url, size, long):
    body = json.dumps(_payload(long))
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": size[0], "height": size[1]},
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.route("**/data/ui_mock/lobby.json", lambda r: r.fulfill(
        status=200, content_type="application/json", body=body))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(url + "/?ui_mock=1#lobby", wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.view === 'lobby' && document"
            ".querySelectorAll('#lv-top8-list"
            " .lv-top8-row:not(.is-placeholder)').length >= 7",
            timeout=10_000,
        )
        page.evaluate(_SETTLE)
        got = page.evaluate(_READ_JS)
    finally:
        ctx.close()
    assert not errors, f"page errors at {size}: {errors[:3]}"
    return got


@pytest.fixture(scope="module")
def shots(mock_server, pw_browser):
    mock_server._store["data"] = {}
    return {(s, lng): _read(pw_browser, mock_server.url, s, lng)
            for s in _VPS for lng in (False, True)}


_BOTH = pytest.mark.parametrize("long", [False, True],
                                ids=("fixture", "long"))
_SIZES = pytest.mark.parametrize("size", _VPS, ids=_IDS)


@_BOTH
@_SIZES
def test_rows_are_present(shots, size, long):
    rows = shots[(size, long)]["rows"]
    assert len(rows) == 7, rows
    names = [r["cells"]["name"]["text"] for r in rows]
    want = list(_FIXTURE_NAMES)
    if long:
        want[4] = _LONG_NAME
    assert names == want, names
    for r in rows:
        for k in ("name", "games", "role", "rank", "tag"):
            assert r["cells"][k] is not None, (k, r)
        for k in ("dot", "invite", "up", "down", "remove"):
            assert r["ctl"][k] is not None, (k, r)


@_BOTH
@_SIZES
def test_games_role_and_rank_are_never_cut(shots, size, long):
    bad = []
    for r in shots[(size, long)]["rows"]:
        assert r["sw"] <= r["cw"] + 1, (size, r["row"], r["sw"], r["cw"])
        for k in ("games", "role", "rank"):
            c = r["cells"][k]
            got = c["content"]
            assert got is not None, (size, k, c)
            if got["l"] < c["l"] - 0.5 or got["r"] > c["r"] + 0.5:
                bad.append((k, c["text"], round(c["w"], 1),
                            round(got["r"] - got["l"], 1)))
    assert bad == [], (size, bad)


@_SIZES
def test_every_fixture_name_shows_whole(shots, size):
    bad = [(r["cells"]["name"]["text"], r["cells"]["name"]["sw"],
            r["cells"]["name"]["cw"])
           for r in shots[(size, False)]["rows"]
           if r["cells"]["name"]["sw"] > r["cells"]["name"]["cw"] + 1]
    assert bad == [], (size, bad)


@_BOTH
@_SIZES
def test_long_name_and_tag_keep_a_readable_width(shots, size, long):
    for r in shots[(size, long)]["rows"]:
        n, t = r["cells"]["name"], r["cells"]["tag"]
        assert n["w"] + 0.5 >= min(n["sw"], 6 * n["em"]), (size, n)
        assert t["cw"] + 0.5 >= min(t["sw"], 4 * t["em"]), (size, t)


@_BOTH
@_SIZES
def test_controls_share_one_line_at_the_right_edge(shots, size, long):
    got = shots[(size, long)]
    for r in got["rows"]:
        c = r["ctl"]
        mids = [c[k]["t"] + c[k]["h"] / 2
                for k in ("dot", "invite", "up", "remove")]
        assert max(mids) - min(mids) < 1.5, (size, c)
        assert abs(c["remove"]["r"] - r["innerR"]) <= 5, (size, r)
        inv = c["invite"]
        add = got["add"]
        assert abs((inv["l"] + inv["r"]) / 2 - (add["l"] + add["r"]) / 2) \
            < 1, (size, inv, add)


@_BOTH
@_SIZES
def test_two_line_row_puts_the_tag_under_the_name(shots, size, long):
    got = shots[(size, long)]
    for r in got["rows"]:
        n, g, ro, rk, t = (r["cells"][k] for k in
                           ("name", "games", "role", "rank", "tag"))
        one_line = abs(n["t"] - t["t"]) < 1
        if one_line:
            # one line holds only while every value above fits (the other
            # tests); then the whole row shares one centre line
            mids = [x["t"] + x["h"] / 2 for x in (n, g, ro, rk, t)]
            assert max(mids) - min(mids) < 1.5, (size, r)
            continue
        assert abs(n["t"] - g["t"]) < 1 and abs(n["t"] - ro["t"]) < 1, \
            (size, n, g, ro)
        assert t["t"] >= n["b"] - 0.5, (size, n, t)
        assert t["t"] >= rk["b"] - 0.5, (size, rk, t)


@_BOTH
@_SIZES
def test_no_control_band_takes_a_value_centre(shots, size, long):
    bad = []
    for i, r in enumerate(shots[(size, long)]["rows"]):
        for k in ("name", "games", "role", "rank"):
            if not r["cells"][k]["ownsCentre"]:
                bad.append((i, k))
        for k in ("invite", "up", "down", "remove"):
            if not r["ctl"][k]["ownsCentre"]:
                bad.append((i, k))
    assert bad == [], (size, bad)


def test_baseline_row_stays_one_30px_line(shots):
    for lng in (False, True):
        for r in shots[((1920, 920), lng)]["rows"]:
            n, t = r["cells"]["name"], r["cells"]["tag"]
            assert abs(n["t"] - t["t"]) < 1, r
            assert r["row"]["h"] <= 30.5, r["row"]


def test_a_narrow_card_takes_the_two_line_row(shots):
    """Anchor: the narrow-card branch is exercised, not just tolerated."""
    for size in ((1440, 900), (1366, 768), (1280, 720)):
        rows = shots[(size, False)]["rows"]
        n, t = rows[0]["cells"]["name"], rows[0]["cells"]["tag"]
        assert t["t"] >= n["b"] - 0.5, (size, n, t)
