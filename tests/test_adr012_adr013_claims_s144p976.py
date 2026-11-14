"""S144-P-976 - the deletion, escalation and laning-table claims in ADR-012 and ADR-013 are pinned against the tree.

``docs/adr/README.md`` sends every session to the ADRs before it re-litigates a choice. Read against the tree
(2026-11-14), ADR-012 was accurate but left implicit what guards it, and ADR-013 had four stale statements:

  * ADR-013 measured against "a two-patch gap" (served 16.13.1, requested 16.15.1). No newer table exists and the
    live DS patch is far past it.
  * ADR-013 said the replay tools hold "zero ``hz_choice_shadow`` references". One prose caveat now names the file;
    none of the tools imports or opens it.
  * ADR-013 attributed the shadow writes to ``shadow_log_precomputed_choices`` alone; ``core.hz_choice_shadow``
    owns the path.
  * The set of modules importing the precompute is two, and only one takes anything from it but a shadow log.

Pinned here, every fact read from the tree and never from the record: each ADR carries the dated Update and keeps
its original body; no tracked file matches a deleted bridge / lessons family; the CI watchdog's escalation path;
the champions route registration; the served-patch fallback and the shipped table set; the replay tools' lack of
any shadow-file import; the AST-read importer set of the precompute; and the CV flip's default-off read.

Not pinned (named so a gap is not read as covered): ADR-012's "~67 modules" count, the scheduled-task removals and
the memory sweep; every ADR-013 measurement figure; RM-158 / RM-172 row status.
"""
from __future__ import annotations

import ast
import re
import subprocess

import pytest

from tests._repo_walk import REPO_ROOT

_ADR12 = "docs/adr/ADR-012-bridge-decommissioned.md"
_ADR13 = "docs/adr/ADR-013-laning-verdict-flip-retired.md"
_REPLAY_TOOLS = (
    "tools/replay_laning_verdict_validate.py",
    "tools/replay_matchup_validate.py",
    "tools/laning_verdict_information_probe.py",
)
_DELETED_FAMILIES = re.compile(
    r"^(core/(bridge|lessons_)|tools/(bridge_|lessons_)|dashboard/(routes_bridge|routes_health_peer\.py"
    r"|routes_lessons\.py|_bridge_log\.py)|docs/BRIDGE\.md$|ops/RC-BridgeWatcher\.xml$)"
)
_APP_SKIP = ("tests/", "tools/", "docs/", "scripts/", "benchmarks/", "agents/daemon_slayer/tests/")


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _update(text: str) -> str:
    m = re.search(r"^## Update 2026-11-14", text, re.M)
    return text[m.start():] if m else ""


def _tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    return out.stdout.splitlines()


def test_both_adrs_carry_the_dated_update_and_keep_the_original():
    for rel, kept in ((_ADR12, "## Consequences"), (_ADR13, "## Decision")):
        text = _read(rel)
        upd = _update(text)
        assert upd, f"{rel} must carry a '## Update 2026-11-14' section"
        assert "S144-P-976" in upd
        assert "test_adr012_adr013_claims_s144p976.py" in upd
        assert kept in text.split("## Update 2026-11-14", 1)[0]
    assert "two-patch gap" in _read(_ADR13).split("## Update 2026-11-14", 1)[0]


def test_no_tracked_file_matches_a_deleted_bridge_or_lessons_family():
    tracked = _tracked()
    assert len(tracked) > 500, "an empty listing would make the family check vacuous"
    assert "tools/ci_watchdog.py" in tracked
    offenders = [p for p in tracked if _DELETED_FAMILIES.match(p)]
    assert offenders == []


def test_escalation_is_local_only_and_the_drift_check_imports_no_bridge():
    from tools import ci_watchdog as cw

    assert cw.ESCALATION.name == "ESCALATION.md"
    assert cw.ESCALATION.parent.parts[-3:] == ("ops", "runtime", "ci_watchdog")
    src = _read("tools/upstream_drift_check.py")
    assert "def send_bridge_note" in src and "--bridge-note" in src
    assert "drift logged locally (bridge decommissioned)" in src
    for line in src.splitlines():
        if re.match(r"\s*(import|from)\s", line):
            assert "bridge" not in line.lower(), line


def test_champions_route_exists_and_team_context_documents_no_auth():
    assert (REPO_ROOT / "dashboard" / "routes_champions.py").is_file()
    assert "routes_champions" in _read("dashboard/_dispatch.py")
    assert "GET_ROUTES" in _read("dashboard/routes_champions.py")
    assert "There is no auth" in _read("dashboard/routes_team_context.py")


def test_served_patch_is_the_newest_tracked_table_and_the_tables_are_lfs():
    from core import laning_scenario_precompute as lsp

    pat = re.compile(r"^data/daemon_slayer/laning_scenarios/([^/]+)/laning_scenarios_(sr|aram|arena)\.json$")
    by_mode: dict[str, list[str]] = {"sr": [], "aram": [], "arena": []}
    for rel in _tracked():
        m = pat.match(rel)
        if m:
            by_mode[m.group(2)].append(m.group(1))
    for mode, patches in by_mode.items():
        assert patches, f"no tracked {mode} table: an empty set would pass a max() check"
        newest = max(patches, key=lsp._patch_sort_key)
        assert lsp._latest_available_patch(mode) == newest, mode
    assert "16.13.1" in by_mode["sr"] and "16.13.1" in by_mode["aram"] and "16.13.1" in by_mode["arena"]
    assert re.search(r"laning_scenarios/\*\*/\*\.json\s+filter=lfs", _read(".gitattributes"))


def test_replay_tools_never_import_or_open_the_shadow_corpus():
    counts = {}
    for rel in _REPLAY_TOOLS:
        src = _read(rel)
        counts[rel] = src.count("hz_choice_shadow")
        assert "SHADOW_PATH" not in src, rel
        for line in src.splitlines():
            if re.match(r"\s*(import|from)\s", line):
                assert "hz_choice_shadow" not in line, (rel, line)
    assert counts["tools/replay_laning_verdict_validate.py"] == 1
    assert counts["tools/replay_matchup_validate.py"] == 0
    assert counts["tools/laning_verdict_information_probe.py"] == 0


def test_shadow_file_is_owned_by_core_hz_choice_shadow_and_called_lazily():
    # Source text, not the runtime value: conftest redirects SHADOW_PATH to tmp_path.
    assert re.search(r'^SHADOW_PATH: Path = _APP_DIR / "data" / "hz_choice_shadow\.jsonl"', _read("core/hz_choice_shadow.py"), re.M)
    src = _read("dashboard/_deterministic_coaching.py")
    assert re.search(r"^\s+from core\.hz_choice_shadow import log_precomputed_choices", src, re.M)


def _imports_precompute(tree: ast.AST) -> list[ast.AST]:
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if (node.module or "").endswith("precomputed_laning_coach") or any(
                a.name == "precomputed_laning_coach" for a in node.names
            ):
                hits.append(node)
        elif isinstance(node, ast.Import):
            if any(a.name.endswith("precomputed_laning_coach") for a in node.names):
                hits.append(node)
    return hits


def test_only_two_application_modules_import_the_precompute_and_one_takes_only_laning_trigger():
    importers: dict[str, list[ast.AST]] = {}
    mentioners = []
    for rel in _tracked():
        if not rel.endswith(".py") or rel.startswith(_APP_SKIP):
            continue
        text = _read(rel)
        if "precomputed_laning_coach" not in text:
            continue
        mentioners.append(rel)
        hits = _imports_precompute(ast.parse(text))
        if hits:
            importers[rel] = hits
    assert set(importers) == {"core/laning_verdicts.py", "dashboard/_deterministic_coaching.py"}
    names = {a.name for h in importers["core/laning_verdicts.py"] for a in getattr(h, "names", [])}
    assert names == {"laning_trigger"}
    # Docstring-only mentions: named, not imported.
    assert "core/hz_choice_shadow.py" in mentioners and "core/laning_cv_overrides.py" in mentioners
    assert "core/hz_choice_shadow.py" not in importers and "core/laning_cv_overrides.py" not in importers


@pytest.mark.parametrize("raw, expected", [(None, False), ("0", False), ("1", True), ("on", True)])
def test_cv_served_flip_is_default_off(monkeypatch, raw, expected):
    from dashboard import _deterministic_coaching as dc

    if raw is None:
        monkeypatch.delenv("RC_LANING_CV_SERVED", raising=False)
    else:
        monkeypatch.setenv("RC_LANING_CV_SERVED", raw)
    assert dc._cv_served_enabled() is expected
