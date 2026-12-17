"""S144-P-973 - the code and file claims in ADR-002 and ADR-008 are pinned against the tree.

``docs/adr/README.md`` sends every session to the ADRs before it re-litigates a choice. Read against the tree
(2026-11-14):

  * ADR-002 said Daemon Slayer "injects a ``top_items`` list into the coaching prompt", ranks "by computed DPS
    contribution" and covers "SR-preview". The prompt carries a ``picks_str`` text line from
    ``coach_integration/archetype_dispatch.dispatch_for_coach``, ranked by the champion's archetype scorer; the
    ``top_items`` name belongs to the adaptation-hint aggregate; the SR coach is the live one in
    ``coach_integration/_coach.py``; an unreachable engine yields ``None`` (prompt says ``unavailable``).
  * ADR-008 named root assets (``js/dashboard.js``, ``js/sim.js``, ``js/ws_client.js``) that no longer exist, a
    ``~30`` panel count, a ``rel:int(mtime)`` hash key (now ``rel:st_mtime_ns:st_size``, ``rel:0:0`` for a
    vanished file) and two commits that do not resolve in this clone.

Pinned here, every fact read from the tree and never from the record: each ADR carries a dated Update naming
S144-P-973 and keeps its original body; the dispatcher, the four coach modes, the scorer map, the engine-down
return, the asset fileset, the hash key and the 4 s poller are asserted against the code.

Not pinned (named so a gap is not read as covered): ADR-002's cost ratio ("10-20x") and ADR-008's measured
millisecond figures.
"""
from __future__ import annotations

import hashlib
import re
import time
from types import SimpleNamespace

from dashboard import _static
from tests._repo_walk import REPO_ROOT

_ADR2 = "docs/adr/ADR-002-ds-before-haiku.md"
_ADR8 = "docs/adr/ADR-008-unified-asset-hash.md"
_ME = "test_adr002_adr008_claims_s144p973.py"
_COACH_FILES = ("coaches/aram_coach.py", "coaches/arena_coach.py", "coaches/brawl_coach.py",
                "coach_integration/_coach.py")
_NOT_DISPATCHED = ("coaches/tft_coach.py", "coaches/champ_select_coach.py", "coaches/sr_coach.py")


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _update(text: str) -> str:
    m = re.search(r"^## Update 2026-11-14 \(S144-P-973\)", text, re.M)
    return text[m.start():] if m else ""


# --- the Updates themselves -------------------------------------------------------------------------------

def test_both_adrs_carry_the_dated_update():
    for rel in (_ADR2, _ADR8):
        upd = _update(_read(rel))
        assert upd, f"{rel} must carry a '## Update 2026-11-14 (S144-P-973)' section"
        assert _ME in upd


def test_original_decisions_are_kept_as_history():
    two = _read(_ADR2).split("## Update 2026-11-14", 1)[0]
    assert "injects a `top_items` list" in two, "the 2026-04 wording stays; the Update corrects it"
    assert "SR-preview" in two
    eight = _read(_ADR8).split("## Update 2026-11-14", 1)[0]
    assert "`rel:int(mtime)`" in eight and "`1aba0da`" in eight
    for name in ("`top_items`", "`picks_str`", "SR (`coach_integration/_coach.py`", "`unavailable`"):
        assert name in _update(_read(_ADR2))
    for name in ("`rel:st_mtime_ns:st_size`", "`rel:0:0`", "`1aba0da`", "time.monotonic()"):
        assert name in _update(_read(_ADR8))


# --- ADR-002 ----------------------------------------------------------------------------------------------

def test_four_modes_call_the_dispatcher_and_prompt_carries_the_ds_line():
    for rel in _COACH_FILES:
        text = _read(rel)
        assert "dispatch_for_coach" in text, rel
        assert "DS top items (" in text, rel
        assert "ranked, own-items-accounted" in text, rel
        assert "top_items" not in text, f"{rel}: top_items is the adaptation-hint aggregate, not the DS injection"


def test_tft_champ_select_and_sr_preview_do_not_call_the_dispatcher():
    for rel in _NOT_DISPATCHED:
        assert "dispatch_for_coach" not in _read(rel), rel
    assert '"top_items"' in _read("coaches/adaptation_hint_champion.py")


def test_scorer_map_is_the_archetype_set_the_update_names():
    from coach_integration import archetype_dispatch as ad
    assert set(ad._UNIT_SUFFIX) == {"dps", "ehp", "hybrid", "ability", "burst", "hps", "onhit"}
    assert set(ad._DISPLAY_LABEL) == set(ad._UNIT_SUFFIX)
    assert hasattr(ad.CoachDispatchResult, "__dataclass_fields__")
    assert "picks_str" in ad.CoachDispatchResult.__dataclass_fields__
    assert "top_items" not in ad.CoachDispatchResult.__dataclass_fields__


def test_engine_down_returns_none_so_the_prompt_says_unavailable(monkeypatch):
    from core import archetype_picks
    from core import daemon_slayer_client as ds
    from coach_integration import archetype_dispatch as ad
    monkeypatch.setattr(archetype_picks, "get_archetype_for", lambda champ: {"primary": "carry"})
    monkeypatch.setattr(ds, "rank_for_primary_archetype", lambda **kw: None)
    es = SimpleNamespace(armor=60.0, mr=40.0, max_hp=2000.0, bonus_hp=300.0, ad_share=0.5, ap_share=0.5)
    out = ad.dispatch_for_coach("Ezreal", mode_engine="ARAM", level=9, item_ids=["3031"], enemy_stats=es)
    assert out is None
    assert ad.dispatch_for_coach("   ", mode_engine="ARAM", level=9, item_ids=[], enemy_stats=es) is None
    for rel in ("coaches/aram_coach.py", "coaches/arena_coach.py", "coaches/brawl_coach.py"):
        assert '_ds_picks_str = "unavailable"' in _read(rel), rel
    assert '_ds_picks_str = "unavailable"' in _read("coach_integration/_coach.py")


def test_rc_facts_still_surfaces_the_ds_health_line():
    assert 'DS server :8860: {ds_status} patch={ds_patch}' in _read("tools/rc_facts.py")


# --- ADR-008 ----------------------------------------------------------------------------------------------

def test_the_named_root_assets_are_gone_and_the_panel_count_passed_60():
    for gone in ("js/dashboard.js", "js/sim.js", "js/ws_client.js"):
        assert not (REPO_ROOT / "web" / gone).exists(), gone
    rels = {rel for rel, _ in _static.asset_fileset()}
    assert "js/main.js" in rels and "index.html" in rels
    assert not rels & {"js/dashboard.js", "js/sim.js", "js/ws_client.js"}
    assert len([r for r in rels if r.startswith("js/panels/")]) > 60  # the Update says "more than sixty"


def test_hash_key_is_mtime_ns_and_size_and_a_vanished_file_is_rel_0_0(tmp_path, monkeypatch):
    real = tmp_path / "a.js"
    real.write_text("x = 1\n", encoding="utf-8", newline="\n")
    st = real.stat()
    monkeypatch.setattr(_static, "asset_fileset",
                        lambda web_root=None: [("a.js", real), ("gone.js", tmp_path / "missing.js")])
    monkeypatch.setattr(_static, "_ASSET_HASH_CACHE", {})
    expected = hashlib.sha1(
        f"a.js:{st.st_mtime_ns}:{st.st_size}|gone.js:0:0".encode(), usedforsecurity=False).hexdigest()[:10]
    assert _static.compute_asset_hash() == expected


def test_a_missing_subtree_contributes_nothing_and_never_raises(tmp_path):
    (tmp_path / "index.html").write_text("<html></html>\n", encoding="utf-8", newline="\n")
    assert [rel for rel, _ in _static.asset_fileset(tmp_path)] == ["index.html"]
    assert _static.asset_fileset(tmp_path / "no_such_web_root") == []


def test_cache_window_is_2s_and_stamped_on_the_monotonic_clock(monkeypatch):
    assert _static._ASSET_HASH_TTL_S == 2.0
    monkeypatch.setattr(_static, "_ASSET_HASH_CACHE", {"hash": "cachedhash", "at": time.monotonic()})
    monkeypatch.setattr(_static, "asset_fileset", lambda web_root=None: (_ for _ in ()).throw(AssertionError))
    assert _static.compute_asset_hash() == "cachedhash"
    assert "time.monotonic()" in _read("dashboard/_static.py")


def test_ui_version_delegates_and_the_page_polls_every_4s():
    routes = _read("dashboard/routes_state.py")
    body = routes.split("def _serve_ui_version", 1)[1].split("\ndef ", 1)[0]
    assert "compute_asset_hash()" in body
    js = _read("web/js/main.js")
    # S144-U-649: the poll reads /api/ui-version through autoReload's
    # bounded reader (a timed-out fetch) instead of a bare fetch.
    assert '_getJsonBounded("/api/ui-version")' in js
    assert "setInterval(check, 4000)" in js
