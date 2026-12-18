"""S144-U-1020 / -1021: the dashboard TFT Comp Book never splits a name.

tests/snapshot_panels/test_tft_compbook_whole_names_s144u1020.py

S144-U-1020. Each board, trait, item and carry line was one run of text, so it
wrapped at any space or hyphen: "Vanguard" / "2", "Lux" / "(Coven)", "Master" /
"Yi", "Nidalee (4-" / "cost)". Each name is now one unit that carries its own
comma, so a line breaks only between names. A name wider than its whole column
still wraps inside itself rather than run off the card.

S144-U-1021. A carry with no item data read "-, -, - (no item data yet)", and
every comp the engine builds from the set-18 data is one. It now reads "No item
data yet". A carry with one or two items keeps its "-" for the open slot.

Measured on the comps the engine builds from the tracked set-18 data and on the
tracked fixture book, at four widths, per painted character. The harness's stub
font is registered as "Segoe UI", so the "host" face opens the page without it to
read the type a player sees (S144-U-1019); that face ships with Windows only. The
numbers are in docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md under S144-U-1020.
"""
from __future__ import annotations

import json
import re
import sys

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, WEB_DIR
from tft.engine import compbook, comps

_CARD = "#view-active-match section.tft-compbook"
_SET18 = WEB_DIR.parent / "data" / "meta" / "tft_set18_cdragon.json"
_MOCK = json.loads((WEB_DIR / "data" / "ui_mock" / "tft_compbook.json").read_text(encoding="utf-8"))
_SIZES = {"1920": (1920, 920), "1280": (1280, 800), "920": (920, 1280), "360": (360, 800)}
_FACES = ("stub", "host") if sys.platform == "win32" else ("stub",)
_NO_ITEMS = "No item data yet"


def _books() -> dict:
    sd = comps.SetData.from_cdragon(json.loads(_SET18.read_text(encoding="utf-8")))
    return {"set18": compbook._solver_rows(sd, None), "mock": _MOCK["book"]["comps"]}


_BOOKS = _books()
# Anchors: an empty book, or one with only one-word names, proves nothing.
assert len(_BOOKS["set18"]) == 8 and len(_BOOKS["mock"]) == 7
assert all(not c["carry"]["items"] for c in _BOOKS["set18"])
assert all(any(" " in u["name"] for c in b for u in c["units"].values()) for b in _BOOKS.values())

# Every painted character of a line with the centre of its line box, and how
# wide any part of it would be on one line in the same type.
_READ = r"""([sel, open]) => {
  const card = document.querySelector(sel);
  if (open) for (const t of card.querySelectorAll('.tcb-toggle[aria-expanded="false"]')) t.click();
  const shut = (e) => { const h = e.closest('[hidden]'); return !!h && card.contains(h); };
  const line = (el, sep) => {
    const it = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), tops = [];
    let text = '';
    for (let n; (n = it.nextNode());) {
      if (shut(n.parentElement) || n.parentElement.closest('.tcb-sr')) continue;
      for (let i = 0; i < n.data.length; i += 1) {
        const r = document.createRange();
        r.setStart(n, i); r.setEnd(n, i + 1);
        const b = r.getClientRects()[0];
        text += n.data[i];
        tops.push(b && n.data[i] !== ' ' ? b.top + b.height / 2 : null);
      }
    }
    const probe = document.createElement('span');
    probe.style.cssText = 'position:absolute;white-space:nowrap;visibility:hidden';
    el.appendChild(probe);
    const wide = {};
    const parts = text.split(sep);
    parts.push(parts.at(-1).split(' (')[0]);  // the last item, without its note
    for (const p of parts) {
      probe.textContent = p + sep.trimEnd();
      wide[p] = probe.getBoundingClientRect().width;
    }
    probe.remove();
    const q = el.getBoundingClientRect(), w = el.closest('.tcb-row').getBoundingClientRect();
    return { text, tops, wide, room: q.width, fs: parseFloat(getComputedStyle(el).fontSize),
             over: Math.max(el.scrollWidth - el.clientWidth, q.right - w.right) };
  };
  const rows = [...card.querySelectorAll('.tcb-row')].map((row) => {
    const o = { id: row.dataset.compId, label: line(row.querySelector('.tcb-label'), ' + ') };
    if (!row.querySelector('.tcb-snip').hidden) o.snip = line(row.querySelector('.tcb-snip'), ' (');
    if (row.querySelector('.tcb-detail').hidden) return o;
    const [carry, items] = row.querySelectorAll('.tcb-carry .tcb-v');
    const dd = row.querySelectorAll('.tcb-stages dd');
    o.carry = line(carry, ' (');
    o.items = line(items, ', ');
    ['early', 'mid', 'late'].forEach((k, i) => { o[k] = line(dd[i], ', '); });
    o.traits = line(row.querySelector('.tcb-traits .tcb-v'), ', ');
    return o;
  });
  const row = card.querySelector('.tcb-label'), face = [];
  for (const t of ['iiiiiiii', 'MMMMMMMM']) {
    const e = document.createElement('span');
    e.style.cssText = 'position:absolute;visibility:hidden';
    e.textContent = t;
    row.appendChild(e);
    face.push(e.getBoundingClientRect().width);
    e.remove();
  }
  return { rows, face, pageOver: document.documentElement.scrollWidth - innerWidth };
}"""


def _serve(body: str):
    return lambda route: route.fulfill(status=200, content_type="application/json", body=body)


def _paint(browser, url: str, body: str, count: int, viewport: tuple) -> tuple:
    """Return the card's lines as first painted, then with every row open."""
    errors: list[str] = []
    ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route("**/data/ui_mock/tft_compbook.json", _serve(body))
        page.goto(url + "/?ui_mock=1&mode=tft_round#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "([sel, n]) => document.querySelectorAll(sel + ' .tcb-row').length === n",
            arg=[_CARD, count], timeout=10_000)
        page.evaluate("() => document.fonts.ready.then(() => true)")
        got = page.evaluate(_READ, [_CARD, False]), page.evaluate(_READ, [_CARD, True])
    finally:
        ctx.close()
    assert not errors, errors[:3]
    return got


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    out = {}
    mock_server._store["data"] = {}
    for face in _FACES:
        browser = pw_browser._browser if face == "host" else pw_browser
        for name, rows in _BOOKS.items():
            body = json.dumps({
                "ok": True, "status": "ready", "set_id": 18, "live": False, "frozen": False,
                "book": {"set_id": 18, "version": "u1020", "selected_comp_id": None, "comps": rows}})
            for size, viewport in _SIZES.items():
                out[face, name, size] = _paint(browser, mock_server.url, body, len(rows), viewport)
    return out


def _split_names(line: dict, sep: str) -> list[str]:
    """Return the parts of a painted line that sit on more than one line
    although they fit the column, and any comma that starts a line."""
    bad, at = [], 0
    for part in line["text"].split(sep):
        span = part + sep.rstrip() if at + len(part) < len(line["text"]) else part
        tops = [t for t in line["tops"][at:at + len(span)] if t is not None]
        if tops and max(tops) - min(tops) > 8 and line["wide"][part] <= line["room"]:
            bad.append(span)
        at += len(part) + len(sep)
    return bad


def _cost(line: dict) -> list[str]:
    """Return the "(4-cost)" of a carry line when it breaks inside itself."""
    m = re.search(r"\(\d-cost\)$", line["text"])
    assert m, line["text"]
    tops = [t for t in line["tops"][m.start():] if t is not None]
    return [m[0]] if max(tops) - min(tops) > 8 else []


_CASES = [pytest.param(f, b, s, id=f"{f}-{b}-{s}") for f in _FACES for b in _BOOKS for s in _SIZES]


@pytest.mark.parametrize("face", _FACES)
def test_each_face_is_the_one_it_says(painted, face):
    """The stub draws every letter one width; a real face does not."""
    thin, wide = painted[face, "set18", "1920"][1]["face"]
    assert (wide > 2 * thin > 0) if face == "host" else (abs(wide - thin) < 0.5 < thin), (thin, wide)


@pytest.mark.parametrize(("face", "book", "size"), _CASES)
def test_a_line_breaks_only_between_names(painted, face, book, size):
    shut, opened = painted[face, book, size]
    bad, seen = [], 0
    for row in opened["rows"]:
        items = {**row["items"], "text": row["items"]["text"].split(" (")[0]}
        for key, line, sep in (
                ("early", row["early"], ", "), ("mid", row["mid"], ", "), ("late", row["late"], ", "),
                ("traits", row["traits"], ", "), ("items", items, ", "), ("label", row["label"], " + ")):
            seen += 1
            bad += [f"{row['id']} {key}: {p!r} splits" for p in _split_names(line, sep)]
        bad += [f"{row['id']} carry: {p!r} splits" for p in _cost(row["carry"])]
    for row in shut["rows"]:
        bad += [f"{row['id']} label: {p!r} splits" for p in _split_names(row["label"], " + ")]
        bad += [f"{row['id']} snip: {p!r} splits" for p in _cost(row["snip"])]
    assert seen == 6 * len(_BOOKS[book])
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize(("face", "book", "size"), _CASES)
def test_the_words_are_unchanged_and_stay_on_the_card(painted, face, book, size):
    _, opened = painted[face, book, size]
    assert opened["pageOver"] <= 0
    rows = {r["id"]: r for r in opened["rows"]}
    for c in _BOOKS[book]:
        row = rows[c["comp_id"]]
        for stage in ("early", "mid", "late"):
            assert row[stage]["text"] == ", ".join(c["units"][a]["name"] for a in c["boards"][stage])
        assert row["traits"]["text"] == (
            ", ".join(f"{t['trait']} {t['count']}" for t in c["trait_targets"]) or "-")
        assert row["label"]["text"] == c["label"]
        assert row["carry"]["text"] == f"{c['carry']['name']} ({c['carry']['cost']}-cost)"
        for key, line in row.items():
            if key != "id":
                assert line["over"] <= 1 and line["fs"] >= 16, (c["comp_id"], key, line)


@pytest.mark.parametrize("face", _FACES)
@pytest.mark.parametrize("size", list(_SIZES))
def test_a_carry_with_no_item_data_says_so_once(painted, face, size):
    for row in painted[face, "set18", size][1]["rows"]:
        assert row["items"]["text"] == _NO_ITEMS, row["items"]["text"]
    # control: items that exist, and the open slot of a two-item carry, still show
    texts = {r["id"]: r["items"]["text"] for r in painted[face, "mock", size][1]["rows"]}
    assert texts["op-ahri-line"] == "Rabadon's Deathcap, Blue Buff, Jeweled Gauntlet (set by you)"
    assert texts["s-92d4a6c801"].startswith("Gargoyle Stoneplate*, Warmog's Armor*, - (*")
