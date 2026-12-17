"""Top-level names no test read are gone from their test modules (S144-P-1151).

A per-file scan (every top-level assignment or undecorated helper ``def`` in a
test module whose name occurs once in that file, as a whole token, and that no
other tracked .py file names) found these. No tracked file imports them, so
each module was its own only reader:

- tests/test_start_daemon_slayer_import_guard_s144t523.py ``_never_serve``:
  a serve stub no test passed; an injected serve takes the path that needs no
  server module, so it could not have pinned "never serves" either.
- tests/test_tft_sources_eog_file.py ``_rows``: a sqlite reader no test called.
- tests/test_task_xml_templates_rm723.py ``PLACEHOLDERS``: the leftover check
  reads the ``LEFTOVER`` pattern and ``_render`` spells the three tokens.
- tests/test_csv_build_chooser_part3_item240.py ``CHAMP_SELECT_CSS``: its one
  reader went with the push toggles' move to Settings (3cb88f40b2).
- tests/test_data_viz_tier_y07.py ``PANELS``, tests/test_build_insights_skill_tab_dom.py
  ``VIEW_ID``, tests/test_sibling_sweep_main_slot_rm789.py ``_Z`` and
  tests/test_pre_release_name_scrub_doc_claims_s144p934.py ``_FLAT``: never
  read in any commit of their file.

S144-P-1154 adds six more from the same scan, none read in any commit of its
file except ``_REPO`` in tests/test_ds_log_file_handler_rm2092.py, whose two
readers became ``runtime_paths.state_root()`` at acd5619d60 (s185 C47);
its ``Path`` import goes with it:
tests/test_item_hydra_active_burst_r113.py ``_STRIDE_SR`` (Stridebreaker 6631
is still pinned through ``_HYDRA_080_IDS``), tests/test_tls_noverify_census_s144p313.py
``_LOCAL``, tests/test_loop_controller_code_reload.py ``_REPO``,
tests/test_last_match_by_ts.py ``ROOT`` and
tests/snapshot_panels/test_overlay_widget_fixed_size.py ``VW`` (the render test
checks the viewport bottom and a fixed width, never the 1920 right edge).
tests/test_mia_reachability.py ``EXTENT`` was the same shape but marked a weak
guard, as ``_JOKE_NAMES`` did: the ring math is checked at abs=0.01, so a
producer extent of 15000 still passed. It stays, now read by a pin on both
producers' ``_SR_MAP_EXTENT``, so its row has no dead name.

S144-P-1153 (tests/ half) adds the repo-root ``ROOT`` of eight
tests/snapshot_panels render modules, bound once and never read in any commit
of its file (the pages load through the conftest server, never a path):
test_auto_accept_save_truth_rm1222, test_build_insights_review_r30,
test_champ_select_review_r30, test_home_companion_view,
test_overlay_draft_elo_visible (its ``Path`` import goes with it),
test_replay_review_r30, test_settings_client_reorg and test_settings_view.

S144-P-1153 (DS-test half) adds nine agents/daemon_slayer/tests modules, each
dead name bound once and never read in any commit of its file: item ids
``BOTRK`` (p1l22), ``_KRAKEN`` (rm42 extra shot), ``_ECLIPSE`` (r129),
``_SHIELDBOW`` (r60), ``LICH_BANE`` (lightshield strike), ``ICEBORN_GAUNTLET``
and ``SHEEN`` (spellblade burst), ``BAMIS`` (strongest wins), and
``_ALLY_SRC`` (s144d378; every ally-grant check reads the docstring). In
test_per_spell_cc_registry_wave9 ``WAVE_EIGHT_AUGMENTED_CHAMPS`` was the
``EXTENT`` shape: its comment said all three are wave-1 champions and nothing
checked it. It stays, now read by a test that they are wave-1 keys still in
the registry, so its row has no dead name.

S144-P-1155 adds three more agents/daemon_slayer/tests modules:
test_unique_passive_dedup_flip_rm187 ``TRINITY`` (never read in any commit;
its Sheen-tie note stays as a comment), test_conditional_block_index_s232_saturation
``_snap`` (a cache-reset loader never called in any commit; the ``ult_rates``,
``reset_form_index_cache`` and ``DataSnapshot`` imports only it used go with
it), and test_passive_text_ddragon_sync_rm804 ``_HUBRIS_IDS``, read once by
the Eminence-follows-Meraki loop until RM-808 (a) moved the SR row to the
CommunityDragon data and that loop spelled its two ids instead.

The pin parses each module (no import, so no side effects) and checks that
each dead name is no longer bound at top level and no longer a whole token in
its file, while the names the tests do read stay bound and read.
"""
from __future__ import annotations

import ast
import re

from tests._repo_walk import REPO_ROOT

# module -> (dead names, names that must stay bound at top level and be read)
_CASES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "tests/test_start_daemon_slayer_import_guard_s144t523.py": (("_never_serve",), ("SDS", "_free_handoff")),
    "tests/test_tft_sources_eog_file.py": (("_rows",), ("SALT", "LOCAL_PLAYER_ID")),
    "tests/test_task_xml_templates_rm723.py": (("PLACEHOLDERS",), ("LEFTOVER", "KNOWN_TASK_XMLS")),
    "tests/test_csv_build_chooser_part3_item240.py": (("CHAMP_SELECT_CSS",), ("CHAMP_SELECT_JS", "MOCK_SR")),
    "tests/test_data_viz_tier_y07.py": (("PANELS",), ("WEB", "TOKENS")),
    "tests/test_build_insights_skill_tab_dom.py": (("VIEW_ID",), ("PANEL_JS", "SKILL_MOCK")),
    "tests/test_sibling_sweep_main_slot_rm789.py": (("_Z",), ("_D", "_MAIN_LEAF")),
    "tests/test_pre_release_name_scrub_doc_claims_s144p934.py": (("_FLAT",), ("_HEAD", "_STATUS")),
    # S144-P-1154
    "tests/test_item_hydra_active_burst_r113.py": (("_STRIDE_SR",), ("_RAVENOUS_SR", "_PROFANE_SR")),
    "tests/test_tls_noverify_census_s144p313.py": (("_LOCAL",), ("_CENSUS", "_LOOPBACK_HOSTS")),
    "tests/test_ds_log_file_handler_rm2092.py": (("_REPO", "Path"), ("_DS_LOGGER", "_ds_file_handlers")),
    "tests/test_loop_controller_code_reload.py": (("_REPO",), ("_fake_src",)),
    "tests/test_last_match_by_ts.py": (("ROOT",), ("_make_db",)),
    "tests/snapshot_panels/test_overlay_widget_fixed_size.py": (("VW",), ("VH",)),
    "tests/test_mia_reachability.py": ((), ("EXTENT", "_track")),
    # S144-P-1153 (tests/ half)
    "tests/snapshot_panels/test_auto_accept_save_truth_rm1222.py": (("ROOT",), ("_TOAST", "_open")),
    "tests/snapshot_panels/test_build_insights_review_r30.py": (("ROOT",), ("_open_bi",)),
    "tests/snapshot_panels/test_champ_select_review_r30.py": (("ROOT",), ("SCREENSHOTS", "_open")),
    "tests/snapshot_panels/test_home_companion_view.py": (("ROOT",), ("SCREENSHOTS", "_track_count")),
    "tests/snapshot_panels/test_overlay_draft_elo_visible.py": (("ROOT", "Path"), ("CHIP", "BUILD_PANE")),
    "tests/snapshot_panels/test_replay_review_r30.py": (("ROOT",), ("_SNAP_MINUTES", "_open_replay")),
    "tests/snapshot_panels/test_settings_client_reorg.py": (("ROOT",), ("SCREENSHOTS", "_open_settings")),
    "tests/snapshot_panels/test_settings_view.py": (("ROOT",), ("SCREENSHOTS", "_open_settings")),
    # S144-P-1153 (DS-test half)
    "agents/daemon_slayer/tests/test_ability_item_proc_p1l22.py": (("BOTRK",), ("MALIGNANCE", "WITS_END")),
    "agents/daemon_slayer/tests/test_extra_shot_procs_rm42.py": (("_KRAKEN",), ("DEPTH", "_dps")),
    "agents/daemon_slayer/tests/test_fimbulwinter_shield_r129.py": (("_ECLIPSE",), ("_SERAPHS", "_KAENIC")),
    "agents/daemon_slayer/tests/test_hsp_amp_r60.py": (("_SHIELDBOW",), ("_REDEMPTION", "_STERAKS")),
    "agents/daemon_slayer/tests/test_lightshield_strike_burst.py": (("LICH_BANE",), ("SUNDERED_SKY", "TRINITY_FORCE")),
    "agents/daemon_slayer/tests/test_spellblade_burst.py": (("ICEBORN_GAUNTLET", "SHEEN"),
                                                            ("TRINITY_FORCE", "LICH_BANE")),
    "agents/daemon_slayer/tests/test_unique_passive_strongest_wins.py": (("BAMIS",), ("SUNFIRE", "HOLLOW_RADIANCE")),
    "agents/daemon_slayer/tests/test_item_resist_ally_grant_live_text_s144d378.py": (("_ALLY_SRC",),
                                                                                     ("_ALLY_DOC", "_RESIST_SRC")),
    "agents/daemon_slayer/tests/test_per_spell_cc_registry_wave9.py": ((), ("WAVE_EIGHT_AUGMENTED_CHAMPS",
                                                                            "WAVE_ONE_KEYS")),
    # S144-P-1155
    "agents/daemon_slayer/tests/test_unique_passive_dedup_flip_rm187.py": (("TRINITY",),
                                                                          ("SHEEN", "DIVINE_SUNDERER")),
    "agents/daemon_slayer/tests/test_conditional_block_index_s232_saturation.py": (
        ("_snap", "ult_rates", "reset_form_index_cache", "DataSnapshot"),
        ("_SHIPPED_CONDITIONALS", "_DS_DIR")),
    "agents/daemon_slayer/tests/test_passive_text_ddragon_sync_rm804.py": (("_HUBRIS_IDS",),
                                                                          ("UNMODELED_DEFENSIVE_ONLY", "_TAG")),
}


def _top_level_names(src: str) -> set[str]:
    names: set[str] = set()
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
    return names


def _token_count(name: str, src: str) -> int:
    return len(re.findall(rf"(?<![A-Za-z0-9_]){name}(?![A-Za-z0-9_])", src))


def _src(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def test_dead_names_are_not_bound():
    for rel, (dead, _keep) in _CASES.items():
        bound = _top_level_names(_src(rel))
        assert not (set(dead) & bound), (rel, sorted(set(dead) & bound))


def test_dead_names_are_not_named_in_their_file():
    offenders = [f"{rel}: {n}" for rel, (dead, _keep) in _CASES.items()
                 for n in dead if _token_count(n, _src(rel))]
    assert not offenders, offenders


def test_the_names_the_tests_read_stay():
    for rel, (_dead, keep) in _CASES.items():
        src = _src(rel)
        bound = _top_level_names(src)
        assert set(keep) <= bound, (rel, sorted(set(keep) - bound))
        # Each kept name is read, not only bound: at least one more occurrence.
        unread = [n for n in keep if _token_count(n, src) < 2]
        assert not unread, (rel, unread)


def test_the_scan_sees_a_dead_name():
    """Positive control: the same reading flags a bound, once-named name or helper."""
    src = "LIVE = 1\nTIP = 2\ndef _helper():\n    return LIVE\n"
    assert {"TIP", "_helper"} <= _top_level_names(src)
    assert _token_count("TIP", src) == 1
    assert _token_count("_helper", src) == 1
    assert _token_count("TIP", "x = TIPS + _TIP + TIP_X\n") == 0
