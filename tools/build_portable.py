"""tools/build_portable.py - the Amberstone portable bundle builder (PKG-4).

docs/PACKAGING_PLAN.md MUST-FIX M6 measured the previous builder producing a
bundle that could not start: a hand-kept inclusion list that named files no
longer in the tree and omitted web_dashboard.py, app/, dashboard/, web/ and
agents/. This rewrite never keeps an inclusion list:

* INCLUSION = the git INDEX (`git ls-files`) minus an explicit, reasoned
  exclusion list (dev-only trees, operator-only and boot-start scripts,
  secrets and per-host state). Gitignored files are never in the index, so
  keys, certs, logs and data caches cannot ride along; the secret rules apply
  even to a force-added file. A failed or empty `git ls-files` refuses the
  build (no disk-walk fallback). Every tracked .gitignore ships (PKG-2).
* NEVER AT BOOT: besides the named installers, every included text file is
  scanned for task / boot signatures (schtasks, *-ScheduledTask cmdlets,
  -AtStartup / -AtLogOn, the Run registry keys, Startup-folder writes, login
  items); any hit not allow-listed file-by-file with a reason in
  BOOT_SCAN_ALLOW fails the build (plan intent 3).
* CLEAN SOURCE: files are copied from the working tree, so an included file
  that differs from HEAD refuses the build unless `--allow-dirty` (recorded).
* IMPORT CLOSURE: every repo module reachable by static import (plus
  importlib.import_module / __import__ calls on a literal or a module-level
  string constant) from the processes the backend runs (CLOSURE_ENTRIES) and
  from the coaches core/coach_registry.py loads by name must be inside the
  bundle, or the build fails.
* NO LFS POINTER: a tracked LFS file whose working copy is still the pointer
  refuses the build (plan S14: the laning coach would fail soft to live
  Haiku); `--skip-lfs-pointers` omits them instead and records which.
* RUNTIME: python-embed/ is built from the pinned python.org zip and the
  hashed lock by tools/build_python_embed.py (plan section 3.5), with the
  opencv ffmpeg DLL strip and the certifi inclusion as explicit, recorded
  steps (M10). `--python-embed DIR` reuses a prebuilt runtime only after it
  verifies against this tree's lock; `--no-embed` stages the backend alone.
* DISTRIBUTION (RM-2163, docs/AMBERSTONE_PUBLIC_APP.md section 2a RULING D):
  `--distribution` builds the PUBLIC bundle. It drops the in-game TFT opponent
  scouting and the League per-player rank fan-out (DISTRIBUTION_GATED), refuses
  a bundle that still carries one of them or registers GET /api/tft/scouting or
  POST /api/scouting, and writes the DISTRIBUTION_BUILD marker the runtime
  (core/distribution.py) reads to hide the power-spike surfaces (RM-2164). The
  default build is the operator's own box and is unchanged.
* VERIFY: the finished folder is re-checked (no key file, no ops/runtime/,
  no excluded path, no LFS pointer, no boot signature) before success;
  tools/package_portable.py runs the same check before zipping.

The staged folder is the bundle root; its BUILD_MANIFEST.json (repo-relative
paths only) records version, commit, per-file sha256, exclusions and closure.

Usage (from the repo root):
    python tools/build_portable.py                    (embedded runtime, 3.14 host)
    python tools/build_portable.py --output dist/portable_staging
    python tools/build_portable.py --python-embed dist/python-embed
    python tools/build_portable.py --no-embed --skip-lfs-pointers --dry-run
    python tools/build_portable.py --distribution     (the public bundle, RM-2163)

Exit codes: 0 built, 1 refused or failed, 2 dry-run would succeed.
"""
from __future__ import annotations

import argparse
import ast
import datetime
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable, Optional

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from core import distribution as distribution_mod  # noqa: E402
from ops.launcher import updater as updater_mod  # noqa: E402
from tools import build_python_embed as embed_mod  # noqa: E402

# Every process the backend runs: the plan's PKG-4 six, plus the DS launcher
# (core/daemon_slayer_client.py _spawn_child) and the supervisor that owns
# main.py, both spawned by path, so their closures must ship too.
CLOSURE_ENTRIES = (
    # arch: phase 2.4 (2026-05-09) - vision server entrypoint shim (real code in vision_server/)
    "moon_vision_server.py",
    "main.py",
    "web_dashboard.py",
    "tools/lcu_agent.py",
    "tools/liveclient_relay.py",
    "tools/hotkey_listener.py",
    "tools/start_daemon_slayer.py",
    "ops/rc_supervisor.py",
)

BUNDLE_NAME = "Amberstone"
BUILD_TOOL = "tools/build_portable.py"
MANIFEST_NAME = "BUILD_MANIFEST.json"
README_NAME = "PREREQUISITES.md"
EMBED_DIR_NAME = "python-embed"
DEFAULT_OUTPUT = _PROJECT_ROOT / "dist" / "portable_staging"
# PKG-6b: the install's ownership baseline for the PKG-2 updater
# (ops/launcher/updater.py read_installed / plan_apply): version + the files
# a release may overwrite. Without it an install has no installed version and
# no baseline, and plan_apply refuses every update that changes a shipped file.
INSTALLED_MANIFEST = updater_mod.INSTALLED_MANIFEST
# A local build that names no semver: every published release is newer.
DEFAULT_BACKEND_VERSION = "0.0.0"
# Written by the build / package step at the bundle root, never from the index.
# RM-2163: the marker a distribution build writes (core/distribution.py reads it).
DISTRIBUTION_MARKER = distribution_mod.MARKER_NAME
GENERATED_FILES = frozenset({MANIFEST_NAME, README_NAME, "PACKAGE_MANIFEST.json",
                             INSTALLED_MANIFEST, DISTRIBUTION_MARKER})

LFS_POINTER_PREFIX = b"version https://git-lfs.github.com/spec/v1"
_LFS_POINTER_MAX = 1024

# --------------------------------------------------------------------------- #
# Exclusion rules. Order matters only for which reason is reported.
# --------------------------------------------------------------------------- #
R_SECRET = "secret or per-install credential"
R_HOST = "per-host config (gitignored by design)"
R_RUNTIME = "runtime state, logs or build output"
R_DEV = "dev-only"
R_TEST = "dev-only: test code"
R_SCRATCH = "dev-only: scratch or archive"
R_BOOT = "boot-start, scheduled-task or shortcut installer (plan intent 3, S8)"
R_KILL = "operator-only: kills by image name (plan S7)"
R_TASKS = ("operator-only: drives the RC-* scheduled tasks the launcher replaces "
           "(plan section 5)")
R_PHASE3 = ("dev profile only: Phase 3 supervisor + agents (PKG-1 services.json); it "
            "imports ops/loop/fleet_route.py, which is dev-only")
R_BUILD = "dev-only: build-time packaging tool"
R_DISTRIBUTION = (
    "distribution build: opponent scouting / rank lookup (Riot TFT policy, LoL "
    "game-session information; AMBERSTONE_PUBLIC_APP section 2a RULING D)"
)

# RM-2163 (RULING D): never in a distributed bundle. The TFT opponent digest
# (tft_scouting + its GET /api/tft/scouting route module) and the League
# per-player rank fan-out (POST /api/scouting + the opening-tendency reader it
# calls). The kept modules reach them only through guarded optional imports
# (dashboard/_dispatch.py, dashboard/routes_tft.py, dashboard/server.py).
DISTRIBUTION_GATED = frozenset({
    "tft/tft_scouting.py",
    "dashboard/routes_tft_scouting.py",
    "dashboard/routes_scouting.py",
    "core/opening_tendency.py",
})
# A route REGISTRATION, not prose: a quoted path literal (docstrings and log
# labels name the route without the quotes or without the leading slash).
_GATED_ROUTE_RE = re.compile(r"""["']/api/(?:tft/)?scouting["']""")

# s185 C45b (ADR-021 D4: a distribution build never ships or reads a key
# file). Every key / token file a loader in this tree reads, lower-cased:
# core/anthropic_key.py KEY_FILENAME; core/riot_api.py _API_KEY_FILE and
# _TFT_API_KEY_FILE; ops/launcher/first_run.py DASH_TOKEN_REL; core/
# vision_token.py _CONFIG_PATH (and the relay tools' copy); mc/auth.py
# TOKEN_FILE; the dashboard MCP resolver's tools/mcp_token.txt; rc-gep's
# .rc-token; the Cloudflare site-deploy token; plus the generic credential
# stores. tests/test_release_build_c45b.py imports each loader and fails if
# its name is missing here. The name rules below catch them anywhere in the
# tree, force-added included; verify_bundle also checks python-embed/.
KEY_FILE_NAMES = frozenset({
    "api-key-claude.txt", "api-key-riot.txt", "api-key-riot-tft.txt",
    "dash_token.txt", "vision_token.txt", "mission_control_token.txt",
    "mcp_token.txt", ".rc-token", "cloudflare_api_token.txt",
    "credentials.json", ".dev.vars",
})
_SECRET_NAME_RES = (
    re.compile(r"^api-key-.*\.txt$"),
    re.compile(r"^\.env(\..*)?$"),
    re.compile(r"token\.txt$"),
    re.compile(r"^\.rc-token$"),
    re.compile(r"^credentials\.json$"),
    re.compile(r"^\.dev\.vars(\..*)?$"),
)
_SECRET_NAME_OK = {".env.example"}
_SECRET_SUFFIXES = (".pem", ".key", ".pfx", ".p12", ".crt", ".cer")
# wrangler keeps its OAuth token and local state under .wrangler/.
_SECRET_SEGMENTS = frozenset({".wrangler"})

# Key-SHAPED content (C45b, D4): a file whose name passes every rule above but
# whose bytes hold a real-looking key fails the build. Strict shapes only - a
# placeholder (YOUR-KEY, NOTAREALKEY), a bare prefix in a redactor, or a PEM
# header named in prose is not a key - so the scan can gate, not advise. A
# hit names the file and the class, NEVER the value. Each row: (class, the
# lower-case literal that must occur for the regex to run, the regex).
KEY_CONTENT_PATTERNS = (
    ("anthropic_api_key", b"sk-ant-",
     re.compile(rb"sk-ant-[a-z]{2,8}[0-9]{2}-[A-Za-z0-9_\-]{32,}")),
    ("riot_api_key", b"rgapi-",
     re.compile(rb"RGAPI-[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
                rb"-[0-9a-fA-F]{12}(?![0-9A-Za-z])")),
    ("private_key_pem", b"private key-----",
     re.compile(rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----\r?\n"
                rb"[A-Za-z0-9+/=]{40,}")),
    ("github_token", b"gh",
     re.compile(rb"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{36,}"
                rb"|github_pat_[A-Za-z0-9_]{60,})")),
    ("cloudflare_api_token", b"api_token",
     re.compile(rb"(?i:(?:cloudflare|cf)_api_token)[\"']?[ \t]*[:=][ \t]*[\"']?"
                rb"[A-Za-z0-9_\-]{40}(?![A-Za-z0-9_\-])")),
    ("wrangler_oauth_token", b"oauth_token",
     re.compile(rb"oauth_token[ \t]*=[ \t]*\"[A-Za-z0-9._\-]{20,}\"")),
)

_HOST_CONFIG = frozenset({
    "ops/local_hosts.json",
    "ops/moon_sync_repos.json",
    "ops/local_paths.json",
    "ops/lane_worktrees.json",
    "config/coach_settings.json",
    "config/rank_tier_source.json",
    "config/operator_identity.json",
    "config/push_notify.json",
    "config/external_sources.json",
})

_RUNTIME_PREFIXES = ("ops/runtime/", "ops/tls/", "logs/", "dist/", "build/")
_RUNTIME_SUFFIXES = (".log", ".jsonl", ".pyc", ".pyo", ".tmp")

# Shipped on purpose, root and nested alike, ahead of the dev-only rules: the
# PKG-2 updater builds its IgnoreRules from the INSTALL's own ignore files and
# refuses every update when the root one is missing (ops/launcher/updater.py
# IgnoreRules.for_install), so a bundle without them could never be updated.
# Shipping every tracked one makes the install's ignore decisions equal the
# repo's. They hold ignore patterns only (no secret, host or machine path).
# An update payload never carries one (the updater denies the name), so the
# rules stay the installed bundle's own. .gitattributes stays dev-only.
IGNORE_FILE_NAME = ".gitignore"

_DEV_PREFIXES = (
    ("tests/", R_TEST),
    ("docs/", R_DEV + ": documentation"),
    ("ops/loop/", R_DEV + ": headless loop"),
    ("ops/fleet_kit/", R_DEV + ": fleet kit"),
    ("ops/audit/", R_DEV + ": audit artifacts"),
    ("ops/migrate/", R_DEV + ": one-off migration scripts"),
    (".github/", R_DEV + ": CI"),
    (".githooks/", R_DEV + ": git hooks (a packaged install has no git)"),
    (".claude/", R_DEV + ": agent settings"),
    ("lane-widget/", R_DEV + ": Mission Control lane widget"),
    ("mc/", R_DEV + ": Mission Control control plane"),
    ("oss/", R_DEV + ": standalone OSS package, not imported at runtime"),
    ("moon_sync_inbox/", R_DEV + ": cross-repo channel inbox"),
    ("memory/", R_DEV + ": agent memory"),
)

# Root-level files of tools/ that are documentation or agent prompts (31 at
# PKG-4; the /agent/ deploy route that served two of them is Legion-only).
_TOOLS_DOC_RE = re.compile(r"^tools/[^/]+\.md$")

_BUILD_FILES = frozenset({
    "tools/build_portable.py", "tools/build_portable.cmd",
    "tools/build_python_embed.py",
    "tools/package_portable.py", "tools/package_portable.cmd",
    "tools/build_installer.py", "tools/build_installer.cmd",
    "tools/run_packaged_smoke.py", "tools/run_packaged_smoke.cmd",
    "tools/build_shell.py",
})

# Not the app: tools no launcher service runs. Several carry a task-install
# recipe in their docstring, which the boot-signature scan below would flag.
_NOT_THE_APP = {
    "tools/rc_facts.py": R_DEV + ": agent session hook",
    "tools/replay_chain_watch.py": (R_DEV + ": replay-chain scheduled tool (the replay "
                                    "tasks are not the app, plan section 5)"),
    "tools/ds_matchdb_mcp_server.py": (R_DEV + ": Claude MCP server (its docstring "
                                       "registers an AtLogOn task)"),
    "tools/start_ds_matchdb_mcp.py": R_DEV + ": Claude MCP server launcher",
    "tools/keybind_listener.py": ("retired agent, not a launcher service (its docstring "
                                  "registers an AtLogOn task)"),
    "tools/screen_agent.py": ("retired agent, not a launcher service (its docstring "
                              "registers AtLogOn tasks)"),
    # mc/routes.py splices these two tables into Mission Control :8895; :8888
    # serves neither (dashboard/_errors.py header), and both import_module
    # the dev-only ops/loop package.
    "dashboard/routes_loop_control.py": R_DEV + ": Mission Control route table (mc/ only)",
    "dashboard/routes_loop_status.py": R_DEV + ": Mission Control route table (mc/ only)",
}

_PHASE3_RE = re.compile(
    r"^agents/(?:supervisor\.py|_supervisor_[^/]+\.py|_minimap_bbox\.py"
    r"|agent\d+_[^/]+/|state/)")


# s185 C49: tracked files a launcher-run process READS at startup that a rule
# above drops, each shipped as a DERIVED copy holding only what its readers
# use. C47's install smoke measured the frozen supervisor exiting 1 on every
# start without agents/state/resolved_decisions.json (ops/rc_supervisor.py
# _verify_decisions_version: fail-closed on `version`), and lib/modes.py reads
# `db.files` from it at import (reached from coaches/_adaptation_common.py).
# The tracked file is the operator's Phase 3 decision record - workflow prose,
# scheduled-task recipes (the boot scan flags its `schtasks`), machine role
# names - so it is never copied whole. Decision (C49): derive {version,
# db.files}. Alternatives: ship it verbatim (refused: operator prose and a
# boot-scan hit in the public app); edit the supervisor's check (frozen).
def derive_resolved_decisions(src: bytes) -> bytes:
    """Return the startup readers' subset of resolved_decisions.json, as ASCII."""
    data = json.loads(src.decode("utf-8"))
    files = data["db"]["files"]
    if not isinstance(data.get("version"), str) or not isinstance(files, list):
        msg = "resolved_decisions.json lacks version or db.files"
        raise TypeError(msg)
    out = {"version": data["version"], "db": {"files": list(files)},
           "_derived": ("tools/build_portable.py: the startup readers' subset of the "
                        "tracked Phase 3 decision record (s185 C49)")}
    return (json.dumps(out, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")


STARTUP_READ_FILES = {
    "agents/state/resolved_decisions.json": derive_resolved_decisions,
}

# Literal reads of an EXCLUDED tracked file that the import closure makes and
# that tolerate the file's absence (each reader reports "missing" or falls
# back), so they may stay excluded. Every other hit of excluded_path_reads()
# refuses the build. tests/test_build_portable_startup_reads_c49.py fails on a
# stale row.
OPTIONAL_EXCLUDED_READS = {
    "agents/daemon_slayer/tests/test_stranded_hsp_seam_r197.py": (
        "core/ops_panels.py DS seam-map panel (operator ops page): _read_source "
        "reports 'missing'"),
    "docs/LIVE_GAME_GATED_SYNC.md": (
        "core/ops_panels.py gated-queue panel (operator ops page): _read_source "
        "reports 'missing'"),
    "ops/loop/config.json": (
        "dashboard/routes_loop_monitor.py Mission Control loop monitor: "
        "_read_json(CONFIG_PATH) or {}"),
}

_DEV_FILES = frozenset({
    "CLAUDE.md", "WAKEUP_NOTES.md", "ROADMAP.md", "BACKLOG.md",
    "RC-NEXT-SESSION.txt", "atlas.html", "mission_control.py",
    "conftest.py", "pytest.ini", "mypy.ini", "ruff.toml", "requirements.in",
    ".gitattributes", ".nojekyll", "ops/status_board.json",
    "ops/claude_settings.example.json", "ops/lane_worktrees.example.json",
    "ops/moon_sync_repos.example.json", "scripts/start_claude.ps1",
    "scripts/bootstrap_dev.ps1", "scripts/bootstrap_dev.cmd",
    "scripts/install_hooks.py",
})

_BOOT_FILES = frozenset({
    "ops/install_startup.bat",
    "ops/autostart_on_login.bat",
    "ops/rc_league_watcher.ps1",
    "ops/rc_watcher_launch.vbs",
    "ops/phase3_install.ps1",
    "ops/phase3_install_periodic_audit.ps1",
})
_BOOT_RES = (
    re.compile(r"^ops/RC-[^/]*\.xml$"),
    re.compile(r"^ops/install_RC_[^/]*\.ps1$"),
    re.compile(r"^tools/install_[^/]*\.ps1$"),
    re.compile(r"^tools/[^/]*_install\.ps1$"),
)
_TASK_DRIVER_RE = re.compile(r"^tools/legion_[^/]*\.ps1$")
# PKG-7: the operator's one-time cutover (unregisters / re-imports RC-* tasks).
_TASK_DRIVER_FILES = frozenset({"tools/launcher_cutover.ps1"})

_KILL_FILES = frozenset({
    "ops/launch_new_system.bat",
    "scripts/restart.bat",
    "scripts/kill.bat",
    "scripts/restart_clean.bat",
})

_TEST_SEGMENTS = frozenset({"tests", "test"})
_SCRATCH_SEGMENTS = frozenset({"scratch", "_scratch", ".scratch", "tmp", "_tmp",
                               "_archive", "__pycache__"})
_SCRATCH_SUFFIXES = (".bak", ".orig", ".rej")


def exclusion_reason(rel: str, *, distribution: bool = False) -> Optional[str]:
    """Return why `rel` (a repo-relative forward-slash path) never ships, else None.

    `distribution=True` adds the RM-2163 gate on top of the own-box rules; the
    default answers exactly as before.
    """
    rel = rel.replace("\\", "/").lstrip("/")
    if distribution and rel in DISTRIBUTION_GATED:
        return R_DISTRIBUTION
    return _own_box_reason(rel)


# A secret by file name (denylist / pattern / suffix, minus the named
# non-secrets) or by a secret-holding folder anywhere above it (.wrangler).
def _is_secret_path(low: str, parts: list) -> bool:
    if any(seg.lower() in _SECRET_SEGMENTS for seg in parts[:-1]):
        return True
    return low not in _SECRET_NAME_OK and (
        any(r.search(low) for r in _SECRET_NAME_RES) or low.endswith(_SECRET_SUFFIXES))


def _own_box_reason(rel: str) -> str | None:
    """Apply the own-box exclusion rules (`rel` already normalised)."""
    parts = rel.split("/")
    name = parts[-1]
    low = name.lower()
    if _is_secret_path(low, parts):
        return R_SECRET
    if rel in _HOST_CONFIG:
        return R_HOST
    if rel.startswith(_RUNTIME_PREFIXES) or low.endswith(_RUNTIME_SUFFIXES):
        return R_RUNTIME
    if name == IGNORE_FILE_NAME:
        return None
    for prefix, reason in _DEV_PREFIXES:
        if rel.startswith(prefix):
            return reason
    if any(seg in _TEST_SEGMENTS for seg in parts[:-1]) or (
            low.startswith("test_") and low.endswith(".py")) or low == "conftest.py":
        return R_TEST
    if any(seg in _SCRATCH_SEGMENTS for seg in parts[:-1]) or low.endswith(_SCRATCH_SUFFIXES):
        return R_SCRATCH
    if rel in _DEV_FILES or _TOOLS_DOC_RE.match(rel):
        return R_DEV
    if rel in _BUILD_FILES:
        return R_BUILD
    if rel in _NOT_THE_APP:
        return _NOT_THE_APP[rel]
    if _PHASE3_RE.match(rel):
        return R_PHASE3
    if rel in _BOOT_FILES or any(r.match(rel) for r in _BOOT_RES):
        return R_BOOT
    if _TASK_DRIVER_RE.match(rel) or rel in _TASK_DRIVER_FILES:
        return R_TASKS
    if rel in _KILL_FILES:
        return R_KILL
    return None


# --------------------------------------------------------------------------- #
# Boot-signature content scan (plan intent 3: never start at boot)
# --------------------------------------------------------------------------- #
# The exclusion rules above name the installers known at PKG-4; this scan
# catches the next one. Every included text file (NUL-free head, at most
# BOOT_SCAN_MAX_BYTES - a boot installer is never a multi-MB data table) is
# matched against these signatures, and ANY hit the allow-list below does not
# name, file by file and signature by signature, fails the build.
BOOT_SIGNATURES = (
    ("schtasks", re.compile(r"\bschtasks(?:\.exe)?\b", re.I)),
    ("schtasks /Create", re.compile(r"\bschtasks(?:\.exe)?\b.{0,160}?/create\b",
                                    re.I | re.S)),
    ("Register-ScheduledTask", re.compile(r"\bRegister-ScheduledTask\b", re.I)),
    ("New-ScheduledTaskTrigger", re.compile(r"\bNew-ScheduledTaskTrigger\b", re.I)),
    ("ScheduledTask cmdlet", re.compile(
        r"\b(?:Register|Unregister|New|Set|Enable|Disable|Start|Stop|Get)"
        r"-ScheduledTask\w*", re.I)),
    ("-AtStartup", re.compile(r"-AtStartup\b", re.I)),
    ("-AtLogOn", re.compile(r"-AtLogOn\b", re.I)),
    ("Run registry key", re.compile(r"CurrentVersion\\{1,2}Run(?:Once)?\b", re.I)),
    ("Startup folder", re.compile(
        r"Programs(?:\\{1,2}|/)Startup\b|shell:(?:common\s?)?startup\b"
        r"|GetFolderPath\(\s*['\"]?(?:Common)?Startup|SpecialFolder\]::(?:Common)?Startup"
        r"|CSIDL_(?:COMMON_)?STARTUP|FOLDERID_(?:Common)?Startup", re.I)),
    ("login item", re.compile(r"\bsetLoginItemSettings\b|\bopenAtLogin\b")),
    ("Task Scheduler COM", re.compile(r"\bSchedule\.Service\b", re.I)),
)
BOOT_SCAN_MAX_BYTES = 2 * 1024 * 1024
# Cheap literal prefilter: every signature contains one of these (lower-cased),
# so a file holding none of them cannot match and skips the regex pass.
_BOOT_ANCHORS = ("schtasks", "scheduledtask", "-atstartup", "-atlogon",
                 "currentversion", "startup", "loginitem", "openatlogin",
                 "schedule.service")

# rel -> (signatures it may carry, why it still ships). Kept tight: a new
# signature in an allow-listed file is still a failure.
BOOT_SCAN_ALLOW = {
    "core/daemon_slayer_client.py": (
        frozenset({"schtasks"}),
        "DsWatchdog runs / queries an EXISTING RC-DaemonSlayer task and falls back "
        "to a direct child where none is registered (plan S9); it creates no task"),
    "core/port_handoff.py": (
        frozenset({"schtasks"}),
        "docstring measurement note about `schtasks /End` + `/Run`; runs nothing"),
    "dashboard/routes_loop_monitor.py": (
        frozenset({"schtasks"}),
        "a command-name token in the loop monitor's classifier list; runs nothing"),
    "ops/rc_supervisor.py": (
        frozenset({"schtasks"}),
        "FROZEN supervisor: `schtasks /Run RC-Phase3-Supervisor` of an existing task, "
        "breaker-bounded (plan S9); it creates no task"),
    # REL-7 (ADR-021 D7) narrowed intent 3 to "never BY DEFAULT": this is the ONE
    # module allowed to register a login item, only after the user ticks a tray
    # option (both default OFF, pinned by rc-shell/test/launcher_wiring.test.js).
    "rc-shell/src/login_item.js": (
        frozenset({"login item"}),
        ("REL-7 opt-in login item (tray: Launch at Windows startup / when the Riot "
         "Client opens), both default OFF; no task, no Run-key write of its own")),
    "tools/ds_keepalive.py": (
        frozenset({"schtasks"}),
        "`schtasks /Query` only: asks whether RC-DaemonSlayer is registered and stands "
        "down while it is absent (true-audit S144-T-708); it creates and runs no task"),
}


def _scan_text(path: Path, skipped: Optional[list] = None, rel: str = "") -> Optional[str]:
    try:
        if path.stat().st_size > BOOT_SCAN_MAX_BYTES:
            if skipped is not None:
                skipped.append(rel)
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def boot_signature_hits(root: Path, rels: Iterable[str],
                        skipped: Optional[list] = None) -> dict:
    """rel -> sorted signature names found in that file. Files over the size
    cap are appended to `skipped` (recorded in the manifest), never hidden."""
    hits = {}
    for rel in rels:
        text = _scan_text(Path(root) / rel, skipped, rel)
        if text is None:
            continue
        low = text.lower()
        if not any(a in low for a in _BOOT_ANCHORS):
            continue
        found = sorted(name for name, rx in BOOT_SIGNATURES if rx.search(text))
        if found:
            hits[rel] = found
    return hits


def boot_violations(hits: dict, allow: Optional[dict] = None) -> list:
    """'rel: signatures' for every hit the allow-list does not cover."""
    allow = BOOT_SCAN_ALLOW if allow is None else allow
    out = []
    for rel, names in sorted(hits.items()):
        allowed = allow.get(rel, (frozenset(), ""))[0]
        extra = [n for n in names if n not in allowed]
        if extra:
            out.append(f"{rel}: {', '.join(extra)}")
    return out


# Whole files, binary included: a key does not stop being a key past a size
# cap. An unreadable file reads as a hit (a gate that cannot read a file
# cannot clear it). The matched value never leaves key_content_hits.
def key_content_hits(root: Path, rels: Iterable[str]) -> list:
    """Return (rel, class) for every file whose bytes hold a key shape."""
    out = []
    for rel in sorted(rels):
        try:
            data = (Path(root) / rel).read_bytes()
        except OSError:
            out.append((rel, "unreadable"))
            continue
        low = data.lower()
        out.extend((rel, name) for name, literal, rx in KEY_CONTENT_PATTERNS
                   if literal in low and rx.search(data))
    return out


def _key_hit_lines(hits: list) -> list:
    return [f"{rel} ({name})" for rel, name in hits]


# The two content scans build() runs over the files that would ship: an
# un-allow-listed boot signature, then (C45b) any key-shaped content.
def _ship_scan_refusal(root: Path, include: Iterable[str],
                       boot_hits: dict) -> str | None:
    boot_bad = boot_violations(boot_hits)
    if boot_bad:
        return ("boot / scheduled-task signatures in files that would ship (exclude "
                "the file, or allow-list it in BOOT_SCAN_ALLOW with a reason): "
                + "; ".join(boot_bad))
    key_hits = key_content_hits(root, include)
    if key_hits:
        return ("key or secret content in files that would ship (ADR-021 D4: a "
                "distribution build never carries a key; remove it from the file, "
                "never allow-list it): " + "; ".join(_key_hit_lines(key_hits)[:20]))
    return None


# python-embed/ is third-party (certifi's cacert.pem is not a secret), so
# only key / token NAMES count there, not the certificate suffixes.
def _is_runtime_key_name(name: str) -> bool:
    low = name.lower()
    if low in _SECRET_NAME_OK:
        return False
    return low in KEY_FILE_NAMES or any(r.search(low) for r in _SECRET_NAME_RES)


# --------------------------------------------------------------------------- #
# Git index
# --------------------------------------------------------------------------- #
class BundleError(RuntimeError):
    """A refused bundle build."""


def _default_git_runner(cmd: list, cwd: Path) -> tuple:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, timeout=120,
                              creationflags=flags)
    except (OSError, subprocess.SubprocessError):
        return 127, b""
    return proc.returncode, proc.stdout


def git_index_files(root: Path, *, git_runner: Optional[Callable] = None) -> list:
    """Every path in the git index of `root`; raises BundleError on any failure."""
    rc, out = (git_runner or _default_git_runner)(["git", "ls-files", "-z"], Path(root))
    if rc != 0:
        raise BundleError(f"git ls-files failed (exit {rc}); refusing to guess the file set")
    files = sorted({p for p in out.decode("utf-8", errors="strict").split("\0") if p})
    if not files:
        raise BundleError("git ls-files returned an empty index; refusing to build")
    return files


def _git_text(root: Path, args: list, git_runner: Optional[Callable]) -> Optional[str]:
    rc, out = (git_runner or _default_git_runner)(["git", *args], Path(root))
    if rc != 0:
        return None
    return out.decode("utf-8", errors="replace").strip()


def modified_tracked_files(root: Path, *, git_runner: Optional[Callable] = None) -> list:
    """Tracked paths whose working copy or index entry differs from HEAD
    (`git status --porcelain -z --untracked-files=no`). The bundle copies the
    working tree, so any of these makes it differ from `source_commit`.
    Raises BundleError when git cannot say."""
    rc, out = (git_runner or _default_git_runner)(
        ["git", "status", "--porcelain=v1", "-z", "--untracked-files=no"], Path(root))
    if rc != 0:
        raise BundleError(f"git status failed (exit {rc}); cannot prove a clean source")
    tokens = out.decode("utf-8", errors="strict").split("\0")
    paths, i = [], 0
    while i < len(tokens):
        tok = tokens[i]
        i += 1
        if len(tok) < 4:
            continue
        xy, path = tok[:2], tok[3:]
        paths.append(path)
        if "R" in xy or "C" in xy:
            i += 1  # the rename / copy source follows as its own token
    return sorted(set(paths))


# --------------------------------------------------------------------------- #
# Plan
# --------------------------------------------------------------------------- #
def is_lfs_pointer(path: Path) -> bool:
    try:
        if path.stat().st_size > _LFS_POINTER_MAX:
            return False
        with open(path, "rb") as fh:
            return fh.read(len(LFS_POINTER_PREFIX)) == LFS_POINTER_PREFIX
    except OSError:
        return False


@dataclass
class BundlePlan:
    include: list = field(default_factory=list)
    excluded: dict = field(default_factory=dict)
    lfs_pointers: list = field(default_factory=list)
    missing_on_disk: list = field(default_factory=list)


def distribution_universe(universe: frozenset) -> frozenset:
    """Return the repo files a distribution bundle can resolve an import to.

    That is the index minus DISTRIBUTION_GATED. A kept module's guarded
    `try: import` of a gated one then resolves to nothing (it is not a closure
    edge); an unguarded import of it is refused by `unguarded_gated_imports`.
    """
    return frozenset(universe) - DISTRIBUTION_GATED


def gated_route_hits(root: Path, rels: Iterable[str]) -> list:
    """Return the files among `rels` (under `root`) that register a gated route.

    The routes are GET /api/tft/scouting and POST /api/scouting, matched as a
    quoted path literal.
    """
    root = Path(root)
    hits = []
    for rel in sorted(set(rels)):
        if not rel.endswith(".py"):
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if _GATED_ROUTE_RE.search(text):
            hits.append(rel)
    return hits


_GATED_MODULES = frozenset(rel[:-3].replace("/", ".") for rel in DISTRIBUTION_GATED)
_IMPORT_GUARDS = frozenset(
    {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"})


def _try_guards_imports(node: ast.Try) -> bool:
    """Return True when a handler of this `try` catches a failed import."""
    for handler in node.handlers:
        kinds = (handler.type.elts if isinstance(handler.type, ast.Tuple)
                 else [handler.type])
        if handler.type is None or any(
                isinstance(k, ast.Name) and k.id in _IMPORT_GUARDS for k in kinds):
            return True
    return False


def _import_targets(node: ast.AST, rel: str) -> list:
    """Dotted module names an Import / ImportFrom node can bind (absolute)."""
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    base = node.module or ""
    if node.level:
        pkg = rel.split("/")[:-1]
        pkg = pkg[:len(pkg) - (node.level - 1)] if node.level > 1 else pkg
        base = ".".join(pkg + ([node.module] if node.module else []))
    return [base] + [f"{base}.{a.name}" if base else a.name for a in node.names]


def _walk_gated_imports(node: ast.AST, rel: str, found: list, *,
                        guarded: bool = False) -> None:
    """Append `rel: module` to `found` for each unguarded gated import in `node`."""
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        if not guarded:
            found.extend(f"{rel}: {t}" for t in _import_targets(node, rel)
                         if t in _GATED_MODULES)
        return
    if isinstance(node, ast.Try):
        inner = guarded or _try_guards_imports(node)
        for stmt in node.body:
            _walk_gated_imports(stmt, rel, found, guarded=inner)
        for stmt in [*node.handlers, *node.orelse, *node.finalbody]:
            _walk_gated_imports(stmt, rel, found, guarded=guarded)
        return
    for child in ast.iter_child_nodes(node):
        _walk_gated_imports(child, rel, found, guarded=guarded)


def unguarded_gated_imports(root: Path, rels: Iterable[str]) -> list:
    """Return `file: module` for each unguarded import of a gated module.

    Scans `rels` for imports of DISTRIBUTION_GATED modules that no `try`
    catching ImportError (or Exception) wraps. A public bundle does not carry
    the module, so such an import would crash it at start-up or at call time.
    """
    root = Path(root)
    found: list = []
    for rel in sorted(set(rels)):
        if not rel.endswith(".py"):
            continue
        try:
            tree = ast.parse((root / rel).read_bytes(), filename=rel)
        except (OSError, SyntaxError, ValueError):
            continue
        _walk_gated_imports(tree, rel, found)
    return sorted(set(found))


# s185 C49 (installer size): per-patch generation folders whose reader serves
# only the NEWEST generation holding a given file name. The laning tables
# (core/laning_scenario_precompute.py load_laning_scenarios) read the current
# patch's table, else the newest patch folder that has one (_latest_available_
# patch); no runtime caller pins an older patch. Measured at C49: the two
# superseded generations are 4 tables, 252 MB on disk, ~9 MB of installer.
R_SUPERSEDED = ("superseded data generation: its reader serves only the newest "
                "patch folder holding the same file")
GENERATION_ROOTS = ("data/daemon_slayer/laning_scenarios/",)


def _generation_key(patch: str) -> tuple:
    return tuple(int(p) if p.isdigit() else -1 for p in patch.split("."))


_GENERATION_DEPTH = 2   # `<patch>/<name>` under a GENERATION_ROOTS entry


def superseded_generations(index_files: Iterable[str]) -> set:
    """Return the GENERATION_ROOTS files a same-named newer-patch file supersedes."""
    # Layout `<root><patch>/<name>`; patches compare in numeric order.
    groups: dict = {}
    for rel in index_files:
        for base in GENERATION_ROOTS:
            parts = rel[len(base):].split("/") if rel.startswith(base) else []
            if len(parts) == _GENERATION_DEPTH:
                groups.setdefault((base, parts[1]), []).append((parts[0], rel))
    out = set()
    for gens in groups.values():
        newest = max(gens, key=lambda g: _generation_key(g[0]))
        out.update(rel for _patch, rel in gens if rel != newest[1])
    return out


def plan_bundle(root: Path, index_files: Iterable[str], *,
                distribution: bool = False) -> BundlePlan:
    root = Path(root)
    plan = BundlePlan()
    superseded = superseded_generations(set(index_files))
    for rel in sorted(set(index_files)):
        reason = exclusion_reason(rel, distribution=distribution) or (
            R_SUPERSEDED if rel in superseded else None)
        if reason:
            plan.excluded.setdefault(reason, []).append(rel)
            continue
        path = root / rel
        if not path.is_file():
            plan.missing_on_disk.append(rel)
        elif is_lfs_pointer(path):
            plan.lfs_pointers.append(rel)
        else:
            plan.include.append(rel)
    return plan


# --------------------------------------------------------------------------- #
# Import closure
# --------------------------------------------------------------------------- #
@dataclass
class Closure:
    files: set = field(default_factory=set)
    script_dir_imports: list = field(default_factory=list)
    unparsable: list = field(default_factory=list)
    missing_entries: list = field(default_factory=list)
    dynamic_imports: list = field(default_factory=list)


_DYNAMIC_IMPORTERS = {"import_module", "__import__"}

# Modules loaded through a NON-literal import_module the AST walk cannot read:
# app/_game_lifecycle.py does importlib.import_module(mp) for each coach in
# core/coach_registry.py MODE_COACH_MAP. The map is parsed (never hand-copied),
# so a new coach becomes a closure root on its own.
COACH_REGISTRY = "core/coach_registry.py"
COACH_REGISTRY_MAP = "MODE_COACH_MAP"


def registry_roots(root: Path, universe: frozenset) -> list:
    """Repo files for every coach module the registry names (empty when the
    registry is not in the index, e.g. a test fixture repo)."""
    if COACH_REGISTRY not in universe:
        return []
    try:
        tree = ast.parse((Path(root) / COACH_REGISTRY).read_bytes(), filename=COACH_REGISTRY)
    except (OSError, SyntaxError, ValueError) as exc:
        raise BundleError(f"{COACH_REGISTRY} unreadable: {exc}") from exc
    mapping = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == COACH_REGISTRY_MAP for t in node.targets):
            try:
                mapping = ast.literal_eval(node.value)
            except ValueError as exc:
                raise BundleError(f"{COACH_REGISTRY_MAP} is not a literal: {exc}") from exc
    if not isinstance(mapping, dict) or not mapping:
        raise BundleError(f"{COACH_REGISTRY} has no literal {COACH_REGISTRY_MAP}")
    out = []
    for value in mapping.values():
        modname = value[0] if isinstance(value, (tuple, list)) and value else None
        if not isinstance(modname, str):
            raise BundleError(f"{COACH_REGISTRY_MAP} entry without a module name: {value!r}")
        hit = _resolve(modname, ("",), universe)
        if hit is None:
            raise BundleError(f"{COACH_REGISTRY_MAP} names {modname}, not in the index")
        out.extend(hit[1])  # the module plus every parent package __init__
    return sorted(set(out))


def closure_roots(root: Path, universe: frozenset) -> list:
    """CLOSURE_ENTRIES plus the registry-loaded coach modules (and the package
    __init__ files importing them executes)."""
    return list(CLOSURE_ENTRIES) + [r for r in registry_roots(root, universe)
                                    if r not in CLOSURE_ENTRIES]


def _resolve(dotted: str, bases: tuple, universe: frozenset) -> Optional[tuple]:
    parts = [p for p in dotted.split(".") if p]
    if not parts:
        return None
    for base in bases:
        prefix = f"{base}/" if base else ""
        stem = prefix + "/".join(parts)
        for cand in (stem + ".py", stem + "/__init__.py"):
            if cand in universe:
                found = [cand]
                for i in range(1, len(parts)):
                    init = prefix + "/".join(parts[:i]) + "/__init__.py"
                    if init in universe:
                        found.append(init)
                return base, found
    return None


def _package_of(rel: str) -> list:
    pp = PurePosixPath(rel)
    return list(pp.parent.parts) if pp.parent.parts != (".",) else []


def _module_str_constants(tree: ast.AST) -> dict:
    """Module-level `NAME = "literal"` bindings (the shape the dashboard's
    `importlib.import_module(_LANES_MODULE)` call sites use)."""
    consts = {}
    for node in getattr(tree, "body", []):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and \
                isinstance(node.value.value, str):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    consts[t.id] = node.value.value
    return consts


def _imports_of(tree: ast.AST, rel: str) -> list:
    """(dotted name, is_relative, is_dynamic) for every import the module
    could execute: import statements, plus import_module / __import__ calls
    whose first argument is a literal or a module-level string constant."""
    names = []
    pkg = _package_of(rel)
    consts = _module_str_constants(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend((a.name, False, False) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                up = node.level - 1
                if up > len(pkg):
                    continue
                base = pkg[:len(pkg) - up] if up else list(pkg)
                mod = ".".join(base + ([node.module] if node.module else []))
                rel_flag = True
            else:
                mod = node.module or ""
                rel_flag = False
            if mod:
                names.append((mod, rel_flag, False))
            for a in node.names:
                if a.name != "*":
                    names.append((f"{mod}.{a.name}" if mod else a.name, rel_flag, False))
        elif isinstance(node, ast.Call) and node.args:
            f = node.func
            fname = f.attr if isinstance(f, ast.Attribute) else (
                f.id if isinstance(f, ast.Name) else "")
            if fname not in _DYNAMIC_IMPORTERS:
                continue
            arg = node.args[0]
            target = None
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                target = arg.value
            elif isinstance(arg, ast.Name) and arg.id in consts:
                target = consts[arg.id]
            if target and not target.startswith("."):
                names.append((target, False, True))
    return names


def import_closure(root: Path, entries: Iterable[str], universe: frozenset) -> Closure:
    """Repo files reachable by import from `entries`, resolved in `universe`.

    A script entry also searches its own folder (sys.path[0] for a script);
    a module found only there is listed in `script_dir_imports`, because the
    embedded runtime's ._pth puts no script folder on sys.path. Every
    resolved dynamic import is listed in `dynamic_imports`.
    """
    root = Path(root)
    out = Closure()
    for entry in entries:
        if entry not in universe:
            out.missing_entries.append(entry)
            continue
        entry_dir = str(PurePosixPath(entry).parent)
        bases = ("",) if entry_dir in ("", ".") else ("", entry_dir)
        queue = [entry]
        seen = set()
        while queue:
            rel = queue.pop()
            if rel in seen:
                continue
            seen.add(rel)
            out.files.add(rel)
            try:
                tree = ast.parse((root / rel).read_bytes(), filename=rel)
            except (OSError, SyntaxError, ValueError):
                out.unparsable.append(rel)
                continue
            for dotted, is_rel, is_dyn in _imports_of(tree, rel):
                hit = _resolve(dotted, ("",) if is_rel else bases, universe)
                if hit is None:
                    continue
                base, found = hit
                if base:
                    out.script_dir_imports.append(f"{rel}: {dotted} -> {found[0]}")
                if is_dyn:
                    out.dynamic_imports.append(f"{rel}: {dotted} -> {found[0]}")
                queue.extend(f for f in found if f not in seen)
    out.script_dir_imports = sorted(set(out.script_dir_imports))
    out.unparsable = sorted(set(out.unparsable))
    out.dynamic_imports = sorted(set(out.dynamic_imports))
    return out


# --------------------------------------------------------------------------- #
# Verify a finished bundle folder
# --------------------------------------------------------------------------- #
def _is_distribution_bundle(bundle_dir: Path, *, distribution: bool | None) -> bool:
    """Return `distribution` as given, else whether the bundle carries the marker."""
    if distribution is None:
        return (Path(bundle_dir) / DISTRIBUTION_MARKER).is_file()
    return distribution


def _distribution_problems(root: Path, rels: Iterable[str], *,
                           distribution: bool) -> list:
    """Return the RM-2163 problems among `rels` under `root` (none if own-box)."""
    if not distribution:
        return []
    rels = list(rels)
    out = [f"{rel}: registers /api/scouting or /api/tft/scouting ({R_DISTRIBUTION})"
           for rel in gated_route_hits(root, rels)]
    out.extend(f"{line}: unguarded import of a gated module ({R_DISTRIBUTION})"
               for line in unguarded_gated_imports(root, rels))
    return out


def _closure_refusal(closure: Closure, included: set, plan: BundlePlan, root: Path,
                     *, distribution: bool) -> str | None:
    """Return why the closure (or the RM-2163 scan) refuses the build, else None."""
    violations = sorted(closure.files - included)
    if violations:
        why = ", ".join(
            f"{v} ({exclusion_reason(v, distribution=distribution) or 'lfs pointer'})"
            for v in violations)
        return "the import closure needs files the exclusion rules drop: " + why
    problems = _distribution_problems(root, plan.include, distribution=distribution)
    if problems:
        return "distribution build refused (RM-2163): " + "; ".join(problems)
    return None


# --------------------------------------------------------------------------- #
# Startup reads of excluded files (s185 C49)
# --------------------------------------------------------------------------- #
# The import closure proves every MODULE ships; it says nothing about the data
# files those modules open. A literal path in a closure module - a pathlib
# join of string segments (`ROOT / "agents" / "state" / "x.json"`) or a string
# holding a slash - that names a tracked file the rules exclude is a read the
# bundle cannot satisfy. Each candidate is tried from the repo root and from
# the reader's own folder (`Path(__file__).parent / "x.json"`).
def excluded_map(plan: BundlePlan) -> dict:
    """Return {excluded rel: reason} from a plan."""
    return {rel: reason for reason, rels in plan.excluded.items() for rel in rels}


def _join_segments(node: ast.BinOp) -> list:
    """Return the trailing string segments of a `/` chain (empty if none)."""
    segs: list = []
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        right = node.right
        if isinstance(right, ast.Constant) and isinstance(right.value, str):
            segs.append(right.value)
        else:
            segs = []
        node = node.left
    return segs[::-1]


_MAX_PATH_LITERAL = 260   # MAX_PATH: a longer string literal is prose, not a path


def _path_candidates(node: ast.AST) -> list:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        segs = _join_segments(node)
        return ["/".join(segs)] if segs else []
    if isinstance(node, ast.Constant) and isinstance(node.value, str) \
            and "/" in node.value and len(node.value) < _MAX_PATH_LITERAL:
        return [node.value]
    return []


def excluded_path_reads(root: Path, rels: Iterable[str], excluded: dict) -> list:
    """Return sorted (excluded rel, reader rel, line) for each literal path naming one."""
    # Only the outermost `/` chain of an expression counts, so `a / "b" / "c"`
    # is one candidate, not three.
    root = Path(root)
    found = set()
    for rel in rels:
        if not rel.endswith(".py"):
            continue
        try:
            tree = ast.parse((root / rel).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        here = PurePosixPath(rel).parent.as_posix()
        inner = {id(n.left) for n in ast.walk(tree)
                 if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)}
        for node in ast.walk(tree):
            if id(node) in inner:
                continue
            for raw in _path_candidates(node):
                cand = raw.replace("\\", "/").strip("/")
                for target in (cand, cand if here == "." else f"{here}/{cand}"):
                    if target in excluded:
                        found.add((target, rel, node.lineno))
    return sorted(found)


def startup_read_refusal(root: Path, closure: Closure, included: set,
                         plan: BundlePlan) -> str | None:
    """Return why a closure module's read of an excluded file refuses the build."""
    readers = sorted(closure.files & included)
    hits = [h for h in excluded_path_reads(root, readers, excluded_map(plan))
            if h[0] not in OPTIONAL_EXCLUDED_READS and h[0] not in STARTUP_READ_FILES]
    if not hits:
        return None
    return ("the import closure reads files the exclusion rules drop (ship them via "
            "STARTUP_READ_FILES, or name an absence-tolerant read in "
            "OPTIONAL_EXCLUDED_READS): " + ", ".join(
                f"{target} ({reader}:{line})" for target, reader, line in hits))


_DERIVED_KEYS = frozenset({"version", "db", "_derived"})


def _is_derived_copy(path: Path) -> bool:
    """Report whether `path` holds a derive_resolved_decisions() shaped copy."""
    try:
        data = json.loads(Path(path).read_bytes().decode("ascii"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and "_derived" in data and set(data) <= _DERIVED_KEYS


def derived_startup_files(root: Path, universe: Iterable[str]) -> dict:
    """Return {rel: derived bytes} for each STARTUP_READ_FILES entry the index tracks."""
    # A tracked entry that cannot be derived raises BundleError.
    out = {}
    tracked = set(universe)
    for rel, derive in sorted(STARTUP_READ_FILES.items()):
        if rel not in tracked:
            continue
        try:
            out[rel] = derive((Path(root) / rel).read_bytes())
        except (OSError, ValueError, KeyError, TypeError) as exc:
            msg = f"{rel}: cannot derive the startup copy ({type(exc).__name__})"
            raise BundleError(msg) from exc
    return out


def _write_bundle_files(root: Path, out: Path, include: Iterable[str], derived: dict) -> dict:
    """Copy `include` from `root` and write the `derived` bytes; return {rel: sha256}."""
    files = {}
    for rel in include:
        dst = out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, dst)
        files[rel] = _sha256(dst)
    for rel, data in derived.items():   # s185 C49: STARTUP_READ_FILES
        dst = out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        files[rel] = _sha256(dst)
    return files


def _write_distribution_marker(out: Path, *, distribution: bool) -> None:
    """Write the DISTRIBUTION_BUILD marker at the bundle root (distribution only)."""
    if distribution:
        (out / DISTRIBUTION_MARKER).write_text(
            "distribution build (AMBERSTONE_PUBLIC_APP section 2a RULINGS D and E)\n",
            encoding="utf-8", newline="\n")


def _closure_universe(universe: frozenset, *, distribution: bool) -> frozenset:
    """Return the files an import may resolve to when building for `distribution`."""
    return distribution_universe(universe) if distribution else universe


def _bundle_file_reason(rel: str, path: Path, *, distribution: bool) -> str | None:
    """Return why a staged file must not ship, or None."""
    if rel in STARTUP_READ_FILES:
        # s185 C49: ships, but only as the derived copy, never whole.
        if _is_derived_copy(path):
            return None
        return "not the derived startup copy (the tracked file never ships whole)"
    return exclusion_reason(rel, distribution=distribution)


def verify_bundle(bundle_dir: Path, *, distribution: bool | None = None) -> list:
    """Return the problems in a staged bundle (empty list = clean).

    `distribution=None` reads the DISTRIBUTION_BUILD marker, so the package and
    smoke steps enforce RM-2163 on a distribution bundle without a flag.
    """
    bundle_dir = Path(bundle_dir)
    distribution = _is_distribution_bundle(bundle_dir, distribution=distribution)
    problems = []
    secret = bundle_dir / "API-Key-Claude.txt"
    if secret.exists():
        problems.append("API-Key-Claude.txt: " + R_SECRET)
    if (bundle_dir / "ops" / "runtime").exists():
        problems.append("ops/runtime/: " + R_RUNTIME)
    scan = []
    for path in sorted(bundle_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(bundle_dir).as_posix()
        if rel == "API-Key-Claude.txt":
            continue
        if rel.startswith(EMBED_DIR_NAME + "/"):
            # The runtime is third-party content checked by its own stamp
            # (certifi's cacert.pem is not a secret); only key files matter:
            # every loader's key file name and the named secret rules (C45b),
            # not the certificate suffixes.
            if _is_runtime_key_name(path.name):
                problems.append(f"{rel}: {R_SECRET}")
            continue
        reason = _bundle_file_reason(rel, path, distribution=distribution)
        if reason:
            problems.append(f"{rel}: {reason}")
        elif is_lfs_pointer(path):
            problems.append(f"{rel}: git-lfs pointer, not the real file")
        elif rel not in GENERATED_FILES:
            # The generated manifests list the signature names themselves.
            scan.append(rel)
    problems.extend(_distribution_problems(bundle_dir, scan, distribution=distribution))
    for line in boot_violations(boot_signature_hits(bundle_dir, scan)):
        problems.append(f"{line}: boot / scheduled-task signature not allow-listed")
    # Key content (C45b): every shipped non-runtime file, generated ones too.
    content = [*scan, *(g for g in sorted(GENERATED_FILES)
                        if (bundle_dir / g).is_file())]
    problems.extend(f"{line}: key or secret content ({R_SECRET})"
                    for line in _key_hit_lines(key_content_hits(bundle_dir, content)))
    return problems


# --------------------------------------------------------------------------- #
# Updater ownership baseline (PKG-6b)
# --------------------------------------------------------------------------- #
# REL-1 (ADR-021 D2): core/version.py is the single version source. Imported
# here, below the sys.path bootstrap, so the phase-journal marker line cites
# above (docs/ARCHITECTURE.md) keep their lines; a plain import, not __import__.
from core import version as version_mod  # noqa: E402


def resolve_backend_version(version: Optional[str], backend_version: Optional[str],
                            repo: Path | None = None) -> str:
    """The backend version the install reports to the updater: an explicit
    --backend-version (must be semver; a leading v is dropped), else the
    built repo's core/version.py RC_VERSION when it is semver (REL-1, ADR-021
    D2: the single version source), else the bundle version when it is
    semver (a release build), else DEFAULT_BACKEND_VERSION."""
    if backend_version is not None:
        ver = _strip_v(str(backend_version))
        if not updater_mod.VERSION_RE.match(ver):
            raise BundleError(f"--backend-version must be semver [v]X.Y.Z[-pre]: "
                              f"{backend_version!r}")
        return ver
    source = version_mod.read_rc_version(repo) if repo is not None else None
    if source and updater_mod.VERSION_RE.match(source):
        return source
    if version and updater_mod.VERSION_RE.match(_strip_v(version)):
        return _strip_v(version)
    return DEFAULT_BACKEND_VERSION


def _strip_v(version: str) -> str:
    """A release tag spelling ("v1.2.3") names the same version."""
    v = version.strip()
    return v[1:] if v[:1] in ("v", "V") else v


def backend_manifest(out: Path, files: dict, version: str) -> dict:
    """backend-manifest.json for the staged bundle `out`: every shipped file
    a release payload may legally replace (the updater's own path check, and
    not ignored by the bundle's shipped .gitignore files), with its sha256
    and size. Everything else ships but is never update-owned."""
    out = Path(out)
    try:
        ignore = updater_mod.IgnoreRules.for_install(out)
    except updater_mod.UpdateError:
        ignore = None   # the updater then refuses every update anyway
        _info("no root .gitignore in the bundle: the updater will refuse updates")
    entries, total = [], 0
    for rel in sorted(files):
        try:
            updater_mod.check_payload_path(rel)
        except updater_mod.UpdateError:
            continue
        if ignore is not None and ignore.ignored(rel):
            continue
        size = (out / rel).stat().st_size
        if size > updater_mod.MAX_FILE_BYTES or total + size > updater_mod.MAX_TOTAL_BYTES:
            continue
        total += size
        entries.append({"path": rel, "sha256": files[rel], "size": size})
    return {"schema": updater_mod.SCHEMA, "kind": updater_mod.KIND, "version": version,
            # REL-4: a prerelease rides the beta channel (the old dev name).
            "channel": updater_mod.PRERELEASE_CHANNELS[0] if "-" in version
            else updater_mod.DEFAULT_CHANNEL, "files": entries}


def write_backend_manifest(out: Path, files: dict, version: str) -> int:
    """Write it atomically and re-read it through the updater's own schema
    check (a baseline the updater cannot parse is no baseline). Returns the
    number of update-owned files."""
    doc = backend_manifest(out, files, version)
    data = (json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")
    updater_mod.parse_manifest_bytes(data, require_archive=False)
    tmp = Path(out) / (INSTALLED_MANIFEST + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(Path(out) / INSTALLED_MANIFEST)
    return len(doc["files"])


# --------------------------------------------------------------------------- #
# Shell backend pin (s185 C45b, ADR-021 D3)
# --------------------------------------------------------------------------- #
# The shell carries {version, manifestSha256} of the backend it ships as
# package.json `amberstoneBackendPin` (rc-shell/src/backend_update.js pinFrom
# reads it; the update cycle refuses a release of that version whose manifest
# bytes differ). The build writes it into the SHELL STAGING copy of
# package.json, the one electron-builder packs, and never the tracked
# rc-shell/package.json: that file ships in this bundle, so pinning it would
# change the very manifest it pins (no fixed point), and it would dirty every
# checkout. tools/build_shell.py stages the shell and passes the copy here.
PIN_KEY = "amberstoneBackendPin"


# The pin is read back through the updater's own schema check (a manifest the
# updater cannot parse pins nothing); a failure raises BundleError.
def backend_pin(bundle_dir: Path) -> dict:
    """Return {version, manifestSha256} of the bundle's backend-manifest.json.

    manifestSha256 is updater.manifest_pin_digest (s185 C47): the cycle
    compares it with the RELEASE manifest backend-<ver>.json, which carries
    an archive block this installed manifest lacks, so both sides hash the
    archive-free canonical form, never the raw bytes.
    """
    raw, man = _installed_manifest(Path(bundle_dir) / INSTALLED_MANIFEST)
    return {"version": man.version, "manifestSha256": updater_mod.manifest_pin_digest(raw)}


def _installed_manifest(path: Path) -> tuple:
    try:
        raw = path.read_bytes()
        man = updater_mod.parse_manifest_bytes(raw, require_archive=False)
    except (OSError, updater_mod.UpdateError) as exc:
        msg = f"{INSTALLED_MANIFEST} unreadable: {exc}"
        raise BundleError(msg) from exc
    return raw, man


def _read_shell_package(path: Path) -> dict:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        msg = f"shell package.json unreadable: {exc}"
        raise BundleError(msg) from exc
    if not isinstance(doc, dict):
        msg = "shell package.json is not a JSON object"
        raise BundleError(msg)
    return doc


# Atomic, ASCII + LF, every other key kept in its order.
def write_shell_pin(package_json: Path, bundle_dir: Path) -> dict:
    """Set the package.json amberstoneBackendPin to backend_pin(); return it."""
    pin = backend_pin(bundle_dir)
    path = Path(package_json)
    doc = _read_shell_package(path)
    doc[PIN_KEY] = pin
    data = (json.dumps(doc, indent=2, ensure_ascii=True) + "\n").encode("ascii")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return pin


def shell_pin_problems(package_json: Path, bundle_dir: Path) -> list:
    """Return every way the shell pin disagrees with the bundle's manifest."""
    try:
        want = backend_pin(bundle_dir)
        doc = _read_shell_package(Path(package_json))
    except BundleError as exc:
        return [str(exc)]
    pin = doc.get(PIN_KEY)
    if not isinstance(pin, dict):
        return [f"no {PIN_KEY} in the shell package.json"]
    return [f"{PIN_KEY}.{key} is {pin.get(key)!r}, the backend manifest says {value!r}"
            for key, value in want.items() if pin.get(key) != value]


def _pin_target_problem(root: Path, package_json: Path | None) -> str | None:
    if package_json is None:
        return None
    r, p = Path(root).resolve(), Path(package_json).resolve()
    if r == p or r in p.parents:
        return ("--shell-package must be the shell STAGING copy outside the repo: "
                "the tracked package.json ships in this bundle, so pinning it would "
                "change the manifest it pins (tools/build_shell.py stages one)")
    if not p.is_file():
        return f"--shell-package is not a file: {p}"
    return None


def _write_and_check_pin(package_json: Path, out: Path) -> str | None:
    try:
        pin = write_shell_pin(package_json, out)
    except (BundleError, OSError) as exc:
        return f"shell pin not written: {exc}"
    bad = shell_pin_problems(package_json, out)
    if bad:
        return "shell pin read-back failed: " + "; ".join(bad)
    _info(f"{PIN_KEY} {pin['version']} {pin['manifestSha256'][:12]}... written to "
          f"{package_json.name}")
    return None


# The pin step of build(): nothing to do without a shell package; else a
# list holding the one write / read-back problem, or empty.
def _pin_step(shell_package: Path | None, out: Path) -> list:
    if shell_package is None:
        return []
    problem = _write_and_check_pin(Path(shell_package), out)
    return [problem] if problem else []


# --------------------------------------------------------------------------- #
# Build
# --------------------------------------------------------------------------- #
def _sha256(path: Path) -> str:
    return embed_mod.sha256_file(path)


def _err(msg: str) -> None:
    print(f"  ERROR   {msg}", file=sys.stderr)


def _info(msg: str) -> None:
    print(f"  INFO    {msg}")


def check_output_dir(root: Path, out: Path, *, marker: str = MANIFEST_NAME,
                     marker_key: str = "build_tool",
                     marker_value: str = BUILD_TOOL) -> Optional[str]:
    """Why `out` may not be wiped and rebuilt (None = safe). Shared with
    tools/build_installer.py: never the repo root or a folder holding it;
    inside the repo only under an excluded tree (dist/); an existing non-empty
    folder only when it holds `marker` written by the same tool."""
    r, o = Path(root).resolve(), Path(out).resolve()
    if o == r:
        return "output dir cannot be the repo root"
    if o in r.parents:
        return "output dir cannot contain the repo root"
    if r in o.parents and exclusion_reason(o.relative_to(r).as_posix() + "/x") is None:
        return "output dir inside the repo must be under an excluded tree (e.g. dist/)"
    if o.exists():
        if not o.is_dir():
            return "output path exists and is not a folder"
        if any(o.iterdir()):
            try:
                man = json.loads((o / marker).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                man = {}
            if not isinstance(man, dict) or man.get(marker_key) != marker_value:
                return (f"output dir is not empty and holds no previous {marker_value} "
                        "output; refusing to delete it")
    return None


def _readme(version: str, python_line: str) -> str:
    return f"""# {BUNDLE_NAME} - portable bundle

Built by {BUILD_TOOL} (PKG-4). Version: {version}.
Python: {python_line}

## First run

1. Optional: put an Anthropic API key in API-Key-Claude.txt next to start.bat.
   Coaching panels need it; DS math and the deterministic coach do not.
   (start.bat still refuses to start without one - PACKAGING_PLAN S11.)
2. Run start.bat. Nothing is registered to start at boot or at logon.

## Not included, on purpose

- API keys (API-Key-Claude.txt, API-Key-Riot.txt), per-host config
  (ops/local_hosts.json), TLS certificates, logs and runtime state.
  ops/runtime/ and logs/ are created on first start.
- Developer tooling: tests, docs, the headless loop, the fleet kit, CI
  config, git hooks.
- Boot-start installers and scripts that kill python by image name.

## Licences

LICENSE (Apache-2.0) covers the source; NOTICE names the third-party data
under data/ that it does NOT cover. python-embed/LICENSE.txt and
python-embed/{embed_mod.STAMP_NAME} record the runtime's licences, including
the opencv ffmpeg DLL and certifi decisions.
"""


def build(root: Path = _PROJECT_ROOT, output_dir: Path = DEFAULT_OUTPUT, *,
          embed: str = "build", embed_dir: Optional[Path] = None,
          embed_pin: Optional[embed_mod.EmbedPin] = None,
          embed_options: Optional[embed_mod.EmbedOptions] = None,
          embed_cache: Optional[Path] = None, embed_zip: Optional[Path] = None,
          opener: Optional[Callable] = None, pip_runner: Optional[Callable] = None,
          host_version=None, skip_lfs_pointers: bool = False,
          version: Optional[str] = None, dry_run: bool = False,
          allow_dirty: bool = False, git_runner: Optional[Callable] = None,
          backend_version: Optional[str] = None,
          distribution: bool = False,
          shell_package: Path | None = None) -> int:
    """Stage the bundle. Returns 0 built, 1 refused / failed, 2 dry-run ok.

    `distribution=True` stages the PUBLIC bundle (RM-2163): the gated scouting
    files are dropped, a route registration or a hard import of one refuses the
    build, and the DISTRIBUTION_BUILD marker is written.
    `shell_package` (C45b) = the shell STAGING package.json that receives the
    amberstoneBackendPin of the manifest this build writes.
    """
    root, out = Path(root), Path(output_dir)
    if embed not in ("build", "dir", "none"):
        _err(f"unknown embed mode {embed!r}")
        return 1
    pin = embed_pin or embed_mod.PINS[embed_mod.DEFAULT_VERSION]
    options = embed_options or embed_mod.EmbedOptions()
    try:
        backend_ver = resolve_backend_version(version, backend_version, root)
    except BundleError as exc:
        _err(str(exc))
        return 1
    version = version or datetime.date.today().strftime("%Y%m%d")
    print(f"{BUNDLE_NAME} bundle builder: version {version} (backend {backend_ver}), "
          f"runtime mode {embed}" + ", DISTRIBUTION" * distribution)

    problem = check_output_dir(root, out) or _pin_target_problem(root, shell_package)
    if problem:
        _err(problem)
        return 1
    try:
        index = git_index_files(root, git_runner=git_runner)
        plan = plan_bundle(root, index, distribution=distribution)
        roots = closure_roots(root, frozenset(index))
        modified = modified_tracked_files(root, git_runner=git_runner)
        derived = derived_startup_files(root, index)
    except BundleError as exc:
        _err(str(exc))
        return 1
    universe = frozenset(index)
    if plan.missing_on_disk:
        _err(f"tracked but missing on disk: {plan.missing_on_disk[:20]}")
        return 1
    shipped = set(plan.include) | set(plan.lfs_pointers) | set(derived)
    dirty = sorted(p for p in modified if p in shipped)
    if dirty and not allow_dirty:
        _err("included files differ from HEAD (commit them, or pass --allow-dirty "
             f"to build the working tree anyway): {dirty[:20]}")
        return 1
    if plan.lfs_pointers and not skip_lfs_pointers:
        _err("git-lfs pointers instead of real files (run `git lfs pull`, or pass "
             f"--skip-lfs-pointers to omit them): {plan.lfs_pointers}")
        return 1
    scan_skipped: list = []
    boot_hits = boot_signature_hits(root, plan.include, scan_skipped)
    boot_bad = _ship_scan_refusal(root, plan.include, boot_hits)
    if boot_bad:
        _err(boot_bad)
        return 1
    closure = import_closure(
        root, roots, _closure_universe(universe, distribution=distribution))
    if closure.missing_entries:
        _err(f"closure entry points not in the index: {closure.missing_entries}")
        return 1
    refusal = (_closure_refusal(closure, set(plan.include), plan, root,
                                distribution=distribution)
               or startup_read_refusal(root, closure, set(plan.include), plan))
    if refusal:
        _err(refusal)
        return 1
    _info(f"{len(plan.include)} files from the index, "
          f"{sum(len(v) for v in plan.excluded.values())} excluded, "
          f"closure {len(closure.files)} modules, boot scan {len(boot_hits)} "
          f"allow-listed hit(s)")

    lock = root / "requirements.txt"
    if embed == "dir":
        if embed_dir is None:
            _err("--python-embed needs a folder")
            return 1
        bad = embed_mod.verify_embed_dir(Path(embed_dir), requirements=lock, pin=pin,
                                         options=options)
        if bad:
            _err("prebuilt python-embed refused: " + "; ".join(bad))
            return 1
    elif embed == "build":
        try:
            embed_mod.check_host_python(pin, host_version)
        except embed_mod.EmbedError as exc:
            _err(str(exc))
            return 1

    if dry_run:
        print("Dry-run: the bundle would build. Nothing written.")
        return 2

    if out.exists():
        shutil.rmtree(out)  # a previous build of this tool, checked above
    out.mkdir(parents=True)

    files = _write_bundle_files(root, out, plan.include, derived)

    stamp = None
    try:
        if embed == "build":
            stamp = embed_mod.build_embed(
                out / EMBED_DIR_NAME, requirements=lock, pin=pin, options=options,
                cache_dir=embed_cache, opener=opener, local_zip=embed_zip,
                runner=pip_runner, version_info=host_version)
        elif embed == "dir":
            shutil.copytree(Path(embed_dir), out / EMBED_DIR_NAME)
            stamp = embed_mod.read_stamp(out / EMBED_DIR_NAME)
    except (embed_mod.EmbedError, OSError) as exc:
        _err(f"embedded runtime failed: {exc}")
        return 1

    if stamp:
        python_line = (f"embedded CPython {stamp['cpython']['version']} in "
                       f"{EMBED_DIR_NAME}/, packages from the hashed requirements.txt")
        python_doc = {"mode": embed, "dir": EMBED_DIR_NAME, "cpython": stamp["cpython"],
                      "requirements_sha256": stamp["requirements_sha256"],
                      "package_count": len(stamp["packages"])}
        steps = {"opencv_ffmpeg_dll": stamp["opencv_ffmpeg"], "certifi": stamp["certifi"]}
        packages = stamp["packages"]
    else:
        python_line = ("NONE - this is the backend payload only and cannot start on "
                       "its own (build with the embedded runtime for a runnable bundle)")
        python_doc = {"mode": "none", "warning": python_line}
        steps = {"opencv_ffmpeg_dll": {"stripped": options.strip_opencv_ffmpeg,
                                       "licence": embed_mod.OPENCV_FFMPEG_LICENCE,
                                       "applies_to": "no runtime in this bundle"},
                 "certifi": {"included": options.include_certifi,
                             "licence": embed_mod.CERTIFI_LICENCE,
                             "applies_to": "no runtime in this bundle"}}
        packages = []
    steps["ruling"] = "M10 licence ruling is operator-gated (PKG-8) before any distribution"

    (out / README_NAME).write_text(_readme(version, python_line), encoding="utf-8",
                                   newline="\n")
    _write_distribution_marker(out, distribution=distribution)
    manifest = {
        "build_tool": BUILD_TOOL,
        "bundle": BUNDLE_NAME,
        "version": version,
        "backend_version": backend_ver,
        "built_utc": datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "source_commit": _git_text(root, ["rev-parse", "--verify", "-q", "HEAD"], git_runner),
        "source_tree_clean": not modified,
        "source_included_clean": not dirty,
        "allow_dirty": allow_dirty,
        "distribution": distribution,
        "dirty_included": dirty,
        "file_count": len(files),
        "files": files,
        "excluded_counts": {k: len(v) for k, v in sorted(plan.excluded.items())},
        "excluded_named": {k: v for k, v in sorted(plan.excluded.items())
                           if k in (R_SECRET, R_HOST, R_BOOT, R_KILL, R_TASKS,
                                    R_DISTRIBUTION)},
        "lfs_pointers_skipped": plan.lfs_pointers,
        "boot_scan": {"signatures": [name for name, _ in BOOT_SIGNATURES],
                      "allow_listed": {k: v for k, v in sorted(boot_hits.items())},
                      "skipped_over_size_cap": scan_skipped},
        "closure": {"entries": roots, "module_count": len(closure.files),
                    "script_dir_imports": closure.script_dir_imports,
                    "dynamic_imports": closure.dynamic_imports,
                    "unparsable": closure.unparsable},
        "python": python_doc,
        "licence_steps": steps,
        "third_party": {
            "python_packages": packages,
            "tracked_data": ("data/ carries third-party game data NOT covered by the "
                             "Apache-2.0 licence - see NOTICE; redistribution is gated "
                             "(PACKAGING_PLAN section 6, OVERLAY_COMPLIANCE_PLAN N8)"),
        },
    }
    try:
        owned = write_backend_manifest(out, files, backend_ver)
    except (updater_mod.UpdateError, OSError) as exc:
        _err(f"{INSTALLED_MANIFEST} not written: {exc}")
        return 1
    manifest["backend_manifest"] = {"name": INSTALLED_MANIFEST, "owned_files": owned}
    tmp = out / (MANIFEST_NAME + ".tmp")
    tmp.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8",
                   newline="\n")
    tmp.replace(out / MANIFEST_NAME)

    problems = (verify_bundle(out, distribution=distribution)
                or _pin_step(shell_package, out))
    if problems:
        _err("post-build verification failed: " + "; ".join(problems[:20]))
        return 1
    print(f"Built {out.name}: {len(files)} files, runtime {python_doc['mode']}.")
    return 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=f"Stage the {BUNDLE_NAME} portable bundle.")
    p.add_argument("--output", "-o", default=str(DEFAULT_OUTPUT))
    p.add_argument("--version", default=None, help="bundle version (default YYYYMMDD)")
    p.add_argument("--backend-version", default=None,
                   help="semver the install reports to the backend updater (default: "
                        "--version when it is semver, else 0.0.0)")
    p.add_argument("--dry-run", "-n", action="store_true")
    p.add_argument("--skip-lfs-pointers", action="store_true",
                   help="omit LFS files whose working copy is still the pointer")
    p.add_argument("--distribution", action="store_true",
                   help="stage the PUBLIC bundle: drop the opponent scouting and rank "
                        "lookup, refuse their routes, write the DISTRIBUTION_BUILD "
                        "marker (RM-2163; the default is the operator's own box)")
    p.add_argument("--allow-dirty", action="store_true",
                   help="build even when included tracked files differ from HEAD "
                        "(recorded in the manifest)")
    p.add_argument("--shell-package", default=None, metavar="FILE",
                   help="the shell STAGING package.json (outside the repo) that gets "
                        "the amberstoneBackendPin of the manifest this build writes "
                        "(C45b; tools/build_shell.py passes it)")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--python-embed", default=None, metavar="DIR",
                       help="reuse a prebuilt runtime (verified against this lock)")
    group.add_argument("--no-embed", action="store_true",
                       help="stage the backend only (cannot start on its own)")
    embed_mod.add_embed_arguments(p)
    args = p.parse_args(argv)
    mode = "none" if args.no_embed else ("dir" if args.python_embed else "build")
    return build(
        _PROJECT_ROOT, Path(args.output), embed=mode,
        embed_dir=Path(args.python_embed) if args.python_embed else None,
        embed_pin=embed_mod.PINS[args.python_version],
        embed_options=embed_mod.options_from_args(args),
        embed_cache=Path(args.embed_cache) if args.embed_cache else None,
        embed_zip=Path(args.embed_zip) if args.embed_zip else None,
        skip_lfs_pointers=args.skip_lfs_pointers, version=args.version,
        dry_run=args.dry_run, allow_dirty=args.allow_dirty,
        backend_version=args.backend_version, distribution=args.distribution,
        shell_package=Path(args.shell_package) if args.shell_package else None)


if __name__ == "__main__":
    sys.exit(main())
