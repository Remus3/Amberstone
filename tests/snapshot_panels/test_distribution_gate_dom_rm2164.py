"""RM-2164: the power-spike surfaces under a REAL DOM (text-first: textContent and
computed geometry, no pixels).

`renderStats` (web/js/panels/right_now.js) paints the stats panel's Spike rows
from the coaching payload. On the personal tool they carry the spike text; once
<body data-distribution="1"> is stamped (dashboard/routes_static.py for a
distribution build) they paint the "-" sentinel, and the rows keep their
geometry (no reflow). The own-ult pill is not in the DOM at all.
"""
import pytest

from tests.snapshot_panels.test_focus_ring_token_sites import VIEWPORTS, _new_page

VP = VIEWPORTS[0]

_PAYLOAD = {"level": 6, "powerspike_status": "L6 hit", "next_spike": "Item 2 in 1:10",
            "power_spike_map": "6 / 11 / 16"}

_PAINT = """
async (payload) => {
  const m = await import('/js/panels/right_now.js');
  // The stats view is mode-gated off the home view; lift it onto the page so the
  // rows have a real layout box to measure (text-first geometry, not pixels).
  // Both passes run in ONE evaluate so a live mock tick cannot re-hide it between.
  const sv = document.getElementById('stats-view');
  if (sv.parentElement !== document.body) document.body.appendChild(sv);
  sv.style.cssText = 'display:block !important';
  sv.hidden = false;
  const row = id => {
    const e = document.getElementById(id);
    const r = e.parentElement.getBoundingClientRect();
    return { text: e.textContent, h: Math.round(r.height), w: Math.round(r.width),
             display: getComputedStyle(e.parentElement).display };
  };
  const pass = flag => {
    if (flag) document.body.dataset.distribution = flag;
    else delete document.body.dataset.distribution;
    m.renderStats(payload);
    return { status: row('st-spike-status'), map: row('st-spike-map'),
             dist: document.body.dataset.distribution || null,
             ult: !!document.getElementById('ult-pill') };
  };
  return { own: pass(null), dist: pass('1') };
}
"""


def _open(pw_browser, mock_server):
    ctx, page, errors = _new_page(pw_browser, mock_server, VP)
    page.goto(mock_server.url + "/?ui_mock=1#home", wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function("() => document.body.dataset.view === 'home'", timeout=10_000)
    return ctx, page, errors


def test_spike_rows_paint_text_on_the_personal_tool_and_the_sentinel_when_distributed(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        both = page.evaluate(_PAINT, _PAYLOAD)
        own, dist = both["own"], both["dist"]
    finally:
        ctx.close()
    assert own["dist"] is None
    assert "L6 hit" in own["status"]["text"] and "Item 2 in 1:10" in own["status"]["text"]
    assert own["map"]["text"] == "6 / 11 / 16"
    assert dist["dist"] == "1"
    assert dist["status"]["text"] == "-" and dist["map"]["text"] == "-"
    # The stats panel already collapses a row whose value is the no-data sentinel
    # (right_now.js _hideEmptyStatRows), so a gated spike row leaves the panel the
    # same way any data-less row does: no "-" placeholder is painted. The personal
    # tool's rows keep a real layout box.
    assert own["status"]["h"] > 0 and own["map"]["h"] > 0
    assert own["status"]["display"] != "none" and own["map"]["display"] != "none"
    assert dist["status"]["display"] == "none" and dist["map"]["display"] == "none"
    assert not errors, errors


def test_the_own_ult_pill_is_not_in_the_dom(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        out = page.evaluate(_PAINT, _PAYLOAD)["own"]
        ult_cells = page.evaluate(
            "() => document.querySelectorAll('.ult-pill, #ult-val').length")
    finally:
        ctx.close()
    assert out["ult"] is False and ult_cells == 0
    assert not errors, errors


@pytest.mark.parametrize("flag", [None, "1"])
def test_spike_markers_mount_hides_in_a_distribution_build(mock_server, pw_browser, flag):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.evaluate("(f) => { if (f) document.body.dataset.distribution = f; }", flag)
        out = page.evaluate("""async () => {
          const m = await import('/js/panels/active_match.js');
          const mount = document.getElementById('am-spike-markers');
          mount.dataset.smState = 'live'; mount.style.display = '';
          m.__test._renderSpikeMarkersFromCtx({ mode: 'sr' }, { champion: 'Ahri', level: 6 }, []);
          return { state: mount.dataset.smState, display: mount.style.display,
                   html: mount.innerHTML.length };
        }""")
    finally:
        ctx.close()
    if flag:
        assert out == {"state": "hidden", "display": "none", "html": 0}
    else:
        assert out["state"] == "live" and out["display"] == ""
    assert not errors, errors
