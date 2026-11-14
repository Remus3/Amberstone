"""
Headless pseudo-screen for the Amberstone in-game overlay HUD.

Renders the overlay dock at 2560x1440 with NO League and NO live game, so
overlay UI / UX / theme work can happen fully offline. It drives the same
?overlay=1 + ?ui_mock=1 fixture path the live overlay uses, injects a
synthetic backdrop (the overlay body is transparent by design, so a raw
capture would read black), and writes a downscaled PNG.

Usage:
    python tools/pseudo_screen_overlay.py <mode>

    mode in {sr, aram, mayhem, complete}. Pass "all" to render every mode.

Requires a RUNNING local dashboard at https://127.0.0.1:8888 (RC supervisor).
It does NOT need League, LCU, or a live game - the frame comes from the
committed /data/ui_mock/active_match_<mode>.json fixtures.

Out: tools/pseudo_screen_out/overlay_<mode>_2560.png (written atomically, so a
failed save keeps the previous capture).

Exit codes: 0 every requested mode rendered ok; 1 at least one did not; 2 usage
(no mode, an unknown mode or an extra argument - nothing is launched).

A mode is ok only when it has no error, the overlay reached body.ovx-ready, it
painted at least one visible .ovx-widget AND the capture is non-black. Luma alone
proves nothing: the harness paints its own backdrop before the capture, and that
backdrop by itself measures a mean luma of 9.28 in headless Chromium (s144t440),
above the 8.0 non-black bar, so a page that painted no overlay at all still reads
"non_black". mean_luma and non_black stay in the report as diagnostics.

Rendering technique (mirrors the scratch ops/runtime/ui_recon/recon.py):
  - ignore_https_errors + --ignore-certificate-errors bypasses the mkcert
    self-signed :8888 cert.
  - deviceScaleFactor=2 renders at 2x then Lanczos-downscales to 2560x1440
    for crisp text output.
  - ovscale=1.333 (= 2560/1920 = 1440/1080) maps the 1920x1080 design-px
    widget field 1:1 onto the 2560x1440 canvas; without it the dock pins
    top-left at 1080p design-px.
"""
import io
import os
import sys
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.polled_json import atomic_write_bytes  # noqa: E402

USAGE = "usage: python tools/pseudo_screen_overlay.py <sr|aram|mayhem|complete|all>"

# Mean RGB byte value above which a capture counts as non-black. A diagnostic and
# one of the four ok conditions, never the success test on its own (see the module
# docstring: the harness backdrop alone measures 9.28).
NON_BLACK_LUMA = 8.0

# How long to poll for body.ovx-ready before recording ovx_ready False.
READY_TIMEOUT_S = 12.0

# Default target = the live RC dashboard. Override with RC_PSEUDO_BASE to point
# at an alternate origin (e.g. a static server rooted at a worktree's web/ dir
# when validating fixtures that the live server does not yet serve).
BASE = os.environ.get("RC_PSEUDO_BASE", "https://127.0.0.1:8888")
OUT_DIR = Path(__file__).resolve().parent / "pseudo_screen_out"

# Target canvas. 2560/1920 == 1440/1080 == 1.3333, so the overlay design-px
# field maps 1:1 when ?ovscale is this ratio.
CANVAS_W = 2560
CANVAS_H = 1440
OVSCALE = 1.333

# The ui_mock ?mode= URL param the fixture dispatcher (_amMockUrl in
# web/js/main.js) understands. mayhem + complete were added alongside this
# harness.
MODES = ("sr", "aram", "mayhem", "complete")

# Synthetic backdrop. The overlay body is transparent by design (it composits
# over the live game in the Electron window), so a headless capture reads
# black. Inject the proven ATLAS gradient from the HARNESS only - never from
# web/css/overlay.css, or the background would leak into the real overlay
# window over the live game.
BACKDROP_CSS = (
    "html,body{background:transparent!important;}"
    "#rc-pseudo-backdrop{position:fixed;inset:0;z-index:-1;pointer-events:none;"
    "background:radial-gradient(130% 120% at 50% -10%,"
    "#1a1206 0%,#0d0a07 45%,#050404 100%);}"
)
BACKDROP_JS = (
    "() => {"
    "  if (!document.getElementById('rc-pseudo-backdrop')) {"
    "    const d = document.createElement('div');"
    "    d.id = 'rc-pseudo-backdrop';"
    "    document.body.insertBefore(d, document.body.firstChild);"
    "  }"
    "}"
)

# Inventory of what actually painted, for the proof report.
INVENTORY_JS = r"""() => {
  const ready = document.body.classList.contains('ovx-ready');
  const shell = document.body.dataset.shell || '';
  const uiMock = document.body.dataset.uiMock || '';
  const widgets = [];
  document.querySelectorAll('.ovx-widget').forEach((el) => {
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const visible = cs.visibility !== 'hidden' &&
                    cs.display !== 'none' &&
                    r.width > 4 && r.height > 4;
    if (visible) {
      widgets.push(el.id || el.className);
    }
  });
  return { ready, shell, uiMock, widgetCount: widgets.length, widgets };
}"""


def _wait_for_ready(page, timeout_s=None):
    """Poll for body.ovx-ready (overlay_layout marks it after first place).

    A Playwright error (the page is mid-navigation, its execution context was
    destroyed) is retried until the deadline; any other exception is a bug in the
    harness and propagates rather than reading as "not ready yet".
    """
    if timeout_s is None:
        timeout_s = READY_TIMEOUT_S
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if page.evaluate("() => document.body.classList.contains('ovx-ready')"):
                return True
        except PlaywrightError:
            pass
        time.sleep(0.25)
    return False


def _capture_png(page):
    """Screenshot, Lanczos-downscale to the canvas and return (png_bytes, mean_luma)."""
    raw = page.screenshot(type="png")
    # deviceScaleFactor=2 gives a 5120x2880 buffer; Lanczos-downscale to the
    # 2560x1440 target for crisp output.
    with Image.open(io.BytesIO(raw)) as shot:
        img = shot.convert("RGB")
    if img.size != (CANVAS_W, CANVAS_H):
        img = img.resize((CANVAS_W, CANVAS_H), Image.LANCZOS)
    # Cheap non-black check: the mean over the RGB bytes of a 64x36 thumbnail.
    buf = img.resize((64, 36), Image.BILINEAR).tobytes()
    mean = sum(buf) / float(len(buf))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue(), mean


def _render_page(mode, ctx):
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    # Belt-and-suspenders mock forcing (WAKEUP 2026-07-22a caveat): set the
    # localStorage flag on the origin BEFORE the app boots, AND pass ?ui_mock=1
    # on the URL. add_init_script runs before any page script on every nav.
    page.add_init_script("try { localStorage.setItem('rc-ui-mock', '1'); } catch (e) {}")

    url = (
        f"{BASE}/?overlay=1&ui_mock=1&mode={mode}"
        f"&ovscale={OVSCALE}#active-match"
    )
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=25_000)
    except PlaywrightError as e:
        return {"mode": mode, "ok": False, "error": f"goto: {e}"}

    ok_ready = _wait_for_ready(page)
    # Short settle for the async fixture fetch + DS pane render after ready.
    time.sleep(2.0)

    # Inject the synthetic backdrop from the harness (not from overlay.css).
    try:
        page.add_style_tag(content=BACKDROP_CSS)
        page.evaluate(BACKDROP_JS)
    except PlaywrightError as e:
        errors.append(f"backdrop: {e}")
    time.sleep(0.4)

    try:
        inv = page.evaluate(INVENTORY_JS)
    except PlaywrightError as e:
        inv = {"inventory_error": str(e)}
    if not isinstance(inv, dict):
        inv = {"inventory_error": f"unexpected inventory {type(inv).__name__}"}

    out_path = OUT_DIR / f"overlay_{mode}_2560.png"
    try:
        png, mean = _capture_png(page)
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(out_path, png)
    except (PlaywrightError, OSError, ValueError) as e:
        return {"mode": mode, "ok": False, "error": f"screenshot: {e}", "errors": errors[:3]}

    widget_count = inv.get("widgetCount")
    widgets_painted = (
        isinstance(widget_count, int) and not isinstance(widget_count, bool) and widget_count > 0
    )
    non_black = mean > NON_BLACK_LUMA
    return {
        "mode": mode,
        "ok": bool(ok_ready) and widgets_painted and non_black,
        "url": url,
        "out": str(out_path),
        "ovx_ready": ok_ready,
        "mean_luma": round(mean, 2),
        "non_black": non_black,
        "inventory": inv,
        "errors": errors[:5],
    }


def render(mode, browser):
    """Render one mode in its own browser context; the context is closed on every path.

    A Playwright or file-system failure becomes this mode's "error" (ok False) so
    the remaining modes still render; anything else is a harness bug and raises.
    """
    if mode not in MODES:
        return {"mode": mode, "ok": False, "error": f"unknown mode (want one of {MODES})"}
    ctx = browser.new_context(
        ignore_https_errors=True,
        viewport={"width": CANVAS_W, "height": CANVAS_H},
        device_scale_factor=2,
    )
    try:
        return _render_page(mode, ctx)
    except (PlaywrightError, OSError) as e:
        return {"mode": mode, "ok": False, "error": f"render: {e}"}
    finally:
        ctx.close()


def main(argv=None):
    args = list(sys.argv if argv is None else argv)[1:]
    if len(args) != 1:
        print(USAGE)
        return 2
    arg = args[0].lower()
    if arg != "all" and arg not in MODES:
        print(f"unknown mode {args[0]!r}")
        print(USAGE)
        return 2
    modes = list(MODES) if arg == "all" else [arg]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--ignore-certificate-errors",
            ],
        )
        try:
            results = [render(m, browser) for m in modes]
        finally:
            browser.close()

    for r in results:
        print("=" * 60)
        for k, v in r.items():
            print(f"  {k}: {v}")
    return 0 if all(r.get("ok") for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
