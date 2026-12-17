# arch: R223 - Section-3b 5-phase UI audit of the overlay callouts panel | section=web | frozen=no
"""R223 - 5-phase UI audit guards for the in-game OVERLAY callouts panel.

Scope: `web/js/panels/callouts.js` + `web/css/panels/callouts.css`, the two
OVERLAY widgets they paint - `#rn-lead` (registry id `w-lead`) and
`#rn-callouts` (`w-callouts`), both declared in
`web/js/lib/overlay_layout.js:50,53`. The Chrome :8888 dashboard is retired as
an audit surface, so every judgement below is made against OVERLAY pixels
first: a fixed-width `.ovx-widget` box (`--ovx-w` default 210px,
`web/css/overlay.css:170`) with `overflow-x: hidden` (`overlay.css:193`).

Two MUST-FIX findings are pinned here, plus regression guards for the phases
that passed so a later edit cannot silently un-pass them.

MUST-FIX 1 (phase 1 STRUCTURE) - `renderLead` assigned `mount.className`
wholesale. `overlay_layout.js` owns classes on that SAME node: `_placeAll`
adds `ovx-widget` (line 625) and `_applyPos` toggles `ovx-hidden` (line 296).
A wholesale write destroys both, so the pill loses `position: fixed` + the
Hextech frame and drops into the collapsed static flow, and an
operator-HIDDEN lead widget flashes back visible, until the debounced
MutationObserver (`overlay_layout.js:938-948`) repairs it up to 150ms later.
Measured population: callouts.js was the ONLY renderer in the tree that wrote
`className` on a registered widget mount (2 of 2 instances); the six sibling
overlay panels never touch their mount's class list.

MUST-FIX 2 (phase 5 HIERARCHY) - the lead pill overflowed its 210px overlay
widget and inverted its own hierarchy. MEASURED headless (Chromium, real
tokens.css + overlay.css + callouts.css, real directive strings from
`core/lead_projection.py`): `#rn-lead` scrollWidth 228 vs clientWidth 226, the
`.rc-lead-line` hero squeezed to 61.8px (27 pct of the interior) while the
uppercase `.rc-lead-tag` metadata held 140.4px (62 pct), and the pill stood
216.5px tall - a 12-line ragged column four characters wide. `flex-wrap: wrap`
plus a `margin-left: auto` on the tag drops it to 87px tall with the directive
line on a full-width row, overflow gone. The wide (dashboard) geometry is
byte-identical before and after, so the fix is narrow-container-only.

Test shape follows tests/test_coach_choices_trigger_render.py (node ESM import
of the module's `_internals` / exports against a hand-rolled DOM stub) and
tests/test_overlay_a3_coach_tag_strip.py (pathlib source + CSS rule asserts).
No jsdom, no playwright dependency: the one geometry test that wants a browser
skips cleanly when Chromium is absent.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
from html.parser import HTMLParser
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
CALLOUTS_JS = REPO / "web" / "js" / "panels" / "callouts.js"
CALLOUTS_CSS = REPO / "web" / "css" / "panels" / "callouts.css"
OVERLAY_LAYOUT_JS = REPO / "web" / "js" / "lib" / "overlay_layout.js"
INDEX_HTML = REPO / "web" / "index.html"
TOKENS_CSS = REPO / "web" / "css" / "tokens.css"
OVERLAY_CSS = REPO / "web" / "css" / "overlay.css"

# --fs-xs is the v2.1 typography floor (docs/UI_SCALE_SPEC_V2.md, 16px).
FS_FLOOR_PX = 16

# The widest real lead directive + its state tag, taken from
# core/lead_projection.py (55 distinct lines, max 54 chars, longest word
# "last-hitting,"). Used by the geometry test so the measurement is about the
# data that actually ships, not a contrived long word.
REAL_LEAD_LINE = "Slight lead: play with your partner, take even fights."
REAL_LEAD_TAG = "behind - large"


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _css() -> str:
    return CALLOUTS_CSS.read_text(encoding="utf-8")


def _js() -> str:
    return CALLOUTS_JS.read_text(encoding="utf-8")


def _rule(css: str, selector: str) -> str:
    """Declaration body of the first rule whose head is `selector`, with
    comments stripped so an assert keys off declarations and not comment prose.
    """
    i = css.find(selector)
    assert i != -1, f"selector {selector!r} not found in callouts.css"
    j = css.find("}", i)
    assert j != -1, f"no closing brace after {selector!r}"
    return re.sub(r"/\*.*?\*/", "", css[i:j], flags=re.S)


def _run_node(script: str, module: Path = CALLOUTS_JS) -> dict:
    """Import `module` (callouts.js by default) as an ES module in node and
    return its JSON stdout."""
    node = shutil.which("node")
    if not node:  # pragma: no cover - node is present on Legion
        pytest.skip("node not on PATH")
    full = script.replace("__URI__", module.resolve().as_uri())
    res = subprocess.run(
        [node, "--input-type=module", "-e", full],
        capture_output=True, text=True, cwd=str(REPO), timeout=30, check=False,
    )
    assert res.returncode == 0, f"node failed: {res.stderr.strip()}"
    return json.loads(res.stdout)


# A minimal element stub with a REAL classList so a renderer that clobbers
# foreign classes is caught. Mirrors what overlay_layout._placeAll leaves on the
# mount: the ovx-widget frame class plus a persisted ovx-hidden.
_DOM_STUB = """
function mkEl(initialClasses) {
  const el = {
    _cls: new Set(initialClasses.split(' ').filter(Boolean)),
    innerHTML: '', hidden: false, htmlWrites: 0,
  };
  el.classList = {
    add: (...c) => c.forEach((x) => el._cls.add(x)),
    remove: (...c) => c.forEach((x) => el._cls.delete(x)),
    contains: (x) => el._cls.has(x),
    toggle: (x, on) => (on ? el._cls.add(x) : el._cls.delete(x)),
  };
  Object.defineProperty(el, 'className', {
    get: () => Array.from(el._cls).join(' '),
    set: (v) => { el._cls = new Set(String(v).split(' ').filter(Boolean)); },
  });
  let _html = '';
  Object.defineProperty(el, 'innerHTML', {
    get: () => _html,
    set: (v) => { _html = v; el.htmlWrites += 1; },
  });
  return el;
}
function installDom(lead, callouts) {
  globalThis.document = {
    getElementById: (id) => (id === 'rn-lead' ? lead
                          : id === 'rn-callouts' ? callouts : null),
  };
}
const snap = (el) => ({ cls: Array.from(el._cls).sort(), html: el.innerHTML,
                        hidden: el.hidden, writes: el.htmlWrites });
"""


# --------------------------------------------------------------------------- #
# PHASE 1 - STRUCTURE
# --------------------------------------------------------------------------- #
def test_render_lead_preserves_overlay_owned_classes():
    """MUST-FIX 1. A populated lead render must ADD its state classes without
    destroying `ovx-widget` / `ovx-hidden`, which overlay_layout.js owns on the
    same node (overlay_layout.js:296,625)."""
    out = _run_node(
        "import {renderLead} from '__URI__';"
        + _DOM_STUB
        + "const lead = mkEl('ovx-widget ovx-hidden');"
        "installDom(lead, mkEl(''));"
        "renderLead({lead_projection:{state:'ahead',magnitude:'clear',"
        "  line:'Clear lead: pressure them, take fights while ahead.'}});"
        "process.stdout.write(JSON.stringify(snap(lead)));"
    )
    assert "ovx-widget" in out["cls"], (
        "renderLead destroyed the overlay frame class - the pill loses "
        "position:fixed until the 150ms MutationObserver repairs it"
    )
    assert "ovx-hidden" in out["cls"], (
        "renderLead un-hid a widget the operator hid via the launcher menu"
    )
    assert "rc-lead" in out["cls"]
    assert "rc-lead-ahead" in out["cls"]


def test_render_lead_clear_preserves_overlay_owned_classes():
    """MUST-FIX 1, empty half. Clearing the pill must drop only its OWN state
    classes."""
    out = _run_node(
        "import {renderLead} from '__URI__';"
        + _DOM_STUB
        + "const lead = mkEl('ovx-widget ovx-hidden');"
        "installDom(lead, mkEl(''));"
        "renderLead({lead_projection:{state:'behind',magnitude:'large',"
        "  line:'Behind: play for scaling.'}});"
        "renderLead({lead_projection:{}});"
        "process.stdout.write(JSON.stringify(snap(lead)));"
    )
    assert "ovx-widget" in out["cls"]
    assert "ovx-hidden" in out["cls"]
    assert "rc-lead" not in out["cls"], "stale state class survived the clear"
    assert "rc-lead-behind" not in out["cls"]
    assert out["hidden"] is True
    assert out["html"] == ""


def test_no_wholesale_classname_assignment_on_the_mount():
    """MUST-FIX 1, source form. `mount.className = ...` is the exact write that
    clobbers a foreign class; classList add/remove is the only safe mutation on
    a node another module also writes to."""
    src = _js()
    assert not re.search(r"\bmount\.className\s*=(?!=)", src), (
        "wholesale className write on an overlay widget mount - use classList"
    )


def test_state_class_helper_still_maps_all_three_states():
    """Behaviour guard for the classList rewrite: the ahead / behind / even
    mapping must be unchanged, and anything unknown must fall to even."""
    out = _run_node(
        "import {_internals} from '__URI__';"
        "const f=_internals._leadStateClass;"
        "process.stdout.write(JSON.stringify({a:f('ahead'),b:f('behind'),"
        "  e:f('even'),junk:f('sideways'),none:f(undefined)}));"
    )
    assert out == {
        "a": "rc-lead-ahead", "b": "rc-lead-behind", "e": "rc-lead-even",
        "junk": "rc-lead-even", "none": "rc-lead-even",
    }


def test_both_mounts_ship_hidden_in_the_markup():
    """No first-paint empty box: an overlay widget with no data must never
    paint its Hextech frame around nothing. The mounts carry `hidden` in the
    static markup, which is what covers the render-before-any-state case (the
    JS clear path only fires on a populated -> empty transition)."""
    html = INDEX_HTML.read_text(encoding="utf-8")
    assert re.search(r'<div id="rn-lead"[^>]*\bhidden\b', html)
    assert re.search(r'<div id="rn-callouts"[^>]*\bhidden\b', html)


def test_render_is_idempotent_across_a_steady_state_tick():
    """No-reflow / no-churn guard. A repeated identical payload must not
    rewrite innerHTML: every rebuild destroys the .ovx-handle child that
    overlay_layout._makeHandle appended and forces a re-place pass."""
    out = _run_node(
        "import {renderLead, renderCallouts} from '__URI__';"
        + _DOM_STUB
        + "const lead = mkEl('ovx-widget'); const co = mkEl('ovx-widget');"
        "installDom(lead, co);"
        "const s={lead_projection:{state:'even',magnitude:'slight',line:'Even.'},"
        "  callouts:[{tag:'baron',kind:'objective',line:'Baron up',eta_s:90}]};"
        "for (let i=0;i<5;i++) { renderLead(s); renderCallouts(s); }"
        "process.stdout.write(JSON.stringify({lead:snap(lead),co:snap(co)}));"
    )
    assert out["lead"]["writes"] == 1, "lead pill re-rendered on a steady tick"
    assert out["co"]["writes"] == 1, "callouts re-rendered on a steady tick"


def test_callouts_render_caps_at_three_rows():
    """STRUCTURE contract: up to 3 rows.

    The overlay clamps further to 2 via overlay.css:266; the JS cap is the
    source-side bound.
    """
    out = _run_node(
        "import {renderCallouts} from '__URI__';"
        + _DOM_STUB
        + "const co = mkEl('ovx-widget'); installDom(mkEl(''), co);"
        "renderCallouts({callouts:[1,2,3,4,5].map((n)=>"
        "  ({tag:'t'+n,kind:'objective',line:'line '+n,eta_s:n}))});"
        "process.stdout.write(JSON.stringify(snap(co)));"
    )
    assert out["html"].count("rc-co-row") == 3


# --------------------------------------------------------------------------- #
# PHASE 2 - TYPOGRAPHY
# --------------------------------------------------------------------------- #
def test_every_font_size_uses_a_scale_token():
    """docs/UI_SCALE_SPEC_V2.md: no hardcoded font-size; every declaration
    resolves through a --fs-* token."""
    css = re.sub(r"/\*.*?\*/", "", _css(), flags=re.S)
    decls = re.findall(r"font-size\s*:\s*([^;]+);", css)
    assert decls, "no font-size declarations found - selector drift?"
    for d in decls:
        assert "var(--fs-" in d, f"hardcoded font-size {d.strip()!r}"


def test_no_font_size_fallback_below_the_xs_floor():
    """A `var(--fs-x, N)` fallback is what renders if tokens.css is late, so it
    is a real rendered size and takes the same 16px floor."""
    css = re.sub(r"/\*.*?\*/", "", _css(), flags=re.S)
    for d in re.findall(r"font-size\s*:\s*var\(--fs-[a-z]+\s*,\s*(\d+)px\)", css):
        assert int(d) >= FS_FLOOR_PX, f"font-size fallback {d}px below the floor"


def test_scale_tokens_used_here_exist_in_tokens_css():
    """A typo'd token silently falls back; pin every token this panel reads."""
    tokens = TOKENS_CSS.read_text(encoding="utf-8")
    used = set(re.findall(r"var\((--fs-[a-z]+)", _css()))
    assert used, "no --fs-* tokens consumed"
    for t in sorted(used):
        assert re.search(rf"{re.escape(t)}\s*:", tokens), f"{t} not defined"


# --------------------------------------------------------------------------- #
# PHASE 3 - HIT-TARGETS
# --------------------------------------------------------------------------- #
def test_panel_declares_no_interactive_affordance_without_a_hit_min():
    """Measured: this panel ships ZERO clickable elements (no listener, no
    cursor:pointer, no button/anchor/tabindex), so --hit-min (42px) is vacuous
    today. This guard is what makes the phase executable: the day someone adds
    a click target here, it must arrive with a --hit-min rule."""
    js, css = _js(), _css()
    interactive = (
        "addEventListener" in js
        or re.search(r"\bon(click|pointerdown|mousedown)\s*=", js)
        or "tabindex" in js.lower()
        or re.search(r"<\s*(button|a)\b", js)
        or "cursor: pointer" in css
    )
    if interactive:
        assert "--hit-min" in css, (
            "callouts gained an interactive affordance without a --hit-min rule"
        )


# --------------------------------------------------------------------------- #
# PHASE 4 - ASCII
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("path", [CALLOUTS_JS, CALLOUTS_CSS])
def test_panel_files_are_pure_7bit_ascii(path):
    """Neither file appears in the RM-125 live-glyph census
    (docs/RM125_web_live_glyph_adjudication.md section 2, 16 files), so there is
    no KEEP / LOAD-BEARING glyph to preserve here and nothing may be
    introduced."""
    bad = [(i, b) for i, b in enumerate(path.read_bytes()) if b > 127]
    assert not bad, f"{path.name} carries non-ASCII bytes at {bad[:5]}"


def test_meta_separator_is_the_ascii_clause_break():
    """The lead tag joins state + magnitude with the repo's spaced hyphen, NOT
    the U+00B7 MIDDLE DOT that 11 sibling panels use (RM-125 section 5.3, 107
    instances, an operator-gated repo-wide sweep). Do not "improve" this one
    into the deferred convention."""
    src = _js()
    assert "${state} - ${mag}" in src
    assert "\u00b7" not in src


# --------------------------------------------------------------------------- #
# PHASE 5 - HIERARCHY
# --------------------------------------------------------------------------- #
def test_lead_pill_wraps_rather_than_overflowing_a_narrow_widget():
    """MUST-FIX 2, source form. In a 210px .ovx-widget the nowrap state tag
    takes 140px of a 226px interior, so a single flex row cannot hold both:
    the directive line collapses to its min-content width and the row overflows
    into overflow-x:hidden. Wrapping gives the hero line a full-width row."""
    body = _rule(_css(), ".rc-lead {")
    assert "flex-wrap: wrap" in body, "lead pill cannot wrap in a narrow widget"
    tag = _rule(_css(), ".rc-lead-tag {")
    assert "margin-left: auto" in tag, (
        "the tag must stay right-aligned once it wraps onto its own row "
        "(justify-content: space-between only right-aligns a 2-item row)"
    )


def test_callout_row_ellipsis_is_reachable():
    """Companion guard for the row list. `.rc-co-line` sets overflow:hidden,
    which zeroes a flex item's automatic minimum size, so the ellipsis DOES
    engage without min-width:0 (measured: row scrollWidth == clientWidth at
    210px). Dropping overflow:hidden would silently re-arm the overflow, so pin
    the three declarations that make the truncation work."""
    body = _rule(_css(), ".rc-co-line {")
    assert "overflow: hidden" in body
    assert "text-overflow: ellipsis" in body
    assert "white-space: nowrap" in body


def _page_html(scale: float) -> str:
    """The synthetic overlay page the geometry probe renders.

    S144-U-787: the wrappers above `#rn-lead` copy the real web/index.html
    ancestry (main#view-content > div.coaching-grid > section#right-now >
    div.panel-body), so the overlay.css wrapper rules that key on
    `.coaching-grid` (S144-U-785 (a)) reach this page as they reach the real
    one. Before, a bare `<main>` + `div#right-now` stood in, and the
    `.coaching-grid` rules matched nothing here.

    S144-U-788: the scale reaches the widget the way overlay_layout.js
    `_applyPos` writes it - the `--ovx-scale` custom property on the mount,
    read by overlay.css `.ovx-widget { zoom: var(--ovx-scale, 1) }`. Before, a
    `body { zoom }` rule stood in, and overlay.css's own
    `body[data-shell="overlay"] { zoom: var(--rc-overlay-scale, 1) }` outranks
    it, so every point in the band measured scale 1.0.
    """
    scale_decl = f";--ovx-scale:{scale}" if scale != 1 else ""
    return f"""
<style>
{TOKENS_CSS.read_text(encoding="utf-8")}
{_css()}
{OVERLAY_CSS.read_text(encoding="utf-8")}
html, body {{ margin: 0; }}
</style>
<body data-shell="overlay" class="ovx-ready">
<main id="view-content" class="view-content">
<div class="coaching-grid" role="region" aria-label="Coaching panels">
<section id="right-now" class="panel panel-right-now"><div class="panel-body">
  <div id="rn-lead" class="ovx-widget rc-lead rc-lead-behind" style="left:786px;top:44px{scale_decl}">
    <span class="rc-lead-line">{REAL_LEAD_LINE}</span>
    <span class="rc-lead-tag">{REAL_LEAD_TAG}</span>
  </div>
</div></section>
</div>
</main>
</body>
"""


def _measure(scale: float) -> dict:
    """Render the two widgets with the REAL stylesheets in headless Chromium."""
    playwright = pytest.importorskip("playwright.sync_api")
    page_html = _page_html(scale)
    js = """() => {
      const lead = document.getElementById('rn-lead');
      const line = lead.querySelector('.rc-lead-line');
      const box = lead.getBoundingClientRect();
      const wrap = (el) => {
        if (!el) return null;
        const cs = getComputedStyle(el);
        return { display: cs.display, padding: cs.padding,
                 background: cs.backgroundColor, borderTop: cs.borderTopStyle };
      };
      return { scrollW: lead.scrollWidth, clientW: lead.clientWidth,
               lineW: line.getBoundingClientRect().width,
               height: box.height, rectW: box.width, offsetW: lead.offsetWidth,
               zoom: getComputedStyle(lead).zoom,
               position: getComputedStyle(lead).position,
               grid: wrap(document.querySelector('.coaching-grid')),
               rightNow: wrap(document.getElementById('right-now')) };
    }"""

    def render() -> dict:
        with playwright.sync_playwright() as p:
            browser = p.chromium.launch()
            pg = browser.new_page(viewport={"width": 1920, "height": 1080})
            pg.set_content(page_html)
            result = pg.evaluate(js)
            browser.close()
        return result

    try:
        # RM-2031: an xdist worker that already ran a snapshot_panels test holds
        # that session browser's loop as its main thread's running loop, and
        # the sync API refuses to start beside it. A fresh thread has no
        # running loop, so the probe starts there and leaves the main-thread
        # marker the session browser needs untouched.
        return _on_a_fresh_thread(render)
    except playwright.Error as exc:
        if _is_a_missing_browser(exc):
            pytest.skip(f"headless chromium unavailable: {exc}")
        raise


def _on_a_fresh_thread(fn, timeout: float = 120.0):
    """Run ``fn`` on a new thread; return its value or re-raise its error."""
    box: dict = {}

    def worker() -> None:
        try:
            box["out"] = fn()
        except BaseException as exc:  # noqa: BLE001 - re-raised on the caller
            box["exc"] = exc

    t = threading.Thread(target=worker, name="callouts-probe", daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise TimeoutError(f"the headless probe ran past {timeout} s")
    if "exc" in box:
        raise box["exc"]
    return box["out"]


def _is_a_missing_browser(exc: BaseException) -> bool:
    """RM-2031: only a missing browser binary is a skip (a missing package is
    the importorskip above). The old blanket `except Exception` also read the
    sync API's refusal as "headless chromium unavailable", a green skip.
    A predicate, not the skip itself: the skip sits in `_measure`'s
    `except playwright.Error` handler, where tests/test_skip_condition_hygiene.py
    can see it gate on the optional playwright import."""
    return "Executable doesn't exist" in str(exc)


@pytest.mark.parametrize("scale", [0.8, 1.0, 1.6])
def test_lead_pill_fits_the_overlay_widget_across_the_scale_band(scale):
    """MUST-FIX 2, measured form. The overlay scale band is [0.8, 1.6]
    (overlay_layout._setScale clamps 0.5-1.6). At every point in it the pill
    must fit its fixed-width widget - overflow-x:hidden means an overflow is a
    silent clip of the state tag, not a scrollbar."""
    m = _measure(scale)
    assert m["position"] == "fixed", "the .ovx-widget frame did not apply"
    # S144-U-788: the point in the band must be the scale the widget renders
    # at, or the fit below is a scale-1.0 measurement under another label.
    assert float(m["zoom"]) == pytest.approx(scale), (
        f"the widget renders at zoom {m['zoom']}, not the band point {scale}"
    )
    assert m["rectW"] == pytest.approx(scale * m["offsetW"], abs=1.0), (
        f"the painted box is {m['rectW']}px, not {scale} x {m['offsetW']}px"
    )
    assert m["scrollW"] <= m["clientW"], (
        f"lead pill overflows its widget at scale {scale}: "
        f"{m['scrollW']} > {m['clientW']}"
    )


def test_lead_directive_line_outweighs_its_metadata_tag():
    """MUST-FIX 2, hierarchy form. The directive line is the hero of the pill
    (weight 600, the larger tier); the state tag is metadata. Pre-fix the line
    held 61.8px of a 226px interior (27 pct) against the tag's 140.4px. The
    line must hold the majority of the interior."""
    m = _measure(1.0)
    assert m["lineW"] >= 0.5 * m["clientW"], (
        f"directive line starved to {m['lineW']:.1f}px of {m['clientW']}px"
    )


def test_lead_pill_is_not_a_ragged_column():
    """MUST-FIX 2, height form. Measured 216.5px tall pre-fix (a 12-line column
    four characters wide) against 87px after. 140px is a generous ceiling that
    still fails the pre-fix render."""
    m = _measure(1.0)
    assert m["height"] <= 140, f"lead pill is {m['height']:.1f}px tall"


class _Ancestry(HTMLParser):
    """Open-element stack at `#rn-lead`: (tag, id, sorted classes) per level."""

    VOID = {"br", "img", "input", "meta", "link", "hr", "source", "wbr"}

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[tuple[str, str, tuple[str, ...]]] = []
        self.found: list[tuple[str, str, tuple[str, ...]]] | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id") == "rn-lead" and self.found is None:
            self.found = list(self.stack)
        if tag not in self.VOID:
            self.stack.append((tag, a.get("id") or "",
                               tuple(sorted((a.get("class") or "").split()))))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break


def _lead_ancestry(markup: str) -> list[tuple[str, str, tuple[str, ...]]]:
    """`#rn-lead`'s ancestors from the first <main> down (main inclusive)."""
    p = _Ancestry()
    p.feed(markup)
    assert p.found is not None, "no #rn-lead in the markup"
    tags = [t for t, _i, _c in p.found]
    assert "main" in tags, f"#rn-lead is not inside a <main>: {p.found}"
    return p.found[tags.index("main"):]


def test_the_probe_page_mirrors_the_real_lead_ancestry():
    """S144-U-787. The geometry probe is only about the overlay if its page
    nests `#rn-lead` the way web/index.html does. Pre-fix the probe wrapped it
    in a bare `<main>` + `div#right-now`, while the real tree is
    main#view-content > div.coaching-grid > section#right-now > div.panel-body,
    and since S144-U-785 (a) overlay.css keys its wrapper rules on
    `.coaching-grid`, so the probe no longer got them."""
    real = _lead_ancestry(INDEX_HTML.read_text(encoding="utf-8"))
    probe = _lead_ancestry(_page_html(1.0))
    assert [t for t, _i, _c in real] == ["main", "div", "section", "div"], real
    assert probe == real, f"probe ancestry {probe} != index.html {real}"


def test_overlay_wrapper_rules_reach_the_probe_wrappers():
    """S144-U-787, measured form. overlay.css rule 3 collapses the wrappers
    that hold the widget mounts (display:block, padding 0, no backing, no
    border). On the probe page they must apply to the same two wrappers the
    real overlay shell collapses: `.coaching-grid` and `#right-now`."""
    m = _measure(1.0)
    for name in ("grid", "rightNow"):
        w = m[name]
        assert w is not None, f"the probe page has no {name} wrapper"
        assert w["display"] == "block", (name, w)
        assert w["padding"] == "0px", (name, w)
        assert w["background"] == "rgba(0, 0, 0, 0)", (name, w)
        assert w["borderTop"] == "none", (name, w)


def test_the_probe_scales_the_widget_the_way_apply_pos_does():
    """S144-U-788, source form. `_applyPos` scales a widget by writing
    `--ovx-scale` on its mount, and overlay.css turns that into the widget's
    `zoom`. The probe page must use the same knob, and must not set a body
    zoom (overlay.css `body[data-shell="overlay"]` outranks a bare `body`
    rule, which is how the old probe measured scale 1.0 at every point)."""
    src = OVERLAY_LAYOUT_JS.read_text(encoding="utf-8")
    assert 'el.style.setProperty("--ovx-scale", String(p.scale))' in src
    assert "zoom: var(--ovx-scale, 1);" in OVERLAY_CSS.read_text(encoding="utf-8")
    page = _page_html(1.6)
    assert "--ovx-scale:1.6" in page
    assert not re.search(r"\bbody\s*\{[^}]*zoom", page), "the probe sets a body zoom"


def test_the_probe_measures_inside_a_running_loop():
    """RM-2031. In an xdist worker that already ran a snapshot_panels test, the
    main thread's running loop is the session browser's, and the sync API
    refused to start beside it; the old blanket `except Exception` read that as
    `pytest.skip("headless chromium unavailable")`, a green skip of all three
    geometry tests. Drive `_measure` inside a running loop (a fresh thread's,
    so the main-thread marker is never touched): it must MEASURE, neither skip
    nor fail."""
    pytest.importorskip("playwright.sync_api")
    from tests._asyncio_isolation import run_coro

    async def inside_a_running_loop():
        try:
            return _measure(1.0)
        except BaseException as exc:  # noqa: BLE001 - pytest.skip raises a BaseException
            return exc

    out = run_coro(inside_a_running_loop(), timeout=180.0)
    if isinstance(out, pytest.skip.Exception):
        # A box with playwright but no chromium binary: skip like the three
        # geometry siblings, never a red (s153 merger, NA5 verifier (v)).
        raise out
    assert isinstance(out, dict), f"the probe did not measure inside a running loop: {out!r}"
    assert out["position"] == "fixed", out


def test_only_a_missing_browser_binary_is_a_skip():
    """RM-2031. Any other Playwright refusal (the sync API's "inside the asyncio
    loop" included) stays an error, never a green skip."""
    playwright = pytest.importorskip("playwright.sync_api")
    refusal = playwright.Error(
        "It looks like you are using Playwright Sync API inside the asyncio loop.")
    assert not _is_a_missing_browser(refusal)  # the caller re-raises it
    missing = playwright.Error("BrowserType.launch: Executable doesn't exist at /x")
    assert _is_a_missing_browser(missing)


# --------------------------------------------------------------------------- #
# Cross-file contract this panel must keep honouring (read-only assertions).
# --------------------------------------------------------------------------- #
def test_overlay_layout_still_owns_these_two_mounts():
    """If the registry stops declaring w-lead / w-callouts, every overlay-first
    judgement above is scoped to the wrong surface."""
    src = OVERLAY_LAYOUT_JS.read_text(encoding="utf-8")
    assert 'id: "w-lead", sel: "#rn-lead"' in src
    assert 'id: "w-callouts", sel: "#rn-callouts"' in src


def _fn_body(src: str, name: str) -> str:
    """Source of top-level `function <name>(` up to the next top-level one."""
    head = f"\nfunction {name}("
    i = src.find(head)
    assert i != -1, f"overlay_layout.js has no top-level function {name}"
    j = src.find("\nfunction ", i + len(head))
    return src[i:] if j == -1 else src[i:j]


def test_overlay_layout_still_owns_the_classes_this_panel_must_not_touch():
    """Pins WHY MUST-FIX 1 matters: these are the foreign writes on the same
    node that a wholesale className assignment would destroy. `ovx-widget` is
    added by `_placeAll` on every registered mount (source-scoped to that
    function: it is not exported). `ovx-hidden` is DRIVEN through the real
    `_applyPos` (exported in `_internals`) on a mount that already carries the
    frame class, so the assertion is the ownership itself - hidden or
    mode-off adds it, shown removes it, the frame class survives - not one
    spelling of the toggle's condition (S135 N9 widened it to
    `p.hidden || p.modeOff === true`)."""
    src = OVERLAY_LAYOUT_JS.read_text(encoding="utf-8")
    assert 'el.classList.add("ovx-widget")' in _fn_body(src, "_placeAll")
    out = _run_node(
        """
globalThis.window = { innerWidth: 1920, innerHeight: 1080 };
// S144-U-935: _applyPos ends in _refreshRooms (S144-U-822), which looks each
// room widget up with document.querySelector. This page has no other widget,
// so the lookup finds none and no room cap is touched.
globalThis.document = { body: {}, querySelector: () => null };
globalThis.getComputedStyle = () => ({ zoom: "1" });
const { _internals } = await import("__URI__");
function mount() {
  const s = new Set(["ovx-widget"]);
  return { dataset: { ovxId: "w-lead" }, _s: s,
    classList: {
      add: (...c) => c.forEach((x) => s.add(x)),
      remove: (...c) => c.forEach((x) => s.delete(x)),
      contains: (x) => s.has(x),
      toggle: (x, on) => {
        if (on === undefined) on = !s.has(x);
        on ? s.add(x) : s.delete(x);
        return on;
      },
    },
    style: { setProperty() {}, removeProperty() {} } };
}
const cases = {
  hidden: { x: 10, y: 10, hidden: true },
  modeOff: { x: 10, y: 10, hidden: false, modeOff: true },
  shown: { x: 10, y: 10, hidden: false },
};
const out = {};
for (const [k, p] of Object.entries(cases)) {
  const el = mount();
  _internals._applyPos(el, p);
  const first = [...el._s].sort();
  _internals._applyPos(el, { x: 10, y: 10, hidden: false });
  out[k] = { applied: first, reshown: [...el._s].sort() };
}
console.log(JSON.stringify(out));
""",
        module=OVERLAY_LAYOUT_JS,
    )
    assert out["hidden"]["applied"] == ["ovx-hidden", "ovx-widget"], out
    assert out["modeOff"]["applied"] == ["ovx-hidden", "ovx-widget"], out
    assert out["shown"]["applied"] == ["ovx-widget"], out
    for k in ("hidden", "modeOff", "shown"):
        assert out[k]["reshown"] == ["ovx-widget"], (k, out)
