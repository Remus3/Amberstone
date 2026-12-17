"""S144-U-748: the ARAM balance grid says what it is, and whether each change is a buff or a nerf.

tests/snapshot_panels/test_aram_balance_spoken_s144u748.py

The ARAM balance grid (#aram-balance-panel, web/js/panels/aram_balance.js)
renders on the dashboard Active Match view and as the in-game overlay widget
w-arambalance. Before this pin Chromium's accessibility tree for it (CDP
Accessibility, the real page) was loose texts in unnamed generics: the head,
then per row "YOU", "Lee Sin", "DMG dealt", "+5%", "DMG taken", "-5%" ...
- nothing named the panel or grouped a row with its champion;
- buff vs nerf was said only by colour: "DMG taken -5%" painted --ovx-good
  is a buff, which the sign alone does not say (a lower DMG taken is good);
- the flat ability-haste chip read "AH" "+20 AH", the unit twice (painted
  "AH +20 AH" too);
- a modifier the map carries as junk painted "?", read as "question mark".

The contract pinned here, read from Chromium's own accessibility tree on the
real page (dashboard and overlay; the ui_mock ARAM fixture with a roster of
real champions and the real 16.23.1 modifiers the S144-U-746 pin carries):
- the panel is one group named "ARAM balance" (natural case: the painted head
  is CSS-uppercase eyebrow text and stays as painted);
- the loaded grid is a list named "ARAM changes by champion", one listitem
  per row, YOU first;
- each chip reads its label, its value, then a visually hidden .ab-sr suffix
  ", buff" / ", nerf" from the same rule that picks its colour; a junk value
  reads ", unknown" after the "?"; a "no ARAM changes" row has no chip;
- the AH chip paints and reads "AH" "+20", the unit once;
- the painted text stays the one accessible copy: nothing in the panel is
  aria-hidden, and each .ab-sr is an absolute 1px clipped box that paints
  nothing;
- the unavailable state is the same named group holding its head and retry
  line, with no list.
"""
from __future__ import annotations

import copy
import json
import math

import pytest

from tests.snapshot_panels.test_aram_balance_display_names_s144u746 import (
    _BALANCE_MAP,
    _ROSTER,
    _fixture,
)
from tests.snapshot_panels.test_overlay_launcher_menu_names_s144u738 import _ax

_PANEL = "#aram-balance-panel"

# aram_balance.js _AB_FIELDS: (key, label, flat, goodWhenUp), render order.
_FIELDS = [
    ("aramDamageDealt", "DMG dealt", False, True),
    ("aramDamageTaken", "DMG taken", False, False),
    ("aramHealing", "Healing", False, True),
    ("aramShielding", "Shielding", False, True),
    ("aramTenacity", "Tenacity", False, True),
    ("aramAttackSpeed", "Atk speed", False, True),
    ("aramAbilityHaste", "AH", True, True),
]
_KINDS = ["YOU"] + ["ALLY"] * 4 + ["ENEMY"] * 5


def _js_num(r: float) -> str:
    return str(int(r)) if float(r).is_integer() else repr(r)


def _chip(value, flat, good_when_up):
    """(painted value, spoken suffix) the way the panel words one chip."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return "?", ", unknown"
    n = value if flat else (value - 1.0) * 100
    r = math.floor(n * 10 + 0.5) / 10  # JS Math.round(n * 10) / 10
    text = ("+" if r >= 0 else "") + _js_num(r) + ("" if flat else "%")
    if r == 0:
        return text, ""
    good = (r > 0) if good_when_up else (r < 0)
    return text, ", buff" if good else ", nerf"


def _spoken(balance):
    """The StaticText sequence every row must read, row by row."""
    rows = []
    for kind, (name, cid) in zip(_KINDS, _ROSTER):
        fields = balance["champions"].get(cid, {})
        texts = [kind, name]
        any_chip = False
        for key, label, flat, up in _FIELDS:
            if key not in fields:
                continue
            any_chip = True
            val, suffix = _chip(fields[key], flat, up)
            texts += [label, val] + ([suffix] if suffix else [])
        if not any_chip:
            texts.append("no ARAM changes")
        rows.append(texts)
    return rows


# The painted panel: every row's painted values, every .ab-sr box, and every
# aria-hidden node (none allowed).
_PAINTED = """
() => {
  const p = document.querySelector('#aram-balance-panel');
  return {
    vals: Array.from(p.querySelectorAll('.ab-row')).map((r) =>
      Array.from(r.querySelectorAll('.ab-chip')).map((c) => [
        (c.querySelector('.ab-chip-label') || {}).textContent || null,
        (c.querySelector('.ab-chip-val') || {}).textContent || null])),
    sr: Array.from(p.querySelectorAll('.ab-sr')).map((s) => {
      const b = s.getBoundingClientRect();
      return {text: s.textContent, w: b.width, h: b.height,
              pos: getComputedStyle(s).position};
    }),
    hidden: Array.from(p.querySelectorAll('[aria-hidden]'))
      .map((e) => e.className),
  };
}
"""


def _open(pw_browser, mock_server, *, overlay, balance, status=200):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    body = _fixture()
    ctx.route("**/data/ui_mock/active_match_aram.json",
              lambda route: route.fulfill(
                  status=200, content_type="application/json", body=body))
    ctx.route("**/api/aram-balance",
              lambda route: route.fulfill(
                  status=status, content_type="application/json",
                  body=json.dumps(balance)))
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if overlay:
        url = mock_server.url + "/?ui_mock=1&mode=aram&overlay=1"
    else:
        url = mock_server.url + "/?ui_mock=1&mode=aram#active-match"
    page.goto(url, wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors


def _junk_map():
    m = copy.deepcopy(_BALANCE_MAP)
    # A malformed value (a string) on one real field: the S144-T-1842 "?".
    m["champions"]["TahmKench"]["aramHealing"] = "1.1"
    return m


_CASES = {"real": _BALANCE_MAP, "junk": _junk_map()}


@pytest.mark.parametrize("case", list(_CASES))
@pytest.mark.parametrize("overlay", [False, True], ids=["dashboard", "overlay"])
def test_every_row_says_its_champion_and_each_change_as_buff_or_nerf(
        mock_server, pw_browser, overlay, case):
    balance = _CASES[case]
    ctx, page, errors = _open(pw_browser, mock_server, overlay=overlay,
                              balance=balance)
    try:
        page.wait_for_function(
            "document.querySelectorAll('#aram-balance-panel .ab-row').length"
            f" >= {len(_ROSTER)}", timeout=10_000)
        page.wait_for_timeout(300)
        painted = page.evaluate(_PAINTED)
        cdp = ctx.new_cdp_session(page)
        panel = _ax(page, cdp, _PANEL)
        lists = _ax(page, cdp, _PANEL, role="list")
        items = _ax(page, cdp, _PANEL, role="listitem")
        rows = []
        for i in range(len(_ROSTER)):
            sel = f"{_PANEL} .ab-grid > .ab-row:nth-child({i + 1})"
            rows.append([t["name"] for t in
                         _ax(page, cdp, sel, role="StaticText")])
    finally:
        ctx.close()

    assert panel and panel[0]["role"] == "group", panel
    assert panel[0]["name"] == "ARAM balance", panel
    assert [(n["role"], n["name"]) for n in lists] == [
        ("list", "ARAM changes by champion")], lists
    assert len(items) == len(_ROSTER), items
    assert rows == _spoken(balance), (
        "each row must read kind, champion, then each change as label, "
        f"value and buff / nerf; got {rows}")

    # The painted chips: label and value as before, the AH unit once.
    want_vals = []
    for (_name, cid) in _ROSTER:
        fields = balance["champions"].get(cid, {})
        want_vals.append([[label, _chip(fields[key], flat, up)[0]]
                          for key, label, flat, up in _FIELDS
                          if key in fields])
    assert painted["vals"] == want_vals, painted["vals"]
    assert ["AH", "+20"] in [c for r in painted["vals"] for c in r]
    # The suffix paints nothing; nothing painted is aria-hidden.
    assert painted["sr"], "no .ab-sr suffix rendered"
    for s in painted["sr"]:
        assert s["pos"] == "absolute" and s["w"] <= 1 and s["h"] <= 1, s
    assert painted["hidden"] == [], painted["hidden"]
    assert errors == [], errors


@pytest.mark.parametrize("overlay", [False, True], ids=["dashboard", "overlay"])
def test_the_unavailable_panel_is_the_same_named_group(
        mock_server, pw_browser, overlay):
    ctx, page, errors = _open(
        pw_browser, mock_server, overlay=overlay, status=503,
        balance={"ok": False, "error": "aram-balance unavailable - see logs"})
    try:
        page.wait_for_selector(f"{_PANEL} .ab-empty", state="visible",
                               timeout=10_000)
        page.wait_for_function(
            "(document.querySelector('#aram-balance-panel .ab-head') || {})"
            ".textContent === 'ARAM balance unavailable'", timeout=10_000)
        cdp = ctx.new_cdp_session(page)
        panel = _ax(page, cdp, _PANEL)
        lists = _ax(page, cdp, _PANEL, role="list")
        texts = [t["name"] for t in _ax(page, cdp, _PANEL, role="StaticText")]
    finally:
        ctx.close()
    assert panel and (panel[0]["role"], panel[0]["name"]) == (
        "group", "ARAM balance"), panel
    assert lists == [], lists
    # The head is CSS-uppercase eyebrow text; Chromium names the transformed
    # text. It stays as painted (the group carries the natural-case name).
    assert texts == ["ARAM BALANCE UNAVAILABLE",
                     "Balance data did not load - retrying."], texts
    assert errors == [], errors
