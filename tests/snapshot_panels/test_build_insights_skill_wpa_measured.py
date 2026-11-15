"""
tests/snapshot_panels/test_build_insights_skill_wpa_measured.py
S144-U-564 (s144 uiux cycle 524): the Build Insights Skills tab mock is what
GET /api/skill-wpa?min_n=20 really returns, and the takeaway rail names the
skill a mover maxed, not only the champion.

WHY. web/js/panels/build_insights.js asks /api/skill-wpa?min_n=<n> with no
queue_id and no patch, so the producer (core/skill_wpa.py compute_skill_wpa)
pools every recorded mode. web/data/ui_mock/build_insights_skill.json
claimed patch "16.10.1" / queue 420 (that filter matches ZERO timeline
matches: matches.patch holds "<major>.<minor>" only), said cached true, and
carried nine hand-picked rows of an earlier pooled measurement: four still
match (Sylas Q, Akshan E, Corki E, Kog'Maw E), the rest drifted (Teemo E
read n 22 / -0.31pp; it is n 86 / +10.82pp).
MEASURED (s144 uiux cycle 524, read-only, data/rewind_history.db + the
trained data/post_game_wpa_model.json v1 / 800 samples): the request the
page sends returns 231 (champion, first-maxed basic) rows over 171
champions: 52 champions appear twice and 4 three times. The table tells
those rows apart by the Skill badge, but the takeaway rail painted the champion alone: the
STRONGEST mover read "Sona +16.09pp" while Sona's Q max is -2.49pp.

Ruling: the fixture carries the measured payload (values and order as the
producer returns them, patch / queue_id null, model trained, cached false,
plus the mock / note keys every ui_mock fixture carries); the Skills rail
draws the table's own skill badge beside the mover's name, and says
"maxed first" to a screen reader. Items, Runes and Spells rails unchanged.

Drive path: /?ui_mock=1#build-insights, then the Skills tab.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_FIXTURE = _REPO / "web" / "data" / "ui_mock" / "build_insights_skill.json"
_PANEL_JS = _REPO / "web" / "js" / "panels" / "build_insights.js"
_CHAMPS = _REPO / "data" / "daemon_slayer" / "16.22.1" / "champions.json"
_INDEX = _REPO / "web" / "data" / "champions_index.json"

# MEASURED identity of every row (champion_id, skill_slot, n), in the
# producer's wpa_shrunk-descending order.
_IDENT = [
    (37, 2, 83), (888, 2, 29), (517, 1, 23), (166, 3, 48), (63, 3, 24),
    (268, 1, 83), (164, 1, 73), (102, 3, 51), (99, 1, 20), (875, 2, 112),
    (4, 3, 26), (19, 2, 24), (40, 3, 72), (29, 1, 33), (18, 1, 22),
    (1, 1, 132), (17, 3, 86), (498, 1, 27), (33, 2, 37), (57, 1, 90),
    (114, 2, 27), (44, 3, 42), (54, 3, 22), (1, 2, 23), (83, 1, 83),
    (350, 3, 64), (201, 3, 21), (412, 3, 35), (3, 1, 154), (902, 2, 56),
    (147, 1, 203), (10, 3, 142), (141, 1, 130), (32, 3, 62), (67, 1, 208),
    (85, 1, 94), (18, 3, 331), (429, 3, 112), (55, 3, 21), (14, 1, 128),
    (136, 1, 173), (804, 1, 22), (222, 1, 372), (161, 1, 208), (111, 1, 182),
    (41, 1, 132), (115, 1, 193), (895, 3, 22), (89, 2, 154), (34, 3, 153),
    (127, 1, 130), (20, 1, 58), (114, 1, 122), (150, 1, 95), (13, 1, 139),
    (10, 1, 36), (11, 1, 145), (111, 2, 35), (895, 1, 84), (2, 1, 61),
    (5, 2, 108), (122, 1, 189), (117, 3, 170), (40, 1, 78), (30, 1, 136),
    (35, 3, 113), (201, 1, 112), (82, 1, 184), (63, 2, 215), (121, 1, 77),
    (75, 1, 112), (45, 1, 237), (50, 1, 204), (31, 3, 49), (143, 1, 126),
    (29, 3, 200), (32, 1, 87), (113, 2, 69), (221, 3, 117), (223, 1, 150),
    (902, 3, 43), (412, 1, 281), (517, 2, 207), (40, 2, 40), (60, 1, 42),
    (119, 1, 196), (8, 1, 257), (22, 2, 236), (26, 1, 144), (19, 1, 67),
    (43, 3, 42), (25, 2, 94), (134, 1, 215), (163, 1, 178), (350, 1, 97),
    (420, 1, 20), (86, 3, 174), (21, 1, 268), (112, 3, 228), (79, 1, 141),
    (54, 1, 175), (103, 1, 342), (31, 1, 156), (9, 2, 132), (80, 1, 212),
    (104, 1, 248), (143, 2, 21), (27, 1, 113), (36, 1, 133), (90, 3, 201),
    (133, 2, 26), (421, 1, 50), (267, 2, 167), (126, 1, 200), (38, 3, 63),
    (35, 2, 50), (16, 2, 127), (78, 1, 158), (39, 1, 125), (24, 2, 130),
    (21, 3, 50), (901, 1, 203), (64, 1, 244), (360, 1, 190), (154, 3, 98),
    (427, 3, 70), (110, 2, 25), (233, 2, 73), (105, 3, 115), (48, 1, 81),
    (121, 2, 76), (147, 2, 35), (77, 1, 29), (92, 1, 139), (516, 2, 65),
    (23, 1, 73), (887, 1, 97), (516, 1, 49), (61, 1, 182), (67, 2, 137),
    (145, 1, 202), (4, 1, 148), (235, 1, 282), (203, 1, 174), (143, 3, 39),
    (432, 1, 140), (51, 1, 409), (25, 1, 189), (96, 2, 120), (12, 1, 147),
    (202, 1, 325), (133, 1, 154), (22, 1, 69), (799, 1, 126), (910, 1, 231),
    (106, 2, 90), (254, 1, 139), (55, 1, 178), (157, 1, 203), (6, 2, 105),
    (777, 1, 234), (145, 2, 160), (897, 1, 100), (81, 1, 373), (98, 1, 135),
    (60, 2, 41), (876, 1, 154), (497, 2, 95), (555, 1, 198), (950, 1, 93),
    (58, 1, 128), (37, 1, 73), (53, 1, 237), (245, 1, 175), (101, 1, 193),
    (266, 1, 176), (131, 1, 207), (72, 1, 73), (888, 3, 89), (120, 1, 88),
    (68, 1, 100), (43, 1, 202), (875, 1, 58), (240, 1, 45), (238, 1, 215),
    (200, 1, 115), (56, 1, 92), (28, 1, 61), (42, 1, 179), (893, 1, 159),
    (498, 3, 185), (107, 1, 90), (902, 1, 26), (429, 1, 26), (236, 1, 256),
    (110, 1, 240), (711, 1, 132), (7, 2, 139), (234, 1, 226), (74, 1, 113),
    (61, 2, 31), (99, 3, 317), (34, 1, 21), (518, 1, 154), (54, 2, 23),
    (62, 1, 142), (74, 2, 23), (15, 1, 178), (166, 1, 136), (800, 1, 167),
    (69, 3, 81), (526, 2, 84), (84, 1, 176), (20, 2, 64), (57, 3, 51),
    (86, 1, 34), (77, 2, 57), (246, 1, 95), (59, 1, 166), (17, 1, 137),
    (221, 2, 24), (142, 1, 194), (91, 2, 92), (523, 1, 128), (222, 2, 30),
    (76, 1, 228), (420, 3, 81), (7, 1, 49), (16, 1, 32), (42, 3, 25),
    (96, 3, 39),
]
# MEASURED values of the anchor rows ((champion_id, skill_slot): observed,
# expected, wpa, wpa_shrunk, avg_max_time_s): the shrunk-strongest, the
# raw-strongest, the shrunk-weakest, the raw-weakest and the old fixture's
# Teemo row.
_ANCHORS = {
    (37, 2): (0.6386, 0.4777, 0.1609, 0.1518, 649.5),
    (888, 2): (0.6897, 0.5191, 0.1705, 0.1455, 498.4),
    (96, 3): (0.3846, 0.5163, -0.1317, -0.1167, 453.1),
    (42, 3): (0.4, 0.5362, -0.1362, -0.1135, 478.2),
    (17, 3): (0.593, 0.4849, 0.1082, 0.1022, 522.5),
}
_KEYS = ("champion_id", "champion", "skill_slot", "skill", "n",
         "observed_winrate", "expected_winrate", "wpa", "wpa_shrunk",
         "avg_max_time_s")
_LETTER = {1: "Q", 2: "W", 3: "E"}

_READ = """() => {
  const mount = document.getElementById('bi-skill-table-mount');
  const rail = document.getElementById('bi-summary-skills');
  const rows = [...mount.querySelectorAll('tbody tr')].map((tr) => {
    const cell = tr.querySelector('td.bi-c-champ');
    const name = cell.querySelector('.bi-champ-name');
    const imgs = cell.querySelectorAll('img');
    const badge = tr.querySelector('td.bi-c-skill .bi-skill-badge');
    const val = tr.querySelector('.bi-wpa-val');
    return {
      name: name.textContent,
      skill: badge ? badge.textContent : null,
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
  const movers = rail ? [...rail.querySelectorAll('.bi-sum-name')]
    .map((el) => {
      const b = el.querySelector('.bi-skill-badge');
      const sr = el.querySelector('.bi-sr');
      return {
        name: el.querySelector('span').textContent,
        badge: b ? b.textContent : null,
        badgeSize: b ? parseFloat(getComputedStyle(b).fontSize) : null,
        sr: sr ? sr.textContent : null,
        over: el.scrollWidth - el.clientWidth,
        text: el.textContent,
      };
    }) : [];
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


def _open_skills(mock_server, pw_browser, width, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-table-mount table.bi-table", timeout=10_000)
    page.click('#bi-tabs [data-bi-tab="skills"]')
    n = len(_IDENT)
    page.wait_for_function(
        "document.querySelectorAll("
        f"'#bi-skill-table-mount tbody tr img.bi-champ-icon').length === {n}",
        timeout=10_000)
    page.wait_for_selector("#bi-summary-skills .bi-sum-block",
                           timeout=10_000)
    return ctx, page, errors


def test_premise_the_page_asks_for_min_n_only():
    src = _PANEL_JS.read_text(encoding="ascii")
    assert "const url = `${tab.endpoint}?min_n=" in src
    assert "endpoint: '/api/skill-wpa'" in src
    assert "mockUrl: '/data/ui_mock/build_insights_skill.json'" in src
    assert "const DEFAULT_MIN_N = 20;" in src


def test_the_fixture_is_the_measured_pooled_payload():
    doc = _doc()
    assert doc["ok"] is True
    assert doc["patch"] is None and doc["queue_id"] is None
    assert doc["min_n"] == 20
    assert doc["model"] == "trained" and doc["cached"] is False
    assert isinstance(doc["elapsed_ms"], int)
    assert doc["mock"] is True and "S144-U-564" in doc["note"]
    assert list(doc) == ["mock", "note", "ok", "patch", "queue_id", "min_n",
                         "items", "model", "elapsed_ms", "cached"]
    rows = doc["items"]
    assert all(tuple(r) == _KEYS for r in rows)
    assert [(r["champion_id"], r["skill_slot"], r["n"])
            for r in rows] == _IDENT
    by_key = {(r["champion_id"], r["skill_slot"]): r for r in rows}
    assert len(by_key) == len(rows)
    for key, want in _ANCHORS.items():
        r = by_key[key]
        assert (r["observed_winrate"], r["expected_winrate"], r["wpa"],
                r["wpa_shrunk"], r["avg_max_time_s"]) == want, r
    # 56 champions maxed more than one basic first in different games,
    # which is why the takeaway rail must say which one.
    champs = [r["champion_id"] for r in rows]
    assert len(set(champs)) == 171
    mult = sorted(champs.count(c) for c in set(champs))
    assert (mult.count(1), mult.count(2), mult.count(3)) == (115, 52, 4)


def test_every_row_obeys_the_producer_arithmetic():
    rows = _doc()["items"]
    shrunk = [r["wpa_shrunk"] for r in rows]
    assert shrunk == sorted(shrunk, reverse=True)
    for r in rows:
        assert r["n"] >= 20, r
        assert r["skill"] == _LETTER[r["skill_slot"]], r
        # Both rates are rounded to 4 places before wpa is, so the residual
        # agrees within one rounding step on each side.
        assert abs(r["wpa"] - (r["observed_winrate"]
                               - r["expected_winrate"])) <= 1.5e-4, r
        assert abs(r["wpa_shrunk"]
                   - r["wpa"] * r["n"] / (r["n"] + 5)) <= 1e-4, r
        assert 0 < r["expected_winrate"] < 1 and 0 < r["observed_winrate"] < 1
        assert r["avg_max_time_s"] > 0, r


def test_every_champion_is_named_as_the_catalog_names_it():
    data = json.loads(_CHAMPS.read_text(encoding="utf-8"))["data"]
    names = {int(v["key"]): v["name"] for v in data.values()}
    by_id = json.loads(_INDEX.read_text(encoding="utf-8"))["byId"]
    for r in _doc()["items"]:
        assert r["champion"] == names[r["champion_id"]], r
        assert str(r["champion_id"]) in by_id, r


@pytest.mark.parametrize("size", [(1920, 1080), (1920, 920)],
                         ids=["1920x1080", "1920x920"])
def test_the_skills_tab_draws_every_measured_row(mock_server, pw_browser,
                                                 size):
    ctx, page, errors = _open_skills(mock_server, pw_browser, *size)
    try:
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    rows = _doc()["items"]
    by_id = json.loads(_INDEX.read_text(encoding="utf-8"))["byId"]
    want = sorted((x["champion"], x["skill"]) for x in rows)
    painted = [(row["name"], row["skill"]) for row in r["rows"]]
    # Default sort is raw WPA descending: every fixture row, once each.
    assert sorted(painted) == want
    vals = [float(row["wpa"]) for row in r["rows"]]
    assert vals == sorted(vals, reverse=True)
    assert painted[0] == ("Renata Glasc", "W")
    assert r["rows"][0]["wpa"] == "+17.05"
    assert painted[-1] == ("Corki", "E")
    assert r["rows"][-1]["wpa"] == "-13.62"
    by_pair = {(x["champion"], x["skill"]): x for x in rows}
    for row in r["rows"]:
        cid = by_pair[(row["name"], row["skill"])]["champion_id"]
        assert row["imgs"] == 1, row
        assert row["src"].endswith(
            f"/img/champion/{by_id[str(cid)]}.png"), row
        assert row["size"] >= 16, row
        assert row["cellOver"] <= 0 and row["nameOver"] <= 0, row
        assert row["controls"] == 0, row
    # The rail ranks by wpa_shrunk: Sona's n 83 W max beats Renata's n 29
    # one, and Kog'Maw's n 39 E max is weaker than Corki's n 25 one. Each
    # mover names the skill it maxed, so it points at exactly one row.
    assert [(m["name"], m["badge"]) for m in r["movers"]] == [
        ("Sona", "W"), ("Kog'Maw", "E")], r["movers"]
    for m in r["movers"]:
        assert m["sr"] == "maxed first", m
        assert m["badgeSize"] >= 16, m
        assert m["over"] <= 0, m
        assert m["text"] == m["name"] + m["badge"] + "maxed first", m
    assert r["pps"] == ["+16.09pp", "-13.17pp"]
    assert r["railTop"] is not None and r["railTop"] < r["innerH"], r
    assert r["pageOver"] <= 0 and r["tableOver"] <= 0, r
    assert not errors, errors[:3]


def test_the_other_rails_draw_no_skill_badge(mock_server, pw_browser):
    ctx, page, errors = _open_skills(mock_server, pw_browser, 1920, 920)
    try:
        counts = {}
        for key in ("items", "runes", "spells"):
            page.click(f'#bi-tabs [data-bi-tab="{key}"]')
            page.wait_for_selector(f"#bi-summary-{key} .bi-sum-block",
                                   timeout=10_000)
            counts[key] = page.evaluate(
                f"document.querySelectorAll('#bi-summary-{key} "
                f".bi-skill-badge, #bi-summary-{key} .bi-sum-name .bi-sr')"
                ".length")
    finally:
        page.close()
        ctx.close()
    assert counts == {"items": 0, "runes": 0, "spells": 0}, counts
    assert not errors, errors[:3]
