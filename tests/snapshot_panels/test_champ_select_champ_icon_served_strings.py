"""
tests/snapshot_panels/test_champ_select_champ_icon_served_strings.py
Every champion icon on the champ select page builds its src from an id token,
and the enemy tag chips render their served tags as text (s144 lane uiux,
S144-U-334).

MEASURED headless before the fix (/?ui_mock=1&mode=<sr|aram|arena>
#champ-select, 1920x920, the champions index and the champion-tags dictionary
page-routed to hostile values):
  - _csChampImg (team cells, the My Pick portrait, the counter picks) and the
    Pick & Ban champImg spliced the served DDragon version and the index's
    champion id into the img src raw. A version carrying a quote closed the
    src attribute and its markup rendered as elements; an id carrying a quote
    and an onerror handler ran that handler as script (the cut src 404s).
    The ARAM bench and the Arena duo / enemy cells escaped the same two
    values, so they were safe but built a different src.
  - _csvRenderTeam spliced each served enemy tag into the chip text AND the
    chip's class modifier raw (a tag carrying markup rendered as markup), and
    called t.toLowerCase() on it, so one non-string tag threw and every enemy
    cell after it never rendered.

Contract pinned here:
  - in all three modes no served index value injects an element or runs as
    script, and every champion icon src is
    /data/ddragon/<token>/img/champion/<token>.png, a token being
    [0-9A-Za-z._-]+ (a value cut to nothing falls back to "latest");
  - an enemy tag renders as its literal text, its class modifier is a
    [a-z0-9-] token, a non-string or blank tag draws no chip, and every enemy
    cell renders; an ordinary tag keeps its csv-team-cell-tag--<tag> class.
"""

import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_bench_keyboard import _NO_MOTION
from tests.snapshot_panels.test_champ_select_rune_side_hover_fill import _close

_WEB = Path(__file__).resolve().parents[2] / "web"
_VIEW = "#view-champ-select"
_TOKEN_SRC = re.compile(r"^/data/ddragon/[0-9A-Za-z._-]+/img/champion/[0-9A-Za-z._-]+\.png$")

# Served version -> the version token every icon src must carry. The hostile
# version breaks the markup before an id's handler can run, so the clean case
# is what proves an id alone can no longer run script.
_VERSIONS = {
    "hostile_version": ('16.22.1"><b class="inj">v</b>', "16.22.1bclassinjvb"),
    "clean_version": ("16.22.1", "16.22.1"),
}
# An index id that, spliced raw into the src, closes it and adds an onerror
# handler ahead of the page's own (the first of two same-name attributes
# wins; the ".png" the src appends reads as Math.png, so the handler
# compiles). The src it leaves has no .png suffix, so the mock server 404s it
# and the handler runs.
_PWN = '" onerror="document.body.dataset.pwned=1;Math'
_HOSTILE_IDS = {"412": "Thresh" + _PWN, "22": "Ashe" + _PWN, "117": "Lulu" + _PWN}


def _index(version):
    data = json.loads((_WEB / "data" / "champions_index.json").read_text(encoding="utf-8"))
    data["version"] = version
    data["byId"].update(_HOSTILE_IDS)
    return json.dumps(data)


def _fulfill_json(body):
    return lambda route: route.fulfill(status=200, content_type="application/json", body=body)


def _open(mock_server, pw_browser, mode, install_routes, ready):
    """`install_routes(page)` registers the test's routes. Each caller writes
    its page.route call with a literal pattern, so the RM-1506 matcher guard
    can read the pattern at the call site."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    install_routes(page)
    page.goto(
        mock_server.url + f"/?ui_mock=1&mode={mode}#champ-select",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(ready, timeout=10_000)
    return ctx, page, errors


# The page's own champion icon handlers: the hide, and the S144-U-704 swap
# to "?" in the boxes whose missing-URL template is "?" (champ_select.js
# _CSV_PORTRAIT_FALLBACK). Any other onerror on an icon is injected.
_OWN_ONERROR = ["this.style.display='none'", "this.replaceWith('?')"]


# Per mode: the selector of a cell whose index id is hostile, so the wait
# knows that cell has painted its icon.
_HOSTILE_CELL_IMG = {
    "sr": "#csv-enemies-list .csv-team-cell[data-cid='412'] .csv-team-cell-icon img",
    "aram": ".csv-bench-cell[data-bench-id='22'] img",
    "arena": "#csv-enemies-list .csv-arena-team:last-child .csv-arena-cell:nth-child(2) img",
}


@pytest.mark.parametrize("version", sorted(_VERSIONS))
@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_champion_icon_src_is_an_id_token(mock_server, pw_browser, mode, version):
    served, token = _VERSIONS[version]
    ctx, page, errors = _open(
        mock_server,
        pw_browser,
        mode,
        lambda page: page.route("**/data/champions_index.json*", _fulfill_json(_index(served))),
        f"!!document.querySelector({json.dumps(_HOSTILE_CELL_IMG[mode])})"
        f" || document.querySelectorAll('{_VIEW} .inj').length > 0",
    )
    try:
        # Let every champion icon settle: loaded, or hidden by the page's own
        # onerror - or an injected onerror has run. A broken icon whose error
        # event has not fired yet is neither, so the wait covers that gap.
        page.wait_for_function(
            f"!!document.body.dataset.pwned || [...document.querySelectorAll('{_VIEW} img')]"
            ".filter((i) => (i.getAttribute('src') || '').includes('/img/champion/'))"
            ".every((i) => i.complete && (i.naturalWidth > 0 || i.style.display === 'none'))",
            timeout=10_000,
        )
        got = page.evaluate(
            f"""() => {{
  const view = document.querySelector('{_VIEW}');
  const _OWN = {json.dumps(_OWN_ONERROR)};
  const srcs = [...view.querySelectorAll('img')]
    .map((i) => i.getAttribute('src') || '')
    .filter((s) => s.includes('/img/champion/'));
  return {{
    srcs,
    injected: view.querySelectorAll('.inj').length,
    stray: [...view.querySelectorAll('img')]
      .filter((i) => (i.getAttribute('src') || '').includes('/img/champion/'))
      .filter((i) => !_OWN.includes(i.getAttribute('onerror'))).length,
    pwned: document.body.dataset.pwned || null,
  }};
}}"""
        )
    finally:
        _close(ctx, page, errors)
    assert got["pwned"] is None, f"{mode}: a served index id ran as script in an icon onerror"
    assert got["injected"] == 0, (mode, got)
    assert got["stray"] == 0, (mode, got)
    assert got["srcs"], (mode, got)
    bad = [s for s in got["srcs"] if not _TOKEN_SRC.match(s)]
    assert not bad, (mode, bad)
    # Every icon shares the one cut version token.
    assert {s.split("/")[3] for s in got["srcs"]} == {token}, (mode, got["srcs"])


_HOSTILE_TAGS = ['<b class="inj">Burst</b>', 'Tank x" data-inj="1']
_TAGS = json.dumps(
    {
        # Keyed by the DDragon id the enemy cell looks the tags up by.
        "Darius": {"tags": _HOSTILE_TAGS},
        "Khazix": {"tags": [7, None]},
        "Yasuo": {"tags": ["CC", "  "]},
        "Kaisa": {"tags": ["AD", "ADC"]},
    }
)


def test_enemy_tag_chips_render_served_tags_as_text(mock_server, pw_browser):
    ctx, page, errors = _open(
        mock_server,
        pw_browser,
        "sr",
        lambda page: page.route("**/api/dictionary/champion-tags*", _fulfill_json(_TAGS)),
        "document.querySelectorAll('#csv-enemies-list .csv-team-cell-tag').length > 0"
        " || document.querySelectorAll('#csv-enemies-list .inj').length > 0",
    )
    try:
        got = page.evaluate(
            """() => {
  const list = document.querySelector('#csv-enemies-list');
  const cells = [...list.querySelectorAll('.csv-team-cell')];
  return {
    names: cells.map((c) => (c.querySelector('.csv-team-cell-nm') || {}).textContent || ''),
    chips: Object.fromEntries(cells.map((c) => [c.dataset.cid,
      [...c.querySelectorAll('.csv-team-cell-tag')].map((t) => [t.textContent, t.className])])),
    injected: list.querySelectorAll('.inj, b, [data-inj]').length,
  };
}"""
        )
    finally:
        _close(ctx, page, errors)
    assert got["injected"] == 0, got
    # Every enemy cell renders, the ones after a junk-tag cell included.
    assert len(got["names"]) == 5 and all(n and n != "-" for n in got["names"]), got
    # S144-T-1214..1220 (champion_tags.js, the trust boundary): an entry holding a
    # markup-bearing, non-string or blank tag is dropped whole before it reaches
    # championTags(), so the hostile Darius entry and the junk Yasuo entry draw no
    # chip at all, and chip.textContent / the class token (S144-U-334) stay the
    # second line behind it. A clean entry still renders as plain text chips.
    assert got["chips"]["122"] == [], got
    assert got["chips"]["121"] == [], got
    assert got["chips"]["157"] == [], got
    assert got["chips"]["145"] == [
        ["AD", "csv-team-cell-tag csv-team-cell-tag--ad"],
        ["ADC", "csv-team-cell-tag csv-team-cell-tag--adc"],
    ], got
