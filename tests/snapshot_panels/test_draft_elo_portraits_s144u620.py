"""
tests/snapshot_panels/test_draft_elo_portraits_s144u620.py
S144-U-620 (s144 uiux): the Active Match draft-elo chip's TOP CONTRIBUTIONS
hover rows draw each champion's portrait, and the chip repaints when a row it
paints changes.

THE DEFECT (two halves).
1. web/js/panels/draft_elo.js resolved a contribution's champion through
   _defaultSlugLookup / _defaultVersionLookup, which probe window.CHAMPS and
   window.RC.CHAMPS. Nothing in web/ sets either (the index is the CHAMPS
   export of web/js/lib/items_index.js), and the only caller,
   active_match.js _renderDraftEloFromCtx, passes no lookup. So on the
   dashboard every row drew its 9px fallback box holding the bare numeric
   champion key ("222", "412") instead of a portrait - only the injected
   test lookup ever drew one.
2. The sig-dedup gate keyed top_contributions as count plus the rounded sum
   of |delta|. A row's kind, champions and n are painted but were not keyed,
   so a payload that changed only those kept the old rows (the QA-ledger
   FUTURE (b) of S144-U-616).

THE FIX. The default lookups read the imported CHAMPS (byId -> slug,
nameById -> display name for the alt), and the gate keys the painted markup
(the S144-U-425 precedent).

Headless: the sr ui_mock fixture (10 players, Jinx on ORDER), /api/draft-elo
answered with three contributions over that lineup.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_JS = _REPO / "web" / "js" / "panels" / "draft_elo.js"
_INDEX = json.loads(
    (_REPO / "web" / "data" / "champions_index.json").read_text(
        encoding="utf-8"))

# Numeric keys of the sr ui_mock lineup (web/data/champions_index.json byId).
_JINX, _THRESH, _TEEMO, _KAISA, _LEESIN, _EKKO = (
    "222", "412", "17", "145", "64", "245")

# The /api/draft-elo ?breakdown=1 success shape (dashboard/routes_draft_elo.py
# top_contributions: kind, a, b, delta, n with integer champion keys).
_ELO = {
    "ok": True,
    "team_score": 31.0,
    "predicted_wr": 0.61,
    "sample": {"min_solo": 42, "min_pair": 8, "min_matchup": 3},
    "top_contributions": [
        {"kind": "ally-pair", "a": int(_JINX), "b": int(_THRESH),
         "delta": 18.4, "n": 9},
        {"kind": "matchup", "a": int(_LEESIN), "b": int(_EKKO),
         "delta": -11.2, "n": 6},
        {"kind": "enemy-pair", "a": int(_TEEMO), "b": int(_KAISA),
         "delta": -7.9, "n": 4},
    ],
}

_QUERY = "/?ui_mock=1&mode=sr#active-match"

_READ_ROWS = """() => {
  const d = document.getElementById('am-draft-elo');
  const rows = d ? Array.from(d.querySelectorAll('.de-contrib-row')) : [];
  return rows.map((r) => ({
    kind: r.dataset.kind,
    imgs: Array.from(r.querySelectorAll('img.de-portrait')).map((i) => {
      const b = i.getBoundingClientRect();
      return {src: i.getAttribute('src'), alt: i.getAttribute('alt'),
              w: Math.round(b.width), h: Math.round(b.height),
              display: getComputedStyle(i).display,
              loaded: i.complete && i.naturalWidth > 0};
    }),
    fallbacks: Array.from(r.querySelectorAll('.de-portrait-fallback'))
      .map((s) => s.textContent),
  }));
}"""

_READ_BOX = """() => {
  const o = document.querySelector('#am-draft-elo .draft-elo-contributions');
  const b = o.getBoundingClientRect();
  const rows = Array.from(o.querySelectorAll('.de-contrib-row'))
    .map((r) => Math.round(r.getBoundingClientRect().height));
  return {left: b.left, right: b.right, top: b.top, bottom: b.bottom,
          vw: window.innerWidth, vh: window.innerHeight, rows,
          scrollW: o.scrollWidth, clientW: o.clientWidth};
}"""

# Paint two payloads through one mount, in-page, with the dashboard's own
# lookups (no opts), and return the mount after each.
_TWO_PAINTS = """async (pair) => {
  const m = await import('/js/panels/draft_elo.js');
  const el = document.createElement('span');
  el.id = 'de-u620-probe';
  el.className = 'draft-elo-chip';
  document.body.appendChild(el);
  m.renderDraftElo(el, pair[0]);
  const first = el.innerHTML;
  m.renderDraftElo(el, pair[1]);
  const second = el.innerHTML;
  el.remove();
  return {first, second};
}"""


def _slug(key):
    return _INDEX["byId"][key]


def _src(version, key):
    return f"/data/ddragon/{version}/img/champion/{_slug(key)}.png"


@pytest.fixture(scope="module")
def page_state(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/draft-elo*", lambda route, _r: route.fulfill(
        status=200, content_type="application/json", body=json.dumps(_ELO)))
    out = {}
    try:
        page.goto(mock_server.url + _QUERY, wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "() => { const d = document.getElementById('am-draft-elo');"
            " return !!d && d.dataset.deState === 'ready'"
            " && d.querySelectorAll('.de-contrib-row').length === 3; }",
            timeout=12_000)
        out["version"] = page.evaluate(
            "() => import('/js/lib/items_index.js')"
            ".then((m) => m.CHAMPS.version)")
        page.hover("#am-draft-elo")
        page.wait_for_timeout(300)
        out["overlay_display"] = page.evaluate(
            "() => getComputedStyle(document.querySelector("
            "'#am-draft-elo .draft-elo-contributions')).display")
        page.wait_for_function(
            "() => Array.from(document.querySelectorAll("
            "'#am-draft-elo img.de-portrait')).every((i) => i.complete)",
            timeout=5_000)
        out["rows"] = page.evaluate(_READ_ROWS)
        out["box"] = page.evaluate(_READ_BOX)
        out["page"] = page
        out["errors"] = errors
        yield out
    finally:
        page.close()
        ctx.close()


def test_every_contribution_row_draws_two_portraits(page_state):
    rows = page_state["rows"]
    assert [r["kind"] for r in rows] == [
        "ally-pair", "matchup", "enemy-pair"], rows
    for r in rows:
        # No bare numeric key in a fallback box; two drawn portraits.
        assert r["fallbacks"] == [], r
        assert len(r["imgs"]) == 2, r
    assert not page_state["errors"], page_state["errors"][:3]


def test_portraits_use_the_champion_index_slug_and_version(page_state):
    ver = page_state["version"]
    assert ver, page_state
    want = [(_JINX, _THRESH), (_LEESIN, _EKKO), (_TEEMO, _KAISA)]
    got = [tuple(i["src"] for i in r["imgs"]) for r in page_state["rows"]]
    assert got == [(_src(ver, a), _src(ver, b)) for a, b in want], got


def test_portrait_alt_is_the_display_name(page_state):
    alts = [i["alt"] for r in page_state["rows"] for i in r["imgs"]]
    assert alts == ["Jinx", "Thresh", "Lee Sin", "Ekko", "Teemo",
                    "Kai'Sa"], alts


def test_portraits_render_at_their_authored_box_on_hover(page_state):
    assert page_state["overlay_display"] == "block", page_state
    for r in page_state["rows"]:
        for i in r["imgs"]:
            assert i["display"] != "none", i
            assert i["loaded"] is True, i
            assert (i["w"], i["h"]) == (22, 22), i


def _payload(**row0):
    p = json.loads(json.dumps(_ELO))
    p["top_contributions"][0].update(row0)
    return p


@pytest.mark.parametrize("change", [
    {"a": int(_LEESIN)},           # same delta, another champion
    {"n": 27},                     # sample size only
    {"kind": "enemy-pair"},        # kind only
], ids=["champion", "n", "kind"])
def test_the_chip_repaints_when_only_a_painted_row_field_changes(
        page_state, change):
    page = page_state["page"]
    got = page.evaluate(_TWO_PAINTS, [_payload(), _payload(**change)])
    assert got["first"] != got["second"], change
    if "a" in change:
        assert _slug(_LEESIN) + ".png" in got["second"].split(
            "de-contrib-row")[1], got["second"]
    if "n" in change:
        assert "n=27" in got["second"], got["second"]
    if "kind" in change:
        assert got["second"].count('data-kind="enemy-pair"') == 2, got


def test_the_chip_skips_an_identical_repaint(page_state):
    # The gate still dedups: an identical payload leaves the node alone.
    page = page_state["page"]
    same = page.evaluate("""async (p) => {
      const m = await import('/js/panels/draft_elo.js');
      const el = document.createElement('span');
      el.id = 'de-u620-same';
      document.body.appendChild(el);
      m.renderDraftElo(el, p);
      const node = el.firstChild;
      m.renderDraftElo(el, JSON.parse(JSON.stringify(p)));
      const kept = el.firstChild === node;
      el.remove();
      return kept;
    }""", _ELO)
    assert same is True


def test_source_reads_the_imported_champion_index():
    js = _JS.read_text(encoding="utf-8")
    assert "window.CHAMPS" not in js
    assert "CHAMPS" in js.split("from \"../lib/items_index.js\"")[0]


def test_the_hover_box_stays_on_screen_one_line_per_row(page_state):
    # STRUCTURE: portraits fit the row (no wrap, no overflow) and the box
    # stays inside the 1920x920 baseline viewport.
    box = page_state["box"]
    assert 0 <= box["left"] and box["right"] <= box["vw"], box
    assert 0 <= box["top"] and box["bottom"] <= box["vh"], box
    assert box["scrollW"] <= box["clientW"], box
    assert len(box["rows"]) == 3 and max(box["rows"]) <= 30, box
