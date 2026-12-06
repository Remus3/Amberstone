"""
tests/snapshot_panels/test_champ_select_build_row_served_strings.py
Every served string on a legacy (non-collapsed) build chooser row renders as
text, and the row's dataset reads back the served values (s144 lane uiux,
S144-U-333).

MEASURED headless before the fix (/?ui_mock=1&mode=aram#champ-select,
1920x920; one legacy row "Lethal Tempo (On-Hit)"): _csvBuildVariantRowsHtml
spliced the served variant key (data-variant), variant label (the badge),
keystone (the fallback title, the keystone name and the icon src), the
adaptive-summoner swap tooltip (swap_from, reason, an unknown spell id), the
override summoners, the item ids (data-item-ids) and each item id inside the
img src AND the inline onerror script into the markup raw. A label or
keystone carrying markup rendered as markup, a quote cut its attribute
short, and an item id carrying a quote ran as script in the onerror
handler when the local icon 404ed. The S144-U-332 path rows still spliced
the item ids into their img / onerror and data-item-ids the same way.

Contract pinned here:
  - a hostile variant label, keystone, swap reason / source, summoner id and
    item id render as their literal text, the row holds no injected
    element, and no onerror handler runs a served string as script;
  - data-variant, data-override-summoners and data-item-ids read back the
    served values exactly (ampersands and quotes included), so the click
    handlers still see the raw keys;
  - the keystone fallback title and the swapped spell's title read back the
    whole served string;
  - the same holds for the item ids on a collapsed card's path rows.
"""

import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_bench_keyboard import _NO_MOTION
from tests.snapshot_panels.test_champ_select_rune_side_hover_fill import _close

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_ROW = "#view-champ-select .csv-build-row:not(.csv-build-row-collapsed)"
_PATH_ROW = "#view-champ-select .csv-build-row-collapsed .csv-build-path-row"

_KEY = 'onhit & "x"'
_LABEL = 'Lethal <b class="inj">Tempo</b> "On-Hit" & co'
_KEYSTONE = 'Lethal <i class="inj">Tempo</i> "LT" & co'
# An item id that, spliced raw into the onerror script's single-quoted
# string, closes it and runs an assignment.
_PWN_ITEM = "'+(document.body.dataset.pwned=1)+'"
_QUOTE_ITEM = '3153"><b class="inj">x</b>'
_SWAP_FROM = '<i class="inj">Heal</i> & "Ghost"'
_REASON = 'burst "threat" & <b class="inj">cc</b>'
_ODD_SPELL = '14"><b class="inj">s</b>'


def _aram_fixture():
    data = json.loads((_MOCK / "champ_select_aram.json").read_text(encoding="utf-8"))
    v = data["build_variants"]["Jinx|aram"][0]
    v["key"] = _KEY
    v["label"] = _LABEL
    v["keystone"] = _KEYSTONE
    v["item_ids"] = [3094, _PWN_ITEM, _QUOTE_ITEM]
    return json.dumps(data)


_ADAPT = json.dumps(
    {"ok": True, "summoners": [4, _ODD_SPELL], "swapped": True, "swap_from": _SWAP_FROM, "reason": _REASON}
)


def _sr_fixture():
    data = json.loads((_MOCK / "champ_select_sr.json").read_text(encoding="utf-8"))
    path = data["build_variants"]["Jinx|sr"][0]["build_paths"][0]
    path["item_ids"] = [3031, _PWN_ITEM, _QUOTE_ITEM]
    return json.dumps(data)


def _open(mock_server, pw_browser, mode, body, ready):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        f"**/data/ui_mock/champ_select_{mode}.json*",
        lambda route: route.fulfill(status=200, content_type="application/json", body=body),
    )
    page.route(
        "**/api/champ-select/adaptive-summoners*",
        lambda route: route.fulfill(status=200, content_type="application/json", body=_ADAPT),
    )
    # The mock server answers every local icon with a placeholder, so the
    # onerror fallback never runs; 404 the item icons (local and CDN, which
    # also keeps the fallback offline) so it runs twice per icon.
    page.route("**/img/item/**", lambda route: route.fulfill(status=404, body=""))
    page.goto(
        mock_server.url + f"/?ui_mock=1&mode={mode}#champ-select",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(ready, timeout=10_000)
    return ctx, page, errors


def _read_when_icons_failed(page, row_sel, img_sel, read_js):
    # Every item icon 404s locally, then on the CDN, so the onerror fallback
    # has run both rounds once each icon carrying a handler is hidden (an
    # onerror script that throws before hiding never gets there, and the
    # wait times out). An icon whose handler a quote cut off never hides, so
    # the wait counts only icons with a handler; the caller then asserts all
    # three are hidden.
    # READ_JS runs in the SAME evaluation that saw the icons hidden: a
    # separate read after the wait raced a page repaint that rebuilt the row
    # with fresh, not-yet-failed icons (CI run 47227470619: items 3, imgs 3,
    # hidden 0 right after the wait had passed).
    handle = page.wait_for_function(
        "([row, sel]) => { const r = document.querySelector(row);"
        " const imgs = r ? [...r.querySelectorAll(sel)] : [];"
        " const live = imgs.filter((i) => i.hasAttribute('onerror'));"
        " if (!(imgs.length === 3 && live.length >= 2"
        " && live.every((i) => i.style.display === 'none'))) return false;"
        " return (" + read_js + ")(row); }",
        arg=[row_sel, img_sel],
        timeout=10_000,
    )
    return handle.json_value()


_READ_ROW = """(sel) => {
  const row = document.querySelector(sel);
  const main = row.querySelector('.csv-build-rune-main');
  const spells = [...row.querySelectorAll('.csv-build-spell')];
  return {
    badge: row.querySelector('.csv-build-badge').textContent,
    keystone: (row.querySelector('.csv-build-rune-tree-name') || {}).textContent,
    ksTitle: main ? main.getAttribute('title') : null,
    variant: row.dataset.variant,
    summ: row.dataset.overrideSummoners,
    itemIds: row.dataset.itemIds,
    swapTip: spells.length > 1 ? spells[1].getAttribute('title') : null,
    spellCount: spells.length,
    itemCount: row.querySelectorAll('.csv-build-item').length,
    imgs: row.querySelectorAll('.csv-build-item img').length,
    hidden: [...row.querySelectorAll('.csv-build-item img')]
      .filter((i) => i.style.display === 'none').length,
    injected: row.querySelectorAll('.inj, b, i').length,
  };
}"""


def test_legacy_row_served_strings_render_as_text(mock_server, pw_browser):
    ctx, page, errors = _open(
        mock_server,
        pw_browser,
        "aram",
        _aram_fixture(),
        f"(() => {{ const r = document.querySelector('{_ROW}');"
        " return !!r && r.querySelectorAll('.csv-build-spell.is-swapped').length === 1; })()",
    )
    try:
        got = _read_when_icons_failed(page, _ROW, ".csv-build-item img", _READ_ROW)
        pwned = page.evaluate("() => document.body.dataset.pwned || null")
    finally:
        _close(ctx, page, errors)
    assert pwned is None, "a served item id ran as script in the icon onerror handler"
    assert got["injected"] == 0, got
    assert got["badge"] == _LABEL, got
    assert got["keystone"] == _KEYSTONE, got
    assert got["ksTitle"] == _KEYSTONE, got
    assert got["variant"] == _KEY, got
    assert got["summ"] == f"4,{_ODD_SPELL}", got
    assert got["itemIds"] == f"3094,{_PWN_ITEM},{_QUOTE_ITEM}", got
    assert got["spellCount"] == 2, got
    assert got["swapTip"] == f"spell {_ODD_SPELL} (swapped from {_SWAP_FROM} . {_REASON})", got
    assert got["itemCount"] == 3 and got["imgs"] == 3 and got["hidden"] == 3, got


def test_path_row_item_ids_render_as_text(mock_server, pw_browser):
    ctx, page, errors = _open(
        mock_server,
        pw_browser,
        "sr",
        _sr_fixture(),
        f"document.querySelectorAll('{_PATH_ROW}').length === 3",
    )
    try:
        got = _read_when_icons_failed(
            page, _PATH_ROW, ".csv-build-path-item img",
            """(sel) => {
  const row = document.querySelector(sel);
  return {itemIds: row.dataset.itemIds,
          items: row.querySelectorAll('.csv-build-path-item').length,
          imgs: row.querySelectorAll('.csv-build-path-item img').length,
          hidden: [...row.querySelectorAll('.csv-build-path-item img')]
            .filter((i) => i.style.display === 'none').length,
          injected: row.closest('.csv-build-row').querySelectorAll('.inj, b, i').length,
          pwned: document.body.dataset.pwned || null};
}""",
        )
    finally:
        _close(ctx, page, errors)
    assert got["pwned"] is None, "a served path item id ran as script in the icon onerror handler"
    assert got["injected"] == 0, got
    assert got["itemIds"] == f"3031,{_PWN_ITEM},{_QUOTE_ITEM}", got
    assert got["items"] == 3 and got["imgs"] == 3 and got["hidden"] == 3, got
