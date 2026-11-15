"""
tests/snapshot_panels/test_home_recent_card_items_honest.py
S144-U-465 (s144 uiux): the Home RECENT card (web/js/main.js
`_homeRenderRecent`) reads the stored build items and match id only when
each is honest.

THE DEFECT. `_homeRenderRecent` read `m.items` by `.length` and index, so
  - a string "3031" painted 4 one-character item icons ("3", "0", "3", "1");
  - an object with a `length` key painted its indexed values as item ids;
  - a string id "3031", a fractional, negative, boolean, list or object id
    inside the list was painted as an icon URL ("true.png", "3006.png" from
    [3006], "[object Object].png");
and `card.dataset.matchId = m.match_id || ""` stamped "[object Object]" or
"3006" (from a list) into the card's data-match-id.

THE RULING. dashboard/builders_home.py `_lcu_build_items` writes a list of
six integers (0 = empty slot) or []. An item icon paints only for a positive
integer id taken from a real list; anything else is an empty (hidden) slot,
and a non-list `items` reads as [] (the pre-ingest shape). At most 6 slots,
as before. The builder writes no `match_id`; the card carries one only when
it is honest text (trimmed) or a positive integer, else "".

WHAT IS MEASURED (headless Chromium, rendered DOM, never a grep): each card's
painted item ids (from the icon src), its slot count, its data-match-id, that
the Home render ran past the RECENT cards (the TONIGHT'S PICK card painted)
and zero page errors. Junk rows are synthetic; no game data.
"""
import json
import re
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"
TS = "2025-01-16 18:05:00"

_MISSING = object()
FULL = [3094, 3006, 3144, 3072, 3046, 3158]
# (items, match_id) -> (painted item ids, slot count, data-match-id)
_CASES = [
    # honest baseline, the builder's own shape (0 = empty slot)
    ([3094, 3006, 0, 3072, 0, 0], _MISSING, [3094, 3006, 3072], 6, ""),
    (FULL, _MISSING, FULL, 6, ""),
    ([], _MISSING, [], 6, ""),
    # a 7th id never adds a slot
    (FULL + [3340], _MISSING, FULL, 6, ""),
    # a string painted one icon per character
    ("3031", _MISSING, [], 6, ""),
    # an object with a length painted its values
    ({"length": 2, "0": 3031, "1": 3006}, _MISSING, [], 6, ""),
    # junk ids inside a real list
    (["3031", 3006], _MISSING, [3006], 2, ""),
    ([3031.5, -1, True, [3006], {"i": 1}, 3006], _MISSING, [3006], 6, ""),
    (None, _MISSING, [], 6, ""),
    (_MISSING, _MISSING, [], 6, ""),
    # the match id is honest text or a positive integer, else ""
    ([3006], "  NA1_1000000911  ", [3006], 1, "NA1_1000000911"),
    ([3006], 1000000912, [3006], 1, "1000000912"),
    ([3006], {"id": 1}, [3006], 1, ""),
    ([3006], [1000000913], [3006], 1, ""),
    ([3006], True, [3006], 1, ""),
    ([3006], -5, [3006], 1, ""),
    ([3006], 1.5, [3006], 1, ""),
    ([3006], "   ", [3006], 1, ""),
]


def _fulfil(text):
    def handler(route):
        route.fulfill(status=200, content_type="application/json", body=text)
    return handler


_READY = (
    "document.body.dataset.view === 'home' && document.querySelectorAll("
    "'#home-recent-list .home-recent-card').length === 3")

_READ = r"""() => ({
  cards: Array.from(document.querySelectorAll(
    '#home-recent-list .home-recent-card')).map((c) => ({
      srcs: Array.from(c.querySelectorAll(
        '.home-recent-items .home-recent-item-icon')).map(
          (i) => i.getAttribute('src')),
      slots: c.querySelectorAll('.home-recent-items .home-recent-item-slot')
        .length,
      painted: c.querySelectorAll(
        '.home-recent-items .home-recent-item-slot:not(.empty)').length,
      matchId: c.getAttribute('data-match-id'),
  })),
  pickHidden: document.getElementById('home-coach-pick').hidden,
  pickChamp: document.getElementById('home-coach-pick-champ').textContent,
})"""

_SRC = re.compile(r"^/data/ddragon/[^/]+/img/item/(\d+)\.png$")


def _ids(srcs):
    out = []
    for s in srcs:
        m = _SRC.match(s or "")
        assert m, s
        out.append(int(m.group(1)))
    return out


def _load(mock_server, pw_browser, body):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data/ui_mock/home.json", _fulfil(json.dumps(body)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(_READY, timeout=12_000)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got


def _home():
    return json.loads((MOCK / "home.json").read_text(encoding="utf-8"))


def _pick_champ(body):
    c = (body.get("tonight_pick") or {}).get("champion")
    return c.strip() if isinstance(c, str) else ""


def test_home_recent_card_items_and_match_id_read_only_when_honest(
        mock_server, pw_browser):
    for i in range(0, len(_CASES), 3):
        chunk = _CASES[i:i + 3]
        while len(chunk) < 3:
            chunk = chunk + [_CASES[0]]
        body = _home()
        rows = []
        for items, mid, _ids_want, _slots, _mid_want in chunk:
            row = dict(body["recent"][0])
            row.update({"mode": "SR", "timestamp": TS})
            row.pop("items", None)
            row.pop("match_id", None)
            if items is not _MISSING:
                row["items"] = items
            if mid is not _MISSING:
                row["match_id"] = mid
            rows.append(row)
        body["recent"] = rows
        got = _load(mock_server, pw_browser, body)
        for j, (items, mid, ids_want, slots, mid_want) in enumerate(chunk):
            card = got["cards"][j]
            case = (items if items is not _MISSING else "missing",
                    mid if mid is not _MISSING else "missing")
            assert _ids(card["srcs"]) == ids_want, (case, card)
            assert card["painted"] == len(ids_want), (case, card)
            assert card["slots"] == slots, (case, card)
            assert card["matchId"] == mid_want, (case, card)
        champ = _pick_champ(body)
        assert champ and got["pickHidden"] is False, got
        assert got["pickChamp"] == champ, got


def test_shipped_home_fixture_cards_paint_their_items(mock_server, pw_browser):
    body = _home()
    got = _load(mock_server, pw_browser, body)
    for row, card in zip(body["recent"][:3], got["cards"]):
        want = [i for i in row["items"][:6] if i]
        assert want, row
        assert _ids(card["srcs"]) == want, (row, card)
