"""
tests/snapshot_panels/test_ds_skill_order_junk_values.py
S144-U-433 (s144 uiux): the DS skill-order card paints only what its
/api/ds-skill-order payload honestly says, in real headless Chromium.

WHY. renderDsSkillOrder painted max_order_str whenever it was present (so a
string that disagreed with max_order painted the wrong order), joined
max_order and ult_levels as-is (null, objects, a non-basic letter, level 0 /
19 / "abc" all painted), painted a bare "Ult: " line when no level was sent,
and let ok "false" paint. MEASURED red on the prior module with
web/js/panels/ds_skill_order.test.mjs (10 of 12 cases) and with this test.
Every value now goes through the exported reader dsSkillOrderView().

Drive path: /?ui_mock=1&mode=sr#champ-select, where the page's own
champ-select render (champ_select.js -> renderDsSkillOrderForChampSelect)
mounts the card on its real mount #csv-sugg-ds-skill-order, with
/api/ds-skill-order routed to a junk-laden payload. The same read covers the
5-phase audit numbers: page overflow, the card's own sideways overflow,
computed font sizes, controls.
Synthetic values only: no game, match or player id.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

_MOUNT = "csv-sugg-ds-skill-order"

# Route-shaped, with junk mixed in: a null, an object, an ult letter and a
# lower-case basic in max_order, a max_order_str that disagrees with it, and
# null / text / out-of-range / repeated ult levels out of order.
_JUNK = {
    "ok": True, "champion": "Jinx", "mode": "SR",
    "max_order": ["Q", None, {"x": 1}, "R", "e", "W", "Q"],
    "max_order_str": "W > Q > E",
    "ult_levels": [16, None, "abc", 0, 19, 6, 6, 11.5, 11],
}

_READ = """(id) => {
  const el = document.getElementById(id);
  const txt = (sel) => {
    const n = el.querySelector(sel);
    return n ? n.textContent.replace(/\\s+/g, ' ').trim() : null;
  };
  const fs = (sel) => {
    const n = el.querySelector(sel);
    return n ? parseFloat(getComputedStyle(n).fontSize) : 0;
  };
  return {
    hidden: el.hidden,
    title: txt('.dsso-head-title'),
    sub: txt('.dsso-head-sub'),
    max: txt('.dsso-max'),
    ult: txt('.dsso-ult'),
    order: [...el.children].map((c) => c.className),
    sideways: el.scrollWidth - el.clientWidth,
    controls: el.querySelectorAll('button, a, input, select, [tabindex]')
      .length,
    fsTitle: fs('.dsso-head-title'),
    fsSub: fs('.dsso-head-sub'),
    fsMax: fs('.dsso-max'),
    fsUlt: fs('.dsso-ult'),
  };
}"""


def test_ds_skill_order_card_paints_only_the_honest_values(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/ds-skill-order**",
               lambda r: r.fulfill(status=200,
                                   content_type="application/json",
                                   body=json.dumps(_JUNK)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            """(id) => { const el = document.getElementById(id);
                 return el && !el.hidden && !el.hasAttribute('aria-busy')
                   && el.innerHTML.trim().length > 0; }""",
            arg=_MOUNT, timeout=10_000)
        got = page.evaluate(_READ, _MOUNT)
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth"
            " - document.documentElement.clientWidth")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got["hidden"] is False, got
    assert got["title"] == "Skill order", got
    assert got["sub"] == "Jinx", got
    # max_order's own basics, first place kept; the disagreeing
    # max_order_str is not painted.
    assert got["max"] == "Max: Q > E > W", got
    # Whole levels 1..18 only, ascending, once.
    assert got["ult"] == "Ult: 6/11/16", got
    assert got["order"] == ["dsso-head", "dsso-max", "dsso-ult"], got
    # 5-phase audit numbers on the painted card.
    assert got["sideways"] <= 0, got
    assert got["controls"] == 0, got
    for key in ("fsTitle", "fsSub", "fsMax", "fsUlt"):
        assert got[key] >= 16, (key, got)
    assert overflow <= 0, overflow
