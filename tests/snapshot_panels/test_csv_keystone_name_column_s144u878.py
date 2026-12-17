"""
tests/snapshot_panels/test_csv_keystone_name_column_s144u878.py
The Champ Select build row draws every live keystone's icon, keeps the
keystone name in its own column when an icon cannot load, and reads its
variant badge whole (s144 lane uiux, S144-U-878).

MEASURED headless before the fix (/?ui_mock=1&mode=aram#champ-select, a
private static server of web/ with no /icons/ route, 1920x920 and 923x1280;
then the DDragon 16.24.1 keystone list against data/icons/runes/):
  - `_csvKeystoneIcon` (web/js/panels/champ_select.js) asked for
    /icons/runes/StormraidersSurge.png and /icons/runes/DeathfireTouch.png.
    The tracked files are StormraidersSurgeRuneIcon2.png and
    DEATHFIRE_TOUCH_KEYSTONE.png, so on the live dashboard both icons 404ed
    and hid themselves (onerror display none). Stormraider's Surge is the
    live 8230 keystone the SR draft presets now name (S144-D-211).
  - With the icon hidden, `.csv-build-rune-tree-name` was auto-placed into
    the 30 px icon column of `.csv-build-rune-main` (grid 30px 1fr), so the
    name wrapped one word a line in 30 px and was cut: "Lethal Tempo" read
    sw 54 / cw 30, the second word clipped by the two-line overflow box.
  - The variant badge "Lethal Tempo (On-Hit)" was cut by its own ellipsis
    at both widths (sw 212 / cw 198): the fixed 200 px pill the operator
    widened (2026-05-23) so that very label reads in full no longer holds it
    at the --fs-xs (16 px) / 800 floor.

Contract pinned here:
  - every DDragon keystone (data/meta/ddragon_runes.json, slot 0 of each
    tree) resolves to a tracked file under data/icons/runes/;
  - a keystone icon that fails to load leaves the name in the second
    column, uncut, at 1920x920 and at the 923x1280 companion window;
  - the badge reads whole (no cut) at both widths: "Lethal Tempo (On-Hit)"
    on one line, a short label still at the 200 px minimum, and a long
    served label wraps inside the pill without leaving the row.
"""

import json
import subprocess
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_bench_keyboard import _NO_MOTION
from tests.snapshot_panels.test_champ_select_rune_side_hover_fill import _close

_ROOT = Path(__file__).resolve().parents[2]
_MOCK = _ROOT / "web" / "data" / "ui_mock"
_ROW = "#view-champ-select .csv-build-row:not(.csv-build-row-collapsed)"
_LONG = (
    "My saved Jinx build for long ARAM fights with lots of poke and heals,"
    " tuned for a front line that dives the back row before the first big fight"
)


def _keystones():
    runes = json.loads((_ROOT / "data" / "meta" / "ddragon_runes.json").read_text(encoding="utf-8"))
    names = [r["name"] for tree in runes for r in tree["slots"][0]["runes"]]
    assert len(names) >= 15, names
    return names


def _tracked_rune_icons():
    out = subprocess.run(
        ["git", "ls-files", "data/icons/runes"],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    files = {Path(p).name for p in out}
    assert len(files) >= 30, files
    return files


def _fixture(variants):
    data = json.loads((_MOCK / "champ_select_aram.json").read_text(encoding="utf-8"))
    base = data["build_variants"]["Jinx|aram"][0]
    rows = []
    for i, (label, keystone) in enumerate(variants):
        v = dict(base)
        v["key"] = f"{base['key']}-{i}" if i else base["key"]
        v["label"] = label
        v["keystone"] = keystone
        rows.append(v)
    data["build_variants"]["Jinx|aram"] = rows
    return json.dumps(data)


def _open(mock_server, pw_browser, body, n_rows, size=(1920, 920), fail_runes=False):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/champ_select_aram.json*",
        lambda route: route.fulfill(status=200, content_type="application/json", body=body),
    )
    if fail_runes:
        # The mock server answers a missing icon with a placeholder, so the
        # onerror hide never runs; 404 the rune icons so it does.
        page.route("**/icons/runes/**", lambda route: route.fulfill(status=404, body=""))
    page.goto(
        mock_server.url + "/?ui_mock=1&mode=aram#champ-select",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(f"document.querySelectorAll('{_ROW}').length === {n_rows}", timeout=10_000)
    return ctx, page, errors


_READ_ICONS = """(sel) => [...document.querySelectorAll(sel)].map((r) => {
  const img = r.querySelector('.csv-build-rune-keystone');
  return {ks: (r.querySelector('.csv-build-rune-tree-name') || {}).textContent,
          src: img ? img.getAttribute('src') : null};
})"""

_READ_GEOM = """(sel) => [...document.querySelectorAll(sel)].map((r) => {
  const box = (e) => { if (!e) return null; const b = e.getBoundingClientRect();
    return {l: b.left, r: b.right, t: b.top, b: b.bottom, w: b.width, h: b.height,
            sw: e.scrollWidth, cw: e.clientWidth, sh: e.scrollHeight, ch: e.clientHeight}; };
  const img = r.querySelector('.csv-build-rune-keystone');
  return {
    badgeText: r.querySelector('.csv-build-badge').textContent,
    badge: box(r.querySelector('.csv-build-badge')),
    lineH: parseFloat(getComputedStyle(r.querySelector('.csv-build-badge')).lineHeight)
           || 1.2 * parseFloat(getComputedStyle(r.querySelector('.csv-build-badge')).fontSize),
    meta: box(r.querySelector('.csv-build-meta')),
    row: box(r),
    main: box(r.querySelector('.csv-build-rune-main')),
    name: box(r.querySelector('.csv-build-rune-tree-name')),
    nameCol: getComputedStyle(r.querySelector('.csv-build-rune-tree-name')).gridColumnStart,
    imgShown: !!img && img.style.display !== 'none' && img.getBoundingClientRect().width > 0,
  };
})"""


def test_every_ddragon_keystone_icon_is_a_tracked_file(mock_server, pw_browser):
    names = _keystones()
    tracked = _tracked_rune_icons()
    body = _fixture([("Lethal Tempo (On-Hit)", n) for n in names])
    ctx, page, errors = _open(mock_server, pw_browser, body, len(names))
    try:
        got = page.evaluate(_READ_ICONS, _ROW)
    finally:
        _close(ctx, page, errors)
    assert [g["ks"] for g in got] == names, got
    missing = []
    for g in got:
        src = g["src"] or ""
        assert src.startswith("/icons/runes/"), g
        if src.rsplit("/", 1)[-1] not in tracked:
            missing.append((g["ks"], src))
    assert not missing, f"keystone icons with no tracked file: {missing}"


def _assert_name_in_own_column(rows):
    for g in rows:
        name, main = g["name"], g["main"]
        assert not g["imgShown"], g
        # Column 2 starts after the 30 px disc and the 8 px column gap.
        assert name["l"] >= main["l"] + 30 + 8 - 0.5, g
        assert name["r"] <= main["r"] + 0.5, g
        assert name["sw"] <= name["cw"] + 1, g
        assert name["w"] >= 60, g


def test_failed_keystone_icon_keeps_name_in_second_column(mock_server, pw_browser):
    variants = [("Lethal Tempo (On-Hit)", "Lethal Tempo"), ("Crit", "Grasp of the Undying"), ("Tank", "Conqueror")]
    for size in ((1920, 920), (923, 1280)):
        ctx, page, errors = _open(mock_server, pw_browser, _fixture(variants), 3, size=size, fail_runes=True)
        try:
            # Hidden and settled: a repaint after the first paint draws new
            # icons that show for some ms until they 404 too.
            page.wait_for_function(
                "(sel) => { const i = [...document.querySelectorAll(sel)];"
                " const off = i.length === 3 && i.every((e) => e.style.display === 'none');"
                " if (!off) { window.__ksOff = 0; return false; }"
                " window.__ksOff = window.__ksOff || performance.now();"
                " return performance.now() - window.__ksOff > 600; }",
                arg=f"{_ROW} .csv-build-rune-keystone",
                timeout=10_000,
            )
            got = page.evaluate(_READ_GEOM, _ROW)
        finally:
            _close(ctx, page, errors)
        assert len(got) == 3, got
        _assert_name_in_own_column(got)
        assert [g["nameCol"] for g in got] == ["2", "2", "2"], (size, got)


def test_loaded_keystone_icon_and_name_share_the_row(mock_server, pw_browser):
    # Control: with the icon drawn the name sits in the same second column.
    ctx, page, errors = _open(mock_server, pw_browser, _fixture([("Lethal Tempo (On-Hit)", "Lethal Tempo")]), 1)
    try:
        page.wait_for_function(
            f"(() => {{ const i = document.querySelector('{_ROW} .csv-build-rune-keystone');"
            " return !!i && i.complete; })()",
            timeout=10_000,
        )
        g = page.evaluate(_READ_GEOM, _ROW)[0]
    finally:
        _close(ctx, page, errors)
    assert g["imgShown"], g
    assert g["name"]["l"] >= g["main"]["l"] + 30 + 8 - 0.5, g
    assert g["name"]["sw"] <= g["name"]["cw"] + 1, g


_MID = "Lethal Tempo (On-Hit) Crit Build"

# The label's one-line width at the badge's own font, padding and border,
# measured on a detached clone (no wrap, no width rule).
_NATURAL = """(sel) => [...document.querySelectorAll(sel)].map((r) => {
  const b = r.querySelector('.csv-build-badge');
  const c = b.cloneNode(true);
  c.style.cssText = 'position:absolute;visibility:hidden;width:max-content;'
    + 'min-width:0;max-width:none;white-space:nowrap';
  r.querySelector('.csv-build-meta').appendChild(c);
  const w = c.getBoundingClientRect().width;
  c.remove();
  return w;
})"""


def test_variant_badge_reads_whole(mock_server, pw_browser):
    variants = [
        ("Lethal Tempo (On-Hit)", "Lethal Tempo"),
        ("Crit", "Conqueror"),
        (_LONG, "Conqueror"),
        (_MID, "Conqueror"),
    ]
    for size in ((1920, 920), (923, 1280)):
        ctx, page, errors = _open(mock_server, pw_browser, _fixture(variants), 4, size=size)
        try:
            got = page.evaluate(_READ_GEOM, _ROW)
            natural = page.evaluate(_NATURAL, _ROW)
        finally:
            _close(ctx, page, errors)
        lt, short, long_, mid = got
        assert natural[3] > 200, (size, natural)
        if size[0] == 1920:
            # A label wider than the 200 px pill that fits its meta column
            # sits on ONE line at its full width (the stub font cannot
            # reproduce the Segoe UI width of "Lethal Tempo (On-Hit)", so
            # _MID carries that case).
            assert natural[3] <= mid["meta"]["w"], (size, natural, mid)
            assert abs(mid["badge"]["w"] - natural[3]) < 1, (size, natural, mid)
            assert abs(mid["badge"]["h"] - short["badge"]["h"]) < 1, (size, mid, short)
        else:
            # At the companion width the same label is wider than its
            # column: it fills the column and wraps, whole.
            assert natural[3] > mid["meta"]["w"], (size, natural, mid)
            assert abs(mid["badge"]["w"] - mid["meta"]["w"]) < 1, (size, mid)
            assert mid["badge"]["h"] >= short["badge"]["h"] + mid["lineH"] - 1, (size, mid)
        assert natural[2] > long_["meta"]["w"], (size, natural, long_)
        assert [g["badgeText"] for g in got] == [v[0] for v in variants], got
        for g in got:
            b = g["badge"]
            assert b["sw"] <= b["cw"] + 1, (size, g)
            assert b["sh"] <= b["ch"] + 1, (size, g)
            assert b["r"] <= g["meta"]["r"] + 0.5, (size, g)
            assert b["r"] <= g["row"]["r"] + 0.5, (size, g)
        # "Lethal Tempo (On-Hit)" on one line: as tall as the short badge.
        assert abs(lt["badge"]["h"] - short["badge"]["h"]) < 1, (size, lt, short)
        # A short label keeps the 200 px pill (the shared left-column rhythm).
        assert abs(short["badge"]["w"] - 200) < 0.5, (size, short)
        assert lt["badge"]["w"] >= 200 - 0.5, (size, lt)
        # A long served label wraps inside the pill (never elides).
        assert long_["badge"]["h"] >= short["badge"]["h"] + long_["lineH"] - 1, (size, long_)
