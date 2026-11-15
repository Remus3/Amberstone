"""
tests/snapshot_panels/test_build_insights_item_wpa_measured.py
S144-U-563 (s144 uiux cycle 523): the Build Insights Items tab mock is what
GET /api/item-wpa?min_n=20 really returns.

WHY. web/js/panels/build_insights.js asks /api/item-wpa?min_n=<n> with no
queue_id and no patch, so the producer (core/item_wpa.py compute_item_wpa)
pools every recorded mode. web/data/ui_mock/build_insights.json claimed patch
"16.10.1" / queue 420 and carried eleven invented rows (Experimental
Hexplate first at n 107, +9.56pp; Edge of Night last at n 21, -7.56pp), no
model key, cached true, and a stale name ("Navori Quickblades"; the 16.22.1
catalog the producer names items from says "Navori Flickerblade").
MEASURED (s144 uiux cycle 523, read-only, data/rewind_history.db + the
trained data/post_game_wpa_model.json v1 / 800 samples + the DDragon 16.22.1
items catalog that data/daemon_slayer/current.txt selects): that filter
returns ZERO matches (matches.patch holds "<major>.<minor>" only), and the
request the page sends returns the 98 rows pinned below. Kraken Slayer is a
-2.10pp item over 1261 buys, not +6.92pp over 64.

Ruling: the fixture carries the measured payload (values and order as the
producer returns them, patch / queue_id null, model trained, plus the mock /
note keys every ui_mock fixture carries). No JS, CSS or token changes.

Drive path: /?ui_mock=1#build-insights; Items is the default tab.
"""
import json
from pathlib import Path

import pytest

from core.item_wpa import load_legendary_ids
from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_FIXTURE = _REPO / "web" / "data" / "ui_mock" / "build_insights.json"
_PANEL_JS = _REPO / "web" / "js" / "panels" / "build_insights.js"
_ITEMS = _REPO / "data" / "daemon_slayer" / "16.22.1" / "items.json"

# MEASURED identity of every row (item_id, n), in the producer's
# wpa_shrunk-descending order.
_IDENT = [
    (2501, 152), (2523, 42), (3073, 116), (3748, 407), (6620, 214),
    (6664, 384), (3109, 175), (3053, 607), (3181, 90), (3095, 79),
    (4401, 404), (3143, 359), (6662, 323), (3504, 477), (3124, 852),
    (4005, 465), (3119, 1335), (8020, 210), (3083, 1101), (3222, 163),
    (4633, 843), (3190, 505), (6631, 479), (3065, 1166), (3142, 431),
    (6665, 697), (3742, 270), (2504, 548), (2510, 29), (3115, 701),
    (6695, 321), (2502, 1336), (3085, 922), (6617, 967), (2503, 1868),
    (6673, 633), (3075, 1408), (3091, 742), (6657, 1076), (3072, 1208),
    (6653, 4079), (3033, 678), (6616, 275), (3068, 561), (3139, 135),
    (3107, 556), (3003, 1632), (6697, 205), (6610, 1698), (6333, 1057),
    (3102, 282), (3116, 1495), (3084, 2366), (3078, 1444), (3152, 476),
    (3302, 407), (3153, 2507), (3071, 836), (3156, 424), (3110, 499),
    (3508, 431), (3074, 430), (3031, 3339), (3046, 452), (4629, 706),
    (3032, 1018), (3094, 967), (3137, 345), (3161, 716), (3087, 937),
    (6655, 3316), (6675, 912), (6672, 1261), (6692, 1381), (3118, 2285),
    (3157, 1432), (2065, 238), (6676, 3744), (6699, 252), (3089, 2966),
    (4646, 1774), (4645, 3725), (3036, 1419), (3165, 620), (3004, 1360),
    (6621, 249), (3814, 497), (8010, 227), (6698, 345), (6696, 719),
    (3135, 1155), (6694, 768), (3026, 81), (3050, 128), (3100, 894),
    (4628, 635), (3179, 69), (6609, 59),
]
# MEASURED values of the anchor rows (item_id: observed, expected, wpa,
# wpa_shrunk, avg_purchase_time_s): the shrunk-strongest, the raw-strongest,
# the weakest and the old fixture's first row.
_ANCHORS = {
    2501: (0.625, 0.5333, 0.0917, 0.0888, 936.1),
    2523: (0.5476, 0.4536, 0.094, 0.084, 851.6),
    6609: (0.4237, 0.5048, -0.0811, -0.0748, 1279.8),
    3073: (0.5776, 0.4927, 0.0849, 0.0814, 855.8),
}
_KEYS = ("item_id", "name", "n", "observed_winrate", "expected_winrate",
         "wpa", "wpa_shrunk", "avg_purchase_time_s")

_READ = """() => {
  const mount = document.getElementById('bi-table-mount');
  const rail = document.getElementById('bi-summary-items');
  const rows = [...mount.querySelectorAll('tbody tr')].map((tr) => {
    const cell = tr.querySelector('td.bi-c-item');
    const name = cell.querySelector('.bi-item-name');
    const imgs = cell.querySelectorAll('img');
    const val = tr.querySelector('.bi-wpa-val');
    return {
      name: name.textContent,
      size: parseFloat(getComputedStyle(name).fontSize),
      imgs: imgs.length,
      src: imgs.length ? imgs[0].getAttribute('src') : null,
      wpa: val ? val.textContent : null,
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


def _open(mock_server, pw_browser, width, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-table-mount tbody tr", timeout=10_000)
    page.wait_for_selector("#bi-summary-items .bi-sum-block",
                           timeout=10_000)
    return ctx, page, errors


def test_premise_the_page_asks_for_min_n_only():
    src = _PANEL_JS.read_text(encoding="ascii")
    assert "const url = `${tab.endpoint}?min_n=" in src
    assert "endpoint: '/api/item-wpa'" in src
    assert "mockUrl: '/data/ui_mock/build_insights.json'" in src
    assert "const DEFAULT_MIN_N = 20;" in src


def test_the_fixture_is_the_measured_pooled_payload():
    doc = _doc()
    assert doc["ok"] is True
    assert doc["patch"] is None and doc["queue_id"] is None
    assert doc["min_n"] == 20
    assert doc["model"] == "trained" and doc["cached"] is False
    assert isinstance(doc["elapsed_ms"], int)
    assert doc["mock"] is True and "S144-U-563" in doc["note"]
    assert set(doc) == {"mock", "note", "ok", "patch", "queue_id", "min_n",
                        "items", "model", "elapsed_ms", "cached"}
    rows = doc["items"]
    assert all(tuple(r) == _KEYS for r in rows)
    assert [(r["item_id"], r["n"]) for r in rows] == _IDENT
    by_id = {r["item_id"]: r for r in rows}
    for iid, want in _ANCHORS.items():
        r = by_id[iid]
        assert (r["observed_winrate"], r["expected_winrate"], r["wpa"],
                r["wpa_shrunk"], r["avg_purchase_time_s"]) == want, r
    # The old fixture's invented values are gone from the rows it named.
    assert (by_id[3814]["n"], by_id[3814]["wpa"]) == (497, -0.0436)
    assert (by_id[6672]["n"], by_id[6672]["wpa"]) == (1261, -0.021)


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
        assert r["avg_purchase_time_s"] > 0, r


def test_every_row_is_a_completed_legendary_named_as_the_catalog_names_it():
    legendary = load_legendary_ids(_ITEMS)
    rows = _doc()["items"]
    names = [r["name"] for r in rows]
    assert len(set(names)) == len(names)
    for r in rows:
        assert r["name"] == legendary[r["item_id"]], r
    assert "Navori Quickblades" not in names
    assert "Navori Flickerblade" in names


@pytest.mark.parametrize("size", [(1920, 1080), (1920, 920)],
                         ids=["1920x1080", "1920x920"])
def test_the_items_tab_draws_every_measured_row(mock_server, pw_browser,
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
    # Default sort is raw WPA descending: every fixture row, once each.
    assert sorted(painted) == sorted(by_name)
    vals = [float(row["wpa"]) for row in r["rows"]]
    assert vals == sorted(vals, reverse=True)
    assert r["rows"][0]["name"] == "Hexoptics C44"
    assert r["rows"][0]["wpa"] == "+9.40"
    assert r["rows"][-1]["name"] == "Chempunk Chainsword"
    for row in r["rows"]:
        iid = by_name[row["name"]]["item_id"]
        assert row["imgs"] == 1, row
        assert row["src"].endswith(f"/img/item/{iid}.png"), row
        assert row["size"] >= 16, row
        assert row["cellOver"] <= 0 and row["nameOver"] <= 0, row
        assert row["controls"] == 0, row
    # The takeaway rail ranks by wpa_shrunk (so the n 152 Bloodmail beats
    # the n 42 Hexoptics) and stays above the fold.
    assert r["movers"] == ["Overlord's Bloodmail", "Chempunk Chainsword"]
    assert r["pps"] == ["+9.17pp", "-8.11pp"]
    assert r["railTop"] is not None and r["railTop"] < r["innerH"], r
    assert r["pageOver"] <= 0 and r["tableOver"] <= 0, r
    assert not errors, errors[:3]
