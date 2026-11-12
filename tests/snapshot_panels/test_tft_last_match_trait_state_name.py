"""
tests/snapshot_panels/test_tft_last_match_trait_state_name.py
S144-U-381 (s144 uiux): on the TFT Post Game Review, each trait chip says
whether the trait was active, in words, to a screen reader and on hover.

WHY. web/js/panels/last_match.js _renderTftLastMatch draws the Traits list
as chips "<name> <units>" and, when the record carries trait tiers (a merged
end-of-game + match-history record: tft/tft_placement.py merge sets
active = tier > 0), marks each chip data-active "1" / "0". The state was drawn
only as style (an accent border and full text for active, faint text for
inactive), so a screen reader read "Lunar 3" and "Brawler 1" alike and never
learned which traits were live - the one thing a trait list is for.

MEASURED headless under /?ui_mock=1&mode=tft#last-match at 1920x920, the
stock fixture's trait list replaced (page.route) with the traits of the same
game as tft.tft_placement.merge builds them from RC's stored end-of-game and
match-history records (13 traits, 8 active, 5 inactive; no id copied): the
accessibility tree named every chip by its visible text only ("Lunar 3",
"Brawler 1"), no aria-label, no title. Contrast was already fine (inactive
4.88 - 5.35:1 over six themes), so the paint is unchanged.

Fix: a chip whose state is known carries aria-label and title
"<name>, <n> unit(s), active|inactive" (the visible name first). A chip
whose state is unknown (an end-of-game-only record, the stock fixture) is
left exactly as it was.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURE = Path(__file__).resolve().parents[2] / "web/data/ui_mock/last_match_tft.json"

# (name, units, tier) as tft.tft_placement.merge builds them for the fixture's
# game from the stored end-of-game + match-history pair (measured 2026-11-12).
_TRAITS = [
    ("Lunar", 3, 2), ("Flora Fatalis", 2, 2), ("Blossom", 3, 1),
    ("Executioner", 2, 1), ("Spellweaver", 2, 1), ("Vanguard", 2, 1),
    ("Attuned", 1, 1), ("Emerald Aspect", 1, 1), ("Brawler", 1, 0),
    ("Defender", 1, 0), ("Hunter", 1, 0), ("Rapidfire", 1, 0),
    ("Ravager", 1, 0),
]

_READ = """() => [...document.querySelectorAll('#lm-tft [data-list="traits"] > .lm-tft-trait')]
  .map((e) => ({text: e.textContent.trim(), act: e.dataset.active,
                label: e.getAttribute('aria-label'), title: e.getAttribute('title')}))"""


def _expect(name, units, active):
    unit = "unit" if units == 1 else "units"
    return f"{name}, {units} {unit}, {'active' if active else 'inactive'}"


def _open(mock_server, pw_browser, traits=None, augments=None):
    body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    match = body.get("match", body)
    if traits is not None:
        match["traits"] = traits
    if augments is not None:
        match["augments"] = augments
        match["augments_recorded"] = True
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/last_match_tft.json",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(body)),
    )
    page.goto(mock_server.url + "/?ui_mock=1&mode=tft#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "!!document.querySelector('#lm-tft [data-list=\"traits\"] > .lm-tft-trait')",
        timeout=10_000,
    )
    return ctx, page, errors


@pytest.fixture
def tiers_known(mock_server, pw_browser):
    traits = [{"name": n, "id": n, "units": u, "tier": t, "active": t > 0}
              for n, u, t in _TRAITS]
    ctx, page, errors = _open(mock_server, pw_browser, traits)
    try:
        yield page, errors
    finally:
        page.close()
        ctx.close()


def test_a_known_trait_state_is_named_in_words(tiers_known):
    page, errors = tiers_known
    got = page.evaluate(_READ)
    assert len(got) == len(_TRAITS)
    assert page.locator("#lm-tft .lm-tft-section h3").nth(1).inner_text().strip().lower() == "traits"
    for row, (name, units, tier) in zip(got, _TRAITS):
        want = _expect(name, units, tier > 0)
        # The paint and the visible text are unchanged.
        assert row["text"] == f"{name} {units}", row
        assert row["act"] == ("1" if tier > 0 else "0"), row
        assert row["label"] == want, row
        assert row["title"] == want, row
    assert not errors, errors[:3]


def test_the_accessibility_tree_hears_active_and_inactive(tiers_known):
    page, _ = tiers_known
    traits = page.locator('#lm-tft [data-list="traits"]')
    for name, units, tier in _TRAITS:
        want = _expect(name, units, tier > 0)
        assert traits.get_by_role("listitem", name=want, exact=True).count() == 1, want
    # 8 active, 5 inactive, in the record's own order.
    snap = traits.aria_snapshot()
    assert snap.count(", active") == 8 and snap.count(", inactive") == 5, snap


def test_units_missing_or_state_unknown_inside_a_known_list(mock_server, pw_browser):
    traits = [
        {"name": "Lunar", "id": "Lunar", "units": 3, "tier": 2, "active": True},
        {"name": "Hunter", "id": "Hunter", "units": None, "tier": 0, "active": False},
        {"name": "Attuned", "id": "Attuned", "units": 1, "active": None},
    ]
    # The Augments list reuses the chip class; its chips are not traits and
    # must not take a trait's label (augment names are made up, not real).
    ctx, page, errors = _open(mock_server, pw_browser, traits,
                              augments=["Augment A", "Augment B"])
    try:
        got = page.evaluate(_READ)
        aug = page.evaluate(
            "() => [...document.querySelectorAll('#lm-tft .lm-tft-traits:not([data-list]) > li')]"
            ".map((e) => [e.textContent.trim(), e.getAttribute('aria-label'), e.getAttribute('title')])")
    finally:
        page.close()
        ctx.close()
    assert [r["label"] for r in got] == ["Lunar, 3 units, active", "Hunter, inactive", None]
    assert [r["title"] for r in got] == ["Lunar, 3 units, active", "Hunter, inactive", None]
    assert [r["text"] for r in got] == ["Lunar 3", "Hunter -", "Attuned 1"]
    assert aug == [["Augment A", None, None], ["Augment B", None, None]]
    assert not errors, errors[:3]


def test_the_stock_end_of_game_record_is_unchanged(mock_server, pw_browser):
    """Regression guard: the stock fixture carries active null on every trait
    (an end-of-game-only record), so no chip gains a label or a title."""
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        got = page.evaluate(_READ)
        head = page.locator("#lm-tft .lm-tft-section h3").nth(1).inner_text()
    finally:
        page.close()
        ctx.close()
    assert len(got) == 13 and got[0]["text"] == "Blossom 3"
    assert all(r["act"] == "" and r["label"] is None and r["title"] is None for r in got), got
    assert head.strip().lower() == "traits (unit counts)"
    assert not errors, errors[:3]
