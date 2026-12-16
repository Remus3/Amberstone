"""Every Settings checkbox dev.js wires names a real control and a live key.

S144-U-942 (s144 uiux cycle 880). The CLIENT SETTINGS card's Champ Select
group carried a checkbox "Force Flash + Snowball in ARAM (default for new
champ-selects)" (#set-force-flash-snowball). web/js/panels/dev.js stored
it under rc-force-flash-snowball, and nothing in the live web tree has read
that key since s208 (2026-05-14) retired the legacy #cs-overlay page, whose
_csForceSummsOn() was its only reader ("Force-Flash-Snowball override -
removed permanently", docs/history_notes.md s208). So the box was a dead
control: ticking or clearing it changed nothing, while ARAM summoners are
already Flash + Snowball by the backend spell default (CS2, item 360,
tests/test_champ_select_spell_autopush.py). The same sweep found
cb("set-zen", ...) wiring an id web/index.html does not carry.

Ruling: remove the row and both dead cb() lines; do not re-wire. s208 ruled
the override out permanently, and a re-wire would suppress the selected
build's own summoner push (the s208 "spells not forwarding" complaint).

Pinned here: the Settings view renders no Force Flash row and its Champ
Select group holds exactly the three auto-push boxes; and a source guard
over dev.js: every cb("<id>", "<key>") names an id web/index.html carries
and a key some other live web/js module reads.
"""

import re
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
DEV_JS = ROOT / "web" / "js" / "panels" / "dev.js"
INDEX_HTML = ROOT / "web" / "index.html"
WEB_JS = ROOT / "web" / "js"

_CB_CALL = re.compile(r'\bcb\(\s*"([^"]+)"\s*,\s*"([^"]+)"')


def _cb_pairs():
    return _CB_CALL.findall(DEV_JS.read_text(encoding="utf-8"))


def test_every_wired_settings_checkbox_has_a_control_and_a_live_reader():
    """dev.js cb(id, key): the id is in index.html, the key is read elsewhere."""
    pairs = _cb_pairs()
    # Anchor: the parse found the wiring (ui-mock + the three push toggles).
    ids = {i for i, _ in pairs}
    assert {"set-ui-mock", "set-push-runes", "set-push-spells",
            "set-push-build"} <= ids, pairs
    html = INDEX_HTML.read_text(encoding="utf-8")
    others = [
        p.read_text(encoding="utf-8")
        for p in sorted(WEB_JS.rglob("*.js"))
        if p != DEV_JS and not p.name.endswith(".test.mjs")
    ]
    assert len(others) > 20, "web/js enumeration came back near-empty"
    no_control = [i for i, _ in pairs if f'id="{i}"' not in html]
    assert not no_control, f"cb() wires ids index.html lacks: {no_control}"
    no_reader = [
        k for _, k in pairs
        if not any(f'"{k}"' in src or f"'{k}'" in src for src in others)
    ]
    assert not no_reader, f"cb() stores keys no other web/js module reads: {no_reader}"


def _open(pw_browser, mock_server):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(
        mock_server.url + "/?ui_mock=1#settings",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(
        "document.body.dataset.view === 'settings' && "
        "document.getElementById('set-push-runes') !== null",
        timeout=10_000,
    )
    return ctx, page, errors


_CHAMP_SELECT_GROUP = """
() => {
  const heads = Array.from(document.querySelectorAll(
      '#settings-body .settings-subhead'));
  const head = heads.find((h) => (h.textContent || '').trim() === 'Champ Select');
  if (!head) return null;
  const group = head.closest('.settings-subgroup');
  return Array.from(group.querySelectorAll('input[type=checkbox]'))
    .map((c) => c.id);
}
"""


def test_settings_renders_no_force_flash_row(mock_server, pw_browser):
    """No Force Flash + Snowball row; Champ Select holds the 3 push boxes."""
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        text = page.evaluate(
            "document.getElementById('settings-body').innerText"
        )
        gone = page.evaluate(
            "document.getElementById('set-force-flash-snowball') === null"
        )
        group = page.evaluate(_CHAMP_SELECT_GROUP)
    finally:
        page.close()
        ctx.close()
    assert "Snowball" not in text, "a Force Flash + Snowball row still renders"
    assert gone, "#set-force-flash-snowball is still in the DOM"
    assert group == ["set-push-runes", "set-push-spells", "set-push-build"], group
    assert not errors, f"JS errors: {errors[:3]}"
