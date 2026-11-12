"""
tests/snapshot_panels/test_lobby_top8_online_dot_name.py
S144-U-354 (s144 uiux): the Pre-Game Lobby's Top 8 online status dot is a
named image, so the online state reaches assistive tech, not only a mouse
hover.

The defect (S144-U-353's audit, its FUTURE row 1): each Top 8 row ends its
data cells with a status dot, `<span class="lv-top8-dot ...">`, a filled
--good disc when the member is online and a hollow ring when offline (an
empty slot draws the hollow ring too). The dot is the only place the row
says online or offline in words, and those words lived in a title tooltip
on a generic <span> with no role: the dot was not in the accessibility tree
at all, so a screen reader reading the row heard the name, games, role,
rank and tag but never whether the member is online (WCAG 1.1.1 / 1.3.1).
The offline row's soft tint is colour only and an in-party row drops it.

Each dot is now role="img" named for the state it draws, the same word its
title tooltip shows:
  member online    "Online"
  member offline   "Offline"
  empty slot       "Empty slot"
The visible dot (its classes) and the title are unchanged.

Names and roles are read through Playwright's role query (the browser's
computed accessible name and role, exact match), never by grepping the
attribute.

Drive path: the RM-338 harness (_open_lobby_stability, as
test_lobby_tag_and_crown_names.py uses it) with its own 3-entry /api/top8
seed, one member online and two offline (synthetic ids, RM-906), so the
8-slot list draws 3 member dots and 5 empty-slot dots.
"""
import copy

from tests.snapshot_panels.test_lobby_render_stability import (
    _POLL_LCU,
    _open_lobby_stability,
)

_DOT_SEED = [
    {"riot_id": "Alpha#AAA", "summoner_name": "Alpha", "is_online": True,
     "games_with_me": 11, "preferred_role": "TOP", "rank": None},
    {"riot_id": "Bravo#BBB", "summoner_name": "Bravo", "is_online": False,
     "games_with_me": 22, "preferred_role": "MIDDLE", "rank": None},
    {"riot_id": "Charlie#CCC", "summoner_name": "Charlie",
     "games_with_me": 33, "preferred_role": "UTILITY", "rank": None},
]

# (row index, expected name, expected state class)
_MEMBER_DOTS = [
    (0, "Online", "lv-top8-dot-on"),
    (1, "Offline", "lv-top8-dot-off"),
    (2, "Offline", "lv-top8-dot-off"),
]
_TOP8_MAX = 8


def _open(mock_server, pw_browser):
    ctx, page, errors, _hits = _open_lobby_stability(
        pw_browser, mock_server, top8=_DOT_SEED, poll=True,
        ui_mock=False, lcu=copy.deepcopy(_POLL_LCU),
    )
    page.wait_for_function(
        "document.querySelectorAll('#lv-top8-list .lv-top8-dot').length >= 8"
        " && document.querySelectorAll("
        "'#lv-top8-list .lv-top8-tag[data-action=\"edit-tag\"]').length >= 3",
        timeout=15_000,
    )
    return ctx, page, errors


def test_top8_member_dot_names_its_online_state(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        rows = page.locator("#lv-top8-list > li")
        bad = []
        for i, name, state_cls in _MEMBER_DOTS:
            row = rows.nth(i)
            hit = row.get_by_role("img", name=name, exact=True)
            if hit.count() != 1:
                bad.append(f"row {i}: {hit.count()} images named {name!r}")
                continue
            cls = (hit.get_attribute("class") or "").split()
            if "lv-top8-dot" not in cls or state_cls not in cls:
                bad.append(f"row {i}: {name!r} is on {cls}, not the "
                           f"{state_cls} dot")
            if hit.get_attribute("title") != name:
                bad.append(f"row {i}: title changed to "
                           f"{hit.get_attribute('title')!r}")
        assert not bad, "Top 8 online dots:\n  " + "\n  ".join(bad)
        assert not errors, f"JS errors [online dot]: {errors[:3]}"
    finally:
        ctx.close()


def test_top8_empty_slot_dot_is_named(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        top8 = page.locator("#lv-top8-list")
        empty = top8.locator("li.is-placeholder").get_by_role(
            "img", name="Empty slot", exact=True)
        want = _TOP8_MAX - len(_DOT_SEED)
        assert empty.count() == want, (
            f"{empty.count()} empty-slot dots are named 'Empty slot'; "
            f"expected {want} (one per placeholder row)"
        )
        # Every dot in the list is a named image: none is left out of the
        # tree, and the three state names account for all eight.
        counts = {n: top8.get_by_role("img", name=n, exact=True).count()
                  for n in ("Online", "Offline", "Empty slot")}
        assert counts == {"Online": 1, "Offline": 2, "Empty slot": want}, counts
        assert top8.locator(".lv-top8-dot").count() == _TOP8_MAX
        assert not errors, f"JS errors [empty slot dot]: {errors[:3]}"
    finally:
        ctx.close()
