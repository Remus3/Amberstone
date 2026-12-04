"""
tests/snapshot_panels/test_items_costs_arena_prismatic_s144u671.py
S144-U-671 (session 144, lane uiux): the item cost table prices the Arena
prismatic items at their DDragon gold, so an Arena player's prismatic item
counts as a FINISHED item.

THE DEFECT. web/data/items_costs.json (shipped in the initial commit, never
refreshed) priced every Arena prismatic item (ids 443054-447123, plus the
Arena Goredrinker 226630 and Prowler's Claw 226693) at 1000 g. DDragon
16.23.1 (data/daemon_slayer/<current>/items.json gold.total) prices each of
them at 2750 g. web/js/panels/active_match.js _amCompletedItemCount counts
an owned item as finished only at a cost of _AM_COMPLETED_GOLD_MIN (2000 g)
or more, so a prismatic item, the strongest item an Arena player owns, was
never counted. The same table feeds web/js/lib/item_value.js (team gold
value) and web/js/lib/next_buy_model.js.

MEASURED headless on the served-shape Arena twin (?ui_mock=1&mode=arena_live,
S144-U-668: the recorded Vayne row, owned 223008 Gluttonous Greaves 500 g,
447106 Dragonheart, and four 2500 g legendaries): the power-spike strip asked
/api/spike-markers with item_count=4. Dragonheart was not counted; the
correct count is 5.

THE FIX. The 49 entries whose shipped price sat on the other side of the
2000 g cut from DDragon's gold.total now carry DDragon's price. The 14
other price drifts against 16.23.1 (all on the same side of the cut, e.g.
Statikk Shiv 2700 vs 3000) are left for a table refresh (filed, not taken
here: they change displayed gold, not any count).

Reverses if: DDragon re-prices the prismatic items below 2000 g (the parity
test fails and names the item), or _amCompletedItemCount stops reading
items_costs.json.
"""
import json
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from dashboard import routes_spike_markers
from tests.snapshot_panels.conftest import _WS_STUB

_HERE = Path(__file__).parent
_ROOT = _HERE.parent.parent
_COSTS = _ROOT / "web" / "data" / "items_costs.json"
_AM_JS = _ROOT / "web" / "js" / "panels" / "active_match.js"
_TWIN = _ROOT / "web" / "data" / "ui_mock" / "active_match_arena_live.json"
_DRAGONHEART = "447106"


def _cut() -> int:
    m = re.search(r"const _AM_COMPLETED_GOLD_MIN = (\d+);",
                  _AM_JS.read_text(encoding="utf-8"))
    assert m, "_AM_COMPLETED_GOLD_MIN not found in active_match.js"
    return int(m.group(1))


def _costs() -> dict:
    return json.loads(_COSTS.read_text(encoding="utf-8"))["byId"]


def _ddragon() -> dict:
    ver = (_ROOT / "data" / "daemon_slayer" / "current.txt").read_text(
        encoding="utf-8").strip()
    doc = json.loads((_ROOT / "data" / "daemon_slayer" / ver / "items.json")
                     .read_text(encoding="utf-8"))
    return doc.get("data", doc)


def test_costs_file_is_ascii_lf():
    raw = _COSTS.read_bytes()
    assert all(b < 128 for b in raw)
    assert b"\r" not in raw


def test_every_priced_item_sits_on_ddragons_side_of_the_finished_cut():
    cut = _cut()
    dd = _ddragon()
    costs = _costs()
    shared = [i for i in costs if i in dd]
    # Anchor: an empty overlap would pass vacuously.
    assert len(shared) > 500, len(shared)
    wrong = sorted(
        (i, dd[i]["name"], costs[i], dd[i]["gold"]["total"]) for i in shared
        if (costs[i] >= cut) != (dd[i]["gold"]["total"] >= cut))
    assert wrong == [], wrong


def test_arena_prismatic_items_are_priced_as_finished():
    cut = _cut()
    dd = _ddragon()
    costs = _costs()
    prismatic = [i for i in costs if i.startswith(("443", "444", "446", "447"))
                 and i in dd and dd[i]["maps"].get("30") is True]
    assert len(prismatic) >= 40, len(prismatic)
    for i in prismatic:
        assert costs[i] == dd[i]["gold"]["total"], (i, dd[i]["name"])
        assert costs[i] >= cut, (i, dd[i]["name"], costs[i])


def test_twin_owns_dragonheart():
    lc = json.loads(_TWIN.read_text(encoding="utf-8"))["liveclient"]
    me = lc["activePlayer"]["riotIdGameName"]
    row = next(p for p in lc["allPlayers"] if p["riotIdGameName"] == me)
    owned = [str(it["itemID"]) for it in row["items"]]
    assert _DRAGONHEART in owned, owned


class _Req:
    def __init__(self, path):
        self.path = path


def test_arena_twin_counts_the_prismatic_item(mock_server, pw_browser):
    routes_spike_markers._reset_caches()
    asked: list = []
    errors: list = []
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _spike(route, request):
        u = urlparse(request.url)
        status, body = routes_spike_markers._build(
            _Req(u.path + "?" + u.query), time.monotonic())
        asked.append(parse_qs(u.query))
        route.fulfill(status=status, content_type="application/json",
                      body=body)

    # String-glob matcher written at the call site (RM-1506).
    page.route("**/api/spike-markers*", _spike)
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=arena_live#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.querySelectorAll('#am-spike-markers .spm-cell')"
            ".length === 6", timeout=15_000)
        # The cost table lands async and the strip re-asks (S144-U-609).
        page.wait_for_timeout(1500)
        pips = page.evaluate(
            "() => Array.from(document.querySelectorAll("
            "'#am-spike-markers .spm-cell')).map((c) => c.dataset.spmState)")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert asked, "the strip never asked its route"
    last = asked[-1]
    assert last["champion"] == ["Vayne"], last
    assert last["mode"] == ["ARENA"], last
    assert _DRAGONHEART in last["items"][0].split(","), last
    # Four 2500 g legendaries plus Dragonheart; the 500 g boots do not count.
    assert last["item_count"] == ["5"], last
    assert pips[3:] == ["crossed", "crossed", "crossed"], pips
