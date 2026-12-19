"""
tests/snapshot_panels/test_view_name_whole_when_narrow_s144u1065.py
The header names the current view whole in a narrow window (s144 lane uiux,
S144-U-1065).

The brand and the view name shared one row, and only the name gave way. In
Segoe UI, the face the app renders in, 11 of the 12 names were cut at 320 px,
7 at 360 and 4 at 400, and nothing held the whole text.

Contract, for every view name with and without the "AUTO" prefix, from 320 px
up: the name is whole, the prefix is whole or away, the brand and the caret
stay whole in the trigger, and the trigger keeps its 43 px height and one
width on every view (s218). At 540 px and under the name has its own line
under the brand; above that the one-row trigger is as it was.
"""
import sys

import pytest

from tests.snapshot_panels.test_view_label_text_floor import _PREFIX, _VIEWS, _open

_STACKED = (320, 360, 400, 480, 540)
_ONE_ROW = (541, 640, 923, 1920)

# The harness serves a one-width stub as "Segoe UI" (RM-2182), so the
# installed faces are loaded under a name of their own (S144-U-1019).
_REAL_FACE = """async () => {
  for (const [src, weight] of [["local('Segoe UI Bold')", '700'],
                               ["local('Segoe UI Black')", '900']]) {
    const f = new FontFace('RC Host Segoe', src, {weight});
    try { await f.load(); } catch (e) { return false; }
    document.fonts.add(f);
  }
  document.getElementById('view-trigger').style.fontFamily = "'RC Host Segoe'";
  return true;
}"""

# One synchronous pass, so no state tick can rewrite the label in between.
_READ = """([prefix, names]) => {
  const q = (s) => document.querySelector('#view-trigger ' + s);
  const trig = document.getElementById('view-trigger');
  const label = q('.title-current');
  const box = (e) => e.getBoundingClientRect();
  const within = (a, b) => a.left >= b.left - 0.5 && a.right <= b.right + 0.5
    && a.top >= b.top - 0.5 && a.bottom <= b.bottom + 0.5;
  const span = (cls, text) => {
    const s = document.createElement('span');
    s.className = cls;
    s.textContent = text;
    return s;
  };
  const was = [...label.childNodes];
  const out = [];
  for (const name of names) for (const pre of ['', prefix]) {
    const n = span('title-current-name', name);
    const a = pre ? span('title-current-auto', pre) : null;
    label.replaceChildren(...(a ? [a, n] : [n]));
    const T = box(trig), L = box(label), B = box(q('.title-label')), C = box(q('.title-caret'));
    const mid = a ? (box(a).top + box(a).bottom) / 2 : null;
    out.push({
      text: pre + name,
      nameWhole: n.scrollWidth <= n.clientWidth && within(box(n), L),
      // Wrapped away below the label's clip, or whole on its line.
      prefixOk: !a || mid > L.bottom || within(box(a), L),
      prefixAway: !!a && mid > L.bottom,
      inside: [B, C, L].every((r) => within(r, T)),
      apart: L.top >= B.bottom - 0.5 ? 'stacked' : L.left >= B.right ? 'row' : 'overlap',
      caretClear: C.left >= B.right && (L.top >= C.bottom - 0.5 || C.left >= L.right),
      w: Math.round(T.width * 10) / 10, h: T.height, right: T.right,
      fs: [q('.title-label'), label, q('.title-caret')]
        .map((e) => parseFloat(getComputedStyle(e).fontSize)),
    });
  }
  label.replaceChildren(...was);
  return {rows: out, vw: document.documentElement.clientWidth,
          sw: document.documentElement.scrollWidth};
}"""


@pytest.mark.parametrize("face", [
    "stub",
    pytest.param("segoe", marks=pytest.mark.skipif(
        sys.platform != "win32", reason="Segoe UI ships with Windows only")),
])
def test_every_view_name_is_whole(face, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, (320, 640), "home")
    try:
        if face == "segoe":
            assert page.evaluate(_REAL_FACE), "Segoe UI is missing on a Windows host"
        for width in _STACKED + _ONE_ROW:
            page.set_viewport_size({"width": width, "height": 640})
            got = page.evaluate(_READ, [_PREFIX, list(_VIEWS.values())])
            rows = got["rows"]
            assert len(rows) == 2 * len(_VIEWS)
            cut = [r["text"] for r in rows if not r["nameWhole"]]
            assert not cut, f"{width} px: view names cut: {cut}"
            want = "stacked" if width in _STACKED else "row"
            for r in rows:
                assert r["prefixOk"] and r["inside"] and r["caretClear"], (width, r)
                assert r["apart"] == want, (width, r)
                assert r["h"] == 43 and min(r["fs"]) >= 16, (width, r)
                assert r["right"] <= got["vw"], (width, r)
            if width == 320:
                # Anchor: the prefix gives way to the one name that needs the room.
                away = [r["text"] for r in rows if r["prefixAway"]]
                assert away == [_PREFIX + _VIEWS["historical-pgr"]], away
            assert len({r["w"] for r in rows}) == 1, (width, {r["w"] for r in rows})
            assert got["sw"] <= got["vw"], (width, got["sw"])
        assert not errors, errors[:3]
    finally:
        ctx.close()
