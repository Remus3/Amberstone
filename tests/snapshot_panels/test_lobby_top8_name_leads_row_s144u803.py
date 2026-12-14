"""
tests/snapshot_panels/test_lobby_top8_name_leads_row_s144u803.py
A MY TOP 8 row is led by the friend's name: the name is the heaviest text
in its row and weighs what a PARTY name weighs (session 144, lane uiux,
S144-U-803).

MEASURED at HEAD in headless Chromium, /?ui_mock=1#lobby at 1920x920 (the
lobby.json fixture: 7 MY TOP 8 rows, one in the party, one offline): every
filled row's .lv-top8-name computed font-weight 400, the LIGHTEST text in
its row - games 700, role 800, rank 700 - while all of them read 16 px.
"FrenLuvr" sat beside a bolder "142 G" in the same --text colour, so the
count, not the person, led the row. The PARTY panel names the same people
at weight 800 (.lobby-member-name), so one member read two ways on one
page. Cycle 748 logged it FUTURE.

Rule pinned here, by computed style and layout (a grep sees none):
- the enumeration is anchored: at least 3 filled rows, each with a name,
  games, role and rank cell, so an empty list cannot pass;
- in every filled row the name's font-weight is at least every other text
  cell's (games, role, rank text, tag text) and at least 700;
- the name weighs what the PARTY .lobby-member-name weighs;
- an online name paints the resolved --text, an offline name the resolved
  --dim (the S144-U-237 recede is kept);
- the heavier name still fits its cell: no fixture name is cut by the
  ellipsis (scrollWidth <= clientWidth), and the row keeps its height.
Synthetic Riot IDs only (RM-906).
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_READ_JS = r"""
() => {
  const resolve = (v) => {
    const p = document.createElement("span");
    p.style.cssText = "position:absolute;color:var(" + v + ")";
    document.body.appendChild(p);
    const c = getComputedStyle(p).color;
    p.remove();
    return c;
  };
  const text = resolve("--text"), dim = resolve("--dim");
  const fw = (el) => parseFloat(getComputedStyle(el).fontWeight);
  const rows = [];
  document.querySelectorAll("#lv-top8-list .lv-top8-row:not(.is-placeholder)")
    .forEach((r) => {
      const name = r.querySelector(".lv-top8-name");
      const others = {
        games: r.querySelector(".lv-top8-games"),
        role: r.querySelector(".lv-top8-role"),
        rank: r.querySelector(".lv-top8-rank-pip, .lv-top8-rank-empty")
          || r.querySelector(".lv-top8-rank"),
        tag: r.querySelector(".lv-top8-tag-text"),
      };
      const ow = {};
      for (const [k, el] of Object.entries(others)) ow[k] = el ? fw(el) : null;
      rows.push({
        cls: r.className,
        name: name ? name.textContent.trim() : null,
        nameW: name ? fw(name) : null,
        nameColor: name ? getComputedStyle(name).color : null,
        sw: name ? name.scrollWidth : 0,
        cw: name ? name.clientWidth : 0,
        h: r.getBoundingClientRect().height,
        ow,
      });
    });
  const pn = document.querySelector(".lobby-member-name");
  return {text, dim, rows, partyW: pn ? fw(pn) : null};
}
"""


@pytest.fixture(scope="module")
def top8(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#lobby",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.querySelectorAll('#lv-top8-list"
            " .lv-top8-row:not(.is-placeholder)').length > 0"
            " && document.querySelector('.lobby-member-name') !== null",
            timeout=10_000,
        )
        page.evaluate(
            "document.fonts.ready.then(() => new Promise((ok) =>"
            " requestAnimationFrame(() => requestAnimationFrame(ok))))"
        )
        yield page.evaluate(_READ_JS), errors
    finally:
        page.close()
        ctx.close()


def test_rows_and_cells_are_present(top8):
    r, errors = top8
    assert len(r["rows"]) >= 3, r["rows"]
    for row in r["rows"]:
        assert row["name"], row
        for k in ("games", "role", "rank"):
            assert row["ow"][k] is not None, (k, row)
    assert any("is-offline" in row["cls"] for row in r["rows"]), r["rows"]
    assert r["partyW"] is not None
    assert errors == []


def test_name_is_the_heaviest_text_in_its_row(top8):
    r, _ = top8
    bad = []
    for row in r["rows"]:
        heaviest = max(w for w in row["ow"].values() if w is not None)
        if row["nameW"] < 700 or row["nameW"] < heaviest:
            bad.append((row["name"], row["nameW"], row["ow"]))
    assert bad == [], bad


def test_name_weighs_what_a_party_name_weighs(top8):
    r, _ = top8
    off = [(row["name"], row["nameW"]) for row in r["rows"]
           if row["nameW"] != r["partyW"]]
    assert off == [], (r["partyW"], off)


def test_online_name_is_text_and_offline_name_recedes(top8):
    r, _ = top8
    for row in r["rows"]:
        want = r["dim"] if "is-offline" in row["cls"] else r["text"]
        assert row["nameColor"] == want, (row["name"], row["cls"],
                                          row["nameColor"], want)


def test_heavier_name_still_fits_and_row_keeps_height(top8):
    r, _ = top8
    cut = [(row["name"], row["sw"], row["cw"]) for row in r["rows"]
           if row["sw"] > row["cw"]]
    assert cut == [], cut
    heights = {round(row["h"], 1) for row in r["rows"]}
    assert len(heights) == 1, heights
