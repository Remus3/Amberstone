"""RM-2154 (s183): Amberstone desktop-window prototype guards.

- tools/build_amberstone_app_mock.py: the generated preview module is in sync
  with its two real fixtures, and the compliance scrub (no augments, no
  win-rates, own data only) refuses a forbidden key at any depth.
- rc-gep/renderer/: ASCII + LF only, a CSP that forbids every network
  connection, no ad SDK / remote script, the Riot disclaimer verbatim from the
  spec, and the Overwolf Ads slot sized 400x600 (provisional, RM-2154 Q1/Q5) in the desktop rail only.
- The rc-gep node tests for the renderer and the window factory pass (a real
  ES module import, not `node --check`); skipped only where node is absent.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RENDERER = ROOT / "rc-gep" / "renderer"
SPEC = ROOT / "docs" / "AMBERSTONE_PUBLIC_APP.md"
# index.html, app.css, app.js, model.js, favicon.svg, data/mock_data.js
_MIN_RENDERER_FILES = 6
# renderer_model + window node tests measured at 17 on 2026-12-07; floor only.
_MIN_NODE_PASSES = 15

import tools.build_amberstone_app_mock as gen  # noqa: E402


def _sources() -> tuple[dict, dict]:
    return (
        json.loads(gen.COMPBOOK_SRC.read_text(encoding="utf-8")),
        json.loads(gen.POSTGAME_SRC.read_text(encoding="utf-8")),
    )


def test_generated_module_is_in_sync_with_its_fixtures():
    assert gen.OUT.exists(), "run python tools/build_amberstone_app_mock.py"
    assert gen.OUT.read_bytes() == gen.expected_text().encode("ascii")
    assert gen.main(["--check"]) == 0


def test_shaped_mock_keeps_every_non_lobby_comp_and_the_whole_board():
    cb, pg = _sources()
    doc = gen.build_mock(cb, pg)
    # RM-2162 B1: every comp survives except the "lobby" origin rows.
    kept = [c["comp_id"] for c in cb["book"]["comps"] if c.get("origin") != "lobby"]
    assert [c["comp_id"] for c in doc["compbook"]["comps"]] == kept
    assert len(doc["post_game"]["board"]) == len(pg["match"]["board"])
    assert doc["post_game"]["placement"] == pg["match"]["placement"]
    assert doc["post_game"]["queue_label"] == "Normal"
    assert gen.forbidden_keys(doc) == []


def test_public_build_drops_the_lobby_origin_rm2162_b1():
    """2a RULING B1: the first submission ships without "Your lobbies"."""
    cb, pg = _sources()
    # The RC fixture DOES carry lobby rows; only the public shaper drops them.
    assert any(c.get("origin") == "lobby" for c in cb["book"]["comps"])
    doc = gen.build_mock(cb, pg)
    assert all(c["origin"] != "lobby" for c in doc["compbook"]["comps"])
    # A selected comp that was a lobby row must not dangle.
    cb2 = copy.deepcopy(cb)
    lobby_id = next(c["comp_id"] for c in cb2["book"]["comps"] if c.get("origin") == "lobby")
    cb2["book"]["selected_comp_id"] = lobby_id
    shaped = gen.build_mock(cb2, pg)["compbook"]
    assert shaped["selected_comp_id"] in {c["comp_id"] for c in shaped["comps"]}
    # The generated module holds no lobby origin.
    text = gen.expected_text().split("export const MOCK = ", 1)[1]
    assert '"origin": "lobby"' not in text
    # The RC dashboard source (fixture + engine) is unchanged.
    assert any(c.get("origin") == "lobby" for c in _sources()[0]["book"]["comps"])


def test_renderer_model_has_no_lobby_source_filter_or_label_rm2162_b1():
    model = (RENDERER / "model.js").read_text(encoding="utf-8")
    css = (RENDERER / "app.css").read_text(encoding="utf-8")
    app_js = (RENDERER / "app.js").read_text(encoding="utf-8")
    assert "your lobbies" not in app_js.lower()
    for text in (model, css):
        assert "your lobbies" not in text.lower()
        assert not re.search(r"\blobby\s*:", text)
        assert "badge-lobby" not in text
        assert 'id: "lobby"' not in text


def test_scrub_drops_rates_lobby_and_augments_present_in_the_sources():
    cb, pg = _sources()
    # The sources DO carry the fields; the shaping is what removes them.
    assert any("top4_rate" in (c.get("sample") or {}) for c in cb["book"]["comps"])
    assert "lobby" in pg["match"]
    assert "augments" in pg["match"]
    # The data body only: the generated header comment names the ban itself.
    text = gen.expected_text().split("export const MOCK = ", 1)[1]
    for banned in ("top4", "avg_placement", "augment", '"lobby":', "hp_curve", "game_id", "puuid"):
        assert banned not in text, banned


@pytest.mark.parametrize(
    "key",
    ["augments", "god_choice", "win_rate", "winrate", "top4_rate", "lobby", "puuid", "game_id"],
)
def test_build_mock_refuses_a_forbidden_key_at_depth(
    key: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cb, pg = _sources()
    shaped = gen.shape_post_game(pg)
    shaped["board"][0]["nested"] = {key: 1}
    monkeypatch.setattr(gen, "shape_post_game", lambda _resp: copy.deepcopy(shaped))
    with pytest.raises(ValueError, match=re.escape(key)):
        gen.build_mock(cb, pg)


def test_forbidden_keys_does_not_flag_legitimate_names():
    ok = {"duration_s": 1, "lobby_size": 8, "comp_id": "x", "generated": 1, "origin": "lobby"}
    assert gen.forbidden_keys(ok) == []


def _renderer_files() -> list[Path]:
    files = sorted(p for p in RENDERER.rglob("*") if p.is_file())
    assert len(files) >= _MIN_RENDERER_FILES, files
    return files


def test_renderer_and_new_files_are_ascii_and_lf_only():
    extra = [
        ROOT / "rc-gep" / "src" / "window.js",
        ROOT / "rc-gep" / "test" / "window.test.mjs",
        ROOT / "rc-gep" / "test" / "renderer_model.test.mjs",
        ROOT / "tools" / "build_amberstone_app_mock.py",
    ]
    for p in _renderer_files() + extra:
        raw = p.read_bytes()
        assert b"\r" not in raw, p
        bad = re.findall(rb"[^\x09\x0a\x20-\x7e]", raw)
        assert not bad, (p, bad[:5])


def test_csp_forbids_network_and_no_remote_script_or_ad_sdk():
    html = (RENDERER / "index.html").read_text(encoding="ascii")
    m = re.search(r'Content-Security-Policy"\s+content="([^"]+)"', html)
    assert m, "CSP meta missing"
    csp = m.group(1)
    assert "connect-src 'none'" in csp
    assert "script-src 'self'" in csp
    for p in _renderer_files():
        if p.suffix not in {".js", ".html", ".css"}:
            continue
        text = p.read_text(encoding="ascii").lower()
        assert '<script src="http' not in text, p
        for marker in ("owad", "overwolf.windows", "fetch(", "xmlhttprequest", "websocket"):
            assert marker not in text, (p, marker)


# s185 C31b (CodeQL py/redos 130): the old `\s*\+?\s*` between string
# literals let two \s* runs split one whitespace run every possible way, so
# a long run of blanks with no closing ";" backtracked exponentially. With the
# "+" and its trailing blanks one optional group, a whitespace run has exactly
# one parse.
_DISCLAIMER_RE = re.compile(r"RIOT_DISCLAIMER =\s*((?:\"[^\"]*\"\s*(?:\+\s*)?)+);")


def test_disclaimer_regex_is_linear_on_long_whitespace():
    import time

    from tests._timing_budget import fleet_test_guard
    hostile = 'RIOT_DISCLAIMER =""' + ' ""' * 5000 + " " * 20000
    t0 = time.perf_counter()
    assert _DISCLAIMER_RE.search(hostile) is None
    assert time.perf_counter() - t0 < fleet_test_guard.budget(2.0)
    ok = 'RIOT_DISCLAIMER = "a" +\n  "b"   +   "c";'
    m = _DISCLAIMER_RE.search(ok)
    assert m and "".join(re.findall(r"\"([^\"]*)\"", m.group(1))) == "abc"


def test_riot_disclaimer_is_verbatim_from_the_spec():
    spec = SPEC.read_text(encoding="utf-8")
    sec = spec.split("## 5. Riot mandatory disclaimer (verbatim)", 1)[1].split("##", 1)[0]
    want = " ".join(sec.split())
    app_js = (RENDERER / "app.js").read_text(encoding="ascii")
    m = _DISCLAIMER_RE.search(app_js)
    assert m
    got = "".join(re.findall(r"\"([^\"]*)\"", m.group(1)))
    assert got == want


def test_ad_slot_is_400x600_and_lives_in_the_desktop_rail():
    model = (RENDERER / "model.js").read_text(encoding="ascii")
    assert re.search(r"AD_SLOT = Object\.freeze\(\{ width: 400, height: 600 \}\)", model)
    css = (RENDERER / "app.css").read_text(encoding="ascii")
    block = css.split(".ad-slot {", 1)[1].split("}", 1)[0]
    assert "width: 400px" in block
    assert "height: 600px" in block


def test_rc_gep_renderer_and_window_node_tests_pass():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not on PATH")
    proc = subprocess.run(
        [node, "--test", "test/renderer_model.test.mjs", "test/window.test.mjs"],
        cwd=ROOT / "rc-gep",
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out[-3000:]
    m = re.search(r"pass (\d+)", out)
    assert m, out[-1000:]
    assert int(m.group(1)) >= _MIN_NODE_PASSES, out[-1000:]
