r"""RM-2195: the glyphs three stylesheets paint survive becoming CSS escapes.

header.css, input_activity.css and map_state.css spelled five `content` glyphs
as raw bytes. They are escapes now, and a CSS escape swallows one whitespace
character after it: "\26A0 " paints the sign with NO gap before the label,
while "\26A0  " paints sign plus space. Chromium's computed `content` is the
decoded string, so the wanted values below hold on the raw-byte source too -
the render did not move.

The elements are added to the real page, so the served cascade answers, not a
stylesheet read on its own.
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_HOST = """() => {
  const host = document.createElement('div');
  host.id = 'rm2195-host';
  host.innerHTML = `
    <span class="lq-lane-pref needs-pick"><span class="lq-lane-empty"></span></span>
    <span class="advisory-badge">x</span>
    <span class="digest-icon">x</span>
    <div class="turn-user">x</div>`;
  document.body.appendChild(host);
}"""

_CONTENT = """([sel, pseudo, zen]) => {
  if (zen) document.body.dataset.zen = '1'; else delete document.body.dataset.zen;
  const el = document.querySelector(sel);
  return el ? getComputedStyle(el, pseudo).content : null;
}"""

_CASES = {
    "needs-pick": ("#rm2195-host .lq-lane-empty", "::before", False, "\u2715"),
    "advisory": ("#rm2195-host .advisory-badge", "::before", False, "\u26a0 "),
    "digest": ("#rm2195-host .digest-icon", "::before", False, "\u27f3 "),
    "turn-user": ("#rm2195-host .turn-user", "::before", False, "\u203a "),
    "zen": (".panel-right-now .panel-head", "::after", True,
            "ZEN \u27e8Z\u27e9"),
}


@pytest.fixture(scope="module")
def page(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    pg = ctx.new_page()
    pg.add_init_script(_WS_STUB)
    errors: list[str] = []
    pg.on("pageerror", lambda err: errors.append(str(err)))
    pg.goto(mock_server.url + "/?ui_mock=1", wait_until="load", timeout=15_000)
    pg.wait_for_function("!!document.body.dataset.view", timeout=10_000)
    pg.evaluate(_HOST)
    yield pg
    pg.close()
    ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


@pytest.mark.parametrize("case", sorted(_CASES))
def test_the_painted_glyph_text_is_unchanged(page, case):
    sel, pseudo, zen, want = _CASES[case]
    got = page.evaluate(_CONTENT, [sel, pseudo, zen])
    assert got == f'"{want}"', f"{case}: {got!a}"


def test_the_zen_tag_is_a_zen_only_rule(page):
    # Control: without zen the same read answers "none", so the cases above
    # read the rule and not a value every element carries.
    sel, pseudo, _zen, _want = _CASES["zen"]
    assert page.evaluate(_CONTENT, [sel, pseudo, False]) == "none"
