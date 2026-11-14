"""S144-P-936 - the claims in ``docs/DS_PERMUTATION_SWARM_PLAN.md`` are pinned against the engine, the ledger and the tree.

The page was written 2026-06-17 as the plan for the Daemon Slayer permutation swarm and was never revised after the
swarm ran to its stop rule the same week. Read against the tree (2026-11-14) it still listed the summoner-spell and
enemy-rune seams as NEW ("none - build ..."), though ``agents/daemon_slayer/summoners.py`` and ``enemy_runes.py`` have
shipped; it still sent an engine bump through ``ds_share_sync.py`` and ``schtasks /Run /TN RC-DaemonSlayer``, both gone;
and it still handed the next session to a Gemini director that was deleted 2026-08-01. No test named the page.

The page now opens with a Status section and the two NEW rows read HAVE. Pinned here, each value read from the files and
never from the doc:
  * the Status section exists, sits before the plan body, and the two former NEW rows are HAVE rows;
  * the seam modules exist with their ``*_SEAM_IDS`` markers and a DEFAULT-OFF statement, and ``target_preset`` defaults
    to None on the burst ranker;
  * the DSP tests the page's seams cite exist;
  * LEDGER items 464-477 really are the DSP sessions the Status section numbers, each DONE;
  * the machinery the contract names but the Status section retires is really absent (no ``ds_share_sync`` module, no
    tracked ``Share/`` tree, ``docs/OPERATIONS.md`` records no ``RC-DaemonSlayer`` task);
  * every concrete repo path the page names resolves, bare module names against the engine and tools directories.
"""
from __future__ import annotations

import re
import subprocess

from tests._repo_walk import REPO_ROOT

_DOC = "docs/DS_PERMUTATION_SWARM_PLAN.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_DS = REPO_ROOT / "agents" / "daemon_slayer"

# LEDGER item number -> the DSP label its title carries (the Status section cites these numbers).
_LEDGER_DSP = {
    464: "DSP1", 465: "DSP2", 467: "DSP3", 468: "DSP4", 470: "DSP5", 471: "DSP6",
    472: "DSP7", 473: "DSP8", 474: "DSP9", 475: "DSP10", 476: "DSP11", 477: "DSP10 pass 2",
}

# Backticked tokens that are NOT repo paths, or are paths that are retired / gitignored on purpose.
_NOT_PATHS = {"/items.json", "/root-cause-fix", "taskkill /F /PID", "schtasks /Run /TN RC-DaemonSlayer"}
_RETIRED_OR_LOCAL = {"Share/", "ds_share_sync.py", "data/rewind_history.db", "ops/audit/ds_cross_eval/data/<Champ>.json"}


def _status_section() -> str:
    m = re.search(r"^## Status .*?(?=^## )", _TEXT, re.S | re.M)
    assert m, "the page has no Status section"
    return m.group(0)


def _tracked(*patterns: str) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--", *patterns], cwd=REPO_ROOT, capture_output=True,
                         check=True, text=True).stdout
    return [p for p in out.split("\0") if p]


def _resolve(token: str):
    """Resolve a backticked path token the way the page uses it; None when it names nothing tracked."""
    cands = [REPO_ROOT / token]
    if "/" not in token:
        cands += [_DS / token, REPO_ROOT / "tools" / token]
    stem = token.rsplit(".", 1)[0] if "." in token and not token.endswith((".py", ".md", ".json")) else None
    if stem and "/" in stem:  # module.function
        cands.append(REPO_ROOT / (stem + ".py"))
    cands.append(REPO_ROOT / (token + ".py"))  # package-less module path
    for c in cands:
        if c.exists():
            return c
    return None


def test_the_page_opens_with_a_status_section_and_no_row_still_says_new():
    assert _TEXT.index("## Status ") < _TEXT.index("## Tractability")
    rows = [ln for ln in _TEXT.splitlines() if ln.startswith("| ")]
    for needle, label in (("summoner spells", "DSP5"), ("enemy runes (threat)", "DSP6")):
        (row,) = [r for r in rows if r.startswith("| " + needle)]
        assert f"HAVE ({label})" in row, row
        assert "| NEW |" not in row, row
    assert not [r for r in rows if "| NEW |" in r], "a table row still reads NEW although every DSP session landed"


def test_the_two_formerly_new_seams_exist_default_off_with_their_markers():
    for mod, marker, label in (("summoners.py", "SUMMONER_SEAM_IDS", "DSP5"), ("enemy_runes.py", "ENEMY_RUNE_SEAM_IDS", "DSP6")):
        text = (_DS / mod).read_text(encoding="utf-8")
        assert f"({label})" in text.split('"""', 2)[1].splitlines()[0], mod
        assert "DEFAULT-OFF" in text, mod
        assert f"{marker}" in text and re.search(rf"^{marker}\b", text, re.M), (mod, marker)
    assert (_DS / "tests" / "test_summoners_seam_dsp5.py").is_file()
    assert (_DS / "tests" / "test_enemy_runes_seam_dsp6.py").is_file()
    assert (_DS / "tests" / "test_ally_flat_hp_grant_dsp7.py").is_file()
    assert (_DS / "tests" / "test_burst_target_preset_dsp8.py").is_file()


def test_the_target_preset_seam_defaults_to_none_on_the_burst_ranker():
    burst = (_DS / "burst.py").read_text(encoding="utf-8")
    assert re.search(r"target_preset:\s*Optional\[str\]\s*=\s*None|target_preset:\s*str \| None\s*=\s*None", burst), (
        "rank_items_by_burst no longer takes target_preset defaulting to None"
    )
    assert re.search(r"^\s*assume_takedown: bool = False", (_DS / "dps.py").read_text(encoding="utf-8"), re.M)


def test_the_ledger_items_the_status_section_cites_are_the_dsp_sessions():
    ledger = (REPO_ROOT / "docs" / "LEDGER.md").read_text(encoding="utf-8")
    status = _status_section()
    for n, label in _LEDGER_DSP.items():
        m = re.search(rf"^{n}\. (\S+) \*\*2026-06-17 - ({re.escape(label)})\b[: ]", ledger, re.M)
        assert m, f"LEDGER item {n} is not the {label} entry"
        assert "\u2705" in m.group(1), f"LEDGER item {n} is not DONE"
    for n in (464, 470, 471, 472, 473, 476, 477):
        assert f"LEDGER {n}" in status, f"the Status section no longer cites LEDGER {n}"


def test_the_live_flip_of_the_orphan_seams_is_still_a_gated_row():
    gated = (REPO_ROOT / "docs" / "LIVE_GAME_GATED_SYNC.md").read_text(encoding="utf-8")
    assert re.search(r"^- \*\*G4-02\*\*.*DSP5 summoner-spell plumb", gated, re.M)
    assert re.search(r"^- \*\*G4-03\*\*.*DSP6 enemy-rune threat plumb", gated, re.M)
    assert "G4 gated rows" in _status_section()


def test_the_machinery_the_contract_names_is_really_gone():
    assert not _tracked("*ds_share_sync*"), "ds_share_sync is back in the tree; the Status section is wrong"
    assert not _tracked("Share/*"), "a tracked Share/ tree is back"
    ops = (REPO_ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")
    assert "no `RC-DaemonSlayer` task" in ops.replace("\n", " ")
    adj = (REPO_ROOT / "docs" / "ADJUDICATOR_SWAP.md").read_text(encoding="utf-8")
    assert "2026-08-01" in adj and "Gemini" in adj
    status = _status_section()
    for retired in ("ds_share_sync.py", "RC-DaemonSlayer", "gemini director"):
        assert retired in status, f"the Status section no longer explains the retired {retired}"


def test_every_concrete_repo_path_the_page_names_resolves():
    tokens = sorted(set(re.findall(r"`([^`\s]+(?:\s[^`\s]+)*)`", _TEXT)))
    checked = []
    for tok in tokens:
        if tok in _NOT_PATHS or tok in _RETIRED_OR_LOCAL:
            continue
        if not ("/" in tok or tok.endswith((".py", ".md", ".json"))) or " " in tok:
            continue
        assert _resolve(tok) is not None, f"the page names {tok!r}, which resolves to nothing"
        checked.append(tok)
    assert len(checked) >= 12, checked  # an empty walk would pass; the page names about two dozen
    for tok in ("data/rewind_history.db",):
        assert tok in _TEXT


def test_the_cross_eval_baseline_the_page_calls_172_files_is_at_least_that_big():
    files = _tracked("ops/audit/ds_cross_eval/data/*.json")
    assert len(files) >= 172, len(files)


def test_probe_the_resolver_accepts_real_forms_and_rejects_a_missing_one():
    assert _resolve("allyamp.py") == _DS / "allyamp.py"
    assert _resolve("core/aram_comp_verdict.compute_factors") is not None
    assert _resolve("truth_gate.py") is not None
    assert _resolve("agents/daemon_slayer/no_such_seam_zzz.py") is None
    assert _resolve("core/no_such_module_zzz.some_function") is None


def test_the_page_is_ascii_and_lf_only():
    raw = (REPO_ROOT / _DOC).read_bytes()
    assert b"\r" not in raw
    assert not [b for b in raw if b > 127]
