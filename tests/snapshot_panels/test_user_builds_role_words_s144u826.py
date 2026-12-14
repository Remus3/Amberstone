"""
tests/snapshot_panels/test_user_builds_role_words_s144u826.py
A User Builds role reads as a lane word, never as the Riot enum
(session 144, lane uiux, S144-U-826).

Defect (measured headless on the prior tree, ?ui_mock=1#user-builds,
1920x920): every build row's sub-line led with the stored Riot position
enum, "BOTTOM - Hail of Blades - Flash/Heal - 6 items" (the separator is a
middle dot), and the editor's Role picker listed TOP / JUNGLE / MIDDLE /
BOTTOM / UTILITY. "UTILITY" is the client's internal name for the support
lane: a reader looking for Support finds no such option, and a support
build's row reads "UTILITY - ...". The Lobby lane picker already names the
same five lanes Top / Jungle / Middle / Bottom / Support (web/js/main.js
LANE_NAMES, RM-1556).

Ruling: the row sub-line and the picker's option text use those five words;
the stored value stays the enum (coaches/sr_user_builds.py upper-cases the
role it stores), so the picker's option values, the save payload and the
edit round trip are unchanged. A stored role outside the five is shown as
stored, never dropped.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock" / "user_builds.json"

_WORDS = {"TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Middle",
          "BOTTOM": "Bottom", "UTILITY": "Support"}
_ENUMS = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
# `_ubFormatSubLine` joins its parts on " <middle dot> " (U+00B7).
_SEP = " " + chr(0xB7) + " "


def _payload(roles):
    base = json.loads(MOCK.read_text(encoding="utf-8"))
    tmpl = base["builds"][0]
    builds = []
    for i, role in enumerate(roles):
        b = dict(tmpl)
        b["id"] = f"s144u826{i:02d}"
        b["label"] = f"role probe {i}"
        b["role"] = role
        builds.append(b)
    return {"champion": base["champion"], "builds": builds}


def _open(mock_server, pw_browser, payload=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if payload is not None:
        body = json.dumps(payload)
        page.route("**/data/ui_mock/user_builds.json",
                   lambda r: r.fulfill(status=200, body=body,
                                       content_type="application/json"))
    page.goto(mock_server.url + "/?ui_mock=1#user-builds",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector(".ub-build-row", timeout=10_000)
    return ctx, page, errors


_SUBS = """() => [...document.querySelectorAll('.ub-build-row .ub-build-sub')]
  .map((e) => e.textContent)"""


def test_every_row_names_its_role_in_words(mock_server, pw_browser):
    roles = list(_ENUMS) + [None]
    ctx, page, errors = _open(mock_server, pw_browser, _payload(roles))
    try:
        subs = page.evaluate(_SUBS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(subs) == len(roles), subs
    for role, sub in zip(roles, subs):
        head = sub.split(_SEP)[0]
        if role is None:
            # no role: the line starts at the keystone, as before
            assert head == "Hail of Blades", sub
        else:
            assert head == _WORDS[role], (role, sub)
        for enum in _ENUMS:
            assert enum not in sub.split(_SEP), (enum, sub)


def test_a_role_outside_the_five_is_shown_as_stored(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, _payload(["FILL"]))
    try:
        subs = page.evaluate(_SUBS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert subs and subs[0].startswith("FILL" + _SEP), subs


def test_the_shipped_mock_rows_read_words(mock_server, pw_browser):
    builds = json.loads(MOCK.read_text(encoding="utf-8"))["builds"]
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        subs = page.evaluate(_SUBS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(subs) == len(builds), subs
    for b, sub in zip(builds, subs):
        if b.get("role"):
            assert sub.startswith(_WORDS[b["role"]] + _SEP), (b, sub)


_OPTS = """() => [...document.querySelectorAll('#ub-f-role option')]
  .map((o) => [o.value, o.textContent.trim()])"""


def test_the_role_picker_lists_words_and_keeps_enum_values(
        mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser)
    try:
        opts = page.evaluate(_OPTS)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert opts == [["", "(none)"]] + [[e, _WORDS[e]] for e in _ENUMS], opts


_INDEX = json.loads((ROOT / "web" / "data" / "champions_index.json")
                    .read_text(encoding="utf-8"))
_CHAMPIONS = {
    str(cid): {"name": _INDEX["nameById"].get(slug, slug), "slug": slug}
    for cid, slug in _INDEX["byId"].items()
}


def test_editing_a_support_build_selects_support(mock_server, pw_browser):
    # A picked champion is the editor's precondition (_userBuildsOpenForm:
    # "Pick a champion first."), so the champion list and the user-builds
    # route answer here; the store answers one UTILITY build.
    body = json.dumps(_payload(["UTILITY"]))
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/state", lambda r, _q: r.abort())
    page.route("**/api/champions",
               lambda r, _q: r.fulfill(status=200,
                                       content_type="application/json",
                                       body=json.dumps(_CHAMPIONS)))
    page.route("**/api/sr-draft/user-builds**",
               lambda r, _q: r.fulfill(status=200,
                                       content_type="application/json",
                                       body=body))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#user-builds",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#ub-champion-input", timeout=10_000)
        page.fill("#ub-champion-input", "Tristana")
        page.dispatch_event("#ub-champion-input", "change")
        page.wait_for_function(
            "[...document.querySelectorAll('.ub-build-label')]"
            ".some((e) => e.textContent.trim() === 'role probe 0')",
            timeout=10_000)
        page.click(".ub-build-row .ub-btn-ghost")
        page.wait_for_function(
            "!document.getElementById('ub-form-pane').hidden",
            timeout=10_000)
        shown = page.evaluate("""() => {
          const s = document.getElementById('ub-f-role');
          return [s.value, s.options[s.selectedIndex].textContent.trim()];
        }""")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert shown == ["UTILITY", "Support"], shown
