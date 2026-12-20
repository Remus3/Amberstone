"""S144-U-1095: Tonight's Pick keeps its room until the first Home answer.

web/index.html authored the card hidden, so on every load RECENT 3 and THIS
WEEK were drawn where the card goes, and dropped when /api/home/summary
answered with a pick.

THE FIX: the card is authored in the state a newly picked tab already gives it
(aria-busy on #home-combo, S144-U-1093): drawn, its data hidden, reading
"loading...". The boot call of _homeApplyModeTab leaves that state alone, and
the first answer ends it. An answer with no pick still drops the card.

Determinism: the S144-U-1093 init script holds the first answer until the test
lets it go, so the waiting state is chosen, never raced.
"""
import pytest

from tests.snapshot_panels.test_home_hero_line_waits_for_first_answer_s144u1094 import (
    _First,
    _idle,
)
from tests.snapshot_panels.test_home_tab_waits_for_its_summary_s144u1093 import (
    _summary,
)

# Measured from the mode tabs, the row above the card: the snapshot card and
# the hero have rules of their own.
_READ = """() => {
  const top = document.querySelector("#home-mode-tabs")
    .getBoundingClientRect().top;
  const drawn = (el) => el.getClientRects().length > 0
    && getComputedStyle(el).visibility === "visible";
  const box = (sel) => {
    const el = document.querySelector(sel);
    if (!el.getClientRects().length) return "not drawn";
    const r = el.getBoundingClientRect();
    return [r.x, r.y - top, r.width, r.height];
  };
  const line = getComputedStyle(
    document.querySelector(".home-coach-pick-body"), "::before");
  return {
    card: box("#home-coach-pick"),
    recent: box(".home-card-recent"),
    week: box(".home-card-week"),
    head: drawn(document.querySelector(".home-coach-pick-head")),
    data: [...document.querySelectorAll(".home-coach-pick-body *")]
      .filter(drawn).length,
    line: line.content === "none" ? "" : line.content + " " + line.visibility,
    busy: document.getElementById("home-combo").getAttribute("aria-busy"),
    heroBusy: document.getElementById("home-hero").getAttribute("aria-busy"),
  };
}"""
_LOADING = '"loading..." visible'


def _assert_waiting(seen):
    assert seen["card"] != "not drawn"
    assert seen["head"]
    assert seen["data"] == 0, "no pick is shown before an answer names one"
    assert seen["line"] == _LOADING
    assert seen["busy"] == "true"
    assert seen["heroBusy"] is None, "the hero has its own line (S144-U-1094)"


def _assert_answered(seen):
    assert seen["busy"] is None
    assert seen["line"] == ""


@pytest.mark.parametrize(("width", "height"), [(1920, 920), (923, 1280)])
def test_the_lists_keep_their_place_when_a_pick_lands(
        mock_server, pw_browser, width, height):
    with _First(mock_server, pw_browser, _summary("ALL"), width,
                height) as view:
        before = view.page.evaluate(_READ)
        _assert_waiting(before)
        view.release()
        after = view.page.evaluate(_READ)
        _assert_answered(after)
        assert after["data"] > 0
        assert view.page.inner_text("#home-coach-pick-champ") == "Jinx"
        assert after["card"] == pytest.approx(before["card"], abs=0.49)
        # At 923 px THIS WEEK is under RECENT 3 and moves with its rows.
        for part in ("recent", "week") if width > 1200 else ("recent",):
            # x, y and width; the height is the answer's number of rows.
            assert after[part][:3] == pytest.approx(
                before[part][:3], abs=0.49), part


def test_the_waiting_pick_is_not_a_stop_or_a_name(mock_server, pw_browser):
    with _First(mock_server, pw_browser, _summary("ALL")) as view:
        _assert_waiting(view.page.evaluate(_READ))
        view.page.focus(".home-mode-tab[data-hmode='ARENA']")
        view.page.keyboard.press("Tab")
        assert not view.page.evaluate(
            "!!document.activeElement.closest('#home-combo')")
        cdp = view.ctx.new_cdp_session(view.page)
        nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
        said = [str(n["name"].get("value", "")) for n in nodes
                if not n.get("ignored") and n.get("name")]
        assert "TONIGHT'S PICK" in said
        assert "The Good" not in said


@pytest.mark.parametrize("pick", ["absent", "null"])
def test_an_answer_with_no_pick_drops_the_card(mock_server, pw_browser, pick):
    body = {**_idle(), "tonight_pick": None}
    if pick == "absent":
        del body["tonight_pick"]
    with _First(mock_server, pw_browser, body) as view:
        _assert_waiting(view.page.evaluate(_READ))
        view.release()
        after = view.page.evaluate(_READ)
        _assert_answered(after)
        assert after["card"] == "not drawn"
        assert not view.page.locator("#home-combo").is_visible()


def test_a_first_answer_that_fails_drops_the_card(mock_server, pw_browser):
    with _First(mock_server, pw_browser, {"ok": False}, status=500) as view:
        _assert_waiting(view.page.evaluate(_READ))
        view.release()
        after = view.page.evaluate(_READ)
        _assert_answered(after)
        assert after["card"] == "not drawn"


def test_a_tab_picked_before_the_first_answer_keeps_waiting(
        mock_server, pw_browser):
    with _First(mock_server, pw_browser, _summary("SR")) as view:
        view.page.click(".home-mode-tab[data-hmode='SR']")
        view.page.wait_for_function("() => window.__held() >= 2",
                                    timeout=10_000)
        _assert_waiting(view.page.evaluate(_READ))
        view.release()
        after = view.page.evaluate(_READ)
        _assert_answered(after)
        assert after["data"] > 0
