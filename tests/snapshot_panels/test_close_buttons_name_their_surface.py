"""
tests/snapshot_panels/test_close_buttons_name_their_surface.py
S144-U-351 (s144 uiux): an icon-only close button says WHAT it closes.

Before this slice the User Builds editor's close button (#ub-form-close) was
a bare multiplication-sign glyph with no aria-label and no title, so its
computed accessible name was the glyph itself: a screen reader tabbing the
editor heard "multiplication x" (or nothing) beside a "Cancel" button that
does the same thing. The task detail modal's close button (#task-modal-close)
carried aria-label="close", which names no surface. Both now read
"Close <surface>": "Close build form" and "Close task detail" (the modal's
own title, "Task detail"; pinned in test_modal_focus_open_close.py). The
visible glyphs are unchanged.

The names are read through Playwright's role query (the browser's computed
accessible name, exact match), never by grepping the attribute.

Drive path: /?ui_mock=1#user-builds -> select Tristana -> + Add build opens
#ub-form-pane (helpers shared with test_user_builds_review_r30.py).
"""
import pytest

from tests.snapshot_panels.test_user_builds_review_r30 import (
    _open_user_builds,
    _select_champion_and_open_form,
)

# 1920x920 = the design baseline viewport with Chrome chrome (CLAUDE.md);
# 923x1280 = the companion width the other User Builds tests use.
VIEWPORTS = [(1920, 920), (923, 1280)]


@pytest.mark.parametrize("width,height", VIEWPORTS)
def test_ub_form_close_is_named_close_build_form(mock_server, pw_browser, width, height):
    ctx, page, errors = _open_user_builds(pw_browser, mock_server, width, height)
    try:
        _select_champion_and_open_form(page)
        named = page.get_by_role("button", name="Close build form", exact=True)
        assert named.count() == 1, "no button is named 'Close build form'"
        assert named.get_attribute("id") == "ub-form-close"
        # the visible glyph stays (U+2715), only the name changes
        assert named.inner_text().strip() == "\u2715"
        # the glyph is not exposed as the name of any button
        assert page.get_by_role("button", name="\u2715", exact=True).count() == 0
        # the click still closes the editor
        named.click()
        page.wait_for_function(
            "() => document.querySelector('#ub-form-pane').hasAttribute('hidden')",
            timeout=5_000,
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
