"""One-shot setup helper for Phase 3 folder tree + state files.

Run from: the repo root
Creates:
  - agents/ tree (see S4)
  - lib/ tree
  - web/ tree
  - data/db/, data/meta_build/scraped/{site_b,site_d}, data/meta_build/curated/, data/coach_cache/
  - logs/agents/, logs/scrapers/, logs/ws/
  - agents/state/task_queue.jsonl (empty)
  - agents/state/lockfile (empty)
  - agents/state/resolved_decisions.json (atomic write)

Idempotent - safe to re-run. Existing files are left untouched. The
resolved_decisions.json register is rewritten to refresh the static blocks
(topology/agents/panels/...) but PRESERVES any accreted `decisions` array +
its version/locked_at stamps - a re-run never wipes locked decisions.

An existing register that cannot be used - unreadable, not UTF-8, malformed
JSON, not an object, a non-list `decisions` or a non-string stamp - is LEFT
UNTOUCHED and reported, never replaced by the empty seed (S144-T-1557/1558:
the error path used to reach the very wipe the 2026-06-28 fix closed). A
UTF-8 BOM is tolerated and dropped by the rewrite. A folder whose path is
held by a non-directory, or a stub file the OS refuses, is reported too and
the rest of the scaffold still runs (S144-T-1561).

Exit code: 0 when every step succeeded, 1 when anything was reported.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

# Run as ``python ops/phase3_setup.py``, so sys.path[0] is ops/ and the
# repo's own packages are invisible without this.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.polled_json import atomic_write_text  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

FOLDERS = [
    # agents tree
    "agents/state",
    "agents/agent0_gatekeeper",
    "agents/agent1_lead",
    "agents/agent2_backend/pipeline",
    "agents/agent3_testing/suite",
    "agents/agent4_coach_mentor/proposals",
    "agents/agent5_ui",
    "agents/agent6_auditor/safeguards",
    "agents/agent7_context",
    # lib tree
    "lib/ddragon",
    "lib/scrapers",
    "lib/http",
    "lib/icons",
    # web tree
    "web/assets",
    "web/js",
    "web/css",
    # data subtrees (existing data/ stays untouched)
    "data/db",
    "data/meta_build/ddragon",
    "data/meta_build/scraped/site_b",
    "data/meta_build/scraped/site_d",
    "data/meta_build/curated",
    "data/coach_cache",
    # logs
    "logs/agents",
    "logs/scrapers",
    "logs/ws",
]

RESOLVED_DECISIONS = {
    "version": "phase3-1.1",
    "locked_at": "2026-04-22",
    # The locked-decision register is the runtime source of truth (charter
    # L18) and ACCRETES via audit backfills into the runtime file, so it is
    # NOT authored here - merge_resolved_decisions() preserves an existing
    # register and only seeds this empty list on a fresh `to restore` scaffold.
    "decisions": [],
    # 1-PC (ADR-011, phase3-d021; RM-768): Legion is the only runtime host.
    # Game-PC is retired and the Peer bridge decommissioned (ADR-012,
    # phase3-d024), so neither keeps a role here. OPERATOR ORDER 2026-12-08
    # ("remove tailscale as a thing"): RC is loopback-only, so Legion is
    # named by loopback and no tailnet or LAN identity is recorded.
    "topology": {
        "runtime_hosts": ["legion_pc"],
        "legion_pc": "localhost",
        "network": "loopback-only (OPERATOR ORDER 2026-12-08)",
        "install_root": "<repo>\\",
        "retired": (
            "Game-PC retired 2026-05-29 (ADR-011, phase3-d021); Peer bridge "
            "decommissioned 2026-06-24 (ADR-012, phase3-d024)"
        ),
    },
    "agents": {
        "0": {"role": "gatekeeper", "substrate": "python"},
        "1": {"role": "lead", "substrate": "python"},
        "2": {"role": "backend", "substrate": "ephemeral_llm", "model": "claude-sonnet-5-5"},
        "3": {"role": "testing", "substrate": "python_plus_ephemeral_llm", "model": "claude-sonnet-5-5"},
        "4": {
            "role": "coach_mentor",
            "substrate": "ephemeral_llm",
            "model_default": "claude-sonnet-5-5",
            "model_deep": "claude-opus-5-5",
        },
        "5": {"role": "ui", "substrate": "ephemeral_llm", "model": "claude-sonnet-5-5"},
        "6": {"role": "auditor", "substrate": "ephemeral_llm", "model": "claude-opus-5-5"},
        "7": {"role": "user_context", "substrate": "warm_llm_during_play",
              "model": "claude-haiku-4-5-20251001"},
    },
    "panels": {
        "roster": [
            "minimap_or_arena_map",
            "right_now",
            "next",
            "next_milestone",
            "item_build",
            "team_directive",
            "augments",
        ],
        "mode_visibility": {
            "sr_draft": [1, 2, 3, 4, 5, 6],
            "sr_ranked": [1, 2, 3, 4, 5, 6],
            "aram": [1, 2, 3, 4, 5, 6, 7],
            "arena": ["1A", 2, 3, 4, 5, 7],
            "brawl": [1, 2, 3, 4, 5, 6, 7],
        },
    },
    "latency_tiers": {
        "right_now": "1-2s",
        "next": "~8s",
        "next_milestone": "30-60s",
        "item_build": "event_driven",
        "team_directive": "~8s",
        "augments": "event_driven",
        "minimap": "matches_right_now",
    },
    "transport": "websocket_end_to_end",
    "sources": ["live_client", "lcu", "ddragon", "site_b", "site_d"],
    "scraper_discipline": {
        "user_agent": "Amberstone/3.0",
        "rate_limit": "<=1 req/sec per hostname",
        "respect_robots_txt": True,
        "circuit_breaker_owner": "agent6",
        "cease_and_desist_fallback": "curated_jsons",
    },
    "fallback": "last_known_greyed_plus_staleness_indicator",
    "learn_adapt": {
        "axis": "per_champion_x_per_mode_plus_matchup_modifier_at_5_games",
        "save_intervals": "event_triggered_plus_post_match_summary",
        "ingestion_trigger": "queued_idle_after_2min_idle",
        "manual_feedback": False,
        "autonomy": {
            "autonomous_data_json": True,
            "propose_and_queue_code_and_prompts": True,
        },
        "data_quality_signal_path": "agent4_files_task_to_agent6",
    },
    "db": {
        "strategy": "separate_db_per_mode",
        "files": ["sr_draft.db", "sr_ranked.db", "aram.db", "arena.db", "brawl.db"],
        "seed_source": "data/rewind_history.db",
        "seed_size": "1.62 GB",
        "seed_games": 2800,
    },
    "bypass_mode": {
        "flag": "--dangerously-skip-permissions",
        "hard_gates": [1, 7, 8],
        "soft_gate_agent0": [5],
        "ungated": [2, 3, 4, 6],
        "outbound_net_control": "blocklist_via_lib_http",
        "cross_machine_mechanism": "retired_see_phase3-d026",
    },
    # The Legion -> Game-PC SMB share path is retired and its push module
    # deleted (phase3-d026, C6 F4); no reader keys off these fields. The
    # Agent 0 traversal guard keeps its own allowlist file (d026 KEPT).
    "cross_machine": {
        "status": "retired",
        "superseded_by": ["phase3-d021", "phase3-d024", "phase3-d026"],
    },
    "agent0_rejection": {
        "reasons_1_2_3_6": "dead_letter_immediately",
        "reasons_4_5": "auto_retry_once_then_dead_letter",
    },
    "parallelism": {
        "model": "event_loop_async_supervisor",
        "deterministic_agents": [0, 1, 3],
        "ephemeral_llm_agents": [2, 4, 5, 6],
        "warm_llm_agents": [7],
        "warm_window": "from_ui_open_or_game_start_until_30min_idle_or_ui_close",
    },
    "post_setup_first_task": "agent6_full_audit_pass",
}


def atomic_write_json(path: Path, data: dict) -> None:
    # Trailing newline: the tracked resolved_decisions.json ends in one, so a
    # re-run without it drops the final byte and dirties the tree (RM-820).
    atomic_write_text(path, json.dumps(data, indent=2) + "\n")


def merge_resolved_decisions(existing: dict | None) -> dict:
    """Build the resolved_decisions.json payload without wiping locked decisions.

    The static register blocks (topology/agents/panels/...) are refreshed from
    RESOLVED_DECISIONS, but the locked-decision register itself - the
    `decisions` array plus its `version`/`locked_at` stamps - is the runtime
    source of truth (charter L18) and ACCRETES via audit backfills. A re-run
    MUST preserve an existing register rather than overwrite it (idempotency
    bug fixed 2026-06-28; the prior unconditional rewrite dropped every
    accreted decision). When no file exists yet (fresh `to restore` scaffold)
    we seed an empty register from the generator defaults.

    The payload is a deep copy: it never shares a list or dict with
    RESOLVED_DECISIONS or with ``existing`` (S144-T-1560 - on a fresh seed
    the returned ``decisions`` WAS the module-level list).
    """
    payload = copy.deepcopy(RESOLVED_DECISIONS)
    if existing:
        payload["decisions"] = copy.deepcopy(existing.get("decisions", []))
        payload["version"] = existing.get("version", RESOLVED_DECISIONS["version"])
        payload["locked_at"] = existing.get(
            "locked_at", RESOLVED_DECISIONS["locked_at"]
        )
    else:
        payload.setdefault("decisions", [])
    return payload


class RegisterUnusable(Exception):
    """The existing register cannot be read or trusted; it must not be rewritten."""


def read_existing_register(path: Path) -> dict | None:
    """Return the existing register, or None when no file exists.

    Raises RegisterUnusable for every other failure, so the caller can leave
    the file untouched instead of seeding over it. One read (no exists()
    pre-check to race). ``utf-8-sig`` drops a leading BOM; undecodable bytes,
    malformed or over-deep JSON, a non-object top level, a non-list
    ``decisions`` and a non-string ``version`` / ``locked_at`` all refuse.
    """
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as e:
        raise RegisterUnusable(f"cannot be read ({type(e).__name__})") from e
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise RegisterUnusable("is not valid UTF-8") from e
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as e:
        # JSONDecodeError is a ValueError; deep nesting exhausts the decoder.
        raise RegisterUnusable(f"is malformed JSON ({type(e).__name__})") from e
    if not isinstance(data, dict):
        raise RegisterUnusable(
            f"is not a JSON object (top level is {type(data).__name__})")
    if "decisions" in data and not isinstance(data["decisions"], list):
        raise RegisterUnusable("has a 'decisions' register that is not a list")
    for key in ("version", "locked_at"):
        if key in data and not isinstance(data[key], str):
            raise RegisterUnusable(f"has a {key!r} stamp that is not a string")
    return data


def _ensure_dir(rel: str, created: list, skipped: list, problems: list) -> None:
    p = ROOT / rel
    if p.is_dir():
        skipped.append(rel)
        return
    if p.exists():
        problems.append(f"{rel}: the path is held by a non-directory")
        return
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        problems.append(f"{rel}: cannot create the folder ({type(e).__name__})")
        return
    created.append(rel)


def _touch_empty(rel: str, created: list, skipped: list, problems: list) -> None:
    """Create an empty LF stub; an existing file is never truncated."""
    p = ROOT / rel
    if p.exists():
        skipped.append(rel)
        return
    try:
        p.write_text("", encoding="utf-8", newline="\n")
    except OSError as e:
        problems.append(f"{rel}: cannot create the file ({type(e).__name__})")
        return
    created.append(rel)


def main() -> int:
    created: list[str] = []
    refreshed: list[str] = []
    skipped: list[str] = []
    problems: list[str] = []
    for rel in FOLDERS:
        _ensure_dir(rel, created, skipped, problems)

    # Empty state files - touch without truncation if already present.
    for name in ("task_queue.jsonl", "lockfile"):
        _touch_empty(f"agents/state/{name}", created, skipped, problems)

    # Rewrite resolved_decisions.json, PRESERVING the accreted locked-decision
    # register if the file already exists (idempotent - never wipe decisions).
    decisions_rel = "agents/state/resolved_decisions.json"
    decisions_path = ROOT / decisions_rel
    try:
        existing = read_existing_register(decisions_path)
    except RegisterUnusable as e:
        problems.append(
            f"{decisions_rel} {e} - left untouched; restore it (for example "
            f"git checkout -- {decisions_rel}) and re-run")
    else:
        try:
            atomic_write_json(decisions_path, merge_resolved_decisions(existing))
        except OSError as e:
            problems.append(
                f"{decisions_rel}: cannot be written ({type(e).__name__})")
        else:
            (created if existing is None else refreshed).append(decisions_rel)

    # Agent log stubs so RotatingFileHandler has a seed file.
    for i in range(8):
        _touch_empty(f"logs/agents/agent{i}.log", created, skipped, problems)
    for name in ("site_b.log", "site_d.log"):
        _touch_empty(f"logs/scrapers/{name}", created, skipped, problems)
    for name in ("ingest.log", "push.log"):
        _touch_empty(f"logs/ws/{name}", created, skipped, problems)

    print(f"[phase3_setup] created={len(created)} refreshed={len(refreshed)} "
          f"skipped={len(skipped)} problems={len(problems)}")
    for c in created:
        print(f"  + {c}")
    for r in refreshed:
        print(f"  ~ {r}")
    for s in skipped[:5]:
        print(f"  = {s}")
    if len(skipped) > 5:
        print(f"  = ... and {len(skipped) - 5} more already present")
    for msg in problems:
        print(f"[phase3_setup] PROBLEM: {msg}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
