"""
tests/snapshot_panels/test_ds_matchup_swing_marker_whole.py
The Active Match DS matchup swing marker is drawn whole at every reading
(s144 lane uiux, S144-U-317).

The swing bar (web/js/panels/ds_matchup.js renderDsMatchup, styled by
web/css/panels/ds_matchup.css .dsm-swing-track / .dsm-swing-marker) is a
12 px rounded track with a 4 px gold marker that is authored to stand 2 px
proud of the track above and below (top / bottom -2px) with a 6 px glow,
centred on swing_pct by a -2px margin. The track was overflow: hidden with
a 6 px border-radius, so it clipped its own marker:
  - at every reading the marker lost its 2 px overhang (16 px authored,
    12 px painted) and the glow outside the track;
  - at swing 0 and 100 - the decisive "ALL IN" / "BACK OFF" readings, the
    ones the bar most needs to show - half the marker sat outside the track
    and the other half inside the 6 px rounded corner, so only a sliver of
    it painted.
MEASURED headless under /?ui_mock=1&mode=sr#active-match at 1920x920 before
the fix: the marker box is 4 x 16 px, the track (its clipping ancestor) is
12 px tall, and at swing 0 the marker's left edge is 2 px outside the track.

Contract pinned here, at four window sizes, landed at swing 0 / 3 / 50 / 56
/ 97 / 100 and pending:
  - no ancestor up to the BUILD pane clips the marker: it lies inside every
    clipping ancestor's box and clear of its rounded corners;
  - the marker keeps its authored 2 px overhang (track height + 4);
  - the marker sits on the bar: its left and right edges are inside the
    track at every reading, 0 and 100 included;
  - it still reads the swing: its centre is within 2.5 px of the swing
    position (exact at 50, "dead centre"), and it moves left to right as
    the swing rises;
  - the track itself is unchanged: 12 px tall, 6 px radius (control).

Drive path: the real renderer (renderDsMatchup) against its real mount
#csv-sugg-ds-matchup with a synthetic payload (hand-written champion slugs,
no Riot ids), detached from the page's own render sources first, the
pattern test_ds_matchup_grid_fits.py uses (RM-2032).
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_SWINGS = [0, 3, 50, 56, 97, 100]

_MEASURE = """async (swings) => {
  await document.fonts.ready;
  const m = await import('/js/panels/ds_matchup.js');
  const host = document.getElementById('csv-sugg-ds-matchup');
  m.setDsMatchupScheduler(null);
  host.removeAttribute('id');
  const landed = (s) => ({ok: true, champ_a: 'Jinx', champ_b: 'Kaisa',
    verdict: s >= 58 ? 'all_in' : (s <= 42 ? 'back_off' : 'even'),
    swing_pct: s, pct_a_removed: 0.3, pct_b_removed: 0.55, notes: [],
    a_can_full_combo: false});
  const cells = [{champ: 'Kaisa', champA: 'Jinx', role: 'BOTTOM',
                  isLane: true, payload: null}];
  const frame = () => new Promise(
    (r) => requestAnimationFrame(() => requestAnimationFrame(() => r())));
  const box = (el) => {
    const r = el.getBoundingClientRect();
    return {left: r.left, right: r.right, top: r.top, bottom: r.bottom,
            w: r.width, h: r.height};
  };
  const pane = host.closest('.am-pane');
  const read = async (payload, swing) => {
    m._resetDsMatchup();
    m.renderDsMatchup(host, payload, cells);
    await frame();
    const marker = host.querySelector('.dsm-swing-marker');
    // The card stands under the build list (S144-U-1110), below the fold of
    // the pane's own scroller: bring it into view, then ask what cuts it.
    marker.scrollIntoView({block: 'center'});
    const track = host.querySelector('.dsm-swing-track');
    const clips = [];
    for (let a = marker.parentElement; a; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
        clips.push({cls: String(a.className), box: box(a),
                    radius: parseFloat(cs.borderTopLeftRadius) || 0});
      }
      if (a === pane) break;
    }
    const tcs = getComputedStyle(track);
    return {swing, marker: box(marker), track: box(track), clips,
            trackRadius: parseFloat(tcs.borderTopLeftRadius),
            visible: marker.checkVisibility()};
  };
  const out = [];
  for (const s of swings) out.push(await read(landed(s), s));
  out.push(await read(null, 50));
  return out;
}"""

_SIZES = [(1920, 920), (1280, 920), (768, 1024), (480, 800)]

_CACHE: dict = {}


def _measure(pw_browser, mock_server, w: int, h: int) -> list:
    key = (w, h)
    if key in _CACHE:
        return _CACHE[key]
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(
            mock_server.url + "/?ui_mock=1&mode=sr#active-match",
            wait_until="domcontentloaded",
            timeout=15_000,
        )
        page.wait_for_function(
            "(() => { const g = document.querySelector("
            "'#csv-sugg-ds-matchup .dsm-swing-track');"
            " return !!g && g.checkVisibility(); })()",
            timeout=10_000,
        )
        rows = page.evaluate(_MEASURE, _SWINGS)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors at {w}x{h}: {errors[:3]}"
    assert [r["swing"] for r in rows] == _SWINGS + [50], rows
    assert all(r["visible"] for r in rows), rows
    _CACHE[key] = rows
    return rows


def _in_corner(mk: dict, a: dict, r: float) -> bool:
    """True when the marker box overlaps a corner square of a rounded
    clipping box (where the radius cuts painted pixels away)."""
    if r <= 0.5:
        return False
    near_x = mk["left"] < a["left"] + r - 0.5 or mk["right"] > a["right"] - r + 0.5
    near_y = mk["top"] < a["top"] + r - 0.5 or mk["bottom"] > a["bottom"] - r + 0.5
    return near_x and near_y


@pytest.mark.parametrize("w,h", _SIZES)
def test_no_ancestor_clips_the_marker(w, h, mock_server, pw_browser):
    for r in _measure(pw_browser, mock_server, w, h):
        mk = r["marker"]
        for c in r["clips"]:
            a = c["box"]
            inside = (mk["left"] >= a["left"] - 0.5
                      and mk["right"] <= a["right"] + 0.5
                      and mk["top"] >= a["top"] - 0.5
                      and mk["bottom"] <= a["bottom"] + 0.5)
            assert inside, (w, r["swing"], c["cls"], mk, a)
            assert not _in_corner(mk, a, c["radius"]), (
                w, r["swing"], c["cls"], mk, a, c["radius"])


@pytest.mark.parametrize("w,h", _SIZES)
def test_marker_keeps_its_overhang(w, h, mock_server, pw_browser):
    for r in _measure(pw_browser, mock_server, w, h):
        mk, tr = r["marker"], r["track"]
        assert abs(mk["h"] - (tr["h"] + 4)) < 0.5, (w, r["swing"], mk, tr)
        assert abs(mk["top"] - (tr["top"] - 2)) < 0.5, (w, r["swing"], mk, tr)


@pytest.mark.parametrize("w,h", _SIZES)
def test_marker_sits_on_the_bar(w, h, mock_server, pw_browser):
    for r in _measure(pw_browser, mock_server, w, h):
        mk, tr = r["marker"], r["track"]
        assert mk["left"] >= tr["left"] - 0.5, (w, r["swing"], mk, tr)
        assert mk["right"] <= tr["right"] + 0.5, (w, r["swing"], mk, tr)


@pytest.mark.parametrize("w,h", _SIZES)
def test_marker_centre_reads_the_swing(w, h, mock_server, pw_browser):
    rows = _measure(pw_browser, mock_server, w, h)
    centres = []
    for r in rows:
        mk, tr = r["marker"], r["track"]
        centre = (mk["left"] + mk["right"]) / 2
        want = tr["left"] + tr["w"] * r["swing"] / 100
        tol = 0.5 if r["swing"] == 50 else 2.5
        assert abs(centre - want) <= tol, (w, r["swing"], centre, want)
        centres.append(centre)
    landed = centres[: len(_SWINGS)]
    assert landed == sorted(landed) and len(set(landed)) == len(landed), (
        w, landed)


@pytest.mark.parametrize("w,h", _SIZES)
def test_track_geometry_is_unchanged(w, h, mock_server, pw_browser):
    for r in _measure(pw_browser, mock_server, w, h):
        assert abs(r["track"]["h"] - 12) < 0.5, (w, r)
        assert abs(r["trackRadius"] - 6) < 0.5, (w, r)
        assert abs(r["marker"]["w"] - 4) < 0.5, (w, r)
