"""
tests/snapshot_panels/test_lobby_row_actions_name_their_member.py
S144-U-352 (s144 uiux): a per-row lobby action button names the member it acts on.

Before this slice every icon-only action button in the Pre-Game Lobby's
PARTY rows and "My Top 8" rows carried the same accessible name on every
row: "Copy username", "Promote to leader", "Kick" (party) and "Invite",
"Move up", "Move down", "Remove" (Top 8). A screen reader tabbing a full
Top 8 heard eight identical "Remove" buttons and could not tell whose
entry each one deletes (WCAG 2.4.6 / 4.1.2: the name must say what the
control acts on; the row's own name cell is not part of the button's name).

Each button now names its member by the name the row shows (the Riot ID's
game-name half, the same text as the row's name cell):
  party  copy     "Copy username of <name>"
  party  promote  "Promote <name> to leader"
  party  kick     "Kick <name> from party"
  top 8  invite   "Invite <name> to lobby"
  top 8  up/down  "Move <name> up" / "Move <name> down"
  top 8  remove   "Remove <name> from Top 8"
The visible glyphs and the title tooltips are unchanged.

The names are read through Playwright's role query (the browser's computed
accessible name, exact match), never by grepping the attribute.

Drive path: the RM-338 harness (_open_top8 in test_lobby_hit_targets.py):
a 3-entry /api/top8 seed (Alpha, Bravo, Charlie; synthetic ids, RM-906) and
a 2-member party where self (SamplePlayer) leads, so the other member
(Brawler) carries copy, promote and kick.
"""
from tests.snapshot_panels.test_lobby_hit_targets import _open_top8

# (data-action, data-idx, expected computed name, visible glyph, title)
_TOP8 = []
for _i, _n in enumerate(("Alpha", "Bravo", "Charlie")):
    _TOP8 += [
        ("invite", str(_i), f"Invite {_n} to lobby", "\u2795", "Invite to lobby"),
        ("up", str(_i), f"Move {_n} up", "\u25b2", "Move up"),
        ("down", str(_i), f"Move {_n} down", "\u25bc", "Move down"),
        ("remove", str(_i), f"Remove {_n} from Top 8", "\u2715", "Remove from Top 8"),
    ]

# (data-action, data-ign, expected computed name, visible glyph or None, title)
_PARTY = [
    ("copy", "SamplePlayer#Trist", "Copy username of SamplePlayer", None, "Copy username"),
    ("copy", "Brawler#NA1", "Copy username of Brawler", None, "Copy username"),
    ("promote", "Brawler#NA1", "Promote Brawler to leader", "\u2b06", "Promote to leader"),
    ("kick", "Brawler#NA1", "Kick Brawler from party", "\u2715", "Kick from party"),
]

_OLD_SHARED_NAMES = (
    "Copy username", "Promote to leader", "Kick",
    "Invite", "Move up", "Move down", "Remove",
)


def test_top8_row_actions_name_their_member(mock_server, pw_browser):
    ctx, page, errors = _open_top8(mock_server, pw_browser)
    try:
        top8 = page.locator("#lv-top8-list")
        bad = []
        for action, idx, name, glyph, title in _TOP8:
            hit = top8.get_by_role("button", name=name, exact=True)
            if hit.count() != 1:
                bad.append(f"{name!r}: {hit.count()} buttons carry it")
                continue
            got = (hit.get_attribute("data-action"), hit.get_attribute("data-idx"))
            if got != (action, idx):
                bad.append(f"{name!r} is on {got}, expected {(action, idx)}")
            if hit.text_content().strip() != glyph:
                bad.append(f"{name!r}: visible glyph changed to {hit.text_content()!r}")
            if hit.get_attribute("title") != title:
                bad.append(f"{name!r}: title changed to {hit.get_attribute('title')!r}")
        assert not bad, "Top 8 row actions:\n  " + "\n  ".join(bad)
        assert not errors, f"JS errors [top8 names]: {errors[:3]}"
    finally:
        ctx.close()


def test_party_row_actions_name_their_member(mock_server, pw_browser):
    ctx, page, errors = _open_top8(mock_server, pw_browser)
    try:
        page.wait_for_selector('.lv-member-action[data-action="kick"]', timeout=15_000)
        bad = []
        for action, ign, name, glyph, title in _PARTY:
            hit = page.get_by_role("button", name=name, exact=True)
            if hit.count() != 1:
                bad.append(f"{name!r}: {hit.count()} buttons carry it")
                continue
            got = (hit.get_attribute("data-action"), hit.get_attribute("data-ign"))
            if got != (action, ign):
                bad.append(f"{name!r} is on {got}, expected {(action, ign)}")
            if glyph is not None and hit.text_content().strip() != glyph:
                bad.append(f"{name!r}: visible glyph changed to {hit.text_content()!r}")
            if hit.get_attribute("title") != title:
                bad.append(f"{name!r}: title changed to {hit.get_attribute('title')!r}")
        assert not bad, "party row actions:\n  " + "\n  ".join(bad)
        assert not errors, f"JS errors [party names]: {errors[:3]}"
    finally:
        ctx.close()


def test_no_lobby_row_action_keeps_a_row_blind_name(mock_server, pw_browser):
    """No party or Top 8 row action is left with the old name that every
    row shared (a guard against one action being missed)."""
    ctx, page, errors = _open_top8(mock_server, pw_browser)
    try:
        page.wait_for_selector('.lv-member-action[data-action="kick"]', timeout=15_000)
        left = []
        for scope in ("#lv-top8-list", ".lobby-member-row"):
            for old in _OLD_SHARED_NAMES:
                n = page.locator(scope).get_by_role("button", name=old, exact=True).count()
                if n:
                    left.append(f"{scope}: {n} x {old!r}")
        assert not left, "row-blind names remain:\n  " + "\n  ".join(left)
        assert not errors, f"JS errors [row-blind names]: {errors[:3]}"
    finally:
        ctx.close()
