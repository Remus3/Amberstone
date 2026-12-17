"""A Lobby MAINS row with no last match reads its RECENT "-" dim.

tests/snapshot_panels/test_lobby_mains_empty_recent_s144u814.py
S144-U-814 (s144 uiux; the cycle 747 FUTURE row "a served party card
carries no last_match, so a real member row's RECENT cell reads '-' at full
text brightness").

THE DEFECT. web/js/main.js writes the RECENT result word as
<span class="lv-mc-result lv-mc-result-<word lower-cased>"> on both MAINS
tabs. When the row's last_match carries no result the word is "-" and the
class is "lv-mc-result-" with an empty suffix, which no rule matches, so
the "-" paints the inherited --text at weight 800: the brightest, heaviest
text in a row whose real data (mastery, the champion) is beside it. The
same "-" on a dashed placeholder row, and the "-" KDA beside it on the same
row, both read --text-dim. Reachable live on every filled row:
  - PARTY MAINS: dashboard/_party_mains.py serves name / player /
    mastery_level / mastery_points and never a last_match, so EVERY real
    party row hit it (the ?ui_mock=1#lobby page shows it on its two
    fixture rows, Brawler and WardBot);
  - YOUR MAINS: dashboard/routes_lobby_aux.py serves last_match {} when
    the champion has no stored match row (`last_match = {}` before
    `if lm:`).
Measured before the fix (headless Chromium, 1920x920, default theme): the party
rows' "-" computed the --text colour, not the --text-dim of the "-" KDA
next to it, and carried the dangling "lv-mc-result-" class.

Contract pinned here:
  - on ?ui_mock=1#lobby (empty envelope, PARTY MAINS opens) each fixture
    party row's RECENT result reads "-", carries no dangling
    "lv-mc-result-" class and computes --text-dim, the colour of its own
    "-" KDA and of a placeholder row's "-";
  - on YOUR MAINS, a served row with last_match {} reads the same, while a
    WIN row on the same list keeps its --good word.
Every colour is compared with a probe resolved in the same page, so the
test never swaps the theme (test_theme_swap_reads_settled inventory).
All names are synthetic (RM-906).
"""
from __future__ import annotations

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}

_READ = """() => {
  const probe = (v) => {
    const s = document.createElement('span');
    s.style.color = 'var(' + v + ')';
    document.body.appendChild(s);
    const c = getComputedStyle(s).color;
    s.remove();
    return c;
  };
  const list = document.getElementById('lv-mainchamps-list');
  const rows = [...list.querySelectorAll('li.lv-mc-row')].map((li) => {
    const res = li.querySelector('.lv-mc-result');
    const kda = li.querySelector('.lv-mc-kda');
    const name = li.querySelector('.lv-mc-summoner-name');
    const img = li.querySelector('.lv-mc-icon img');
    return {
      cls: li.className,
      who: name ? name.textContent.trim()
                : (img ? img.getAttribute('alt') : null),
      resText: res ? res.textContent.trim() : null,
      resCls: res ? [...res.classList] : null,
      resColor: res ? getComputedStyle(res).color : null,
      kdaText: kda ? kda.textContent.trim() : null,
      kdaColor: kda ? getComputedStyle(kda).color : null,
    };
  });
  return {rows, dim: probe('--text-dim'), text: probe('--text'),
          good: probe('--good')};
}"""


def _open(pw_browser, mock_server, state):
    mock_server._store["data"] = state
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#lobby",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("document.body.dataset.view === 'lobby'",
                           timeout=10_000)
    return ctx, page, errors


def _assert_empty_recent_is_dim(row, read):
    assert row["resText"] == "-", row
    assert "lv-mc-result-" not in row["resCls"], row
    assert row["resColor"] == read["dim"], (row, read)
    assert row["resColor"] != read["text"], (row, read)
    assert row["kdaText"] == "-", row
    assert row["resColor"] == row["kdaColor"], row


def test_party_rows_without_last_match_read_dim(pw_browser, mock_server):
    """ui_mock PARTY MAINS: the fixture rows' empty RECENT is --text-dim."""
    ctx, page, errors = _open(pw_browser, mock_server, {})
    try:
        page.wait_for_function(
            "() => { const l = document.getElementById('lv-mainchamps-list');"
            " return !!l && l.dataset.tab === 'party' &&"
            " l.querySelectorAll('.lv-mc-row[data-member-idx]').length === 2;"
            " }", timeout=10_000)
        page.wait_for_timeout(1500)   # let a state poll land first
        read = page.evaluate(_READ)
        assert read["dim"] != read["text"], read
        filled = [r for r in read["rows"] if "is-placeholder" not in r["cls"]]
        holders = [r for r in read["rows"] if "is-placeholder" in r["cls"]]
        assert [r["who"] for r in filled] == ["Brawler", "WardBot"], read
        assert holders, read
        for row in filled:
            _assert_empty_recent_is_dim(row, read)
        for row in holders:
            assert row["resColor"] == read["dim"], row
        assert errors == []
    finally:
        ctx.close()


def test_your_mains_row_without_last_match_reads_dim(pw_browser,
                                                     mock_server):
    """YOUR MAINS: a served last_match {} row reads dim, WIN stays --good."""
    avg = {"kp": 50.0, "cs": 150, "vision": 10.0, "dmg": 20000,
           "cs_per_min": 6.0, "avg5": "B"}
    seeded = [
        {"name": "Ashe", "champion_id": 22,
         "icon": "/icons/champions/Ashe.png",
         "last_match": {"result": "WIN", "kda": "3/1/9"},
         "overall": {"games": 5, "wins": 3, "losses": 2,
                     "total_kda": "20/9/41"},
         "averaged": avg},
        {"name": "Sona", "champion_id": 37,
         "icon": "/icons/champions/Sona.png",
         "last_match": {},
         "overall": {"games": 0, "wins": 0, "losses": 0,
                     "total_kda": "0/0/0"},
         "averaged": avg},
    ]
    ctx, page, errors = _open(
        pw_browser, mock_server, {"lcu": {"main_champs": seeded}})
    try:
        page.click("#lv-mc-tab-you")
        page.wait_for_function(
            "() => { const l = document.getElementById('lv-mainchamps-list');"
            " if (!l) return false;"
            " const got = [...l.querySelectorAll('.lv-mc-row .lv-mc-icon img')]"
            "   .map((i) => i.getAttribute('alt'));"
            " return JSON.stringify(got) === '[\"Ashe\",\"Sona\"]'; }",
            timeout=10_000)
        page.wait_for_timeout(1500)
        read = page.evaluate(_READ)
        ashe, sona = read["rows"]
        assert ashe["resText"] == "WIN", ashe
        assert ashe["resColor"] == read["good"], (ashe, read)
        _assert_empty_recent_is_dim(sona, read)
        assert errors == []
    finally:
        ctx.close()
