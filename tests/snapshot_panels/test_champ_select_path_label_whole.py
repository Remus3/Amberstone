"""Every served build path label reads whole on the champ-select chooser.

tests/snapshot_panels/test_champ_select_path_label_whole.py

A collapsed build variant on the champ-select chooser draws one row per build
path: a label chip and six item icons (web/js/panels/champ_select.js
_csvBuildPathRowHtml). Session 144, lane uiux, S144-U-591 (closes S144-U-590).

THE DEFECT. .csv-build-path-row (web/css/panels/champ_select_view.css) was a
grid of a fixed 110px label column and the icons, and .csv-build-path-label is
nowrap + ellipsis. The labels coaches/loadout_resolver.list_variants serves
over the committed data/champion_loadouts.json are longer than that: measured
headless on the Arena audit page (?ui_mock=1&mode=arena#champ-select) at
1920x920 and 1920x1080, "Assassin (flav)" needed 144px and "Bruiser (sec)"
126px in a 110px chip, so both drew cut ("Assassin (fl...") while the variant
row beside them had about 690px free. The longest served labels per mode
(measured over every champion, read-only): Arena "Enchanter (sec)",
"Assassin (flav)", "Bruiser (flav)"; SR "Shadow (Blue)", "Rhaast (Red)",
"Utility ADC"; ARAM "AP Assassin", "Tank Veigar". Only the title attribute
carried the whole text.

THE FIX. The path list is a two-track grid, label track
minmax(110px, max-content) and items track minmax(0, 1fr), and every path
row spans both tracks as a subgrid, so the label column is as wide as the
widest label in that list (never under the old 110px) and the six icon
columns stay aligned across the rows. At 480px and under the rows stack as
before (label above items) and the list is a plain column again.

Contract pinned here:
  - on the Arena page at 1920x920 and 1920x1080 every path label's
    scrollWidth <= clientWidth, its text is its title, with the fixture's own
    labels and with each recorded longest served label written into a row;
  - every row's items start at one x (aligned columns), each row keeps the
    42px hit height and six icons inside the row, the list stays inside its
    variant row, the page has no horizontal overflow and 0 page errors;
  - a short label never shrinks the chip under 110px (no reflow for SR's
    short labels);
  - at 480px the label still sits above its items and the row fits the page.
"""
from pathlib import Path

import pytest

from tests.snapshot_panels.test_champ_select_view import _open_champ_select

ROOT = Path(__file__).resolve().parent.parent.parent
CSS = ROOT / "web" / "css" / "panels" / "champ_select_view.css"
THIS = Path(__file__).resolve()

# The longest labels list_variants serves per mode over the committed
# loadouts (measured 2026-12-03, read-only); recorded, not live-coupled.
LONGEST_SERVED = [
    "Enchanter (sec)",
    "Assassin (flav)",
    "Bruiser (flav)",
    "Shadow (Blue)",
    "Rhaast (Red)",
    "Utility ADC",
    "AP Assassin",
    "Tank Veigar",
]

_MEASURE = """() => {
  const rows = [...document.querySelectorAll('#view-champ-select .csv-build-path-row')]
    .filter(r => r.offsetParent !== null);
  return {
    pageOverflow: document.documentElement.scrollWidth - window.innerWidth,
    rows: rows.map(r => {
      const l = r.querySelector('.csv-build-path-label');
      const it = r.querySelector('.csv-build-path-items');
      const rr = r.getBoundingClientRect();
      const lr = l.getBoundingClientRect();
      const ir = it.getBoundingClientRect();
      const icons = [...it.querySelectorAll('.csv-build-path-item')].map(i => {
        const b = i.getBoundingClientRect();
        return {left: b.left, right: b.right};
      });
      const v = r.closest('.csv-build-row').getBoundingClientRect();
      return {
        text: l.textContent, title: l.getAttribute('title'),
        sw: l.scrollWidth, cw: l.clientWidth,
        labelW: lr.width, labelTop: lr.top, labelBottom: lr.bottom,
        itemsLeft: ir.left, itemsTop: ir.top,
        rowLeft: rr.left, rowRight: rr.right, rowH: rr.height,
        varLeft: v.left, varRight: v.right,
        icons,
      };
    }),
  };
}"""


def _open(pw_browser, mock_server, width, height):
    ctx, page, errors = _open_champ_select(pw_browser, mock_server, "arena")
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_function(
        "document.querySelectorAll('#view-champ-select .csv-build-path-row').length >= 3",
        timeout=10_000,
    )
    page.wait_for_timeout(150)
    return ctx, page, errors


def _set_label(page, idx, text):
    page.evaluate(
        """([i, t]) => {
          const l = document.querySelectorAll('#view-champ-select .csv-build-path-label')[i];
          l.textContent = t; l.setAttribute('title', t);
        }""",
        [idx, text],
    )
    page.wait_for_timeout(30)


def _assert_whole_and_aligned(m, where):
    rows = m["rows"]
    assert len(rows) >= 3, f"{where}: expected the Arena page's 3 path rows, got {len(rows)}"
    assert m["pageOverflow"] <= 0, f"{where}: page overflows by {m['pageOverflow']}px"
    lefts = {round(r["itemsLeft"], 1) for r in rows}
    assert len(lefts) == 1, f"{where}: icon columns not aligned, items start at {sorted(lefts)}"
    for r in rows:
        tag = f"{where} {r['text']!r}"
        assert r["sw"] <= r["cw"], f"{tag}: label cut, needs {r['sw']}px in {r['cw']}px"
        assert r["text"] == r["title"], f"{tag}: text differs from its title"
        assert r["labelW"] >= 110 - 0.5, f"{tag}: chip {r['labelW']}px under the 110px floor"
        assert abs(r["rowH"] - 42) <= 0.5, f"{tag}: row is {r['rowH']}px, not the 42px hit height"
        assert len(r["icons"]) == 6, f"{tag}: {len(r['icons'])} icons"
        for ic in r["icons"]:
            assert ic["left"] >= r["rowLeft"] and ic["right"] <= r["rowRight"] + 0.5, (
                f"{tag}: an icon falls outside its row"
            )
        assert r["rowLeft"] >= r["varLeft"] - 0.5 and r["rowRight"] <= r["varRight"] + 0.5, (
            f"{tag}: the path row runs outside its variant row"
        )


@pytest.mark.parametrize("height", [920, 1080])
def test_the_fixture_labels_read_whole(height, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, 1920, height)
    try:
        m = page.evaluate(_MEASURE)
        texts = [r["text"] for r in m["rows"]]
        assert "Assassin (flav)" in texts and "Bruiser (sec)" in texts, texts
        _assert_whole_and_aligned(m, f"1920x{height}")
        assert errors == [], errors
    finally:
        ctx.close()


@pytest.mark.parametrize("height", [920, 1080])
def test_every_recorded_longest_served_label_reads_whole(height, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, 1920, height)
    try:
        for label in LONGEST_SERVED:
            _set_label(page, 1, label)
            m = page.evaluate(_MEASURE)
            _assert_whole_and_aligned(m, f"1920x{height} with {label!r}")
        assert errors == [], errors
    finally:
        ctx.close()


def test_short_labels_keep_the_110px_chip(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, 1920, 920)
    try:
        for i in range(3):
            _set_label(page, i, "Crit")
        m = page.evaluate(_MEASURE)
        for r in m["rows"]:
            assert abs(r["labelW"] - 110) <= 0.5, f"short chip is {r['labelW']}px, not 110px"
        lefts = {round(r["itemsLeft"], 1) for r in m["rows"]}
        assert len(lefts) == 1, sorted(lefts)
        assert errors == [], errors
    finally:
        ctx.close()


def test_at_480_the_label_sits_above_its_items(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, 480, 900)
    try:
        _set_label(page, 1, LONGEST_SERVED[0])
        m = page.evaluate(_MEASURE)
        assert m["pageOverflow"] <= 0, f"page overflows by {m['pageOverflow']}px at 480"
        for r in m["rows"]:
            tag = f"480 {r['text']!r}"
            assert r["itemsTop"] >= r["labelBottom"] - 0.5, f"{tag}: items not under the label"
            assert r["sw"] <= r["cw"], f"{tag}: label cut at 480"
            assert r["rowRight"] <= 480, f"{tag}: row runs past the page"
        assert errors == [], errors
    finally:
        ctx.close()


def test_the_css_and_this_pin_are_ascii_lf():
    for p in (CSS, THIS):
        b = p.read_bytes()
        assert b"\r" not in b, f"{p.name}: CR byte"
        assert all(c < 128 for c in b), f"{p.name}: non-ASCII byte"
