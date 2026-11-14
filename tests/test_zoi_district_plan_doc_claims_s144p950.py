"""S144-P-950 - the claims in ``docs/ZOI_DISTRICT_ORCHESTRATION_PLAN.md`` are pinned against the tree.

The page is a dated build plan (2026-07-05). Read against the tree (2026-11-14) every wave it dispatches is built, so
its "GREEN-FIELD ... do not exist yet" list read backwards, section 9 called ``RC_ZOI_IDENTITY`` OFF when the code
defaults it ON, and about ninety ``file:line`` cites had drifted. Only ``core/zoi_mia.py`` was never authored (the plan's
decision 1 chose one ``zoi.mia`` producer, ``core/mia_reachability.py``).

Pinned here, every value read from the code and never from the page:
  * the page carries no ``file:NNN`` line cite and no bare ``:NNN`` line reference (4-digit ports are not cites);
  * the Status section exists, names this id and this file;
  * every backticked repo path resolves, apart from ``core/zoi_mia.py`` (named as never built) and the gitignored
    per-host ``config/coach_settings.json``;
  * each BUILT claim in the Status is a real symbol, and the NOT-built claims hold: no ``core/zoi_mia.py``, the macro
    registry is SR-only with empty ``aram`` / ``arena``, ``compute_zoi`` adds ``dmz`` only when a roster is given and
    the state builder passes none, ``RC_ZOI_IDENTITY`` defaults ON.
"""
from __future__ import annotations

import ast
import re

import pytest

from core import (
    district_fusion,
    macro_decision_tree,
    mia_reachability,
    minimap_blob_detect,
    minimap_presence,
    mode_capabilities,
    zoi_capability,
    zoi_field,
    zoi_influence,
)
from tests._repo_walk import REPO_ROOT

_DOC = "docs/ZOI_DISTRICT_ORCHESTRATION_PLAN.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_SELF = "tests/test_zoi_district_plan_doc_claims_s144p950.py"
_NEVER_BUILT = {"core/zoi_mia.py"}
_GITIGNORED = {"config/coach_settings.json"}


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _status() -> str:
    m = re.search(r"^## Status \(.*?\)\n(.*?)^## 1\. ", _TEXT, re.S | re.M)
    assert m, "the page has lost its Status section"
    return " ".join(m.group(1).split())


def test_the_page_carries_no_line_cite():
    hits = re.findall(r"[\w/.-]+\.(?:py|md|js|css|mjs|json|html):\d+", _TEXT)
    assert not hits, f"the page cites file:line (cite by symbol): {hits}"
    # Ports (`:2999`, `:8860`) are 4 digits; a line cite is 1-3 digits, bare or ranged.
    bare = re.findall(r"`:\d{1,3}(?:-\d+)?`", _TEXT) + re.findall(r"\(:\d{1,3}(?:-\d+)?\)", _TEXT)
    assert not bare, f"a bare line reference is back: {bare}"
    assert not re.findall(r"[A-Za-z_]\w*:\d{1,3}-\d{2,4}\b", _TEXT), "a symbol:range cite is back"


def test_the_cite_removal_kept_the_values_that_only_look_like_cites():
    """Ports, a data literal and a call spelling that a `:NNN` / `()` strip would eat."""
    assert "Live Client `:2999` event/state stream" in _TEXT
    assert "DS `:8860` restart" in _TEXT
    assert "`grid_hint {cols:3, rows:3}`" in _TEXT
    assert "(sync `get_obs_frame()`)" in _TEXT
    assert "the `minimap_rect` and `zoi` gates in `_state_builder.py` are `sr/aram/brawl` and `sr/aram`" in _TEXT


def test_the_status_section_names_this_id_and_its_pin():
    heading = re.search(r"^## Status \(.*?\)$", _TEXT, re.M)
    assert heading and "S144-P-950" in heading.group(0)
    assert _SELF in _status()
    assert (REPO_ROOT / _SELF).is_file()


def test_every_backticked_repo_path_resolves():
    paths = set(re.findall(
        r"`((?:core|tools|docs|tests|data|config|coaches|dashboard|modes|vision_server|web|game_reader|"
        r"coach_integration|agents)/[\w./-]+\.(?:py|md|json|js|html))`", _TEXT))
    assert len(paths) >= 30, f"path extraction went vacuous: {sorted(paths)}"
    missing = sorted(p for p in paths if not (REPO_ROOT / p).is_file() and p not in _NEVER_BUILT | _GITIGNORED)
    assert not missing, f"the page names paths that do not exist: {missing}"
    for gone in _NEVER_BUILT:
        assert not (REPO_ROOT / gone).exists(), f"{gone} exists now: the Status says it was never authored"
        assert gone in _status()


def test_wave_1_and_2_modules_and_grids_exist():
    for rel in ("core/minimap_districts.py", "core/mode_capabilities.py", "core/obs_frame_source.py",
                "core/champion_movespeed.py", "core/minimap_presence.py", "core/district_fusion.py",
                "core/macro_context.py", "core/macro_decision_tree.py", "core/minimap_identity.py"):
        assert (REPO_ROOT / rel).is_file(), rel
    for mode in ("sr", "aram", "arena", "brawl", "tft"):
        assert (REPO_ROOT / f"config/minimap_grids/{mode}.json").is_file(), mode
    assert callable(mode_capabilities.has_capability)
    assert callable(minimap_presence.presence_payload) and callable(minimap_presence.current_presence)
    assert callable(district_fusion.fuse_districts)


def test_the_ward_gate_calls_has_capability():
    assert "from core.mode_capabilities import district_config, has_capability" in _read(
        "game_reader/snapshot_normalizer.py")
    assert 'has_capability(game_mode, "has_wards")' in _read("game_reader/snapshot_normalizer.py")
    assert 'has_capability(game_mode, "has_wards")' in _read("coach_integration/_sr_prompt.py")
    assert mode_capabilities.has_capability("SR", "has_wards") is True
    for mode in ("ARAM", "ARENA", "BRAWL", "TFT"):
        assert mode_capabilities.has_capability(mode, "has_wards") is False, mode


def test_the_macro_tree_is_fog_only_sr_v0():
    reg = macro_decision_tree.MACRO_RULE_REGISTRY
    assert set(reg) == {"sr", "aram", "arena"}
    assert len(reg["sr"]) == 2 and reg["aram"] == () and reg["arena"] == ()
    sr_names = " ".join(repr(r) for r in reg["sr"])
    assert "objective" in sr_names.lower() and "gank" in sr_names.lower(), sr_names
    # zoi / districts are accepted and ignored in v0.
    assert "del zoi, districts" in _read("core/macro_decision_tree.py")
    assert "macro_tree_evaluate" in _read("dashboard/_deterministic_coaching.py")


def test_mia_has_one_producer_and_zoi_mia_was_never_authored():
    assert callable(mia_reachability.compute_mia)
    state = _read("dashboard/_state_builder.py")
    assert state.count("from core.mia_reachability import compute_mia") == 1
    assert 'zoi["mia"] = _mia' in state
    assert 'mode_key == "sr"' in state
    assert not (REPO_ROOT / "core" / "zoi_mia.py").exists()
    assert "zoi_mia" not in state


def _state_builder_calls(name: str) -> list[ast.Call]:
    tree = ast.parse(_read("dashboard/_state_builder.py"))
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call)
            and getattr(n.func, "id", getattr(n.func, "attr", None)) == name]


def test_the_state_builder_serves_zoi_for_sr_and_aram_and_passes_no_roster():
    assert 'if minimap_dots and mode_key in ("sr", "aram"):' in _read("dashboard/_state_builder.py")
    assert 'if mode_key in ("sr", "aram", "brawl"):' in _read("dashboard/_state_builder.py")
    calls = _state_builder_calls("compute_zoi")
    assert len(calls) == 1
    assert {k.arg for k in calls[0].keywords} == {"my_level", "game_time_s"}, "roster wiring was flipped"
    assert not calls[0].args[1:], "a positional roster was added"


def test_dmz_is_added_only_when_a_roster_is_given():
    dots = [{"team": "blue", "x_frac": 0.3, "y_frac": 0.4, "px": 10, "confidence": 0.9},
            {"team": "red", "x_frac": 0.7, "y_frac": 0.6, "px": 10, "confidence": 0.9}]
    plain = zoi_influence.compute_zoi(dots, my_level=6, game_time_s=400)
    assert set(plain) == {"bubbles", "demarcation", "map_control"}
    rostered = zoi_influence.compute_zoi(dots, my_level=6, game_time_s=400,
                                         ally_roster=["Ahri"], enemy_roster=["Garen"])
    assert "dmz" in rostered
    assert callable(zoi_field.field_dmz) and callable(zoi_capability.capability_weight)


@pytest.mark.parametrize("value, expected", [(None, True), ("1", True), ("0", False), ("off", False)])
def test_identity_pass_is_default_on(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("RC_ZOI_IDENTITY", raising=False)
    else:
        monkeypatch.setenv("RC_ZOI_IDENTITY", value)
    assert minimap_blob_detect._identity_enabled() is expected
    assert "RC_ZOI_IDENTITY" in _status()


def test_the_overlay_paints_the_zoi_keys_the_status_names():
    js = _read("web/js/panels/minimap_zoi.js")
    for key in ("zoi.districts_fused", "zoi.mia", "zoi.dmz", "champion_dots"):
        assert key in js, key
        short = key.split(".")[-1]
        assert short in _status(), short
