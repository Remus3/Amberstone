"""
tests/snapshot_panels/test_player_gpi_unknown_ordinal_s144u715.py
S144-U-715 (s144 uiux): the Home GPI radar's champion picker
(web/js/panels/player_gpi.js _champSelect) tells apart two champions it has
no name for.

Before, every id the champion index lacks read the same short label
"Unknown (n)" (S144-U-709), so two such champions in one pool were told
apart only by their game counts, and two with the same count were not told
apart at all. A radar painted before the index lands (or after its fetch
fails) shows EVERY option that way. Now, when more than one option has no
name, each reads "Unknown <k> (n)" in pool order (k from 1); a lone one
keeps "Unknown (n)". Option values keep the id, and named champions are
untouched. In the closed picker the "Unknown <k>" part reads whole; the
count may end in an ellipsis there, as a long name's does.

Drive path: the S144-U-709 harness (?ui_mock=1#home, SR tab, the
player-snapshot card's real "View Profile" button). Text-first: option
labels and a canvas text measure against the picker's own computed font.
No pixels. Synthetic payloads only (RM-906): 64 / 62 index the shipped
champions_index.json, 9001-9040 are ids no index holds; no real game,
match or player.
"""
from tests.snapshot_panels.test_player_gpi_champ_name_s144u709 import (
    _OPTIONS,
    _index_bytes,
    _open_with,
    _profile_body,
)
from tests.snapshot_panels.test_player_gpi_loading_s144u695 import (
    _view_profile,
)

_VALUES = """() => Array.from(document.querySelectorAll(
  '#home-gpi-radar [data-gpi-champ] option')).map(o => o.value)"""


def _body(pool):
    b = _profile_body()
    b["champions"] = pool
    return b


def _wait_named(page, label):
    page.wait_for_function(
        "(l) => Array.from(document.querySelectorAll("
        "'#home-gpi-radar [data-gpi-champ] option'))"
        ".some(o => o.textContent.trim() === l)",
        arg=label, timeout=10_000)


def _run(mock_server, pw_browser, pool, check, hang_index=False):
    ctx, page, errors, parked, _pp = _open_with(
        mock_server, pw_browser, _body(pool), hang_index=hang_index)
    try:
        _view_profile(page)
        check(page, parked)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_two_unknown_ids_read_as_two_labels(mock_server, pw_browser):
    pool = [{"champion_id": 64, "n_games": 12},
            {"champion_id": 9001, "n_games": 5},
            {"champion_id": 62, "n_games": 5},
            {"champion_id": 9002, "n_games": 5}]

    def check(page, _parked):
        _wait_named(page, "Lee Sin (12)")
        opts = page.evaluate(_OPTIONS)
        assert opts == ["All champions", "Lee Sin (12)", "Unknown 1 (5)",
                        "Wukong (5)", "Unknown 2 (5)"], opts
        assert len(set(opts)) == len(opts), opts
        assert page.evaluate(_VALUES) == ["", "64", "9001", "62", "9002"]
    _run(mock_server, pw_browser, pool, check)


def test_a_lone_unknown_id_keeps_the_plain_label(mock_server, pw_browser):
    pool = [{"champion_id": 64, "n_games": 12},
            {"champion_id": 9001, "n_games": 2}]

    def check(page, _parked):
        _wait_named(page, "Lee Sin (12)")
        assert page.evaluate(_OPTIONS) == [
            "All champions", "Lee Sin (12)", "Unknown (2)"]
    _run(mock_server, pw_browser, pool, check)


def test_before_the_index_lands_every_option_is_distinct(
        mock_server, pw_browser):
    pool = [{"champion_id": 64, "n_games": 9},
            {"champion_id": 62, "n_games": 9},
            {"champion_id": 1, "n_games": 4}]

    def check(page, parked):
        assert len(parked) >= 1, "index was not parked"
        assert page.evaluate(_OPTIONS) == [
            "All champions", "Unknown 1 (9)", "Unknown 2 (9)",
            "Unknown 3 (4)"], page.evaluate(_OPTIONS)
        data = _index_bytes()
        for r in parked:
            r.fulfill(status=200, content_type="application/json",
                      body=data)
        _wait_named(page, "Lee Sin (9)")
        assert page.evaluate(_OPTIONS) == [
            "All champions", "Lee Sin (9)", "Wukong (9)", "Annie (4)"]
    _run(mock_server, pw_browser, pool, check, hang_index=True)


_HEAD_FITS = """() => {
  const s = document.querySelector('#home-gpi-radar [data-gpi-champ]');
  const cs = getComputedStyle(s);
  const c = document.createElement('canvas').getContext('2d');
  c.font = cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily;
  const room = s.clientWidth - parseFloat(cs.paddingLeft)
    - parseFloat(cs.paddingRight);
  const heads = Array.from(s.options)
    .map(o => o.textContent.trim().replace(/ \\(\\d+\\)$/, ''))
    .filter(t => t.indexOf('Unknown') === 0);
  return [room, heads.map(t => Math.ceil(c.measureText(t).width))];
}"""


def test_widest_ordinal_reads_whole_in_the_picker(mock_server, pw_browser):
    """Forty no-name champions: the part that tells them apart ("Unknown
    40") reads whole in the closed picker, inside the S144-U-709 room
    (text box less 20px for the native arrow; rendered check: the picker
    shows "Unknown 40..." with the count cut, as "Aurelion Sol (12)" is)."""
    pool = [{"champion_id": 9000 + i, "n_games": 100 if i == 40 else 140 - i}
            for i in range(1, 41)]

    def check(page, _parked):
        page.wait_for_function(
            "() => document.querySelectorAll("
            "'#home-gpi-radar [data-gpi-champ] option').length === 41",
            timeout=10_000)
        opts = page.evaluate(_OPTIONS)
        assert opts[-1] == "Unknown 40 (100)", opts[-3:]
        assert len(set(opts)) == len(opts)
        room, widths = page.evaluate(_HEAD_FITS)
        assert len(widths) == 40, widths
        assert max(widths) < room - 20, (room, max(widths))
        # The lone-label guarantee (S144-U-709) is unchanged: see
        # test_player_gpi_champ_name_s144u709.py
        # test_picker_no_name_label_fits_the_picker.
    _run(mock_server, pw_browser, pool, check)
