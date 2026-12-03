"""
tests/snapshot_panels/test_cc_conditional_chip_agrees.py.

S144-U-428: the champ-select Conditional CC chip never contradicts itself and
never paints a false number, on the real page in headless Chromium.

MEASURED on the prior tree: the badge (FAVORABLE / EVEN / AT RISK) and the
data-cc-cond-tier tint came from the route's `tier` - the ratio of
PER-CHAMPION AVERAGES with a 5% band - while the two rows and the verdict read
the TEAM TOTALS with a 0.3 s band. A partial roster (5 allies at 0.6 s each,
2 enemies picked at 1.0 s each) painted "AT RISK" over "You out-chain them
3.0s vs 2.0s", and a total that was not a number painted "NaNs". The badge,
tint and verdict now come from the two painted chain values.

Host canvas and drive pattern as tests/snapshot_panels/test_cc_threat_chips_view.py
(the Active-Match view is the render-quiet canvas; the renderer takes the
payload directly, no fetch). Payloads are route-shaped with synthetic values.
"""
from pathlib import Path

# Route-shaped (dashboard/routes_cc_conditional_pressure.py _compute):
# 5 allies, total 3.0 s (avg 0.6); 2 enemies, total 2.0 s (avg 1.0).
# ratio = 0.6 / 1.0 = 0.6 < 0.95, so the route says tier "bad".
_PARTIAL = {
    "ok": True, "mode": "ARAM",
    "ally_conditional_cc_s": 0.6, "enemy_conditional_cc_s": 1.0,
    "ratio": 0.6, "tier": "bad",
    "ally_total_cc_seconds": 3.0, "enemy_total_cc_seconds": 2.0,
}
# A total that is not a number (and a tier that is not one of the three).
_JUNK = {
    "ok": True, "mode": "ARAM", "tier": "constructor",
    "ally_total_cc_seconds": "abc", "enemy_total_cc_seconds": 2.0,
}

_DRIVE = """
async (p) => {
  const view = document.getElementById('view-active-match');
  let el = document.getElementById('csv-sugg-cc-conditional-pressure');
  if (!el) {
    el = document.createElement('div');
    el.id = 'csv-sugg-cc-conditional-pressure';
    el.className = 'cc-conditional-pressure';
    el.setAttribute('data-cc-cond-tier', 'warn');
    el.hidden = true;
  }
  view.appendChild(el);
  const m = await import('/js/panels/cc_conditional_pressure.js');
  m._resetCcConditionalPressure();
  m.renderCcConditionalPressure(el, p);
  const q = (s) => {
    const n = el.querySelector(s);
    return n ? n.textContent.trim() : null;
  };
  const badge = el.querySelector('.cc-conditional-pressure-tier');
  const value = el.querySelector('.cc-conditional-pressure-row-value');
  const verdictEl = el.querySelector('.cc-conditional-pressure-verdict');
  const r = el.getBoundingClientRect();
  return {
    hidden: el.hidden,
    tier: el.dataset.ccCondTier,
    badge: q('.cc-conditional-pressure-tier'),
    values: Array.from(el.querySelectorAll('.cc-conditional-pressure-row-value'))
      .map((n) => n.textContent.trim()),
    verdict: q('.cc-conditional-pressure-verdict'),
    text: el.textContent,
    badgeColor: badge ? getComputedStyle(badge).color : null,
    verdictColor: verdictEl ? getComputedStyle(verdictEl).color : null,
    fsBadge: badge ? getComputedStyle(badge).fontSize : null,
    fsValue: value ? getComputedStyle(value).fontSize : null,
    fsVerdict: verdictEl ? getComputedStyle(verdictEl).fontSize : null,
    overflowX: el.scrollWidth - el.clientWidth,
    width: r.width,
    controls: el.querySelectorAll('button,input,select,textarea,a').length,
  };
}
"""


def _open(mock_server, pw_browser):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(
        mock_server.url + "/?ui_mock=1&mode=sr#active-match",
        wait_until="domcontentloaded", timeout=15_000,
    )
    page.wait_for_function(
        "document.querySelector('#am-sub') && "
        "document.querySelector('#am-sub').textContent.indexOf('InProgress') >= 0",
        timeout=10_000,
    )
    return ctx, page, errors


def test_conditional_chip_badge_agrees_with_rows(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        got = page.evaluate(_DRIVE, _PARTIAL)
        assert got["hidden"] is False, got
        assert got["values"] == ["2.0s", "3.0s"], got
        assert got["verdict"].startswith("You out-chain them 3.0s vs 2.0s"), got
        # The badge and the tint follow the rows, not the route's average tier.
        assert got["badge"] == "FAVORABLE", got
        assert got["tier"] == "good", got
        # The good tint differs from the bad tint on the same page (CSS keyed
        # on data-cc-cond-tier): repaint the AT-RISK case and compare.
        good_color = got["badgeColor"]
        bad = page.evaluate(_DRIVE, {
            "ok": True, "tier": "good",
            "ally_total_cc_seconds": 1.2, "enemy_total_cc_seconds": 2.8,
        })
        assert bad["badge"] == "AT RISK" and bad["tier"] == "bad", bad
        assert bad["verdict"].startswith("Enemy out-chains you 2.8s vs 1.2s"), bad
        assert bad["badgeColor"] != good_color, (bad, good_color)
        # 5-phase readings on the painted chip: no horizontal overflow, the
        # type stays on the --fs-* floor (16px), display-only.
        for row in (got, bad):
            assert row["overflowX"] <= 0, row
            for key in ("fsBadge", "fsValue", "fsVerdict"):
                assert float(row[key].rstrip("px")) >= 16, (key, row)
            assert row["controls"] == 0, row
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_conditional_chip_junk_values_paint_no_false_number(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        got = page.evaluate(_DRIVE, _JUNK)
        assert got["hidden"] is False, got
        for bad in ("NaN", "Infinity", "[object", "undefined", "constructor"):
            assert bad not in got["text"], (bad, got)
        assert got["values"] == ["2.0s", "0.0s"], got
        assert got["badge"] == "AT RISK", got
        assert got["tier"] == "bad", got
        # ok that is not the boolean true hides the chip.
        hid = page.evaluate(_DRIVE, {"ok": "true", "ally_total_cc_seconds": 1.0,
                                     "enemy_total_cc_seconds": 1.0})
        assert hid["hidden"] is True, hid
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_no_em_dashes_or_smart_quotes():
    """Hard rule: ASCII-only authored text - 0 bytes above 0x7F."""
    raw = Path(__file__).read_bytes()
    offenders = [b for b in raw if b > 0x7F]
    assert not offenders, f"non-ASCII byte(s): {offenders[:5]}"
