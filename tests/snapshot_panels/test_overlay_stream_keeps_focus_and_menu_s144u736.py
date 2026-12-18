"""
tests/snapshot_panels/test_overlay_stream_keeps_focus_and_menu_s144u736.py
S144-U-736 (s144 uiux): the overlay field never takes a keyboard user's place
away while the live feed streams - pinned across every overlay game family.

Why: S144-U-735 pinned the dashboard pages under ?ui_mock=1, where a timer is
the only thing that repaints. The overlay (?overlay=1) is different: under
ui_mock it repaints nothing at all (measured, s144 cycle 686: 0 focusable
controls destroyed in 32 s of page clock on all ten ui_mock overlay modes),
because what repaints it in a game is the LIVE STATE STREAM - one SSE envelope
per coach tick, each with a new clock, CS and call. So this file drives the
real overlay page with a stream of envelopes that change the way a game does
(same champion; clock, CS, gold, call text and level move) and reads back:

  1. NOTHING DESTROYED. A MutationObserver over the whole page records every
     keyboard-focusable control the stream removes: none may be. Then each
     control KIND (tag plus first class, or its id) is focused and the stream
     run on: focus stays on that very node.
  2. THE LAUNCHER MENU. Opened (the tap the rc-shell delivers), a focused menu
     row and a focused slider keep focus and the menu stays open while the
     stream runs.
  3. A TYPED KNOB. A value typed into the fight-model armor knob is still
     there, and still focused, after the stream.

Non-vacuity: every case asserts the stream really delivered envelopes and the
page really repainted from them (the League sub line names the moving clock,
the TFT HUD clock moves); the League families must list their named control
kinds (OVERLAY_KINDS); two positive controls prove the readers bite - a real
overlay rebuild (the champion changing mid-stream rebuilds the knob strip, by
design: a new game) is recorded by the watcher and flagged by the focus check,
and an injected control the stream replaces is flagged, while the same
injection that carries focus passes.

Measured on this branch (s144 cycle 686): 0 controls destroyed, 0 focus lost,
the menu stayed open, the typed value held, on SR / ARAM / Arena / Mayhem and
TFT. Envelope values come from the repo's own fixtures (the ui_mock Active
Match coach and live blocks, the recorded TFT overlay feed), moved one second
per envelope.
"""
import json
import pathlib

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = pathlib.Path(__file__).resolve().parents[2]
_UI_MOCK = _ROOT / "web" / "data" / "ui_mock"
_FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"

# The League overlay families and their ui_mock Active Match fixture.
LEAGUE = {"sr": "active_match_sr", "aram": "active_match_aram",
          "arena": "active_match_arena", "mayhem": "active_match_aram_mayhem"}
FAMILIES = [*LEAGUE, "tft"]
# The controls every League overlay family draws (s144 cycle 686 floor: the
# overlay settings strip and the fight-model knobs). A new kind is welcome;
# a lost one is a reader that stopped seeing the field.
# S144-U-764: the launcher's keyboard button (its icon), in every family.
LAUNCHER_KIND = "div.ovx-launcher-icon"
OVERLAY_KINDS = {
    "#ovset-rank-tier", "#ovset-role", "#ovset-keep", "#ovset-pin",
    "#ovset-separate", "#ovset-pulse", "#ovset-zones", "#ovset-opacity",
    "#ovset-revert", "button.ovset-seg-btn", "#ovset-interact",
    "#ovset-rearrange", "#ovset-raise", "#ovset-reset-items",
    "#ovds-armor", "#ovds-mr", "#ovds-budget", "#ovds-flen",
    LAUNCHER_KIND,
}
_RETRY_MS = 500  # the SSE reconnect hint: one envelope about every 0.5 s


def _base(family):
    """One real-shaped envelope for FAMILY, before the stream moves it."""
    if family == "tft":
        return json.loads((_FIXTURES / "tft_overlay_feed.json")
                          .read_text(encoding="utf-8"))
    d = json.loads((_UI_MOCK / f"{LEAGUE[family]}.json")
                   .read_text(encoding="utf-8"))
    return {"mode_key": d["mode"], "coach": d["coach"],
            "liveclient": d["liveclient"], "lcu": {"phase": "InProgress"}}


def _evolve(base, i):
    """Envelope I of a game: the clock one second on per envelope, CS and gold
    climbing, the call re-worded every other tick, a level every sixth."""
    d = json.loads(json.dumps(base))
    c, lc = d.get("coach") or {}, d.get("liveclient") or {}
    for blk in (c, lc):
        if isinstance(blk.get("game_time_s"), (int, float)):
            blk["game_time_s"] += i
    if isinstance(lc.get("cs"), int):
        lc["cs"] += i // 2
    if isinstance(lc.get("gold"), (int, float)):
        lc["gold"] += 7 * i
    for blk in (c, lc):
        if isinstance(blk.get("level"), int):
            blk["level"] = min(18, blk["level"] + i // 6)
    if isinstance(c.get("action"), str) and i % 2:
        c["action"] += " - now"
    return d


def _open(pw_browser, mock_server, family, swap=None, index_after=0):
    """The real overlay page fed by an envelope stream. SWAP(i, envelope) may
    rewrite envelope I (the positive control's champion change). INDEX_AFTER
    holds champions_index.json back until that many envelopes are served.
    Returns (ctx, page, errors, sent) where sent["n"] counts envelopes served."""
    base = _base(family)
    mock_server._store["data"] = base
    sent = {"n": 0}
    held = []

    def stream(route):
        sent["n"] += 1
        env = _evolve(base, sent["n"])
        if swap:
            env = swap(sent["n"], env)
        route.fulfill(status=200,
                      headers={"Content-Type": "text/event-stream",
                               "Cache-Control": "no-cache"},
                      body=f"retry: {_RETRY_MS}\ndata: {json.dumps(env)}\n\n")
        while held and sent["n"] >= index_after:
            held.pop().continue_()

    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/state-stream*", stream)
    if index_after:
        page.route("**/champions_index.json*", lambda route: held.append(route))
    page.goto(mock_server.url + "/?overlay=1", wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function(
        "() => document.body.classList.contains('ovx-ready')",
        timeout=15_000)
    page.wait_for_function(_LIVE[family], timeout=15_000)
    if family in LEAGUE:
        # The sub line goes live on the first envelope; the fight-model strip
        # also needs champions_index.json, so it can mount an envelope later.
        page.wait_for_selector("#ovds-armor", timeout=15_000)
    page.mouse.move(0, 0)
    page.keyboard.press("Shift")  # keyboard modality, as a Tab user has
    return ctx, page, errors, sent


def _close(ctx, page, errors):
    page.close()
    ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


# The page is live: League names the champion in the sub line with phase
# InProgress; TFT shows its HUD. League also waits for the fight-model knobs:
# they are built only once the champion index has loaded, so on a busy box the
# sub line went live up to 0.6 s before them and the kinds were read too early.
_LIVE = dict.fromkeys(
    LEAGUE,
    "() => { const s = document.getElementById('am-sub');"
    " return !!s && s.dataset.amState === 'live'"
    " && !!document.getElementById('ovds-armor'); }")
_LIVE["tft"] = ("() => { const h = document.getElementById('ovt-hud');"
                " return !!h && !h.hidden; }")
# What moves with the stream: the League sub line carries the clock; the TFT
# HUD carries its clock cell.
_MOVING = dict.fromkeys(LEAGUE, "() => document.getElementById('am-sub').textContent")
_MOVING["tft"] = "() => document.getElementById('ovt-hud').textContent"

_LIB = """
  window.__u736 = window.__u736 || {};
  const L = window.__u736;
  L.FOC = 'a[href],button,input,select,textarea,summary,'
    + '[tabindex]:not([tabindex="-1"])';
  L.kind = (e) => { if (e.id) return '#' + CSS.escape(e.id);
    const t = e.tagName.toLowerCase();
    if (e.classList.length) return t + '.' + CSS.escape(e.classList[0]);
    return t + [...e.attributes].map((a) => a.name)
      .filter((n) => n.startsWith('data-') || n === 'role'
        || n === 'aria-haspopup').sort().map((n) => '[' + n + ']').join('');
  };
  L.shown = (e) => { const cs = getComputedStyle(e);
    const r = e.getBoundingClientRect();
    return cs.display !== 'none' && cs.visibility !== 'hidden'
      && r.width > 0 && r.height > 0; };
  L.all = (k) => [...document.querySelectorAll(k)].filter(L.shown);
"""

_KINDS = "() => {" + _LIB + """
  const out = new Set();
  for (const e of document.querySelectorAll(L.FOC))
    if (L.shown(e)) out.add(L.kind(e));
  return [...out].sort(); }"""

_WATCH = "() => {" + _LIB + """
  L.removed = new Set();
  L.mo = new MutationObserver((ms) => { for (const m of ms) {
    for (const n of m.removedNodes) { if (n.nodeType !== 1) continue;
      const list = n.matches(L.FOC) ? [n] : [...n.querySelectorAll(L.FOC)];
      for (const e of list) L.removed.add(L.kind(e)); } } });
  L.mo.observe(document.body, {childList: true, subtree: true}); }"""

_STOP = """() => { const L = window.__u736; L.mo.disconnect();
  return [...L.removed].sort(); }"""

_FOCUS = "(k) => {" + _LIB + """
  const e = L.all(k)[0]; if (!e) return false; e.focus();
  L.f = e; return document.activeElement === e; }"""

_HELD = """() => { const L = window.__u736, a = document.activeElement;
  return {same: a === L.f, connected: L.f.isConnected,
          body: a === document.body,
          act: a.tagName + '.' + String(a.className).slice(0, 40)}; }"""


def _stream_for(page, sent, envelopes):
    """Let the page take ENVELOPES more envelopes off the stream."""
    want = sent["n"] + envelopes
    for _ in range(int(envelopes * _RETRY_MS / 100) * 4):
        if sent["n"] >= want:
            break
        page.wait_for_timeout(100)
    page.wait_for_timeout(250)  # the last one lands and renders
    assert sent["n"] >= want, ("the stream stalled", sent, want)


def _focus_sweep(page, sent, kinds, envelopes=3):
    """Focus the first shown control of each kind, stream ENVELOPES more, and
    return the kinds that lost focus, with what holds it instead."""
    lost = []
    for k in kinds:
        assert page.evaluate(_FOCUS, k), ("could not focus", k)
        _stream_for(page, sent, envelopes)
        r = page.evaluate(_HELD)
        if not r["same"]:
            lost.append({"kind": k, **r})
    return lost


@pytest.mark.parametrize("family", FAMILIES)
def test_the_live_stream_never_drops_keyboard_focus(
        family, mock_server, pw_browser):
    ctx, page, errors, sent = _open(pw_browser, mock_server, family)
    try:
        before = page.evaluate(_MOVING[family])
        kinds = page.evaluate(_KINDS)
        page.evaluate(_WATCH)
        _stream_for(page, sent, 10)
        removed = page.evaluate(_STOP)
        after = page.evaluate(_MOVING[family])
        lost = _focus_sweep(page, sent, kinds)
    finally:
        _close(ctx, page, errors)
    # The stream repainted the page (not a frozen first paint).
    assert before != after, (family, before, after)
    if family in LEAGUE:
        assert set(kinds) >= OVERLAY_KINDS, (family, kinds)
    else:
        # The TFT field draws one keyboard control outside the launcher menu
        # (the menu case covers that): the launcher button (S144-U-764). Its
        # focus sweep is that one BY MEASUREMENT, not by a reader that went
        # blind: a new TFT control lands here and gets a floor of its own.
        assert kinds == [LAUNCHER_KIND], (family, kinds)
    assert removed == [], (
        f"{family}: the live stream destroyed focusable controls: {removed}")
    assert lost == [], f"{family}: the live stream took focus: {lost[:4]}"


_TAP_LAUNCHER = """() => { const el = document.querySelector('#w-launcher');
  if (!el) return false;
  const o = {clientX: 30, clientY: 30, pointerId: 1, bubbles: true,
             cancelable: true};
  el.dispatchEvent(new PointerEvent('pointerdown', o));
  el.dispatchEvent(new PointerEvent('pointerup', o)); return true; }"""
_MENU_OPEN = ("() => !!document.querySelector("
              "'#ovx-launcher-menu.ovx-menu-open .ovx-menu-row')")


@pytest.mark.parametrize("family", FAMILIES)
def test_the_open_launcher_menu_survives_the_stream(
        family, mock_server, pw_browser):
    ctx, page, errors, sent = _open(pw_browser, mock_server, family)
    try:
        assert page.evaluate(_TAP_LAUNCHER), "the launcher must mount"
        page.wait_for_function(_MENU_OPEN, timeout=5_000)
        menu_kinds = [k for k in page.evaluate(_KINDS)
                      if k in ("button.ovx-menu-row", "input[data-ovx-ctl]")]
        page.evaluate(_WATCH)
        _stream_for(page, sent, 6)
        removed = page.evaluate(_STOP)
        lost = _focus_sweep(page, sent, menu_kinds, envelopes=4)
        still_open = page.evaluate(_MENU_OPEN)
    finally:
        _close(ctx, page, errors)
    assert set(menu_kinds) == {"button.ovx-menu-row", "input[data-ovx-ctl]"}, (
        family, menu_kinds)
    assert removed == [], f"{family}: the stream rebuilt the menu: {removed}"
    assert lost == [], f"{family}: the stream took focus off the menu: {lost}"
    assert still_open, f"{family}: the stream closed the launcher menu"


@pytest.mark.parametrize("family", LEAGUE)
def test_the_field_is_read_whole_when_the_champion_index_lands_late(
        family, mock_server, pw_browser):
    """The fight-model strip needs the champion index, which races the first
    envelope on every page load. Forced late here, so _open must wait for the
    strip and never hand a test a field that is still missing its knobs."""
    ctx, page, errors, sent = _open(pw_browser, mock_server, family, index_after=3)
    try:
        kinds = page.evaluate(_KINDS)
        served = sent["n"]
    finally:
        _close(ctx, page, errors)
    assert set(kinds) >= OVERLAY_KINDS, (family, OVERLAY_KINDS - set(kinds))
    assert served >= 3, ("the index was not held back", served)


def test_a_typed_knob_value_survives_the_stream(mock_server, pw_browser):
    ctx, page, errors, sent = _open(pw_browser, mock_server, "sr")
    try:
        assert page.evaluate(_FOCUS, "#ovds-armor")
        page.keyboard.type("45")
        _stream_for(page, sent, 6)  # past the knob debounce, rows repainted
        r = page.evaluate(_HELD)
        value = page.evaluate(
            "() => document.getElementById('ovds-armor').value")
    finally:
        _close(ctx, page, errors)
    assert r["same"], r
    assert value == "45", value


# Positive control 1: a real overlay rebuild. A different champion is a new
# game, so the fight-model strip is rebuilt for it, by design; the watcher must
# record the knobs going and the focus check must flag the knob it held.
def _swap_champion(i, env):
    if i % 2 == 0:
        env["coach"]["champion"] = "Garen"
    return env


def test_readers_flag_a_real_overlay_rebuild(mock_server, pw_browser):
    ctx, page, errors, sent = _open(pw_browser, mock_server, "sr",
                                    swap=_swap_champion)
    try:
        page.evaluate(_WATCH)
        _stream_for(page, sent, 6)
        removed = page.evaluate(_STOP)
        lost = _focus_sweep(page, sent, ["#ovds-armor"])
    finally:
        _close(ctx, page, errors)
    assert {"#ovds-armor", "#ovds-mr", "#ovds-budget",
            "#ovds-flen"} <= set(removed), removed
    assert [x["kind"] for x in lost] == ["#ovds-armor"], lost


# Positive control 2: a control each envelope replaces. CARRY re-focuses the
# new one when the old one held focus (the pattern every fixed host uses).
_INJECT = """(carry) => { const host = document.createElement('div');
  host.id = 'u736-host'; host.style.cssText =
    'position:fixed;left:600px;top:600px;z-index:99';
  document.body.appendChild(host);
  const paint = () => { const had = document.activeElement
      && host.contains(document.activeElement);
    host.innerHTML = '<button class="u736-probe">probe</button>';
    if (carry && had) host.firstChild.focus(); };
  paint();
  const sub = document.getElementById('am-sub');
  new MutationObserver(paint).observe(sub, {childList: true,
    characterData: true, subtree: true}); }"""


@pytest.mark.parametrize("carry", [False, True], ids=["no-carry", "carry"])
def test_focus_reader_flags_a_stream_rebuild(carry, mock_server, pw_browser):
    ctx, page, errors, sent = _open(pw_browser, mock_server, "sr")
    try:
        page.evaluate(_INJECT, carry)
        page.evaluate(_WATCH)
        _stream_for(page, sent, 4)
        removed = page.evaluate(_STOP)
        assert page.evaluate(_FOCUS, "button.u736-probe")
        _stream_for(page, sent, 3)
        r = page.evaluate(_HELD)
    finally:
        _close(ctx, page, errors)
    assert "button.u736-probe" in removed, removed
    # The node itself is gone either way; only CARRY keeps a probe focused.
    assert not r["connected"], r
    assert r["body"] is (not carry), r
