"""Capture outward screenshots of the Amberstone desktop window from SYNTHETIC demo data.

s185 (operator ask 2026-12-08: in-app screenshots on the site and ATLAS with
populated dummy data, not blank panels). Serves rc-gep/renderer/ on loopback,
answers its preview-data module request with data/demo/amberstone_app_demo.json
instead of rc-gep/renderer/data/mock_data.js, and screenshots each page with a
headless Chromium (Playwright). No game, League client, Riot endpoint or
external network is touched; the renderer's own CSP already sets
connect-src 'none'.

Outputs, all under site/assets/screenshots/:
    <page>.webp         1920x1080 app pages, used by the site pages
    comp-book.png, post-game-review.png, lol-post-game-review.png
                        1920x1080 PNG copies the README links
    pinned-plan.png     the site's pinned-plan illustration (site/index.html),
                        captured at 2x; an illustration, not a game capture
    --embed-atlas       rewrites window.ATLAS_SNAPSHOTS in atlas.html with the
                        same frames, downsampled once to 1280x720
                        (docs/specs/SPEC_rm423_atlas_frame_recapture.md)
    --social            writes docs/assets/social-preview.png (1280x640): the
                        brand icon, name, tagline and the Comp Book capture
    --only STEM         write only the named file stems (repeatable); every
                        page is still captured, so --embed-atlas stays whole

Usage (repo root):
    python tools/capture_amberstone_demo_shots.py [--embed-atlas] [--social] [--only STEM ...]

ASCII only.
"""

from __future__ import annotations

import argparse
import base64
import functools
import importlib
import io
import json
import re
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Bound after the sys.path insert above, so a direct `python tools/...` run resolves core/.
polled_json = importlib.import_module("core.polled_json")

RENDERER = ROOT / "rc-gep" / "renderer"
SITE = ROOT / "site"
DEMO = ROOT / "data" / "demo" / "amberstone_app_demo.json"
OUT_DIR = SITE / "assets" / "screenshots"
ATLAS = ROOT / "atlas.html"
SOCIAL = ROOT / "docs" / "assets" / "social-preview.png"
ICON = ROOT / "assets" / "brand" / "png" / "amberstone-512.png"

# (file stem, route hash, gallery label, heading text to scroll to or "")
SHOTS = (
    ("home", "#/home", "Amberstone - Home", ""),
    ("comp-book", "#/compbook/demo-ahri-arcanist", "Amberstone - Comp Book", ""),
    ("comp-detail", "#/compbook/demo-kaisa-kda", "Amberstone - Comp Book line, board by stage", "Board by stage"),
    ("post-game-review", "#/review", "Amberstone - TFT post-game review", ""),
    ("lol-post-game-review", "#/league-review", "Amberstone - League post-game review", ""),
)
README_PNGS = ("comp-book", "post-game-review", "lol-post-game-review")
PIN_STEM = "pinned-plan"
PIN_LABEL = "Amberstone - pinned plan over the game (illustration)"

_SCROLL_JS = """(text) => {
  const el = [...document.querySelectorAll('h1,h2,h3,h4')].find(
    (h) => h.textContent.trim() === text);
  if (!el) return false;
  el.scrollIntoView({block: 'start'});
  return true;
}"""

VIEWPORT = {"width": 1920, "height": 1080}
ATLAS_SIZE = (1280, 720)
WEBP_QUALITY = 82
ATLAS_BACKDROP = (18, 15, 11)

TAGLINE_1 = "Free Windows companion app for Teamfight Tactics and League of Legends."
TAGLINE_2 = "Plan before the game with a static Comp Book. Review your own match after it."

_SOCIAL_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
html,body{margin:0;width:1280px;height:640px;overflow:hidden}
body{background:radial-gradient(900px 520px at 85% 20%,#3a2a12 0%,#16130e 60%);
 font-family:'Segoe UI',system-ui,sans-serif;color:#f4ead8;position:relative}
.l{position:absolute;left:64px;top:86px;width:500px}
.l img{width:112px;height:112px;display:block}
h1{font-size:76px;line-height:1;margin:26px 0 22px;font-weight:700;letter-spacing:-1px}
p{margin:0 0 12px;font-size:25px;line-height:1.35;color:#cbbfa8}
.f{position:absolute;left:64px;bottom:46px;font-size:20px;color:#a2967f}
.shot{position:absolute;left:608px;top:120px;width:640px;height:360px;border-radius:14px;
 border:1px solid #4a3c26;box-shadow:0 18px 60px rgba(0,0,0,.6)}
.bar{position:absolute;left:0;right:0;bottom:0;height:8px;background:#f0a830}
</style></head><body>
<div class="l"><img src="__ICON__" alt=""><h1>Amberstone</h1><p>__T1__</p><p>__T2__</p></div>
<div class="f">amberstone.lol - Apache-2.0</div>
<img class="shot" src="__SHOT__" alt="">
<div class="bar"></div></body></html>"""


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, _fmt: str, *_args: object) -> None:  # silence the access log
        return


def _serve(directory: Path) -> tuple[ThreadingHTTPServer, str]:
    handler = functools.partial(_QuietHandler, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/"


def _demo_module() -> str:
    data = json.loads(DEMO.read_text(encoding="utf-8"))
    return "export const MOCK = " + json.dumps(data, ensure_ascii=True) + ";\n"


def _data_uri(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def capture() -> dict[str, bytes]:
    """Return {stem: PNG bytes} for every app page in SHOTS plus the pinned-plan illustration."""
    module = _demo_module()
    app_server, app_base = _serve(RENDERER)
    site_server, site_base = _serve(SITE)
    shots: dict[str, bytes] = {}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            ctx = browser.new_context(
                viewport=VIEWPORT,
                device_scale_factor=1,
                color_scheme="dark",
                reduced_motion="reduce",
            )
            page = ctx.new_page()
            page.route(
                "**/data/mock_data.js",
                lambda route: route.fulfill(status=200, content_type="application/javascript", body=module),
            )
            for stem, route_hash, _label, scroll_to in SHOTS:
                page.goto(app_base + "index.html" + route_hash)
                page.wait_for_load_state("networkidle")
                page.evaluate("document.fonts.ready")
                if scroll_to and not page.evaluate(_SCROLL_JS, scroll_to):
                    msg = f"{stem}: heading {scroll_to!r} not found"
                    raise SystemExit(msg)
                page.mouse.move(0, VIEWPORT["height"] - 1)
                page.wait_for_timeout(250)
                shots[stem] = page.screenshot(type="png")
            ctx.close()
            ctx = browser.new_context(viewport=VIEWPORT, device_scale_factor=2, reduced_motion="reduce")
            page = ctx.new_page()
            page.goto(site_base + "index.html")
            page.wait_for_load_state("networkidle")
            shots[PIN_STEM] = page.locator(".overlay-scene").first.screenshot(type="png")
            browser.close()
    finally:
        app_server.shutdown()
        site_server.shutdown()
    return shots


def render_social(comp_book_png: bytes, icon_png: bytes) -> bytes:
    """Return the 1280x640 social preview PNG."""
    html = (
        _SOCIAL_HTML.replace("__ICON__", _data_uri(icon_png))
        .replace("__SHOT__", _data_uri(comp_book_png))
        .replace("__T1__", TAGLINE_1)
        .replace("__T2__", TAGLINE_2)
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 640}, device_scale_factor=1)
        page.set_content(html)
        page.wait_for_timeout(200)
        png = page.screenshot(type="png")
        browser.close()
    return _png(png)


def _fit(png: bytes, size: tuple[int, int]) -> Image.Image:
    im = Image.open(io.BytesIO(png)).convert("RGB")
    if im.size == size:
        return im
    scale = min(size[0] / im.size[0], size[1] / im.size[1])
    new = (round(im.size[0] * scale), round(im.size[1] * scale))
    im = im.resize(new, Image.Resampling.LANCZOS)
    if new == size:
        return im
    canvas = Image.new("RGB", size, ATLAS_BACKDROP)
    canvas.paste(im, ((size[0] - new[0]) // 2, (size[1] - new[1]) // 2))
    return canvas


def _webp(png: bytes, size: tuple[int, int] | None = None) -> bytes:
    im = _fit(png, size) if size else Image.open(io.BytesIO(png)).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=WEBP_QUALITY, method=6)
    return buf.getvalue()


def _png(png: bytes) -> bytes:
    buf = io.BytesIO()
    Image.open(io.BytesIO(png)).convert("RGB").save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    polled_json.atomic_write_bytes(path, data)


_SNAP_RE = re.compile(r"window\.ATLAS_SNAPSHOTS=\[.*?\];</script>", re.DOTALL)


def embed_atlas(shots: dict[str, bytes]) -> int:
    """Rewrite the ATLAS_SNAPSHOTS gallery in atlas.html; return the frame count."""
    html = ATLAS.read_bytes().decode("utf-8")
    frames = [(stem, label) for stem, _hash, label, _scroll in SHOTS] + [(PIN_STEM, PIN_LABEL)]
    entries = []
    for stem, label in frames:
        b64 = base64.b64encode(_webp(shots[stem], ATLAS_SIZE)).decode("ascii")
        entries.append({"label": label, "img": "data:image/webp;base64," + b64})
    new = "window.ATLAS_SNAPSHOTS=" + json.dumps(entries, separators=(",", ":")) + ";</script>"
    out, n = _SNAP_RE.subn(lambda _m: new, html, count=1)
    if n != 1:
        msg = "atlas.html: ATLAS_SNAPSHOTS block not found"
        raise SystemExit(msg)
    _atomic_write(ATLAS, out.encode("utf-8"))
    return len(entries)


def _emit(path: Path, data: bytes) -> None:
    _atomic_write(path, data)
    sys.stdout.write(f"{path.relative_to(ROOT).as_posix()} {len(data)} bytes\n")


def main(argv: list[str] | None = None) -> int:
    """Capture every page, write site/assets/screenshots/, optionally atlas.html and the social preview."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--embed-atlas", action="store_true", help="also rewrite the ATLAS_SNAPSHOTS gallery in atlas.html")
    ap.add_argument("--social", action="store_true", help="also write docs/assets/social-preview.png")
    ap.add_argument("--icon", type=Path, default=ICON, help="512px brand icon PNG for --social")
    ap.add_argument(
        "--only",
        action="append",
        metavar="STEM",
        help="write only this file stem under site/assets/screenshots/ (repeatable)",
    )
    args = ap.parse_args(argv)
    stems = {s for s, _h, _l, _sc in SHOTS} | {PIN_STEM}
    unknown = sorted(set(args.only or ()) - stems)
    if unknown:
        ap.error(f"--only: unknown stem(s) {unknown}; known: {sorted(stems)}")

    def wanted(stem: str) -> bool:
        return not args.only or stem in args.only

    shots = capture()
    for stem, _hash, _label, _scroll in SHOTS:
        if wanted(stem):
            _emit(OUT_DIR / f"{stem}.webp", _webp(shots[stem]))
    for stem in README_PNGS:
        if wanted(stem):
            _emit(OUT_DIR / f"{stem}.png", _png(shots[stem]))
    if wanted(PIN_STEM):
        _emit(OUT_DIR / f"{PIN_STEM}.png", _png(shots[PIN_STEM]))
    if args.embed_atlas:
        sys.stdout.write(f"atlas.html: {embed_atlas(shots)} snapshots embedded\n")
    if args.social:
        _emit(SOCIAL, render_social(shots["comp-book"], args.icon.read_bytes()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
