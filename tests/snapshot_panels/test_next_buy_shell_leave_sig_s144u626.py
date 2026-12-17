"""
tests/snapshot_panels/test_next_buy_shell_leave_sig_s144u626.py
S144-U-626 (s144 uiux): the overlay NEXT BUY widget repaints when the page
returns to the overlay shell with an unchanged tick.

THE DEFECT (latent; S144-U-617 FUTURE (b)). web/js/panels/next_buy.js
renderNextBuy hides its mount when body[data-shell] is not "overlay" but
kept the painted signature. A return to the overlay with the same model then
matched that signature, skipped the write, and left the widget hidden until
some painted field changed. objective_chips.js (S144-T-1856) and
objective_gauges.js (S144-U-616) already forget the signature on that path;
minimap_rect.js and minimap_zoi.js reset theirs too. Unreachable on the live
page today because main.js stamps data-shell once per page load, which is why
this is pinned at the module seam.

THE FIX. The shell-leave branch forgets the signature (the S144-U-616 rule).

Headless: the overlay route over a live SR envelope (the test_next_buy_view
shape), then ONE page.evaluate drives the page's own renderNextBuy so no SSE
tick interleaves. A CONTROL render with changed gold repaints on every
version, so a red run cannot come from a module instance the test did not
reach.
"""
from tests.snapshot_panels.conftest import _WS_STUB

_LC = {
    "level": 11,
    "game_time_s": 900,
    "gold": 500,
    "owned_items": ["Berserker's Greaves", "Stealth Ward"],
    "sr_items": [
        {"name": "Berserker's Greaves", "owned": True, "next": False},
        {"name": "Kraken Slayer", "owned": False, "next": True},
    ],
    "objective_events": [],
}

_STATE = {
    "mode_key": "sr",
    "coach": {"action": "Push mid", "immediate": "Group up", "kda": "1/0/0"},
    "liveclient": _LC,
}

# Drive: CONTROL repaint (gold 600) -> leave the shell -> return with the
# SAME env. Report the mount after each step.
_DRIVE = """async (lc) => {
  const nb = await import('/js/panels/next_buy.js');
  const el = document.getElementById('am-next-buy');
  const snap = () => {
    const g = el.querySelector('.nb-row[data-nb-row="gold"] .nb-v');
    return { hidden: !!el.hidden,
             rows: el.querySelectorAll('.nb-row').length,
             gold: g ? g.textContent : null };
  };
  const env = { liveclient: Object.assign({}, lc, { gold: 600 }) };
  nb.renderNextBuy(env);
  const control = snap();
  document.body.dataset.shell = 'dashboard';
  nb.renderNextBuy(env);
  const away = snap();
  document.body.dataset.shell = 'overlay';
  nb.renderNextBuy(env);
  const back = snap();
  // A second unchanged tick after the return keeps the painted node
  // (sig-dedup still holds once the widget is shown again).
  const node = el.querySelector('.nb-row[data-nb-row="gold"]');
  nb.renderNextBuy(env);
  const kept = node === el.querySelector('.nb-row[data-nb-row="gold"]');
  return { control, away, back, kept };
}"""


def _open(pw_browser, mock_server):
    mock_server._store["data"] = dict(_STATE)
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?overlay=1&mode=sr",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => { const m = document.getElementById('am-next-buy');"
        " return document.body.dataset.shell === 'overlay' && m"
        " && !m.hidden && m.querySelectorAll('.nb-row').length === 3; }",
        timeout=15_000)
    return ctx, page, errors


def test_next_buy_reshows_after_a_shell_return(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        r = page.evaluate(_DRIVE, _LC)
        # CONTROL: the changed gold repainted, so the test reached the
        # module instance whose signature gates the mount.
        assert r["control"] == {"hidden": False, "rows": 3,
                                "gold": "2400g"}, r
        assert r["away"]["hidden"] is True, r
        # The defect: the return kept the old signature and stayed hidden.
        assert r["back"] == {"hidden": False, "rows": 3,
                             "gold": "2400g"}, r
        assert r["kept"] is True, r
        assert not errors, errors
    finally:
        ctx.close()


def test_next_buy_shell_leave_forgets_the_signature_source():
    """Source pin: the shell-leave branch forgets _sig, as its siblings do."""
    from pathlib import Path

    src = (Path(__file__).resolve().parents[2]
           / "web" / "js" / "panels" / "next_buy.js").read_text(
               encoding="utf-8")
    start = src.index('dataset.shell !== "overlay"')
    branch = src[start:src.index("return;", start)]
    assert "mount.hidden = true;" in branch
    assert "_sig = null;" in branch
