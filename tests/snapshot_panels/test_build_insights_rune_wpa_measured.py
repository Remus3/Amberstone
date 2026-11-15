"""
tests/snapshot_panels/test_build_insights_rune_wpa_measured.py
S144-U-562 (s144 uiux cycle 522): the Build Insights Runes tab mock is what
GET /api/rune-wpa?min_n=20 really returns.

WHY. web/js/panels/build_insights.js asks /api/rune-wpa?min_n=<n> with no
queue_id and no patch, so the producer (core/rune_wpa.py compute_rune_wpa)
pools every recorded mode. web/data/ui_mock/rune_wpa.json claimed patch
"16.10.1" / queue 420 and carried ten invented rows (Conqueror first at
n 96, +9.26pp; Dark Harvest last at n 21, -7.58pp) and no proc_modeled key.
MEASURED (s144 uiux cycle 522, read-only, data/rewind_history.db + the
trained data/post_game_wpa_model.json v1 / 800 samples + the DDragon 16.22.1
runesReforged catalog): that filter returns ZERO matches (matches.patch holds
"<major>.<minor>" only), and the request the page sends returns the 61 rows
pinned below. Conqueror is a -1.88pp keystone over 4693 picks, not +9.26pp
over 96; the strongest row is a minor rune (Time Warp Tonic).

Ruling: the fixture carries the measured payload (values and order as the
producer returns them, patch / queue_id null, model trained, plus the mock /
note keys every ui_mock fixture carries). No JS, CSS or token changes.

Drive path: /?ui_mock=1#build-insights, the Runes tab opened through its
real tab button (the recipe of test_build_insights_spell_mode_label).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_FIXTURE = _REPO / "web" / "data" / "ui_mock" / "rune_wpa.json"
_PANEL_JS = _REPO / "web" / "js" / "panels" / "build_insights.js"
_RUNES = (_REPO / "data" / "meta_build" / "ddragon" / "16.22.1"
          / "runesReforged.json")

# MEASURED identity of every row (rune_id, slot_kind, n), in the producer's
# wpa_shrunk-descending order.
_IDENT = [
    (8352, "minor", 110), (8230, "keystone", 499), (8313, "minor", 278),
    (8992, "keystone", 67), (8316, "minor", 367), (8214, "keystone", 1589),
    (8410, "minor", 585), (8141, "minor", 79), (8439, "keystone", 1276),
    (8224, "minor", 1076), (8463, "minor", 2608), (8304, "minor", 1917),
    (8008, "keystone", 2929), (8453, "minor", 1971), (8444, "minor", 1536),
    (8242, "minor", 972), (8345, "minor", 1737), (8210, "minor", 6446),
    (8429, "minor", 3463), (8275, "minor", 839), (8351, "keystone", 281),
    (8401, "minor", 1228), (8306, "minor", 304), (8226, "minor", 5093),
    (8237, "minor", 3256), (8017, "minor", 1887), (8347, "minor", 1960),
    (8451, "minor", 4384), (8465, "keystone", 269), (8021, "keystone", 714),
    (8437, "keystone", 2465), (8236, "minor", 3398), (9111, "minor", 9034),
    (8369, "keystone", 435), (9105, "minor", 5905), (9104, "minor", 5431),
    (8135, "minor", 6905), (8299, "minor", 3377), (8126, "minor", 5431),
    (8229, "keystone", 1940), (9923, "keystone", 686), (8446, "minor", 1039),
    (8009, "minor", 10553), (8473, "minor", 1961), (8139, "minor", 5169),
    (8128, "keystone", 6808), (8005, "keystone", 1886), (8321, "minor", 398),
    (9103, "minor", 2851), (8014, "minor", 11930), (8140, "minor", 5006),
    (8105, "minor", 673), (8112, "keystone", 1443), (8233, "minor", 890),
    (8106, "minor", 7461), (8234, "minor", 967), (8010, "keystone", 4693),
    (8143, "minor", 4131), (8232, "minor", 196), (9101, "minor", 276),
    (8137, "minor", 79),
]
# MEASURED rates of the anchor rows (rune_id: observed, expected, wpa,
# wpa_shrunk): the strongest, the weakest, the old fixture's two ends.
_ANCHORS = {
    8352: (0.5818, 0.4943, 0.0876, 0.0837),
    8137: (0.4557, 0.497, -0.0413, -0.0388),
    8010: (0.4803, 0.4991, -0.0188, -0.0188),
    8128: (0.4932, 0.5, -0.0068, -0.0068),
}
_KEYS = ("rune_id", "name", "icon", "slot_kind", "n", "proc_modeled",
         "observed_winrate", "expected_winrate", "wpa", "wpa_shrunk")

_READ = """() => {
  const mount = document.getElementById('bi-rune-table-mount');
  const rail = document.getElementById('bi-summary-runes');
  const rows = [...mount.querySelectorAll('tbody tr')].map((tr) => {
    const cell = tr.querySelector('td.bi-c-rune');
    const name = cell.querySelector('.bi-rune-name');
    const imgs = cell.querySelectorAll('img.bi-rune-icon');
    const val = tr.querySelector('.bi-wpa-val');
    const slot = tr.querySelector('td.bi-c-slot [aria-hidden="true"]');
    return {
      name: name.textContent,
      size: parseFloat(getComputedStyle(name).fontSize),
      imgs: imgs.length,
      src: imgs.length ? imgs[0].getAttribute('src') : null,
      wpa: val ? val.textContent : null,
      slot: slot ? slot.textContent : null,
      cellOver: cell.scrollWidth - cell.clientWidth,
      nameOver: name.scrollWidth - name.clientWidth,
      controls: cell.querySelectorAll('a,button,input,select,[tabindex]')
        .length,
    };
  });
  const movers = rail ? [...rail.querySelectorAll('.bi-sum-name span')]
    .map((s) => s.textContent) : [];
  const pps = rail ? [...rail.querySelectorAll(
    '.bi-sum-pp [aria-hidden="true"]')].map((s) => s.textContent) : [];
  const railTop = rail ? rail.getBoundingClientRect().top : null;
  const tbl = mount.querySelector('table.bi-table');
  return {
    rows, movers, pps, railTop,
    innerH: window.innerHeight,
    pageOver: document.documentElement.scrollWidth
              - document.documentElement.clientWidth,
    tableOver: tbl ? tbl.scrollWidth - tbl.parentElement.clientWidth : null,
  };
}"""


def _doc():
    return json.loads(_FIXTURE.read_text(encoding="ascii"))


def _catalog():
    """rune_id -> (name, icon, is_keystone) over the 16.22.1 trees."""
    out = {}
    for tree in json.loads(_RUNES.read_text(encoding="utf-8")):
        for idx, slot in enumerate(tree["slots"]):
            for rune in slot["runes"]:
                out[int(rune["id"])] = (rune["name"], rune["icon"], idx == 0)
    return out


def _open(mock_server, pw_browser, width, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='runes']",
                           timeout=10_000)
    page.click("#bi-tabs .bi-tab[data-bi-tab='runes']")
    page.wait_for_selector("#bi-rune-table-mount tbody tr", timeout=10_000)
    page.wait_for_selector("#bi-summary-runes .bi-sum-block",
                           timeout=10_000)
    return ctx, page, errors


def test_premise_the_page_asks_for_min_n_only():
    src = _PANEL_JS.read_text(encoding="ascii")
    assert "const url = `${tab.endpoint}?min_n=" in src
    assert "endpoint: '/api/rune-wpa'" in src
    assert "mockUrl: '/data/ui_mock/rune_wpa.json'" in src
    assert "const DEFAULT_MIN_N = 20;" in src


def test_the_fixture_is_the_measured_pooled_payload():
    doc = _doc()
    assert doc["ok"] is True
    assert doc["patch"] is None and doc["queue_id"] is None
    assert doc["min_n"] == 20
    assert doc["model"] == "trained" and doc["cached"] is False
    assert isinstance(doc["elapsed_ms"], int)
    assert doc["mock"] is True and "S144-U-562" in doc["note"]
    assert set(doc) == {"mock", "note", "ok", "patch", "queue_id", "min_n",
                        "items", "model", "elapsed_ms", "cached"}
    rows = doc["items"]
    assert all(tuple(r) == _KEYS for r in rows)
    assert [(r["rune_id"], r["slot_kind"], r["n"]) for r in rows] == _IDENT
    for r in rows:
        if r["rune_id"] in _ANCHORS:
            assert (r["observed_winrate"], r["expected_winrate"], r["wpa"],
                    r["wpa_shrunk"]) == _ANCHORS[r["rune_id"]], r


def test_every_row_obeys_the_producer_arithmetic():
    rows = _doc()["items"]
    shrunk = [r["wpa_shrunk"] for r in rows]
    assert shrunk == sorted(shrunk, reverse=True)
    for r in rows:
        assert r["n"] >= 20, r
        # Both rates are rounded to 4 places before wpa is, so the residual
        # agrees within one rounding step on each side.
        assert abs(r["wpa"] - (r["observed_winrate"]
                               - r["expected_winrate"])) <= 1.5e-4, r
        assert abs(r["wpa_shrunk"]
                   - r["wpa"] * r["n"] / (r["n"] + 5)) <= 1e-4, r
        assert 0 < r["expected_winrate"] < 1 and 0 < r["observed_winrate"] < 1
        assert isinstance(r["proc_modeled"], bool)


def test_every_row_is_a_named_ddragon_rune_in_its_slot():
    cat = _catalog()
    rows = _doc()["items"]
    names = [r["name"] for r in rows]
    assert len(set(names)) == len(names)
    for r in rows:
        name, icon, is_key = cat[r["rune_id"]]
        assert (r["name"], r["icon"]) == (name, icon), r
        assert r["slot_kind"] == ("keystone" if is_key else "minor"), r


@pytest.mark.parametrize("size", [(1920, 1080), (1920, 920)],
                         ids=["1920x1080", "1920x920"])
def test_the_runes_tab_draws_every_measured_row(mock_server, pw_browser,
                                                size):
    ctx, page, errors = _open(mock_server, pw_browser, *size)
    try:
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    rows = _doc()["items"]
    by_name = {x["name"]: x for x in rows}
    painted = [row["name"] for row in r["rows"]]
    # Default sort is WPA descending: every fixture row, once each.
    assert sorted(painted) == sorted(by_name)
    vals = [float(row["wpa"]) for row in r["rows"]]
    assert vals == sorted(vals, reverse=True)
    assert r["rows"][0]["name"] == "Time Warp Tonic"
    assert r["rows"][0]["wpa"] == "+8.76"
    for row in r["rows"]:
        src = by_name[row["name"]]
        assert row["imgs"] == 1, row
        assert row["src"].endswith("/img/" + src["icon"]), row
        assert row["slot"] == ("KEY" if src["slot_kind"] == "keystone"
                               else "MIN"), row
        assert row["size"] >= 16, row
        assert row["cellOver"] <= 0 and row["nameOver"] <= 0, row
        assert row["controls"] == 0, row
    assert sum(row["slot"] == "KEY" for row in r["rows"]) == 16
    # The takeaway rail ranks by wpa_shrunk and stays above the fold.
    assert r["movers"] == ["Time Warp Tonic", "Sixth Sense"]
    assert r["pps"] == ["+8.76pp", "-4.13pp"]
    assert r["railTop"] is not None and r["railTop"] < r["innerH"], r
    assert r["pageOver"] <= 0 and r["tableOver"] <= 0, r
    assert not errors, errors[:3]
