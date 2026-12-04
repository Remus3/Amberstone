"""
tests/snapshot_panels/test_objective_gauges_floor_sig_s144u616.py
S144-U-616 (s144 uiux): the overlay objective dials repaint on every tick
that changes what they paint.

THE DEFECT. web/js/panels/objective_gauges.js renderObjectiveGauges skips
the DOM write when gaugesSig(dials) matches the last one. gaugesSig ROUNDED
each dial's etaS and cut frac to 0.01, while dialHtml paints a FLOORED eta
(fmtEta) and the ring arc at 0.1 of OG_RING_C. A tick from 45.4 s to 44.6 s
left keeps the rounded second (45) and the 0.01 frac, so the drake ring kept
reading 0:45 (and Baron 10:45) when it should read 0:44, then jumped to 0:43.

THE FIX. gaugesSig is the rendered dial markup itself, so any painted change
repaints and an unchanged tick still skips (precedent: draft_score.js
S144-U-425, ds_combo.js).

S144-U-619 later made fmtEta round a pending ETA UP (the objective_chips.js
rule), so the same two ticks now paint 0:46 -> 0:45 (Baron 10:46 -> 10:45);
the old rounded signature matched those ticks just the same (45 and 45).

Headless: the overlay route (?overlay=1, body[data-shell=overlay]) over an
empty envelope, so main.js leaves the dials hidden; the test then calls the
page's own renderObjectiveGauges (the module main.js imported) with two
consecutive SR ticks. A CONTROL third tick crosses a rounded second too, so a
red run cannot come from a module instance the test did not reach.
"""
from tests.snapshot_panels.conftest import _WS_STUB

_FIRE_TAKE = [{"name": "dragon", "killer_team": "ally", "down_at_s": 300,
               "dragon_type": "Fire"}]

_DRAKE = "#am-obj-gauges .og-dial[data-obj=drake]"

_RENDER = """async ([gt, events]) => {
  const og = await import('/js/panels/objective_gauges.js');
  og.renderObjectiveGauges({
    mode: 'sr',
    liveclient: { game_time_s: gt, objective_events: events },
  });
  const el = document.getElementById('am-obj-gauges');
  const eta = (k) => {
    const d = el.querySelector('.og-dial[data-obj="' + k + '"] .og-eta');
    return d ? d.textContent : null;
  };
  return { hidden: !!el.hidden, drake: eta('drake'), baron: eta('baron'),
           elder: eta('elder') };
}"""


def _open(pw_browser, mock_server):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?overlay=1&mode=sr",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => document.body && document.body.dataset.shell === 'overlay'"
        " && !!document.getElementById('am-obj-gauges')",
        timeout=15_000)
    page.wait_for_timeout(800)
    return ctx, page, errors


def test_gauges_repaint_on_a_floor_second(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        a = page.evaluate(_RENDER, [554.6, _FIRE_TAKE])
        assert a == {"hidden": False, "drake": "0:46", "baron": "10:46",
                     "elder": "-"}, a
        b = page.evaluate(_RENDER, [555.4, _FIRE_TAKE])
        assert b["drake"] == "0:45", b
        assert b["baron"] == "10:45", b
        assert b["hidden"] is False, b
        # CONTROL: a tick that also crosses a rounded second repaints on
        # every version, proving the test reached the page's module.
        c = page.evaluate(_RENDER, [556.6, _FIRE_TAKE])
        assert c["drake"] == "0:44", c
        assert c["baron"] == "10:44", c
        assert not errors, errors
    finally:
        ctx.close()


def test_gauges_unchanged_tick_keeps_the_node(mock_server, pw_browser):
    """An unchanged painted tick does not rebuild the dial (sig-dedup kept)."""
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.evaluate(_RENDER, [554.6, _FIRE_TAKE])
        page.evaluate(
            "(sel) => { window.__ogNode = document.querySelector(sel); }",
            _DRAKE)
        page.evaluate(_RENDER, [554.6, _FIRE_TAKE])
        same = page.evaluate(
            "(sel) => window.__ogNode === document.querySelector(sel)", _DRAKE)
        assert same is True
        assert not errors, errors
    finally:
        ctx.close()
