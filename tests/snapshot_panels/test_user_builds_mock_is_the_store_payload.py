"""
tests/snapshot_panels/test_user_builds_mock_is_the_store_payload.py.

The Builds page user-build mock is what GET /api/sr-draft/user-builds
returns, and the editor title names the build by its label (session 144,
lane uiux, S144-U-577).

web/data/ui_mock/user_builds.json is what `_userBuildsFetchAndRender`
(web/js/main.js) draws under ?ui_mock=1 with no champion typed. It was not
a payload the route can send: top-level "ok" and "mock" keys the route
never writes, builds with no "mode", "created_at" or "updated_at", four of
five builds with no minor rune lists, ids like "ub_mock_001" where the
store writes an 8-char hex token, and a "minimal" build on Flash / Flash, a
pair the spell chooser cannot save (`_ubSpellPick` swaps a pick that
matches the other slot). The editor title also read
"Edit build (<first 6 id chars>...)", naming the build by the internal id
the store says the operator never sees (coaches/sr_user_builds.py
`_gen_id`).

Rule pinned here:
- the fixture is exactly the route's body (dashboard/routes_sr_user_builds
  `_serve_user_builds_get`) over a store the fixture's own builds were
  saved into through `coaches.sr_user_builds.add`, ids and clock pinned to
  the fixture's own (key order included), so every field is one the store
  writes and nothing else;
- no build holds the same summoner spell twice;
- at 1920x920 and 1920x1080 every row reads its label and the sub-line the
  row rule gives (role, keystone, spells, item count) as text >= 16 px with
  no overflow and zero page errors;
- the editor opened on a build (?ub_form=mock) is titled "Edit build:
  <label>", the whole title inside its head, the close button still a hit
  target, and no id character in the title.

Store and route run on a tmp_path store (the real
data/daemon_slayer/user_builds.json is never read or written). Synthetic
builds and ids only (RM-906).
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock" / "user_builds.json"
_VIEWPORTS = [(1920, 920), (1920, 1080)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]
_INPUT_KEYS = ("label", "role", "runes", "summoner_spells", "items", "notes")
# The row sub-line's spell names (web/js/main.js `_ubFormatSpells`).
_SPELL = {1: "Cleanse", 3: "Exhaust", 4: "Flash", 6: "Ghost", 7: "Heal",
          11: "Smite", 12: "Teleport", 13: "Clarity", 14: "Ignite",
          21: "Barrier", 32: "Snowball"}
# The row sub-line's role words (web/js/main.js `_UB_ROLE_WORDS`, S144-U-826).
_ROLE_WORDS = {"TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Middle",
               "BOTTOM": "Bottom", "UTILITY": "Support"}
# `_ubFormatSubLine` joins its parts on " <middle dot> " (U+00B7).
_SEP = " " + chr(0xB7) + " "


def _mock():
    return json.loads(MOCK.read_text(encoding="utf-8"))


class _Handler:
    def __init__(self, path):
        self.path = path
        self.code = None
        self.body = b""

    def _send(self, code, body, _ctype):
        self.code = code
        self.body = body


def _route_payload(tmp_path, monkeypatch, builds):
    from coaches import sr_user_builds as store
    from dashboard import routes_sr_user_builds as route
    monkeypatch.setattr(store, "_STORE_PATH", tmp_path / "user_builds.json")
    store.clear_cache()
    try:
        for b in builds:
            monkeypatch.setattr(store, "_gen_id", lambda i=b["id"]: i)
            monkeypatch.setattr(store.time, "time",
                                lambda t=b["created_at"]: t)
            store.add("Tristana", {k: b[k] for k in _INPUT_KEYS if k in b})
        h = _Handler("/api/sr-draft/user-builds?champion=Tristana")
        route._serve_user_builds_get(h)
    finally:
        store.clear_cache()
    assert h.code == 200, h.body
    return json.loads(h.body)


def _key_order(obj):
    if isinstance(obj, dict):
        return [(k, _key_order(v)) for k, v in obj.items()]
    if isinstance(obj, list):
        return [_key_order(v) for v in obj]
    return None


def _sub_line(b):
    parts = []
    if b.get("role"):
        # S144-U-826: the row names the role in words (main.js _UB_ROLE_WORDS)
        parts.append(_ROLE_WORDS.get(b["role"], b["role"]))
    if (b.get("runes") or {}).get("keystone"):
        parts.append(b["runes"]["keystone"])
    s = b["summoner_spells"]
    parts.append(f"{_SPELL.get(s[0], s[0])}/{_SPELL.get(s[1], s[1])}")
    n = len(b["items"])
    parts.append(f"{n} item{'' if n == 1 else 's'}")
    return _SEP.join(parts)


def test_mock_is_the_route_body_over_the_store(tmp_path, monkeypatch):
    mock = _mock()
    got = _route_payload(tmp_path, monkeypatch, mock["builds"])
    assert list(mock) == ["champion", "builds"], list(mock)
    assert got == mock
    assert _key_order(got) == _key_order(mock)
    assert len(mock["builds"]) == 5
    for b in mock["builds"]:
        assert re.fullmatch(r"[0-9a-f]{8}", b["id"]), b["id"]
        assert b["mode"] == "sr"
        assert b["created_at"] == b["updated_at"]


def test_no_mock_build_holds_one_spell_twice():
    for b in _mock()["builds"]:
        d, f = b["summoner_spells"]
        assert d != f, (b["label"], b["summoner_spells"])


_READY = (
    "() => document.body.dataset.view === 'user-builds'"
    " && document.querySelectorAll('#ub-build-list .ub-build-row').length"
    " > 0")

_READ_ROWS = r"""() => Array.from(
  document.querySelectorAll('#ub-build-list .ub-build-row')).map((li) => {
  const one = (sel) => {
    const n = li.querySelector(sel);
    return {text: n.textContent,
            fs: parseFloat(getComputedStyle(n).fontSize),
            over: n.scrollWidth > n.clientWidth + 1};
  };
  return {lab: one('.ub-build-label'), sub: one('.ub-build-sub'),
          over: li.scrollWidth > li.clientWidth + 1};
})"""


def _open(mock_server, pw_browser, viewport, query=""):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        viewport={"width": viewport[0], "height": viewport[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1" + query + "#user-builds",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(_READY, timeout=12_000)
    return ctx, page, errors


@pytest.mark.parametrize("viewport", _VIEWPORTS, ids=_IDS)
def test_every_mock_row_reads_its_build(mock_server, pw_browser, viewport):
    ctx, page, errors = _open(mock_server, pw_browser, viewport)
    try:
        rows = page.evaluate(_READ_ROWS)
        count = page.text_content("#ub-count")
    finally:
        ctx.close()
    builds = _mock()["builds"]
    assert count == f"{len(builds)} builds (mock)"
    assert [r["lab"]["text"] for r in rows] == [b["label"] for b in builds]
    assert [r["sub"]["text"] for r in rows] == [_sub_line(b) for b in builds]
    for r in rows:
        assert not r["over"], r
        for part in ("lab", "sub"):
            assert r[part]["fs"] >= 16, r
            assert not r[part]["over"], r
    assert not errors, errors


_READ_HEAD = r"""() => {
  const t = document.getElementById('ub-form-title');
  const head = t.closest('.ub-form-head');
  const btn = document.getElementById('ub-form-close');
  const tr = t.getBoundingClientRect(), hr = head.getBoundingClientRect();
  const br = btn.getBoundingClientRect();
  const inside = (r) => r.left >= hr.left - 1 && r.right <= hr.right + 1
    && r.top >= hr.top - 1 && r.bottom <= hr.bottom + 1;
  return {text: t.textContent, fs: parseFloat(getComputedStyle(t).fontSize),
          tIn: inside(tr), bIn: inside(br), bw: br.width, bh: br.height,
          overlap: tr.right > br.left + 1 && tr.bottom > br.top
                   && tr.top < br.bottom,
          over: head.scrollWidth > head.clientWidth + 1,
          label: document.getElementById('ub-f-label').value,
          hidden: document.getElementById('ub-form-pane').hidden};
}"""


@pytest.mark.parametrize("viewport", _VIEWPORTS, ids=_IDS)
def test_editor_title_names_the_build_not_its_id(
        mock_server, pw_browser, viewport):
    ctx, page, errors = _open(mock_server, pw_browser, viewport,
                              "&ub_form=mock")
    try:
        page.wait_for_function(
            "() => !document.getElementById('ub-form-pane').hidden"
            " && document.getElementById('ub-f-label').value",
            timeout=12_000)
        head = page.evaluate(_READ_HEAD)
    finally:
        ctx.close()
    first = _mock()["builds"][0]
    assert head["text"] == f"Edit build: {first['label']}"
    assert first["id"][:6] not in head["text"]
    assert head["label"] == first["label"]
    assert head["fs"] >= 16
    assert head["tIn"] and head["bIn"] and not head["overlap"], head
    assert not head["over"], head
    assert head["bw"] >= 42 and head["bh"] >= 42, head
    assert not errors, errors


def test_fixture_and_test_are_ascii_lf():
    for p in (MOCK, Path(__file__)):
        raw = p.read_bytes()
        assert all(b < 0x80 for b in raw), p
        assert b"\r" not in raw, p
