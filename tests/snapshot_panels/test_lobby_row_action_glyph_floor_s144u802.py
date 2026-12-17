"""
tests/snapshot_panels/test_lobby_row_action_glyph_floor_s144u802.py
Every text-glyph row action in the Pre-Game Lobby reads at the 16 px type
floor, inside the box it already had (session 144, lane uiux, S144-U-802).

MEASURED at HEAD in headless Chromium, /?ui_mock=1#lobby at 1920x920 (the
lobby.json fixture: self leads a 3-member party, MY TOP 8 holds 7 rows):
every .lv-member-action computes font-size 14 px (web/css/panels/
header.css .lv-member-action), so the glyph-only controls - PARTY promote
(U+2B06) and kick (U+2715), MY TOP 8 invite (U+2795) and remove (U+2715),
and the search row's add (U+2795) - are the one Lobby text left under the
16 px floor (--fs-xs). Cycles 747 and 748 logged it FUTURE.

Rule pinned here, by computed style and layout (a grep sees none):
- the enumeration is anchored: promote, kick, invite, remove and the
  search add are each present, so an empty page cannot pass;
- every glyph-only .lv-member-action computes a font-size of at least the
  resolved --fs-xs;
- the boxes do not grow to make room: a PARTY row action stays 26 x 26,
  a MY TOP 8 row action stays 20 px tall (S144-U-801's full-list fit),
  and the search add stays 26 px tall;
- the glyph's line box fits inside the button's padding box (no
  scrollable overflow either way), so the larger glyph is not cut.
The SVG copy icons are sized by .lv-copy-svg and are out of scope.
Synthetic Riot IDs only (RM-906).
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_READ_JS = r"""
() => {
  const probe = document.createElement("span");
  probe.style.cssText = "position:absolute;font-size:var(--fs-xs)";
  document.body.appendChild(probe);
  const floor = parseFloat(getComputedStyle(probe).fontSize);
  probe.remove();
  const out = [];
  document.querySelectorAll("#view-lobby button.lv-member-action")
    .forEach((b) => {
      if (b.querySelector("svg, img")) return;
      const txt = b.textContent.trim();
      if (!txt) return;
      const cs = getComputedStyle(b);
      const r = b.getBoundingClientRect();
      const where = b.closest("#lv-top8-search") ? "search"
        : b.closest("#lv-top8-list") ? "top8" : "party";
      out.push({
        action: b.dataset.action || b.id, where, txt,
        fs: parseFloat(cs.fontSize),
        w: r.width, h: r.height,
        // The glyph's own box (a Range over its text) against the
        // button's padding box. scrollHeight cannot be used: the
        // absolutely placed ::before hit band is scrollable overflow.
        ...(() => {
          const rg = document.createRange();
          rg.selectNodeContents(b);
          const g = rg.getBoundingClientRect();
          const bl = parseFloat(cs.borderLeftWidth);
          const bt = parseFloat(cs.borderTopWidth);
          return {
            gt: g.top - (r.top + bt), gb: (r.top + bt + b.clientHeight) - g.bottom,
            gl: g.left - (r.left + bl), gr: (r.left + bl + b.clientWidth) - g.right,
            gh: g.height,
          };
        })(),
      });
    });
  return {floor, out};
}
"""


def _brief(xs):
    return [(x["action"], x["where"], x["fs"], round(x["w"], 1),
             round(x["h"], 1), round(x["gh"], 2), round(x["gt"], 2),
             round(x["gb"], 2), round(x["gl"], 2), round(x["gr"], 2))
            for x in xs]


@pytest.fixture(scope="module")
def glyphs(mock_server, pw_browser):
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
            " && document.querySelector("
            "'.lobby-member-actions [data-action=\"kick\"]') !== null",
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


def test_every_glyph_action_kind_is_present(glyphs):
    r, errors = glyphs
    kinds = {x["action"] for x in r["out"]}
    assert {"promote", "kick", "invite", "remove",
            "lv-top8-search-add"} <= kinds, _brief(r["out"])
    assert errors == []


def test_glyph_actions_read_at_the_type_floor(glyphs):
    r, _ = glyphs
    assert r["floor"] >= 16, r["floor"]
    low = [x for x in r["out"] if x["fs"] < r["floor"] - 0.01]
    assert low == [], (r["floor"], _brief(low))


def test_glyph_action_boxes_do_not_grow(glyphs):
    r, _ = glyphs
    for x in r["out"]:
        if x["where"] == "party":
            assert abs(x["w"] - 26) < 0.5 and abs(x["h"] - 26) < 0.5, x
        elif x["where"] == "top8":
            assert abs(x["h"] - 20) < 0.5, x
        else:
            assert abs(x["h"] - 26) < 0.5, x


def test_glyph_line_box_fits_inside_its_button(glyphs):
    r, _ = glyphs
    spill = [x for x in r["out"]
             if min(x["gt"], x["gb"], x["gl"], x["gr"]) < -0.01]
    assert spill == [], _brief(spill)
