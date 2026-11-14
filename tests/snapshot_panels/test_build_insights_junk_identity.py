"""
tests/snapshot_panels/test_build_insights_junk_identity.py
S144-U-411 (s144 uiux): a Build Insights WPA row whose name, id, skill
letter, rune slot or icon is missing or not text never paints a false
claim, "[object Object]", a dangling "Rune " or payload markup.

WHY. S144-U-408 made the NUMBER cells junk-safe; the identity cells of the
four WPA tabs (web/js/panels/build_insights.js _ITEMS_TAB / _SKILLS_TAB /
_RUNES_TAB / _SPELLS_TAB) still painted the payload straight through:
- a rune row with no slot_kind (or an unknown one) painted the "MIN" badge
  and SAID "minor", a claim the payload never made, and the unknown kind
  became a CSS class (bi-slot-<junk>);
- a skills row with no skill letter painted a "?" chip (spoken "question
  mark"), and an object skill painted "[object Object]";
- a name that is not text painted "[object Object]" in the table and the
  takeaway rail, and a row with neither name nor id painted "Rune " /
  "Spell " / "Item " with nothing after it;
- an icon slug / item id was written into the <img> src and its onerror
  JavaScript unescaped, so a quote in it broke out of the attribute (a
  payload `onmouseover` landed on the row), and an object icon fetched
  ".../[object Object].png";
- a rune_id naming an Object.prototype member ("constructor") read the
  description map's prototype, so the hover title carried native-code text.

Fix: one text reader (_text: a non-blank string or a finite number, else
null) feeds every name, id and skill letter; a row with no usable name
falls back to "<Kind> <id>", else "Unknown <kind>"; a missing skill letter
or a slot kind outside keystone / minor paints the "-" no-data sentinel
(operator-approved) beside a hidden "not available"; icon slugs and item
ids are checked against a safe charset before any <img> is drawn (no icon
otherwise, so the name stays the legible fallback); the rune description
lookup reads own keys only.

Drive path: /?ui_mock=1#build-insights, each WPA tab, its fixture replaced
by a JSON body.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_READ = """(args) => {
  const [mountId, railId] = args;
  const mount = document.getElementById(mountId);
  const rail = document.getElementById(railId);
  const vis = (el) => {
    if (!el) return null;
    const c = el.cloneNode(true);
    c.querySelectorAll('.bi-sr').forEach((n) => n.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim();
  };
  const srs = (el) => el ? [...el.querySelectorAll('.bi-sr')]
    .map((n) => n.textContent) : [];
  const rows = [...mount.querySelectorAll('tbody tr')].map((tr) => {
    const first = tr.querySelector('td');
    const extra = tr.querySelector('td.bi-c-skill, td.bi-c-slot');
    const titled = first.querySelector('[title]');
    return {
      name: vis(first),
      nameSr: srs(first),
      extraVis: vis(extra),
      extraSr: srs(extra),
      extraHtml: extra ? extra.innerHTML : null,
      badges: [...tr.querySelectorAll('.bi-slot-badge, .bi-skill-badge')]
        .map((b) => b.className),
      imgs: [...tr.querySelectorAll('img')].map((i) => i.getAttribute('src')),
      handlers: tr.querySelectorAll('[onmouseover], [onclick], [onfocus]')
        .length,
      title: titled ? titled.getAttribute('title') : null,
    };
  });
  return {rows,
          text: mount.textContent + ' ' + (rail ? rail.textContent : ''),
          railNames: rail ? [...rail.querySelectorAll('.bi-sum-name')]
            .map((n) => vis(n)) : [],
          pwned: window.__pwn === 1};
}"""

_TABS = {
    "items": ("build_insights.json", "bi-table-mount"),
    "skills": ("build_insights_skill.json", "bi-skill-table-mount"),
    "runes": ("rune_wpa.json", "bi-rune-table-mount"),
    "spells": ("summspell_wpa.json", "bi-spell-table-mount"),
}


def _nums(n, wpa):
    return {"n": n, "observed_winrate": 0.5 + wpa, "expected_winrate": 0.5,
            "wpa": wpa, "wpa_shrunk": wpa * n / (n + 5)}


def _open(mock_server, pw_browser, tab, rows):
    mock_file, mount_id = _TABS[tab]
    body = json.dumps({"ok": True, "min_n": 5, "items": rows})
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data/ui_mock/" + mock_file,
               lambda route: route.fulfill(status=200,
                                           content_type="application/json",
                                           body=body))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        sel = f"#bi-tabs .bi-tab[data-bi-tab='{tab}']"
        page.wait_for_selector(sel, timeout=10_000)
        page.click(sel)
        page.wait_for_selector(f"#{mount_id} tbody tr", timeout=10_000)
        # Hover every row so a payload onmouseover, if one landed, fires.
        for tr in page.locator(f"#{mount_id} tbody tr").all():
            tr.hover()
        r = page.evaluate(_READ, [mount_id, "bi-summary-" + tab])
        snap = page.locator("#bi-pane-" + tab).aria_snapshot()
    finally:
        page.close()
        ctx.close()
    return r, snap, errors


def _assert_clean(r, snap, errors):
    assert not errors, errors
    for bad in ("[object", "undefined", "null", "NaN", "native code"):
        assert bad not in r["text"], (bad, r["text"])
        assert bad not in snap, (bad, snap)
    assert not r["pwned"]
    for row in r["rows"]:
        assert row["handlers"] == 0, row


_OBJ = {"x": 1}
_EVIL = 'x" onmouseover="window.__pwn=1" data-x="'


# --- runes -------------------------------------------------------------

_RUNES = [
    dict(_nums(90, 0.06), rune_id=8010, name="Conqueror", slot_kind="keystone",
         icon="perk-images/Styles/Precision/Conqueror/Conqueror.png"),
    dict(_nums(80, 0.03), rune_id=9111, name="Triumph", slot_kind="minor",
         icon="perk-images/Styles/Precision/Triumph.png"),
    dict(_nums(70, 0.02), rune_id=8299, name="No Slot"),
    dict(_nums(60, 0.01), rune_id=8014, name="Bogus Slot",
         slot_kind="bogus kind"),
    dict(_nums(50, -0.01), rune_id=8139, name="Evil Icon", slot_kind="minor",
         icon=_EVIL),
    dict(_nums(40, -0.02), rune_id=8000, slot_kind="minor"),
    dict(_nums(30, -0.03), slot_kind="minor"),
    dict(_nums(20, -0.04), rune_id="constructor", name="Proto",
         slot_kind="minor"),
    dict(_nums(10, -0.05), rune_id=8126, name=_OBJ, slot_kind="minor",
         icon=_OBJ),
]


@pytest.fixture(scope="module")
def runes(mock_server, pw_browser):
    return _open(mock_server, pw_browser, "runes", _RUNES)


def test_runes_paint_no_junk_text(runes):
    _assert_clean(*runes)


def test_a_known_rune_slot_still_paints_its_badge(runes):
    rows = runes[0]["rows"]
    assert rows[0]["extraVis"] == "KEY"
    assert rows[0]["extraSr"] == ["keystone"]
    assert rows[1]["extraVis"] == "MIN"
    assert rows[1]["extraSr"] == ["minor"]


def test_an_unknown_rune_slot_is_not_called_minor(runes):
    rows = runes[0]["rows"]
    for row in (rows[2], rows[3]):
        assert row["extraVis"] == "-", row
        assert row["extraSr"] == ["not available"], row
        assert row["badges"] == [], row
        assert "bogus" not in row["extraHtml"], row


def test_a_rune_with_no_usable_name_says_what_it_is(runes):
    names = [row["name"] for row in runes[0]["rows"]]
    assert names[5] == "Rune 8000"
    assert names[6] == "Unknown rune"
    assert names[8] == "Rune 8126"


def test_an_unsafe_rune_icon_draws_no_image(runes):
    rows = runes[0]["rows"]
    assert len(rows[0]["imgs"]) == 1
    assert rows[0]["imgs"][0].endswith("Conqueror/Conqueror.png")
    assert rows[4]["imgs"] == []
    assert rows[8]["imgs"] == []


def test_a_prototype_rune_id_reads_no_description(runes):
    assert runes[0]["rows"][7]["title"] == "Proto"


# --- skills ------------------------------------------------------------

_SKILLS = [
    dict(_nums(80, 0.05), champion_id=37, champion="Sona", skill="W"),
    dict(_nums(70, 0.03), champion_id=1, champion="No Skill"),
    dict(_nums(60, 0.01), champion_id=2, champion="Obj Skill", skill=_OBJ),
    dict(_nums(50, -0.01), champion_id=3, champion="Blank Skill", skill="  "),
    dict(_nums(40, -0.02), champion_id=4, champion=_OBJ, skill="Q"),
    dict(_nums(30, -0.03), champion=None, skill="E"),
]


@pytest.fixture(scope="module")
def skills(mock_server, pw_browser):
    return _open(mock_server, pw_browser, "skills", _SKILLS)


def test_skills_paint_no_junk_text(skills):
    _assert_clean(*skills)


def test_a_known_skill_letter_still_paints_its_chip(skills):
    row = skills[0]["rows"][0]
    assert row["extraVis"] == "W"
    assert row["badges"] == ["bi-skill-badge"]


def test_a_missing_skill_letter_is_not_a_question_mark(skills):
    for row in skills[0]["rows"][1:4]:
        assert row["extraVis"] == "-", row
        assert row["extraSr"] == ["not available"], row
        assert row["badges"] == [], row
        assert "?" not in skills[0]["text"]


def test_a_champion_with_no_usable_name_says_what_it_is(skills):
    names = [row["name"] for row in skills[0]["rows"]]
    assert names[4] == "Champ 4"
    assert names[5] == "Unknown champion"


# --- spells ------------------------------------------------------------

_SPELLS = [
    dict(_nums(80, 0.05), spell_id=4, name="Flash", icon="SummonerFlash"),
    dict(_nums(70, 0.03), spell_id=14, name="Evil", icon=_EVIL),
    dict(_nums(60, -0.01), spell_id=12, name="Path", icon="../../x"),
    dict(_nums(50, -0.02), spell_id=6, name=_OBJ, icon=_OBJ),
    dict(_nums(40, -0.03), name=""),
]


@pytest.fixture(scope="module")
def spells(mock_server, pw_browser):
    return _open(mock_server, pw_browser, "spells", _SPELLS)


def test_spells_paint_no_junk_text(spells):
    _assert_clean(*spells)


def test_a_safe_spell_icon_still_draws(spells):
    assert spells[0]["rows"][0]["imgs"] == ["/icons/spells/SummonerFlash.png"]


def test_an_unsafe_spell_icon_draws_no_image(spells):
    for row in spells[0]["rows"][1:4]:
        assert row["imgs"] == [], row


def test_a_spell_with_no_usable_name_says_what_it_is(spells):
    names = [row["name"] for row in spells[0]["rows"]]
    assert names[3] == "Spell 6"
    assert names[4] == "Unknown spell"


# --- items (the shared readers) ----------------------------------------

# Listed in the default sort order (WPA descending).
_ITEMS = [
    dict(_nums(80, 0.05), item_id=3006, name=_OBJ),
    dict(_nums(70, 0.03), item_id=3031, name="Infinity Edge"),
    dict(_nums(60, -0.02), item_id=_EVIL, name="Evil Id"),
    dict(_nums(50, -0.04), name=None),
]


@pytest.fixture(scope="module")
def items(mock_server, pw_browser):
    return _open(mock_server, pw_browser, "items", _ITEMS)


def test_items_paint_no_junk_text(items):
    _assert_clean(*items)


def test_a_real_item_id_still_draws_its_icon(items):
    imgs = items[0]["rows"][1]["imgs"]
    assert len(imgs) == 1 and imgs[0].endswith("/img/item/3031.png")


def test_an_unsafe_item_id_draws_no_image(items):
    assert items[0]["rows"][2]["imgs"] == []


def test_an_item_with_no_usable_name_says_what_it_is(items):
    r = items[0]
    names = [row["name"] for row in r["rows"]]
    assert names[0] == "Item 3006"
    assert names[3] == "Unknown item"
    # The STRONGEST mover is the object-named row: the rail names it too.
    assert r["railNames"][0] == "Item 3006"
