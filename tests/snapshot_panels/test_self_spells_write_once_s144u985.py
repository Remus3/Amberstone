"""S144-U-985: the header summoner-spell pair is written only when it changes.

tests/snapshot_panels/test_self_spells_write_once_s144u985.py

#self-spells (web/index.html header row 1) is hidden by the operator's
2026-04-25 rule (web/css/panels/header.css `header .self-spells`, display
none !important), and the markup says "un-hide one line of CSS to restore".
On that restore path two per-tick writers redrew the pair with nothing
changed:

- web/js/main.js renderHeader (every /api/state tick) ran
  classList.remove("hidden") and then innerHTML = "" plus a fresh build of
  both cells, so both spell icons were new <img> nodes every tick (a re-fetch
  under Cache-Control no-store) and the cooldown ticker's .on-cd class,
  .cd-label words and title suffix were thrown away until its next pass: a
  spell on cooldown read ready for up to a second after every tick;
- web/js/panels/map_state.js _tickSpellCooldowns (every 1 s) re-ran
  classList.add / remove("on-cd") and re-set the .cd-label words on every
  cell, a class attribute write and a text node swap each second.

The contract pinned here, over a 7 s window (at least one /api/state tick
read in it, else the test fails as unmeasured) with a state that does not
move, the slot un-hidden by an injected rule the way the markup comment
says:

- the two cells and their icons are the same nodes at the end as at the
  start, and no node is added to or removed from the slot;
- a ready pair (the producers' {spell, cd_s: 0} shape, coaches/aram_coach.py
  ally_spells) and the D / F placeholder pair take no write at all;
- a spell on a long cooldown keeps .on-cd and its "10m" words through every
  sample, with no class or text write (only its seconds title moves);
- hidden (the shipped CSS), the slot stays empty and takes no write;
- positive control: a changed spell rebuilds the pair once, then holds.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURES = Path(__file__).parent / "fixtures"
_URL = "/?ui_mock=1&mode=sr#active-match"

# The operator's restore path: one rule that out-ranks both hide rules.
_UNHIDE = "html body header span#self-spells.self-spells { display: inline-flex !important; }"

_POLLS = """(() => {
  const f = window.fetch;
  window.__u985_polls = 0;
  window.fetch = function (u, ...rest) {
    const s = typeof u === 'string' ? u : (u && u.url) || '';
    if (s.split('?')[0].endsWith('/api/state')) window.__u985_polls++;
    return f.call(this, u, ...rest);
  };
})();"""

# Buffer records in the callback (a no-op callback drops delivered records
# between ticks, measured in S144-U-984) and mark the start nodes.
_WATCH = """() => {
  const slot = document.getElementById('self-spells');
  const st = window.__u985 = {slotAdds: 0, slotRemoves: 0, keys: {}, samples: [], offCd: 0};
  [...slot.children].forEach((c, i) => {
    c.__u985 = i;
    const img = c.querySelector('img');
    if (img) img.__u985 = i;
  });
  const obs = new MutationObserver((recs) => {
    for (const r of recs) {
      const t = r.target instanceof Element ? r.target : r.target.parentElement;
      if (r.target === slot && r.type === 'childList') {
        st.slotAdds += r.addedNodes.length;
        st.slotRemoves += r.removedNodes.length;
      }
      const key = (t.id || t.className) + ':' + (r.type === 'attributes' ? r.attributeName : 'text');
      (st.keys[key] = st.keys[key] || 0);
      st.keys[key]++;
      if (st.samples.length < 12) {
        const what = r.type === 'attributes' ? t.getAttribute(r.attributeName)
          : [...r.addedNodes].map((n) => n.textContent).join('');
        st.samples.push(key + ' -> ' + JSON.stringify(what));
      }
    }
  });
  obs.observe(slot, {subtree: true, childList: true, characterData: true, attributes: true});
  window.__u985_obs = obs;
}"""

_PAINT = """() => {
  const slot = document.getElementById('self-spells');
  return {
    cls: slot.className,
    shown: getComputedStyle(slot).display !== 'none',
    cells: [...slot.children].map((c) => ({
      cls: c.className,
      text: c.textContent,
      alt: (c.querySelector('img') || {}).alt || null,
      kept: c.__u985 === undefined ? null : c.__u985,
      imgKept: (c.querySelector('img') || {}).__u985 === undefined
        ? null : c.querySelector('img').__u985,
    })),
  };
}"""

# Sample the cooldown cell every 50 ms: does it ever read ready mid-window?
_SAMPLE_CD = """() => {
  window.__u985_cd = {n: 0, off: 0};
  window.__u985_cd_t = setInterval(() => {
    const c = document.querySelector('#self-spells .self-spell:nth-child(2)');
    window.__u985_cd.n++;
    if (!c || !c.classList.contains('on-cd')) window.__u985_cd.off++;
  }, 50);
}"""


def _sr(spells: list | None) -> dict:
    data = json.loads((_FIXTURES / "sr.json").read_text(encoding="utf-8"))
    data["coach"]["ally_spells"] = {} if spells is None else {data["coach"]["champion"]: spells}
    return data


def _open(pw_browser, mock_server, data: dict, *, unhide: bool = True, ready: str | None = None):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_POLLS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + _URL, wait_until="domcontentloaded", timeout=15_000)
    if unhide:
        page.add_style_tag(content=_UNHIDE)
    page.wait_for_function("window.__u985_polls >= 2", timeout=15_000)
    if ready:
        page.wait_for_function(ready, timeout=15_000)
    # One more tick after the slot is drawn, so the build settles.
    base = page.evaluate("window.__u985_polls")
    page.wait_for_function(f"window.__u985_polls >= {base + 1}", timeout=15_000)
    page.wait_for_timeout(600)
    return ctx, page, errors


def _window(page, ms: int = 7000) -> tuple[dict, dict, int]:
    page.evaluate(_WATCH)
    polls0 = page.evaluate("window.__u985_polls")
    page.wait_for_timeout(ms)
    polls = page.evaluate("window.__u985_polls") - polls0
    seen = page.evaluate("(() => { window.__u985_obs.takeRecords(); return window.__u985; })()")
    return seen, page.evaluate(_PAINT), polls


_TWO_ICONS = "document.querySelectorAll('#self-spells .self-spell img').length === 2"

_READY = [{"spell": "Flash", "cd_s": 0}, {"spell": "Heal", "cd_s": 0}]
_ON_CD = [{"spell": "Flash", "cd_s": 0}, {"spell": "Heal", "cd_remaining_s": 600}]


def _kept(paint: dict, *, icons: bool) -> None:
    cells = paint["cells"]
    assert [c["kept"] for c in cells] == [0, 1], f"the pair was rebuilt: {cells}"
    if icons:
        assert [c["imgKept"] for c in cells] == [0, 1], f"an icon was re-made: {cells}"


@pytest.mark.parametrize("case", ["ready", "placeholder"])
def test_still_pair_takes_no_write(case, mock_server, pw_browser):
    spells = _READY if case == "ready" else None
    ready = (
        _TWO_ICONS
        if case == "ready"
        else ("document.querySelectorAll('#self-spells .self-spell.placeholder').length === 2")
    )
    ctx, page, errors = _open(pw_browser, mock_server, _sr(spells), ready=ready)
    try:
        start = page.evaluate(_PAINT)
        seen, end, polls = _window(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{case}]: {errors[:3]}"
    assert polls >= 1, f"[{case}] no /api/state tick in the window, so nothing was measured"
    assert start["shown"], f"[{case}] the un-hide rule did not show the slot: {start}"
    if case == "ready":
        assert [c["alt"] for c in start["cells"]] == ["Flash", "Heal"], start
    else:
        assert [c["text"] for c in start["cells"]] == ["D", "F"], start
    _kept(end, icons=case == "ready")
    assert seen["slotAdds"] == seen["slotRemoves"] == 0, seen
    assert seen["keys"] == {}, f"[{case}] writes on a still pair: {seen['samples']}"
    strip = [{k: v for k, v in c.items() if k not in ("kept", "imgKept")} for c in end["cells"]]
    assert strip == [{k: v for k, v in c.items() if k not in ("kept", "imgKept")} for c in start["cells"]], (start, end)


def test_cooldown_cell_never_blinks_ready(mock_server, pw_browser):
    ctx, page, errors = _open(
        pw_browser,
        mock_server,
        _sr(_ON_CD),
        ready=_TWO_ICONS + " && document.querySelector('#self-spells .self-spell:nth-child(2)')"
        ".classList.contains('on-cd')",
    )
    try:
        page.evaluate(_SAMPLE_CD)
        seen, end, polls = _window(page)
        cd = page.evaluate("(() => { clearInterval(window.__u985_cd_t); return window.__u985_cd; })()")
        label = page.evaluate("document.querySelector('#self-spells .self-spell:nth-child(2) .cd-label').textContent")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert polls >= 1, "no /api/state tick in the window, so nothing was measured"
    assert cd["n"] >= 50, f"too few samples to read: {cd}"
    assert cd["off"] == 0, f"the cooldown cell read ready in {cd['off']} of {cd['n']} samples"
    assert label == "10m", label
    assert end["cells"][1]["cls"] == "self-spell on-cd", end
    _kept(end, icons=True)
    assert seen["slotAdds"] == seen["slotRemoves"] == 0, seen
    # Only the seconds title moves; no class, text or icon write.
    moved = {k for k in seen["keys"] if not k.endswith(":title")}
    assert moved == set(), f"class / text writes on a held cooldown: {seen['samples']}"


def test_hidden_slot_stays_empty_and_still(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _sr(_READY), unhide=False)
    try:
        start = page.evaluate(_PAINT)
        seen, end, polls = _window(page, 5000)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert polls >= 1, "no /api/state tick in the window, so nothing was measured"
    assert start == end == {"cls": "self-spells", "shown": False, "cells": []}, (start, end)
    assert seen["keys"] == {}, seen["samples"]


def test_changed_spell_rebuilds_once_then_holds(mock_server, pw_browser):
    data = _sr(_READY)
    ctx, page, errors = _open(pw_browser, mock_server, data, ready=_TWO_ICONS)
    try:
        page.evaluate(_WATCH)
        moved = copy.deepcopy(data)
        champ = moved["coach"]["champion"]
        moved["coach"]["ally_spells"][champ][1] = {"spell": "Ignite", "cd_s": 0}
        mock_server._store["data"] = moved
        page.wait_for_function(
            "(document.querySelector('#self-spells .self-spell:nth-child(2) img') || {}).alt === 'Ignite'",
            timeout=10_000,
        )
        page.wait_for_timeout(4500)
        seen = page.evaluate("(() => { window.__u985_obs.takeRecords(); return window.__u985; })()")
        end = page.evaluate(_PAINT)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert [c["alt"] for c in end["cells"]] == ["Flash", "Ignite"], end
    # One rebuild: the old pair out once, the new pair in once.
    assert (seen["slotRemoves"], seen["slotAdds"]) == (2, 2), seen
