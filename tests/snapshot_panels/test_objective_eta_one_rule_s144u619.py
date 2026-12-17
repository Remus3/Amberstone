"""
tests/snapshot_panels/test_objective_eta_one_rule_s144u619.py
S144-U-619 (s144 uiux): the overlay objective dials and the objective chips
round a pending ETA the same way.

THE DEFECT. The overlay shows one objective twice: a dial
(web/js/panels/objective_gauges.js, #am-obj-gauges) and a respawn chip
(web/js/panels/objective_chips.js, #am-obj-chips). The chips round a pending
ETA UP (S144-T-1856), so a chip never reads 0:00 while the objective is still
down. The dial's fmtEta FLOORED it, so on any tick that is not a whole second
the dial read one second less than the chip beside it (44.6 s left: dial
0:44, chip 0:45), and a dial 0.4 s from the spawn read 0:00 while it was
still counting (the chip read 0:01).

THE FIX. objective_gauges.js fmtEta rounds a pending ETA up, the chips' rule.

Headless: the overlay route (?overlay=1, body[data-shell=overlay]) over an
empty envelope, then the page's own renderObjectiveGauges and
renderObjectiveChips (the modules main.js imported) with one SR tick. A
CONTROL whole-second tick reads the same on every version, so a red run
cannot come from a module instance the test did not reach.
"""
from tests.snapshot_panels.conftest import _WS_STUB

_EVENTS = [
    {"name": "dragon", "killer_team": "ally", "down_at_s": 300,
     "dragon_type": "Fire"},
    {"name": "baron", "killer_team": "enemy", "down_at_s": 1300},
]

_RENDER = """async ([gt, events]) => {
  const og = await import('/js/panels/objective_gauges.js');
  const oc = await import('/js/panels/objective_chips.js');
  const lc = { game_time_s: gt, objective_events: events };
  og.renderObjectiveGauges({ mode: 'sr', liveclient: lc });
  oc.renderObjectiveChips(lc);
  const dial = (k) => {
    const d = document.querySelector(
      '#am-obj-gauges .og-dial[data-obj="' + k + '"] .og-eta');
    return d ? d.textContent : null;
  };
  const chip = (k) => {
    const c = document.querySelector(
      '#am-obj-chips .obj-chip[data-obj="' + k + '"] .obj-eta');
    return c ? c.textContent : null;
  };
  return { dialDrake: dial('drake'), chipDrake: chip('dragon'),
           dialBaron: dial('baron'), chipBaron: chip('baron'),
           drakeAlert: (document.querySelector(
             '#am-obj-gauges .og-dial[data-obj="drake"]') || {}).dataset
             ?.ogAlert ?? null };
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
        " && !!document.getElementById('am-obj-gauges')"
        " && !!document.getElementById('am-obj-chips')",
        timeout=15_000)
    page.wait_for_timeout(800)
    return ctx, page, errors


def test_dial_and_chip_read_the_same_eta(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        # CONTROL: a whole-second tick (gt 1330: the drake is UP, Baron has
        # 330 s left) reads the same on every version.
        c = page.evaluate(_RENDER, [1330, _EVENTS])
        assert c["dialBaron"] == "5:30" == c["chipBaron"], c
        # The defect tick: Baron 329.6 s left. Chip 5:30; the floored dial
        # read 5:29.
        r = page.evaluate(_RENDER, [1330.4, _EVENTS])
        assert r["chipBaron"] == "5:30", r
        assert r["dialBaron"] == r["chipBaron"], r
        assert not errors, errors
    finally:
        ctx.close()


def test_dial_never_reads_zero_while_counting(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    drake_only = _EVENTS[:1]
    try:
        # 0.4 s before the drake respawn (300 + 300 = 600): still counting.
        r = page.evaluate(_RENDER, [599.6, drake_only])
        assert r["chipDrake"] == "0:01", r
        assert r["dialDrake"] == "0:01", r
        assert r["drakeAlert"] == "imminent", r
        # 10.4 s left: the dial reads 0:11 and is not yet imminent; 10.0 s
        # left reads 0:10 and is.
        r = page.evaluate(_RENDER, [589.6, drake_only])
        assert (r["dialDrake"], r["drakeAlert"]) == ("0:11", "soon"), r
        r = page.evaluate(_RENDER, [590.0, drake_only])
        assert (r["dialDrake"], r["drakeAlert"]) == ("0:10", "imminent"), r
        assert r["dialDrake"] == r["chipDrake"], r
        assert not errors, errors
    finally:
        ctx.close()
