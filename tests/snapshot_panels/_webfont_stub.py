"""
tests/snapshot_panels/_webfont_stub.py
RM-1078: a local stand-in for the Lato webfont, so a test that needs a
real webfont swap does not depend on reaching Google Fonts.

web/css/dashboard.css @imports the Lato CSS from fonts.googleapis.com
(display=swap), which then fetches the face from fonts.gstatic.com. A test
calls route_stub_webfont(page, hold) before navigating: the CSS request is
answered with STUB_CSS (one Lato @font-face, every weight, served from a
fixed gstatic URL), and each face request is passed to `hold`, which
answers it later with fulfill_stub_font(route). No byte leaves the box.
RM-1079: route_offline_webfont(ctx) answers both at once for a whole
context; the shared snapshot _new_page installs it on every page it makes.
RM-1080: the session pw_browser fixture is OfflineWebfontBrowser, which
installs it on every context any snapshot file makes.

build_stub_ttf() writes a minimal TrueType font in pure Python (fontTools
is not a test dependency): glyph 0 is .notdef and U+0020..U+007E map one
to one onto glyphs 1..95, each a plain box with one advance width. The
vertical metrics (ascent + descent = 1.2 em, about Lato's normal line
height) and a text-face advance keep a swap close to the real one. Every
glyph sharing one advance is the stub's signature: STUB_APPLIED is true
only while an element set in 'Lato' is drawn by the stub, not a fallback.

Every route here matches a Google Fonts host with _route_match.on_host, a
hostname match, not a substring test and not exact either: its docstring names
what it answers differently from url_has_host (CodeQL
py/incomplete-url-substring, alerts 78-81). A substring test also answered
look-alikes such as
`https://x.example/?q=fonts.gstatic.com` or
`https://fonts.gstatic.com.evil.example/`. RM-1506: it is a compiled regex,
never a function, because one callable matcher sends every request of the
context through Python (_route_match.py).
"""
import struct
from urllib.parse import urlsplit

from tests.snapshot_panels._route_match import on_host

CSS_HOST = "fonts.googleapis.com"
FACE_HOST = "fonts.gstatic.com"

STUB_FONT_URL = "https://fonts.gstatic.com/s/rc-stub/lato-stub.ttf"

# RM-2182 (s186 C5): web/ no longer @imports Lato; the body stack starts at
# "Segoe UI" (web/css/panels/base.css). With no font request left to answer,
# every snapshot page fell through to the HOST's own Segoe UI and 170
# geometry tests calibrated on this stub went red. So the stub now registers
# itself under the stack's first family, from an init script, before any
# page script runs: an author face beats an installed face of the same name,
# so every host draws the same deterministic stub again (RM-1079's intent).
STUB_FAMILY = "Segoe UI"

STUB_FACE_INIT_SCRIPT = (
    "(() => {\n"
    "  try {\n"
    f"    const face = new FontFace({STUB_FAMILY!r}, 'url({STUB_FONT_URL})',\n"
    "      {style: 'normal', weight: '100 900', display: 'swap'});\n"
    "    document.fonts.add(face);\n"
    "    face.load().catch(() => {});\n"
    "  } catch (e) {}\n"
    "})();\n"
)


def url_has_host(url, host):
    """True only when the hostname of `url` IS `host` (case-insensitive,
    as urlsplit lower-cases it). A URL that does not parse is no host."""
    try:
        return urlsplit(url).hostname == host
    except ValueError:
        return False


STUB_CSS = (
    "@font-face {\n"
    f"  font-family: '{STUB_FAMILY}';\n"
    "  font-style: normal;\n"
    "  font-weight: 100 900;\n"
    "  font-display: swap;\n"
    f"  src: url({STUB_FONT_URL}) format('truetype');\n"
    "}\n"
)

UPM = 1000
ASCENT = 950
DESCENT = 250
# RM-1080: real Lato averaged 0.47-0.52 em per character over the visible
# text of six dashboard views (overlay, home, active match, replay,
# settings, lobby; mean about 0.49), measured with canvas measureText at
# each element's own weight. 520 sat at the top of that band, so a string
# heavy in narrow letters ("Farsight Alteration") overran a box real Lato
# fits (test_next_buy_view); 490 is the measured mean.
ADVANCE = 490
_FIRST, _LAST = 0x20, 0x7E

# "iiiiiiii" and "MMMMMMMM" are the same width only in a face whose glyphs
# share one advance; every sans or serif fallback draws i far narrower.
STUB_APPLIED = """() => {
  const s = document.createElement('span');
  s.style.cssText = "font: 400 40px 'Segoe UI'; position: absolute; white-space: pre";
  document.body.appendChild(s);
  s.textContent = 'iiiiiiii';
  const narrow = s.getBoundingClientRect().width;
  s.textContent = 'MMMMMMMM';
  const wide = s.getBoundingClientRect().width;
  s.remove();
  return narrow > 0 && Math.abs(wide - narrow) < 0.5;
}"""


def _checksum(data):
    data += b"\0" * (-len(data) % 4)
    return sum(struct.unpack(f">{len(data) // 4}I", data)) & 0xFFFFFFFF


def _box_glyph():
    # One contour, four on-curve points, int16 deltas (flag 0x01 only).
    x0, x1, y1 = 50, ADVANCE - 50, 700
    return (
        struct.pack(">hhhhh", 1, x0, 0, x1, y1)
        + struct.pack(">HH", 3, 0)
        + bytes([0x01] * 4)
        + struct.pack(">4h", x0, 0, x1 - x0, 0)
        + struct.pack(">4h", 0, y1, 0, -y1)
    )


def _name_table():
    names = {1: "Lato", 2: "Regular", 4: "Lato Regular", 6: "Lato-Regular"}
    records, strings = b"", b""
    for name_id, text in names.items():
        raw = text.encode("utf-16-be")
        records += struct.pack(">6H", 3, 1, 0x409, name_id, len(raw), len(strings))
        strings += raw
    return struct.pack(">3H", 0, len(names), 6 + len(records)) + records + strings


def _cmap_table():
    count = _LAST - _FIRST + 1
    seg_x2, search, selector, shift = 4, 4, 1, 0
    sub = struct.pack(">7H", 4, 16 + 8 * 2, 0, seg_x2, search, selector, shift)
    sub += struct.pack(">2H", _LAST, 0xFFFF) + b"\0\0"
    sub += struct.pack(">2H", _FIRST, 0xFFFF)
    sub += struct.pack(">2H", (1 - _FIRST) & 0xFFFF, 1)
    sub += struct.pack(">2H", 0, 0)
    assert len(sub) == 32 and count == 95
    return struct.pack(">HHHHI", 0, 1, 3, 1, 12) + sub


def build_stub_ttf():
    """The stub font's bytes, deterministic across runs."""
    num_glyphs = 1 + (_LAST - _FIRST + 1)
    glyph = _box_glyph()
    glyf = glyph * num_glyphs
    loca = struct.pack(f">{num_glyphs + 1}H",
                       *(i * len(glyph) // 2 for i in range(num_glyphs + 1)))
    x_max = ADVANCE - 50
    tables = {
        b"head": struct.pack(
            ">IIIIHHqqhhhhHHhhh", 0x00010000, 0x00010000, 0, 0x5F0F3CF5,
            0x000B, UPM, 0, 0, 50, 0, x_max, 700, 0, 8, 2, 0, 0),
        b"hhea": struct.pack(
            ">Ihhh H hhh hhh 4h hH".replace(" ", ""), 0x00010000, ASCENT,
            -DESCENT, 0, ADVANCE, 50, 50, x_max, 1, 0, 0, 0, 0, 0, 0, 0,
            num_glyphs),
        b"maxp": struct.pack(">IHHHHHHHHHHHHHH", 0x00010000, num_glyphs,
                             4, 1, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0),
        b"OS/2": struct.pack(
            ">HhHHH10hh10s4I4sHHHhhhHH2IhhHHH", 4, ADVANCE, 400, 5, 0,
            650, 600, 0, 75, 650, 600, 0, 350, 50, 300, 0, b"\0" * 10,
            1, 0, 0, 0, b"RCST", 0x40, _FIRST, _LAST, ASCENT, -DESCENT, 0,
            ASCENT, DESCENT, 1, 0, 500, 700, 0, 0x20, 1),
        b"hmtx": struct.pack(f">{num_glyphs * 2}h",
                             *([ADVANCE, 50] * num_glyphs)),
        b"cmap": _cmap_table(),
        b"loca": loca,
        b"glyf": glyf,
        b"name": _name_table(),
        b"post": struct.pack(">IIhhIIIII", 0x00030000, 0, -100, 50,
                             0, 0, 0, 0, 0),
    }
    tags = sorted(tables)
    count = len(tags)
    search = 1 << (count.bit_length() - 1)
    header = struct.pack(">IHHHH", 0x00010000, count, search * 16,
                         search.bit_length() - 1, count * 16 - search * 16)
    offset = 12 + 16 * count
    directory, body = b"", b""
    for tag in tags:
        data = tables[tag]
        directory += struct.pack(">4sIII", tag, _checksum(data),
                                 offset + len(body), len(data))
        body += data + b"\0" * (-len(data) % 4)
    font = bytearray(header + directory + body)
    adjust = (0xB1B0AFBA - _checksum(bytes(font))) & 0xFFFFFFFF
    head_at = 12 + 16 * count + sum(
        len(tables[t]) + (-len(tables[t]) % 4) for t in tags[:tags.index(b"head")])
    font[head_at + 8:head_at + 12] = struct.pack(">I", adjust)
    return bytes(font)


def fulfill_stub_font(route):
    """Answer a held face request with the stub (CORS-open, as gstatic is)."""
    route.fulfill(status=200, body=build_stub_ttf(), content_type="font/ttf",
                  headers={"Access-Control-Allow-Origin": "*"})


def route_stub_webfont(page, hold):
    """Serve STUB_CSS for the Google Fonts CSS and pass every face request
    to `hold(route)`. Call before the page navigates. Playwright tags each
    handler with an attribute, so `hold` must be a Python function or
    lambda, not a bound builtin such as `list.append`."""
    page.route(on_host(CSS_HOST),
               lambda route: route.fulfill(
                   status=200, body=STUB_CSS, content_type="text/css",
                   headers={"Access-Control-Allow-Origin": "*"}))
    page.route(on_host(FACE_HOST), hold)


def route_offline_webfont(ctx):
    """RM-1079: answer every Google Fonts request in a browser context
    with the stub at once, so a page renders the same face on every host
    and no byte leaves the box. A page-level route (route_stub_webfont, or
    an abort) is checked before this one and still wins. A second call on
    the same context is a no-op (RM-1080: the fixture browser already
    installed it on every context, and _new_page installs it again)."""
    if getattr(ctx, "_rc_offline_webfont", False):
        return
    ctx._rc_offline_webfont = True
    # RM-2182: no @import remains to fetch the face, so register it.
    ctx.add_init_script(STUB_FACE_INIT_SCRIPT)
    ctx.route(on_host(CSS_HOST),
              lambda route: route.fulfill(
                  status=200, body=STUB_CSS, content_type="text/css",
                  headers={"Access-Control-Allow-Origin": "*"}))
    ctx.route(on_host(FACE_HOST),
              lambda route: fulfill_stub_font(route))


class OfflineWebfontBrowser:
    """RM-1080: the session pw_browser. Every context it makes, through
    new_context or new_page, is answered by route_offline_webfont before
    its first navigation, so no snapshot call site has to install it.
    Everything else (browser_type, contexts, close, ...) is the wrapped
    Playwright Browser's own."""

    def __init__(self, browser):
        self._browser = browser

    def __getattr__(self, name):
        return getattr(self._browser, name)

    def new_context(self, *args, **kwargs):
        ctx = self._browser.new_context(*args, **kwargs)
        route_offline_webfont(ctx)
        return ctx

    def new_page(self, *args, **kwargs):
        page = self._browser.new_page(*args, **kwargs)
        route_offline_webfont(page.context)
        return page
