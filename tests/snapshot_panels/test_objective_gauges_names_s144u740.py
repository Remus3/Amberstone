"""S144-U-740: the overlay objective dials say which objective and when.

tests/snapshot_panels/test_objective_gauges_names_s144u740.py

The overlay objective gauge cluster (#am-obj-gauges, w-objgauges,
web/js/panels/objective_gauges.js) paints three ring dials, DRAKE / BARON /
ELDER, each with its state in the centre: "UP", a pending "M:SS" or the "-"
sentinel (no clock). Before this pin the accessibility tree Chromium built
for it (CDP Accessibility, real ?overlay=1 page) was a run of bare generics
and loose text: "DRAKE", "UP", "BARON", "1:18", "ELDER", "-". Nothing named
the cluster, nothing tied a time to its objective, "1:18" did not say it was
a time left, and "-" read as a dash.

The contract pinned here, read from Chromium's own accessibility tree on the
real overlay page, with the page's own renderObjectiveGauges driving ticks:
- the dial row is one group named "Objective timers";
- each dial is one image, in painted order (Drake, Baron, Elder), named
  "<Objective> up" when UP, "<Objective> up in <n> minutes <n> seconds" when
  counting (the same whole second the ring paints, rounded up, singular /
  plural and a zero part dropped), and "<Objective> no timer" for "-";
- the names follow a repaint, and the painted text is unchanged.
"""
from tests.snapshot_panels.test_objective_gauges_floor_sig_s144u616 import (
    _FIRE_TAKE,
    _RENDER,
    _open,
)
from tests.snapshot_panels.test_overlay_launcher_menu_names_s144u738 import _ax

_GRID = "#am-obj-gauges .og-grid"


def _soul(t4):
    return [
        {"name": "dragon", "killer_team": "ally", "down_at_s": t,
         "dragon_type": ty}
        for t, ty in ((300, "Fire"), (650, "Water"), (1000, "Air"), (t4, "Earth"))
    ]


# (game clock, events, painted centres, spoken dial names)
_TICKS = [
    # Fire drake taken at 5:00, clock 6:00: drake 4:00, baron 14:00, no elder.
    (360, _FIRE_TAKE, {"drake": "4:00", "baron": "14:00", "elder": "-"},
     ["Drake up in 4 minutes", "Baron up in 14 minutes", "Elder no timer"]),
    # No take, clock 18:59: the first drake still stands, baron 1:01.
    (1139, [], {"drake": "UP", "baron": "1:01", "elder": "-"},
     ["Drake up", "Baron up in 1 minute 1 second", "Elder no timer"]),
    # Clock 19:51.5: baron 8.5 s left paints 0:09 and says 9 seconds.
    (1191.5, [], {"drake": "UP", "baron": "0:09", "elder": "-"},
     ["Drake up", "Baron up in 9 seconds", "Elder no timer"]),
    # Soul at 26:40, clock 28:20: pit is Elder (4:20), baron up.
    (1700, _soul(1600), {"drake": "-", "baron": "UP", "elder": "4:20"},
     ["Drake no timer", "Baron up", "Elder up in 4 minutes 20 seconds"]),
]

_PAINTED = """() => {
  const el = document.getElementById('am-obj-gauges');
  const out = {};
  for (const d of el.querySelectorAll('.og-dial')) {
    out[d.dataset.obj] = d.querySelector('.og-eta').textContent;
  }
  return out;
}"""


def _assert_tick(page, cdp, painted, names):
    assert page.evaluate(_PAINTED) == painted, "painted dial text moved"

    group = _ax(page, cdp, _GRID)
    assert len(group) == 1, group
    assert group[0]["role"] == "group" and group[0]["name"] == "Objective timers", (
        f"the dial row must be one group named 'Objective timers', got {group[0]}"
    )
    imgs = _ax(page, cdp, _GRID, role="image")
    got = [n["name"] for n in imgs]
    assert got == names, (
        f"each dial must be one image named by its objective and its state, "
        f"got {got}"
    )


def test_each_dial_names_its_objective_and_its_time(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        cdp = ctx.new_cdp_session(page)
        for gt, events, painted, names in _TICKS:
            page.evaluate(_RENDER, [gt, events])
            _assert_tick(page, cdp, painted, names)
        assert errors == [], errors
    finally:
        ctx.close()


def test_names_follow_a_one_second_repaint(mock_server, pw_browser):
    """A tick that moves the painted second moves the spoken one with it."""
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        cdp = ctx.new_cdp_session(page)
        page.evaluate(_RENDER, [554.6, _FIRE_TAKE])
        _assert_tick(page, cdp, {"drake": "0:46", "baron": "10:46", "elder": "-"},
                     ["Drake up in 46 seconds", "Baron up in 10 minutes 46 seconds",
                      "Elder no timer"])
        page.evaluate(_RENDER, [555.4, _FIRE_TAKE])
        _assert_tick(page, cdp, {"drake": "0:45", "baron": "10:45", "elder": "-"},
                     ["Drake up in 45 seconds", "Baron up in 10 minutes 45 seconds",
                      "Elder no timer"])
        assert errors == [], errors
    finally:
        ctx.close()
