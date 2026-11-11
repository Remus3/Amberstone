"""
tests/snapshot_panels/test_champ_select_collapsed_build_title.py
The collapsed SR build card's title is the theme's own dim text tier, and
every served string on the card is escaped (s144 lane uiux, S144-U-332).

MEASURED headless before the fix (/?ui_mock=1&mode=sr#champ-select,
1920x920, all six themes; one collapsed card "Builds for Jinx", selected,
three build path rows):
  - .csv-build-collapsed-title painted a raw #a8b1c5 (rgb(168, 177, 197),
    relative luminance 0.438) on every theme: one cold blue-grey over the
    warm red ember / bloodmoon cards and the violet arcane card, the
    raw-hex trap S144-U-328..331 fixed on the same chooser. It cleared AA
    (5.30 - 6.70:1) but ignored the theme's own --text-dim tier, which every
    other dim caption on the page follows.
  - _csvBuildPathRowHtml and the collapsed card spliced the served variant
    label, path label (text AND the title attribute), variant key, path key,
    archetype and keystone into the markup raw: a label carrying markup
    rendered as markup, and a label carrying a double quote cut the title
    attribute short.

Contract pinned here:
  - on all six themes the title paints the resolved var(--text-dim), never
    the raw rgb(168, 177, 197); it reaches WCAG AA on its own card fill and
    on the unselected card's var(--surface-2); it stays dimmer than the path
    labels (the click targets) under it;
  - a served variant label and path label carrying markup, ampersands and
    quotes render as their literal text, the path row's title attribute
    reads back the whole label, and the card holds no injected element.
"""

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_bench_keyboard import _NO_MOTION
from tests.snapshot_panels.test_champ_select_rune_side_hover_fill import _THEMES, _close, _open
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _lum, _ratio

_CARD = "#view-champ-select .csv-build-row-collapsed"
_RAW_TITLE = [168, 177, 197, 1]
_FIXTURE = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock" / "champ_select_sr.json"

_READ = (
    """async (cardSel) => {
  await document.fonts.ready;
"""
    + _HELPERS
    + """
  const probe = document.createElement('div');
  document.body.appendChild(probe);
  const ink = (v) => {
    probe.style.color = v;
    return rgba(getComputedStyle(probe).color);
  };
  const paint = (v) => {
    probe.style.backgroundColor = v;
    return rgba(getComputedStyle(probe).backgroundColor);
  };
  const want = {dim: ink('var(--text-dim)'), s2: paint('var(--surface-2)')};
  probe.remove();
  const cards = [...document.querySelectorAll(cardSel)].map((card) => {
    const t = card.querySelector('.csv-build-collapsed-title');
    return {text: t.textContent, ink: rgba(getComputedStyle(t).color), on: surface(t),
            labels: [...card.querySelectorAll('.csv-build-path-label')]
              .map((l) => rgba(getComputedStyle(l).color))};
  });
  return {theme: document.documentElement.dataset.theme || 'hextech', want, cards};
}"""
)


@pytest.mark.parametrize("theme", _THEMES)
def test_title_is_the_theme_dim_tier_and_aa(theme, mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, theme)
    try:
        page.mouse.move(1, 1)
        page.wait_for_timeout(50)
        got = page.evaluate(_READ, _CARD)
    finally:
        _close(ctx, page, errors)
    assert got["theme"] == theme, f"booted on the wrong theme, not {theme}"
    assert len(got["cards"]) == 1, (theme, len(got["cards"]))
    c = got["cards"][0]
    assert c["text"] == "Builds for Jinx", (theme, c["text"])
    assert c["ink"] != _RAW_TITLE, f"{theme}: the title still paints the raw #a8b1c5"
    assert c["ink"] == got["want"]["dim"], (theme, c["ink"], got["want"]["dim"])
    assert c["on"] is not None, (theme, c)
    for fill in (c["on"], got["want"]["s2"]):
        ratio = _ratio(c["ink"], fill)
        assert ratio >= 4.5, f"{theme}: title at {ratio:.2f}:1 on {fill}"
    assert len(c["labels"]) == 3, (theme, c["labels"])
    for lab in c["labels"]:
        assert _lum(lab) > _lum(c["ink"]), (f"{theme}: a path label is not brighter than the title", lab)


_HOSTILE_TITLE = 'Builds <b class="inj">for</b> "Jinx" & co'
_HOSTILE_PATH = '<i class="inj">Crit</i> & "AD"'


def _hostile_fixture():
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    variant = data["build_variants"]["Jinx|sr"][0]
    variant["label"] = _HOSTILE_TITLE
    variant["build_paths"][0]["label"] = _HOSTILE_PATH
    return json.dumps(data)


def test_served_card_strings_render_as_text(mock_server, pw_browser):
    mock_server._store["data"] = {}
    body = _hostile_fixture()
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/champ_select_sr.json*",
        lambda route: route.fulfill(status=200, content_type="application/json", body=body),
    )
    try:
        page.goto(
            mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
            wait_until="domcontentloaded",
            timeout=15_000,
        )
        page.wait_for_function(
            f"document.querySelectorAll('{_CARD} .csv-build-path-row').length === 3",
            timeout=10_000,
        )
        got = page.evaluate(
            """(cardSel) => {
  const card = document.querySelector(cardSel);
  const lab = card.querySelector('.csv-build-path-row .csv-build-path-label');
  return {title: card.querySelector('.csv-build-collapsed-title').textContent,
          label: lab.textContent, tip: lab.getAttribute('title'),
          injected: card.querySelectorAll('.inj, b, i').length,
          variant: card.querySelector('.csv-build-path-row').dataset.variant,
          pathKey: card.querySelector('.csv-build-path-row').dataset.pathKey};
}""",
            _CARD,
        )
    finally:
        _close(ctx, page, errors)
    assert got["title"] == _HOSTILE_TITLE, got
    assert got["label"] == _HOSTILE_PATH, got
    assert got["tip"] == _HOSTILE_PATH, got
    assert got["injected"] == 0, got
    assert got["variant"] == "sr-collapsed" and got["pathKey"] == "crit", got
