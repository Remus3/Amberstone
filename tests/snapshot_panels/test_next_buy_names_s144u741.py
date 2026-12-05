"""S144-U-741: the overlay NEXT BUY widget says each row as one sentence.

tests/snapshot_panels/test_next_buy_names_s144u741.py

The overlay NEXT BUY widget (#am-next-buy, w-nextbuy,
web/js/panels/next_buy.js) paints three fixed rows, NEXT / GOLD / TRINKET,
each a small upper-case key and a value: the next item's name, the gold
still needed ("2500g", "BUY NOW" or "-") and the free trinket upgrade
("Farsight Alteration" or "-"). Before this pin the accessibility tree
Chromium built for it (CDP Accessibility, real ?overlay=1 page) was six
loose texts in bare generics: "NEXT", "Kraken Slayer", "GOLD", "2500g",
"TRINKET", "-". Nothing named the widget, "2500g" did not say it was gold
still needed, and "-" read as a dash.

The contract pinned here, read from Chromium's own accessibility tree on the
real overlay page fed live /api/state envelopes:
- the row stack is one group named "Next buy";
- the painted keys and values are hidden from the tree, and each row speaks
  one sentence from the same model it paints: "Next item: <name>" or
  "Next item: none"; "Gold still needed: <n>", "Gold: enough to buy now",
  "Gold still needed: unknown" (a cost the item table lacks) or
  "Gold: no next item"; "Trinket: free upgrade to <name>" or
  "Trinket: no upgrade due";
- the painted text is unchanged.
"""
from __future__ import annotations

import copy

import pytest

from tests.snapshot_panels.test_next_buy_view import (
    _GOLD,
    _KRAKEN_COST,
    _SR_STATE,
    _SR_STATE_NO_TRINKET,
    _open_live,
    _wait_rows,
)
from tests.snapshot_panels.test_overlay_launcher_menu_names_s144u738 import _ax

_GRID = "#am-next-buy .nb-grid"

_PAINTED = """() => {
  const out = {};
  for (const r of document.querySelectorAll('#am-next-buy .nb-row')) {
    out[r.dataset.nbRow] = [r.querySelector('.nb-k').textContent,
                            r.querySelector('.nb-v').textContent];
  }
  return out;
}"""


def _state(gold=_GOLD, sr_items=None, trinket=True):
    base = _SR_STATE if trinket else _SR_STATE_NO_TRINKET
    data = copy.deepcopy(base)
    data["liveclient"]["gold"] = gold
    if sr_items is not None:
        data["liveclient"]["sr_items"] = sr_items
    return data


_GREAVES = {"name": "Berserker's Greaves", "owned": True, "next": False}

# (envelope, painted {row: [key, value]}, spoken row sentences)
_CASES = {
    "saving": (
        _state(),
        {"item": ["NEXT", "Kraken Slayer"],
         "gold": ["GOLD", f"{_KRAKEN_COST - _GOLD}g"],
         "trinket": ["TRINKET", "Farsight Alteration"]},
        ["Next item: Kraken Slayer",
         f"Gold still needed: {_KRAKEN_COST - _GOLD}",
         "Trinket: free upgrade to Farsight Alteration"],
    ),
    "ready": (
        _state(gold=_KRAKEN_COST + 1, trinket=False),
        {"item": ["NEXT", "Kraken Slayer"],
         "gold": ["GOLD", "BUY NOW"],
         "trinket": ["TRINKET", "-"]},
        ["Next item: Kraken Slayer",
         "Gold: enough to buy now",
         "Trinket: no upgrade due"],
    ),
    "unknown_cost": (
        _state(sr_items=[_GREAVES, {"name": "Zz Unpriced Relic",
                                    "owned": False, "next": True}]),
        {"item": ["NEXT", "Zz Unpriced Relic"],
         "gold": ["GOLD", "-"],
         "trinket": ["TRINKET", "Farsight Alteration"]},
        ["Next item: Zz Unpriced Relic",
         "Gold still needed: unknown",
         "Trinket: free upgrade to Farsight Alteration"],
    ),
    "no_next": (
        _state(sr_items=[_GREAVES], trinket=False),
        {"item": ["NEXT", "-"],
         "gold": ["GOLD", "-"],
         "trinket": ["TRINKET", "-"]},
        ["Next item: none",
         "Gold: no next item",
         "Trinket: no upgrade due"],
    ),
}


def _spoken(page, cdp):
    """The text Chromium exposes inside the row stack, in document order."""
    texts = _ax(page, cdp, _GRID, role="StaticText")
    return [t["name"] for t in texts]


@pytest.mark.parametrize("case", list(_CASES))
def test_each_row_speaks_one_sentence(mock_server, pw_browser, case):
    data, painted, spoken = _CASES[case]
    ctx, page, errors = _open_live(pw_browser, mock_server, data)
    try:
        _wait_rows(page)
        page.wait_for_function(
            "v => { const e = document.querySelector("
            "'#am-next-buy .nb-row[data-nb-row=\"item\"] .nb-v');"
            " return e && e.textContent === v; }",
            arg=painted["item"][1], timeout=10_000)
        assert page.evaluate(_PAINTED) == painted, "painted row text moved"

        cdp = ctx.new_cdp_session(page)
        group = _ax(page, cdp, _GRID)
        assert len(group) == 1, group
        assert group[0]["role"] == "group" and group[0]["name"] == "Next buy", (
            f"the row stack must be one group named 'Next buy', got {group[0]}"
        )
        got = _spoken(page, cdp)
        assert got == spoken, (
            f"each row must speak one sentence and the painted key / value "
            f"must not be read loose, got {got}"
        )
    finally:
        ctx.close()
    assert errors == [], errors
