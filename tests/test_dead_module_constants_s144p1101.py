"""Module names nothing read are gone (S144-P-1101, S144-P-1102, S144-P-1128, S144-P-1178, S144-P-1179, S144-P-1180, S144-P-1181, S144-P-1183, S144-P-1184, S144-P-1185, S144-P-1187, S144-P-1188, S144-P-1190, S144-P-1192, S144-P-1195, S144-P-1196, S144-P-1197, S144-P-1198, S144-P-1199, S144-P-1211, S144-P-1212, S144-P-1216, S144-P-1220, S144-P-1221, S144-P-1232).

A tree scan (every top-level UPPER_CASE assignment in production .py whose
name occurs once across every tracked text file) named them. Each was its
own only occurrence, so no import, attribute read, string or doc reached it:

- tools/atlas_fonts.py ``FONT_MIME`` / ``FONT_FORMAT``: added for the atlas
  generator; cd4f6ecdcf reverted the generator and left both behind.
- tools/moon_sync_poller.py ``BASE_SECONDS``: never read since ec90ff1297;
  the base rate is ``TIERS[0][1]``.
- ops/loop/repo_review.py ``CLASS_IDS``: never read since 9cad9f2bf3; every
  reader iterates ``CLASSES``.
- ops/loop/drain_waves_2_3.py ``RUNS_NEEDED``: a hard-coded 10 that
  d5f71e241c replaced with ``runs_needed(waves)``.

Two more joined in S144-P-1102, each never read since the commit that added
it (its only occurrence in that commit's diff was the assignment):

- tools/moon_sync_poller.py ``DEFAULT_PARTICIPANTS``: added in b6af97dfeb as
  an import-time ``_load_participants()`` snapshot; every reader
  (``code_for`` and the two status builders) calls ``_load_participants()``
  itself, so the snapshot only cost a config read at import.
- lib/game_data/fetch.py ``USER_AGENT_NOTE``: added in c0a8032ec4 and never
  sent; the header the pipeline sends is lib/http/client.py ``USER_AGENT``.

Three more joined in S144-P-1128, found by the same scan:

- lcu/lcu_rune_writer.py ``_SPELL_HEAL``: in the summoner-spell id table
  since the initial commit, where it was already its only occurrence; the
  spell picker returns Flash with Exhaust / Mark / Ignite / Teleport only.
- tools/gated_g413_pulse_ration.py ``ONE_SHOT``: ``expected_pulse`` read it
  until 72ec2d98d0 rewrote the rule as explicit ``spike`` / ``choices``
  branches and left the tuple behind.
- tools/gated_g601_shell_fresh.py ``INCOMPLETE_VERDICTS``: added in
  1218c2ad05 as its only occurrence; ``exit_code`` returns 1 for every
  verdict that is neither ``PASS`` nor in ``FAIL_VERDICTS``, and the module
  docstring names the incomplete set.

Two more joined in S144-P-1178, each its own only occurrence across every
tracked text file since the commit that added it (``git log -S`` names that
commit alone):

- agents/daemon_slayer/_ability_wiki_damage_registry.py ``_WIKI_HOST``:
  added in a4d6862ea3 beside ``_FETCHED`` and never read; ``WIKI_SOURCES``
  rows carry page titles and ``_FETCHED`` only, and the module docstring
  names the host through the extractor's own ``WIKI_HOST`` / ``WIKI_API``.
- docs/_rescore/tally.py ``dist_table``: added in 38a78764d5 and never
  called; ``main`` counts each field with ``Counter`` directly. A function,
  not a constant: a scan of top-level private and public defs whose name is
  its own only token found it.

One more joined in S144-P-1179, from a scan of top-level defs whose every
non-test occurrence is their own ``def`` line (a test that calls a name is
not a consumer of it):

- tools/gated_vision_pillow.py ``find_listener``: added in e3b830e5da with
  ``find_listeners`` and never called outside tests/test_gated_vision_pillow.py
  (``git log -S`` names that commit alone). ``read_process`` and
  tools/gated_tls_2999_probe.py call ``find_listeners`` and read its list, so
  two listeners report as ``listener_pids`` instead of collapsing to None.

One more joined in S144-P-1180, from the same scan:

- tools/gated_lx02_payload_check.py ``fixture_horde_keys``: added in
  16b8e9ee9a with ``fixture_horde_event`` and never called outside
  tests/test_gated_lx02_payload_check.py (``git log -S`` names that commit
  alone). ``check`` calls ``fixture_horde_event`` and reads the event's keys
  itself, and the test pins the fixture's key set through that function.

One more joined in S144-P-1181, from the same scan:

- core/safe_coach_output.py ``coach_status_text``: added in b88e09eabd as a
  pure helper beside ``classify_coach_error`` and never called outside
  tests/test_safe_coach_output_true_audit_s144.py (``git log -S`` names that
  commit alone). ``_degrade`` classifies once and builds the same
  ``(<Mode> coach paused - <reason>)`` line itself, because it also needs
  the reason alone to decide whether the log carries a traceback; the test
  pins the line's shape through the decorator.

One more joined in S144-P-1183, from the same scan:

- core/draft_elo.py ``draft_winrate``: added in 367ca76393 with the module
  as a one-shot ``rating_to_winrate(team_score(...))`` and never called
  outside tests/test_draft_elo.py and tests/test_draft_elo_hardening_s144t582.py
  (``git log -S`` names that commit and the S144-T-582 hardening alone).
  dashboard/routes_draft_elo.py, the module's only scoring consumer, calls
  ``team_score`` and ``rating_to_winrate`` itself because it also returns
  the team rating; the tests pin that composition instead.

One more joined in S144-P-1184, from the same scan:

- tools/aram_raw_replay.py ``replay_one``: added in 196349ae2c as a
  one-record ``CoachOutput.from_fields(parse_fields(...))`` and never called
  outside tests/test_aram_raw_replay.py (``git log -S`` names that commit
  alone). ``replay``, the tool's only consumer of the parse chain, calls
  ``parse_fields`` and ``CoachOutput.from_fields`` itself because it also
  buckets the raw fields; the test pins that chain directly instead.

One more joined in S144-P-1185, from the same scan:

- agents/_minimap_bbox.py ``supported_modes``: added in e660ac623a with the
  FU01 resolver as ``tuple(_HARDCODED_FALLBACK)`` and never called outside
  tests/fu01_minimap/test_minimap_bbox.py (``git log -S`` under agents/ and
  tests/ names that commit as the module's only one; the later hits are
  dashboard routes of the same name). The /api/minimap-crop route in
  agents/_supervisor_http.py calls ``resolve`` and answers 404 on None, and
  ``resolve`` reads ``_HARDCODED_FALLBACK`` itself; the test pins that
  table's keys instead.

One more joined in S144-P-1187, from the same scan:

- core/lead_projection.py ``level_curve_modes``: added in 332994f3c9 (the
  RM-158 residual per-mode levelling curve) as ``tuple(_LEVEL_CURVE)`` and
  never called outside tests/test_lead_projection_level_curve.py (``git log
  -S`` names that commit and its follow-up 7336f0bb17, both of which only
  added test calls). Production asks ``level_curve_is_registered`` (the
  refusal gate) and ``level_curve`` (the fail-soft read), and both read
  ``_LEVEL_CURVE`` themselves; the test iterates that table instead.

One more joined in S144-P-1188, from the same scan:

- tools/desktop_e2e/harness.py ``default_venv_dir``: added in c8ca88b512
  with the harness (ADR-019) and never called outside
  tests/test_desktop_e2e_rails.py (``git log -S`` names that commit alone).
  No code locates the tools venv: ADR-019, tools/desktop_e2e/backend.py
  and requirements-tools.txt name ``<sidecar>/RC/Tools/desktop_e2e_venv``
  for the operator, who runs the venv's own python. Its private name
  constant left the module with it; that check is module-local, because
  tools/build_icons.py binds a ``VENV_NAME`` of its own.

One more joined in S144-P-1190, from the same scan:

- core/runtime_paths.py ``is_relocated``: added in 85807f02b6 with the WA9
  resolver (s185 C45a) and never called outside
  tests/test_wa9_runtime_state_root_s185c45a.py (``git log -S`` names that
  commit alone). No code asks whether state moved: callers ask for a
  path (``state_root``, ``state_path``, ``runtime_dir``), the module's own
  ``state_root`` and ``resolve_for_profile`` read ``state_root_override``
  directly, and the by-path loaders (ops/launcher/service_host.py,
  ops/rc_transactional_deploy.py, tools/liveclient_relay.py) reach other
  names.

Two more joined in S144-P-1192, from the same scan:

- core/skins.py ``skin_count`` / ``skin_name``: added in 6742eb9e04 with the
  s156 skins reader and never called outside tests/test_skins_s156.py
  (``git log -S`` names that commit alone). dashboard/routes_skins.py, the
  only consumer of the module, reads ``skins_for`` and ``chromas_for`` and
  counts the non-default rows of the list it already holds, so a skin count
  or a skin name reaches a reader through the ``/api/skins`` payload
  (``count``, ``skins[].name``), never through these helpers.

One more joined in S144-P-1195, from the S144-P-1194 scan list:

- core/recycle_bin.py ``parse_index_file``: added in bd430e6433 with the
  RM-640 checked Recycle Bin and never called outside tests/test_recycle_bin.py
  and tests/test_recycle_bin_true_audit.py (``git log -S`` names that commit
  and e99ffb3d41, which only added the true-audit test's two calls). It was
  a wrapper returning element 0 of ``parse_index_record`` from the day it
  landed; the module's only reader of a ``$I`` record, ``index_dirs_contain``,
  calls ``parse_index_record`` itself because it needs the deletion time too.

One more joined in S144-P-1196, from the same scan list:

- core/tft_stage_gate.py ``parse_stage_round``: added with the RM-615 gate
  (``git log -S`` names only the RM-615 gate commits) and never called
  outside tests/test_tft_stage_gate_rm615.py. Production reads a stage as
  integers: tft/tft_live_analysis.py feeds ``StageGate.observe`` and
  ``pace_floor_from_table``, and the gate judges a read with ``ordinal`` /
  ``stage_round_of``; no caller ever held a "3-2" label to parse.

One more joined in S144-P-1197, from a scan of top-level defs whose every
non-test occurrence is their own ``def`` line:

- tools/ci_watchdog.py ``escalation_body``: added in 5a1b64c05f (item 204)
  as the ``body=`` of the ``core.bridge.send`` escalation envelope, its only
  caller. 558552a2f9 (ADR-012) removed that send with the bridge and kept the
  function as a "structured escalation payload" nothing built; it was never
  called again outside tests/test_ci_watchdog.py (``git log -S`` names those
  two commits alone). ``send_escalation`` records an escalation through
  ``write_escalation`` (the local ESCALATION.md), and the test pins that
  file instead.

One more joined in S144-P-1198, from the single-occurrence scan above:

- core/self_cast_log.py ``EXCLUDED_RESOURCES``: added in 0fcefa9a17 (RM-606)
  as a review list of the resource types the log refuses, and never read
  (``git log -S`` names that commit alone); its own comment said every type
  outside ``TRACKED_RESOURCES`` is refused whether or not it is listed. It
  had drifted:
  the 16.24.1 DS ability data the module reads (``_load_all_costs``) names
  CURRENT_HEALTH, HEALTH, MAXIMUM_HEALTH, CHARGE, GRIT and MANA_PER_SECOND,
  none of them listed. ``is_tracked_resource`` is the rule, and
  tests/test_self_cast_log.py now checks it against every resource value in
  that data.

One more joined in S144-P-1199, from the def-line-only scan above:

- tools/rc_facts.py ``_read_hook_payload``: added in 52c2498a10 as the
  hook's stdin reader; within the hour 11b0b2ced1 added
  ``_read_hook_payload_with_reason`` beside it, and ``main`` has called that
  one ever since, because an empty payload has to say WHY (``none`` /
  ``tty`` / ``empty`` / ``notdict`` / ``error``) for the invocation log to
  tell a missing stdin from a bad one. Only
  tests/test_hook_invocation_log.py called the old reader after that; its
  three cases now run against ``_read_hook_payload_with_reason``.

Three more joined in S144-P-1211, from the def-line-only scan above:

- core/obj_participation.py ``_herald_from_challenges``,
  ``_void_from_challenges`` and ``_turret_from_challenges``: one-key slices
  of ``_challenges_objectives``, kept "for backward compatibility with any
  external caller" when item 135 moved the module onto the one-parse tuple
  reader. No caller outside tests/test_obj_participation.py ever imported
  them: ``compute_obj_participation`` and
  core/precomputed_replay_narrative.py both unpack the tuple. The fail-soft
  cases now run against the tuple's herald and void slots, and a case pins
  the slot order both callers unpack. The dated history docs still name all
  three, so they are pinned unbound in their module and absent from every
  tracked .py file, not from every tracked text file.

One more joined in S144-P-1212, from the def-line-only scan above:

- core/aram_item_interaction.py ``comp_shape``: added in 06d43a78f2 with the
  RM-111 aggregator as an ids-to-shape helper and never called outside
  tests/test_aram_item_interaction_context.py and
  tests/test_aram_item_interaction_audit_s144.py (``git log -S`` names that
  commit alone). ``_match_observations`` resolves the names through
  ``_team_names`` and calls ``shape_from_factors(compute_factors(names))``
  itself, because an enemy team with no known champion must read as None,
  not as the invented ``mixed/fl_none`` bucket the helper returned; the
  live reader core/aram_item_interaction_context.py resolves display names
  through its own ``_display_names``. The id-parsing cases now run against
  ``_team_names``.

One more joined in S144-P-1216, from the def-line-only scan above:

- tools/regen_arena_laning_table.py ``shipped_roster``: ``main`` called it
  as ``shipped_roster(args.patch) or <snapshot roster>`` until 6dd9b27d58
  inlined the read, because an unreadable shipped table (a git-LFS pointer
  stub, a truncated write) must print why the roster falls back to the
  snapshot while an absent one stays quiet, and a parsed full table is
  dropped before the sweep. Only
  tests/test_regen_arena_laning_table_true_audit_s144t1383.py called it
  since; ``main``'s roster block is pinned there through ``--in-place`` and
  ``--dry-run`` runs over a fake generator.

One more joined in S144-P-1220, from the def-line-only scan above:

- tools/truth_gate.py ``refused_head``: added in 994e2fa6c8 (RM-757) as a
  one-line view of ``launch_argv(argv)[1]`` and never called outside
  tests/test_truth_gate.py and tests/test_truth_gate_head_hardening_rm775.py
  (``git log -S`` names that commit alone). ``run_suite_fresh`` calls
  ``launch_argv`` itself, because it launches the rewritten argv as well as
  reading the refused head; the tests now read the head through
  ``launch_argv``, the function that decides it.

One more joined in S144-P-1221, from the def-line-only scan above:

- agents/daemon_slayer/augments.py ``list_augments_by_rarity``: added in
  c306f56d48 (DS Phase 6, Arena augments) and never called outside
  agents/daemon_slayer/tests/test_augments.py (``git log -S`` names that
  commit alone; no route, scorer, MCP tool or gitignored script reads it).
  Every engine reader resolves augments one at a time through
  ``resolve_augment`` / ``Augment.from_record``; the test now splits the
  snapshot's arena augments by their ``rarity`` field itself, the data
  property it checks.

Two more joined in S144-P-1232, module-local because docs/LEDGER.md (history)
names both; the def-line-only scan above found ``_load_balance_grid_map`` and
its twin by the same shape:

- core/aram_balance_context.py ``_load_balance_map`` and
  ``_load_balance_grid_map``: until be9ed6532b each fed the import-time
  ``_BALANCE_MAP`` / ``_BALANCE_GRID_MAP`` assignment. That commit moved the
  build onto ``_build_maps`` (one ``_read_champion_data`` read, then
  ``_balance_from`` / ``_grid_from`` / ``_aliases_from``) and the patch-flip
  rebuild in ``_current_maps``, and re-added both loaders as two-line wrappers
  that nothing outside tests called. Their per-map docstrings moved onto
  ``_balance_from`` and ``_grid_from``; the tests drive ``_build_maps``, the
  path the module really runs, and the RM-291A probe names its two sites
  ``_build_maps (champions.json)`` and ``_build_maps (current.txt)``.

The pin parses each module (no import, so no side effects) and checks that
the name is no longer bound at top level while its authority stays, and that
no other tracked text file names it as a whole token.

S144-P-1346: the tracked text is about 800 MB and a regex search per dead
name over all of it took 263 s, so a scan runs the regex only for a name the
text holds at all (a plain substring check, about 6 s for the same tree).
"""
from __future__ import annotations

import ast
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests._repo_walk import REPO_ROOT, tracked_relpaths

_THIS = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()

# module -> (dead names, names that must stay bound at top level)
_CASES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "tools/atlas_fonts.py": (("FONT_MIME", "FONT_FORMAT"), ("UNMODIFIED_RFN_FONTS",)),
    "tools/moon_sync_poller.py": (
        ("BASE_SECONDS", "DEFAULT_PARTICIPANTS"),
        ("TIERS", "TICK_SECONDS", "DEFAULT_REPOS", "_load_participants", "code_for"),
    ),
    "ops/loop/repo_review.py": (("CLASS_IDS",), ("CLASSES",)),
    "ops/loop/drain_waves_2_3.py": (("RUNS_NEEDED",), ("runs_needed", "RUNS_RESERVE")),
    "lib/game_data/fetch.py": (("USER_AGENT_NOTE",), ("fetch", "live_client")),
    "lib/http/client.py": ((), ("USER_AGENT",)),
    "lcu/lcu_rune_writer.py": (
        ("_SPELL_HEAL",),
        ("_SPELL_FLASH", "_SPELL_SNOWBALL", "_SPELL_EXHAUST", "_SPELL_TELEPORT", "_SPELL_IGNITE"),
    ),
    "tools/gated_g413_pulse_ration.py": (("ONE_SHOT",), ("CUE_TIER", "PRIORITY", "expected_pulse")),
    "tools/gated_g601_shell_fresh.py": (("INCOMPLETE_VERDICTS",), ("PASS", "FAIL_VERDICTS", "exit_code")),
    "agents/daemon_slayer/_ability_wiki_damage_registry.py": (
        ("_WIKI_HOST",),
        ("_FETCHED", "WIKI_SOURCES", "WIKI_ABILITY_DAMAGE_CHAMPIONS"),
    ),
    "docs/_rescore/tally.py": (("dist_table",), ("parse_rows", "pct", "main")),
    "tools/gated_vision_pillow.py": (("find_listener",), ("find_listeners", "read_process")),
    "tools/gated_lx02_payload_check.py": (("fixture_horde_keys",), ("fixture_horde_event", "check", "FIXTURE")),
    "core/safe_coach_output.py": (
        ("coach_status_text",),
        ("classify_coach_error", "_degrade", "safe_coach_output"),
    ),
    "core/draft_elo.py": (("draft_winrate",), ("team_score", "rating_to_winrate", "winrate_to_rating", "DraftSide")),
    "tools/aram_raw_replay.py": (("replay_one",), ("replay", "iter_raw_records", "RawRecord", "ReplayReport")),
    "agents/_minimap_bbox.py": (
        ("supported_modes",),
        ("resolve", "load_persisted", "parse_http_override", "_HARDCODED_FALLBACK"),
    ),
    "core/lead_projection.py": (
        ("level_curve_modes",),
        ("level_curve", "level_curve_is_registered", "_LEVEL_CURVE", "level_benchmark", "minutes_for_level"),
    ),
    "tools/desktop_e2e/harness.py": (
        ("default_venv_dir",),
        ("default_evidence_root", "_scratch_root", "new_run_id", "Harness"),
    ),
    "core/runtime_paths.py": (
        ("is_relocated",),
        ("state_root_override", "state_root", "install_root", "state_path"),
    ),
    "core/skins.py": (
        ("skin_count", "skin_name"),
        ("skins_for", "chromas_for", "selected_skin_from_lcu", "refresh_cdragon_cache", "_NAME_RE"),
    ),
    "core/recycle_bin.py": (
        ("parse_index_file",),
        ("parse_index_record", "_index_path", "index_dirs_contain", "recycle_checked"),
    ),
    "core/tft_stage_gate.py": (
        ("parse_stage_round",),
        ("ordinal", "stage_round_of", "pace_floor_from_table", "StageGate"),
    ),
    "tools/ci_watchdog.py": (
        ("escalation_body",),
        ("send_escalation", "write_escalation", "ESCALATION", "REPO"),
    ),
    "core/self_cast_log.py": (
        ("EXCLUDED_RESOURCES",),
        ("TRACKED_RESOURCES", "is_tracked_resource", "SelfCastDetector", "match_slot"),
    ),
    "tools/rc_facts.py": (
        ("_read_hook_payload",),
        ("_read_hook_payload_with_reason", "_hook_source", "record_invocation", "main"),
    ),
    "core/obj_participation.py": ((), ("_challenges_objectives", "_coerce_float", "compute_obj_participation")),
    "core/aram_balance_context.py": (
        (),
        ("_read_champion_data", "_balance_from", "_grid_from", "_build_maps", "_current_maps"),
    ),
    "core/aram_item_interaction.py": (
        ("comp_shape",),
        ("shape_from_factors", "_team_names", "champion_names_by_id", "_match_observations"),
    ),
    "tools/regen_arena_laning_table.py": (
        ("shipped_roster",),
        ("read_table", "table_path", "covered_pairs", "main"),
    ),
    "tools/truth_gate.py": (
        ("refused_head",),
        ("launch_argv", "_resolve_head", "run_suite_fresh"),
    ),
    "agents/daemon_slayer/augments.py": (
        ("list_augments_by_rarity",),
        ("Augment", "resolve_augment", "compute_augment_stats", "RARITY_SILVER", "RARITY_HERO"),
    ),
}
# module -> names gone from that module only (another module binds the same
# name for its own use, or a dated history doc still names it, so the
# whole-tree token scan does not cover them)
_MODULE_LOCAL_DEAD: dict[str, tuple[str, ...]] = {
    "tools/desktop_e2e/harness.py": ("VENV_NAME",),
    "core/obj_participation.py": (
        "_herald_from_challenges",
        "_void_from_challenges",
        "_turret_from_challenges",
    ),
    "core/aram_balance_context.py": ("_load_balance_map", "_load_balance_grid_map"),
}
# Module-local dead names no tracked .py file may name (the history docs that
# record their removal are text, not code).
_PY_DEAD = _MODULE_LOCAL_DEAD["core/obj_participation.py"] + _MODULE_LOCAL_DEAD["core/aram_balance_context.py"]
_DEAD = tuple(n for dead, _keep in _CASES.values() for n in dead)


def _top_level_names(rel: str) -> set[str]:
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
    return names


def _whole_tokens(names: tuple[str, ...], text: str) -> list[str]:
    # The substring check first: it decides nearly every file, and the regex
    # alone is over 40 times slower on the tracked tree (S144-P-1346).
    return [n for n in names if n in text and re.search(rf"(?<![A-Za-z0-9_]){n}(?![A-Za-z0-9_])", text)]


def _token_hits(text: str) -> list[str]:
    return _whole_tokens(_DEAD, text)


def _text_offenders(root: Path, rels: list[str]) -> list[str]:
    offenders = []
    for rel in sorted(rels):
        try:
            data = (root / rel).read_bytes()
        except OSError:
            continue
        if b"\0" in data[:4096]:
            continue
        offenders.extend(f"{rel}: {n}" for n in _token_hits(data.decode("utf-8", "replace")))
    return offenders


def test_dead_constants_are_not_bound():
    for rel, (dead, _keep) in _CASES.items():
        bound = _top_level_names(rel)
        assert not (set(dead) & bound), (rel, sorted(set(dead) & bound))
    for rel, dead in _MODULE_LOCAL_DEAD.items():
        bound = _top_level_names(rel)
        assert not (set(dead) & bound), (rel, sorted(set(dead) & bound))


def test_the_authorities_stay():
    for rel, (_dead, keep) in _CASES.items():
        bound = _top_level_names(rel)
        assert set(keep) <= bound, (rel, sorted(set(keep) - bound))


def test_no_tracked_text_names_a_dead_constant():
    tracked = tracked_relpaths()
    assert tracked is not None, "git ls-files failed: no tracked-file list"
    assert len(tracked) > 1000, "the tracked-file walk returned almost nothing"
    offenders = _text_offenders(REPO_ROOT, [rel for rel in tracked if rel != _THIS])
    assert not offenders, offenders


def test_the_text_scan_finds_planted_names(tmp_path):
    plants = {
        "a.py": b"x = mod.CLASS_IDS\nBASE_SECONDS = 5\n",
        "b.md": b"MY_CLASS_IDS, then `CLASS_IDS`\n",
        "c.txt": b"\xff\xfeFONT_MIME\xff damaged bytes around the name\n",
        "near.py": b"CLASS_IDS_2 = find_listeners(MY_BASE_SECONDS)\n",
        "binary.bin": b"\0CLASS_IDS\n",
        "clean.py": b"x = 1\n",
    }
    for rel, data in plants.items():
        (tmp_path / rel).write_bytes(data)
    assert _text_offenders(tmp_path, [*plants, "gone.py"]) == [
        "a.py: BASE_SECONDS",
        "a.py: CLASS_IDS",
        "b.md: CLASS_IDS",
        "c.txt: FONT_MIME",
    ]


def test_a_text_without_a_dead_name_runs_no_regex(monkeypatch):
    def no_search(pattern, _text):
        pytest.fail(f"regex run on a text that holds no dead name: {pattern}")

    monkeypatch.setitem(globals(), "re", SimpleNamespace(search=no_search))
    assert _token_hits("runs_needed(waves)") == []
    assert _py_token_hits("herald, void, turret = _challenges_objectives(blob)") == []


def _py_token_hits(text: str) -> list[str]:
    return _whole_tokens(_PY_DEAD, text)


def test_no_tracked_python_names_a_module_local_dead_name():
    tracked = tracked_relpaths()
    assert tracked is not None, "git ls-files failed: no tracked-file list"
    py = sorted(rel for rel in tracked if rel.endswith(".py") and rel != _THIS)
    assert len(py) > 1000, "the tracked .py walk returned almost nothing"
    offenders = []
    for rel in py:
        try:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        offenders.extend(f"{rel}: {n}" for n in _py_token_hits(text))
    assert not offenders, offenders


def test_py_token_scanner_controls():
    assert _py_token_hits("h = op._herald_from_challenges(blob)") == ["_herald_from_challenges"]
    assert _py_token_hits("from core.obj_participation import _void_from_challenges") == [
        "_void_from_challenges"
    ]
    assert _py_token_hits("t = _turret_from_challenges(b)") == ["_turret_from_challenges"]
    assert _py_token_hits("herald, void, turret = _challenges_objectives(blob)") == []
    assert _py_token_hits("def _herald_from_challenges_v2(blob):") == []
    assert _py_token_hits("class HeraldFromChallengesTests:") == []
    assert _py_token_hits("m = mod._load_balance_map()") == ["_load_balance_map"]
    assert _py_token_hits('getattr(mod, "_load_balance_grid_map")()') == ["_load_balance_grid_map"]
    assert _py_token_hits("balance, grid, aliases = mod._build_maps()") == []
    assert _py_token_hits("def _load_balance_map_v2():") == []


def test_token_scanner_controls():
    assert _token_hits("BASE_SECONDS = 5 * 60") == ["BASE_SECONDS"]
    assert _token_hits("x = mod.CLASS_IDS") == ["CLASS_IDS"]
    assert _token_hits("'RUNS_NEEDED'") == ["RUNS_NEEDED"]
    assert _token_hits("MY_BASE_SECONDS = 1") == []
    assert _token_hits("CLASS_IDS_2 = 1") == []
    assert _token_hits("runs_needed(waves)") == []
    assert _token_hits("p = poller.DEFAULT_PARTICIPANTS") == ["DEFAULT_PARTICIPANTS"]
    assert _token_hits('getattr(fetch, "USER_AGENT_NOTE")') == ["USER_AGENT_NOTE"]
    assert _token_hits('{"User-Agent": USER_AGENT}') == []
    assert _token_hits("DEFAULT_PARTICIPANTS_V2 = {}") == []
    assert _token_hits("_SPELL_HEAL     = 7") == ["_SPELL_HEAL"]
    assert _token_hits("cue in ONE_SHOT") == ["ONE_SHOT"]
    assert _token_hits("v in INCOMPLETE_VERDICTS") == ["INCOMPLETE_VERDICTS"]
    assert _token_hits("_SPELL_HEALTH = 1") == []
    assert _token_hits("ONE_SHOT_CUES = ()") == []
    assert _token_hits("v in FAIL_VERDICTS") == []
    assert _token_hits('_WIKI_HOST = "https://x"') == ["_WIKI_HOST"]
    assert _token_hits("WIKI_API = WIKI_HOST + '/api'") == []
    assert _token_hits("frozenset(WIKI_HOSTS)") == []
    assert _token_hits("rows, c = dist_table(rows, 'k')") == ["dist_table"]
    assert _token_hits("my_dist_table = 1") == []
    assert _token_hits("pid = gvp.find_listener(conns)") == ["find_listener"]
    assert _token_hits("pids = find_listeners(conns, port)") == []
    assert _token_hits("from x import find_listener_pid") == []
    assert _token_hits("keys = lx02.fixture_horde_keys()") == ["fixture_horde_keys"]
    assert _token_hits("want_event = fixture_horde_event(fixture)") == []
    assert _token_hits("fixture_horde_keys_v2 = set()") == []
    assert _token_hits("s = sco.coach_status_text('ARAM', exc)") == ["coach_status_text"]
    assert _token_hits("reason = classify_coach_error(exc)") == []
    assert _token_hits("def coach_status_text_v2(m, e):") == []
    assert _token_hits("wr = draft_elo.draft_winrate(ally, enemy)") == ["draft_winrate"]
    assert _token_hits("predicted_wr = draft_elo.rating_to_winrate(team_rating)") == []
    assert _token_hits("def test_draft_winrate_is_finite():") == []
    assert _token_hits("out = R.replay_one(recs[0])") == ["replay_one"]
    assert _token_hits("rep = R.replay(R.iter_raw_records(paths))") == []
    assert _token_hits("def replay_one_v2(rec):") == []
    assert _token_hits("modes = mb.supported_modes()") == ["supported_modes"]
    assert _token_hits("bbox = _resolve_minimap_bbox(mode)") == []
    assert _token_hits("def supported_modes_v2():") == []
    assert _token_hits("for mode in lp.level_curve_modes():") == ["level_curve_modes"]
    assert _token_hits("ok = lp.level_curve_is_registered(mode)") == []
    assert _token_hits("base, rate = level_curve(mode)") == []
    assert _token_hits("venv = hz.default_venv_dir()") == ["default_venv_dir"]
    assert _token_hits("root = hz.default_evidence_root()") == []
    assert _token_hits("def default_venv_dir_v2():") == []
    assert _token_hits("VENV_NAME = 'icon_venv'") == []
    assert _token_hits("b = cw.escalation_body(42, sha, why)") == ["escalation_body"]
    assert _token_hits("ok, _ = send_escalation(rid, head, why)") == []
    assert _token_hits("def escalation_body_v2(run_id):") == []
    assert _token_hits("if rtype in scl.EXCLUDED_RESOURCES:") == ["EXCLUDED_RESOURCES"]
    assert _token_hits("scl.TRACKED_RESOURCES") == []
    assert _token_hits("MY_EXCLUDED_RESOURCES = set()") == []
    assert _token_hits("p = rc_facts._read_hook_payload(stream)") == ["_read_hook_payload"]
    assert _token_hits("payload, why = _read_hook_payload_with_reason()") == []
    assert _token_hits("from tools.rc_facts import _read_hook_payload,") == ["_read_hook_payload"]
    assert _token_hits("shape = aii.comp_shape(ids)") == ["comp_shape"]
    assert _token_hits("from core.aram_item_interaction import comp_shape") == ["comp_shape"]
    assert _token_hits("shape = shape_from_factors(compute_factors(names))") == []
    assert _token_hits("def comp_shape_v2(ids):") == []
    assert _token_hits("enemy_comp_shape = None") == []
    assert _token_hits("roster = tool.shipped_roster(PATCH)") == ["shipped_roster"]
    assert _token_hits("status, payload = read_table(table_path(patch))") == []
    assert _token_hits("def test_in_place_uses_the_shipped_roster(tool):") == []
    assert _token_hits("head = truth_gate.refused_head(argv)") == ["refused_head"]
    assert _token_hits("from tools.truth_gate import refused_head, split_cmd") == ["refused_head"]
    assert _token_hits("argv, head = launch_argv(split_cmd(cmd))") == []
    assert _token_hits("def test_refused_head_literal_path(monkeypatch):") == []
    assert _token_hits("hero = augments.list_augments_by_rarity(snap, 4)") == ["list_augments_by_rarity"]
    assert _token_hits("from agents.daemon_slayer.augments import list_augments_by_rarity") == [
        "list_augments_by_rarity"
    ]
    assert _token_hits("aug = resolve_augment(entry, snapshot)") == []
    assert _token_hits("def list_augments_by_rarity_v2(snap):") == []
