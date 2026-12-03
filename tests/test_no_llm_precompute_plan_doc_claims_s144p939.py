"""S144-P-939 - the claims in ``docs/NO_LLM_PRECOMPUTE_PLAN.md`` are pinned against the code and the neighbouring docs.

The page was written 2026-06-27 as the pickup doc of one session and extended through 2026-07-14. Read against the tree
(2026-11-14) two of its six "pending" items are false: item 1 says the DS seam flags are not passed across the /rank
boundary (``dispatch_for_coach`` now forwards them) and item 4 says Ctrl+Shift+A is an Electron ``globalShortcut`` whose
``register()`` failure is swallowed (``rc-shell/src/main.js`` now documents that it does NOT register it; the Win32
listener owns it). It also cites a Gemini loop and a share sync that are gone, and called itself the next-session pickup
doc. Only line-cite guards mentioned the page.

The page now carries a Status section. Pinned here, each value read from the files and never from the page:
  * the Status section exists and sits before the Progress log;
  * the shipped slices the Progress log names exist (modules, tools, symbols, the committed atlas manifest);
  * the two superseded pending items really are superseded (the dispatcher forwards seam flags and only the C4 flag
    defaults ON; main.js says Ctrl+Shift+A is not an Electron accelerator and the hotkey listener names the combo);
  * the machinery the log still names but the Status section retires is really absent;
  * every backticked repo path the Status section names resolves (the log body names its files without backticks, so
    the walk covers the section a reader is sent to).
"""
from __future__ import annotations

import ast
import json
import re
import subprocess

from tests._repo_walk import REPO_ROOT

_DOC = "docs/NO_LLM_PRECOMPUTE_PLAN.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")

# Backticked tokens that are not repo paths, or are retired on purpose (the Status section says so).
_NOT_PATHS = {"main.js:1063", "RC-NEXT-SESSION.txt"}


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _status_section() -> str:
    m = re.search(r"^## Status .*?(?=^## )", _TEXT, re.S | re.M)
    assert m, "the page has no Status section"
    return m.group(0)


def _tracked(*patterns: str) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--", *patterns], cwd=REPO_ROOT, capture_output=True,
                         check=True, text=True).stdout
    return [p for p in out.split("\0") if p]


def test_the_page_opens_with_a_status_section_before_the_progress_log():
    assert _TEXT.index("## Status ") < _TEXT.index("## Progress log")
    head = _TEXT.split("## Status ", 1)[0]
    assert "pickup doc of that session" not in head and "It was that session's" in head
    assert "RC-NEXT-SESSION.txt" in head


def test_the_slices_the_progress_log_names_exist():
    arena = _read("core/arena_deterministic_coach.py")
    assert re.search(r"^_ARENA_CHOICE_LABELS\b", arena, re.M)
    assert re.search(r"^def _safe_choices\(", arena, re.M)
    assert re.search(r"^_BLOCK_KEYS\s*=", _read("core/arena_coach_shadow.py"), re.M)
    assert re.search(r"^def synthesize_simple_choices\(", _read("core/coach_choices.py"), re.M)
    for rel in ("tools/aram_shadow_report.py", "tools/arena_shadow_report.py", "tools/hz_shadow_report.py",
                "core/vision_atlas_precompute.py", "core/vision_template_match.py", "docs/OBS_CV_MINIMAP_PLAN.md",
                "ops/audit/ds_perm_swarm/report/live_input_seam_findings_2026-06-27.md",
                "ops/audit/ds_perm_swarm/live_flip_eyeball.py"):
        assert _tracked(rel), f"{rel} is not tracked"
    atlas = _read("core/vision_atlas_precompute.py")
    assert re.search(r"^def build_manifest\(", atlas, re.M) and re.search(r"^def nearest\(", atlas, re.M)


def test_the_committed_atlas_manifest_is_the_227_icon_one_the_log_describes():
    manifest = json.loads(_read("data/daemon_slayer/vision_atlas_manifest.json"))
    assert manifest["total_icons"] == 227
    assert manifest["schema_version"] == 1
    # The Status section says the manifest was not regenerated on later patches; if it is, update the section.
    assert manifest["patch"] == "16.13.1"
    assert "16.13.1" in _status_section()
    assert _read("data/daemon_slayer/current.txt").strip() != manifest["patch"]


def _dispatch_defaults() -> dict[str, object]:
    tree = ast.parse(_read("coach_integration/archetype_dispatch.py"))
    (fn,) = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "dispatch_for_coach"]
    args = fn.args.kwonlyargs
    return {a.arg: (d.value if isinstance(d, ast.Constant) else ast.unparse(d))
            for a, d in zip(args, fn.args.kw_defaults) if d is not None}


def test_pending_item_1_is_superseded_the_dispatcher_forwards_seams_and_only_c4_defaults_on():
    defaults = _dispatch_defaults()
    for seam in ("exempt_offclass_by_win", "prefer_kit_axis_by_win", "prefer_survivability_by_win", "assume_magic_burst",
                 "apply_target_vuln", "assume_missing_hp_heal_amp", "widen_carry_pool"):
        assert seam in defaults, f"dispatch_for_coach no longer takes {seam}"
    assert defaults["prefer_kit_axis_by_win"] is True
    for seam in ("exempt_offclass_by_win", "prefer_survivability_by_win", "assume_magic_burst", "assume_passive_as_stacks",
                 "apply_target_vuln", "assume_missing_hp_heal_amp", "widen_carry_pool", "apply_mode_modifiers"):
        assert defaults[seam] is False, f"{seam} is no longer DEFAULT-OFF; the Status section says only the C4 flag is ON"
    assert "caster_hp" in defaults and "caster_hp_max" in defaults
    status = _status_section()
    assert "SUPERSEDED" in status and "prefer_kit_axis_by_win" in status


def test_pending_item_4_is_superseded_the_win32_listener_owns_ctrl_shift_a():
    main = _read("rc-shell/src/main.js")
    assert "intentionally NOT registered here" in main
    assert re.search(r"^function startActiveToggleWatch\(", main, re.M)
    listener = _read("tools/hotkey_listener.py")
    assert "Ctrl+Shift+A -> stamp the overlay ACTIVE-toggle signal file" in listener
    status = _status_section()
    assert "hotkey_listener.py" in status and "startActiveToggleWatch" in status


def test_the_machinery_the_log_names_but_the_status_section_retires_is_really_gone():
    assert not _tracked("*ds_share_sync*"), "ds_share_sync is back in the tree; the Status section is wrong"
    assert not _tracked("Share/*"), "a tracked Share/ tree is back"
    adj = _read("docs/ADJUDICATOR_SWAP.md")
    assert "2026-08-01" in adj and "Gemini" in adj
    status = _status_section()
    flat = " ".join(status.split())
    for retired in ("gemini-loop cycle 19", "ds_share_sync --check", "docs/ADJUDICATOR_SWAP.md"):
        assert retired in flat, f"the Status section no longer explains {retired}"
    # The log entries themselves stay as the dated record.
    log = " ".join(_TEXT.split("## Progress log", 1)[1].split())
    assert "gemini-loop cycle 19" in log


def test_every_backticked_repo_path_the_status_section_names_resolves():
    tokens = sorted(set(re.findall(r"`([^`\s]+)`", _status_section())))
    checked = []
    for tok in tokens:
        if tok in _NOT_PATHS or not ("/" in tok or tok.endswith((".py", ".md", ".json"))):
            continue
        tok = tok.rstrip(",.;:")  # noqa: PLW2901
        stem = tok.rsplit(".", 1)[0] if "." in tok and not tok.endswith((".py", ".md", ".json", ".txt")) else tok
        if tok.endswith("/*") or "<" in tok or "--" in tok:
            continue
        cands = [REPO_ROOT / tok, REPO_ROOT / (stem + ".py"), REPO_ROOT / (tok + ".py")]
        assert any(c.exists() for c in cands), f"the page names {tok!r}, which resolves to nothing"
        checked.append(tok)
    assert len(checked) >= 8, checked  # an empty walk would pass


def test_the_page_is_ascii_and_lf_only():
    raw = (REPO_ROOT / _DOC).read_bytes()
    assert b"\r" not in raw
    assert not [b for b in raw if b > 127]
