"""
tests/snapshot_panels/test_lobby_tag_and_crown_names.py
S144-U-353 (s144 uiux): the Pre-Game Lobby's Top 8 tag button names the
member whose tag it edits, and the PARTY leader crown is a named image.

Two defects, both found by S144-U-352's audit (its FUTURE rows 1 and 2):

1. The Top 8 tag cell (`data-action="edit-tag"`, a real <button> since
   RM-980) took its accessible name from its visible text only: every
   untagged row's button was named "+ tag" and a tagged row's was its bare
   tag ("duo"). A screen reader tabbing the list heard "+ tag" once per
   untagged row and could not tell whose tag each one edits (WCAG 2.4.6 /
   4.1.2), and a tagged row's button never said it edits anything. Each
   button is now named for its member, by the row's visible game name:
     untagged  "Add tag for <name>"
     tagged    "<tag>, edit tag for <name>"
   A tagged name starts with the tag the button shows (WCAG 2.5.3 label in
   name); an untagged name carries the visible word "tag" (the "+" is a
   symbol). The visible text and the title tooltip are unchanged.

2. The leader crown <span> carried aria-label="Party leader" with no role.
   A <span> is a generic element, on which ARIA 1.2 prohibits aria-label,
   so the browser dropped the name the span declared and the only name in
   the tree came from the inner <img alt>. The span is now role="img"
   named "Party leader" (its title tooltip on the same node), and the
   inner <img> is alt="" so the crown is announced once, not twice.

Names and roles are read through Playwright's role query (the browser's
computed accessible name and role, exact match), never by grepping the
attribute.

Drive path: the RM-338 harness (_open_lobby_stability, as _open_top8 in
test_lobby_hit_targets.py uses it) with its own 3-entry /api/top8 seed
carrying one untagged and two tagged entries (synthetic ids, RM-906) and
the 2-member party where self (SamplePlayer) leads.
"""
import copy

from tests.snapshot_panels.test_lobby_render_stability import (
    _POLL_LCU,
    _open_lobby_stability,
)

_TAG_SEED = [
    {"riot_id": "Alpha#AAA", "summoner_name": "Alpha", "user_tag": "duo",
     "games_with_me": 11, "preferred_role": "TOP", "rank": None},
    {"riot_id": "Bravo#BBB", "summoner_name": "Bravo",
     "games_with_me": 22, "preferred_role": "MIDDLE", "rank": None},
    {"riot_id": "Charlie#CCC", "summoner_name": "Charlie", "user_tag": "flex",
     "games_with_me": 33, "preferred_role": "UTILITY", "rank": None},
]

# (data-idx, expected computed name, visible text)
_TAGS = [
    ("0", "duo, edit tag for Alpha", "duo"),
    ("1", "Add tag for Bravo", "+ tag"),
    ("2", "flex, edit tag for Charlie", "flex"),
]


def _open(mock_server, pw_browser):
    ctx, page, errors, _hits = _open_lobby_stability(
        pw_browser, mock_server, top8=_TAG_SEED, poll=True,
        ui_mock=False, lcu=copy.deepcopy(_POLL_LCU),
    )
    page.wait_for_function(
        "document.querySelectorAll("
        "'#lv-top8-list .lv-top8-tag[data-action=\"edit-tag\"]').length >= 3",
        timeout=15_000,
    )
    page.wait_for_selector(".lv-member-leader-crown", timeout=15_000)
    return ctx, page, errors


def test_top8_tag_button_names_its_member(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        top8 = page.locator("#lv-top8-list")
        bad = []
        for idx, name, text in _TAGS:
            hit = top8.get_by_role("button", name=name, exact=True)
            if hit.count() != 1:
                bad.append(f"{name!r}: {hit.count()} buttons carry it")
                continue
            got = (hit.get_attribute("data-action"), hit.get_attribute("data-idx"))
            if got != ("edit-tag", idx):
                bad.append(f"{name!r} is on {got}, expected ('edit-tag', {idx!r})")
            if hit.text_content().strip() != text:
                bad.append(f"{name!r}: visible text changed to {hit.text_content()!r}")
            if hit.get_attribute("title") != "Click to edit tag":
                bad.append(f"{name!r}: title changed to {hit.get_attribute('title')!r}")
        for old in ("+ tag", "duo", "flex"):
            n = top8.get_by_role("button", name=old, exact=True).count()
            if n:
                bad.append(f"{n} x row-blind name {old!r} remains")
        assert not bad, "Top 8 tag buttons:\n  " + "\n  ".join(bad)
        assert not errors, f"JS errors [tag names]: {errors[:3]}"
    finally:
        ctx.close()


def test_party_leader_crown_is_one_named_image(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        rows = page.locator(".lobby-member-row")
        crowns = rows.get_by_role("img", name="Party leader", exact=True)
        assert crowns.count() == 1, (
            f"{crowns.count()} images named 'Party leader' in the party rows; "
            "expected exactly one (the crown, announced once)"
        )
        cls = crowns.get_attribute("class") or ""
        assert "lv-member-leader-crown" in cls.split(), (
            f"the 'Party leader' image is {cls!r}, not the crown slot span: "
            "the span's own aria-label is dropped (no role)"
        )
        assert crowns.get_attribute("title") == "Party leader"
        # The crown picture itself still renders inside the named slot.
        assert page.locator(".lv-member-leader-crown img.lv-crown-img").count() == 1
        assert not errors, f"JS errors [crown name]: {errors[:3]}"
    finally:
        ctx.close()


def test_no_party_or_top8_generic_carries_a_dropped_name(mock_server, pw_browser):
    """No element in the party or Top 8 rows carries aria-label on a node
    whose role is generic (a <span> / <div> with no role attribute): ARIA
    prohibits it, so the browser drops that name."""
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        dropped = page.evaluate(
            """() => Array.from(document.querySelectorAll(
                '.lobby-member-row [aria-label], #lv-top8-list [aria-label]'))
              .filter((el) => /^(SPAN|DIV)$/.test(el.tagName)
                              && !el.hasAttribute('role'))
              .map((el) => el.className + ' = ' + el.getAttribute('aria-label'))"""
        )
        assert not dropped, "aria-label on a generic node:\n  " + "\n  ".join(dropped)
        assert not errors, f"JS errors [generic names]: {errors[:3]}"
    finally:
        ctx.close()
