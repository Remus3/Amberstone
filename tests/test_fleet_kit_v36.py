"""FLEET-KIT v36 (MAIN 2026-12-04 2105 ORDER to all ten, cumulative v34 + v35 + v36).

RC was at v34 (landed `50f803e824`, s176); its v35 adoption (2026-12-04 night
run) was restored when the gated suite did not finish inside the run window, so
this ONE commit takes v35 and v36 together and this guard covers both.
v35: the suite gate's deadline-aware wait and a durations row for every refusal
(free_commit_mb on every row); fleet_headless.spawn refuses an inbox / triage /
order run on a note tonight's kit rollout has claimed (code "rollout-claim",
helper fleet_inbox.rollout_claim_live); fleet_inbox.hop() reads `HOP: <n>`
anywhere on a header line. v36: KIT-QUIET-WINDOW (a NEW kind build run refuses
with code "quiet-window" while ~/.fleet/quiet_window.json is active and its
owner is on lanes.json quiet_window_owners; pause reason "quiet") and the
statusline BUSYnn state (tokens.json state "busy"). FLEET-COMMON.md is
unchanged (no re-embed). tests/conftest.py pins FLEET_ROLLOUT_CLAIMS_DIR,
FLEET_QUIET_WINDOW and FLEET_SESSION_ROOTS away from machine state. CLAUDE.md
carries the RC "KIT v36" rules line naming this guard; long form in
docs/FLEET_KIT_ADOPTION.md.
"""
from __future__ import annotations

import hashlib
import importlib.util
import inspect
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "ops" / "fleet_kit"
V36_MANIFEST_SHA256 = "4aaaef00d72743f0a5c37746396597f055a3ea84f66088c76f1138e42cc152d2"  # v37 manifest (kit now v37)
V36_COMMON_BLOCK_SHA256 = "2d68f193cdb12a41418b09eba8080768807308a03aac4b1725ca8cfa4bdc3ca4"
# Section 1 of the ORDER: the files v36 changed since v35, then those v35 changed since v34.
V36_FILE_SHA256 = {
    "fleet_headless.py": "dcbf6d5ef4d6b60d882c4c7c038c71707dcad6dfa6d067b3fd110311202927c1",
    "fleet_lanes.py": "7921d0a0014cbf44b43c4f183ba51a5aecb12a88d7d397616122f9c5e2760056",
    "fleet_statusline.js": "cbedb5f3f9770372360fd73c6105db031b3e410482c5b786f66d70e1d3da5723",
    "tokens.json": "dc0fd5e5ba604704e3a321aa49581ceb2643b138d9c8e124fe83ee95ccbab26c",
    "fleet_suite_gate.py": "c5961053f1a4abfd8f45aed938a422a54c67b5c10b6268b008f0844c1da6b8f9",
    "fleet_inbox.py": "11bb6cd09ad8b4b124b3094a36b3bcfbb60cb14a9c6c40be9a3a51f639f3b99f",
}
BEGIN, END = "<!-- FLEET-COMMON BEGIN -->\n", "<!-- FLEET-COMMON END -->"


def _load(name):
    if str(KIT) not in sys.path:
        sys.path.insert(0, str(KIT))  # fleet_suite_gate imports fleet_gitlock
    spec = importlib.util.spec_from_file_location(f"rc_v36_probe_{name}", KIT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_vendored_kit_still_carries_the_v36_files_at_v37_bytes_and_conforms():
    raw = (KIT / "MANIFEST.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == V36_MANIFEST_SHA256
    man = json.loads(raw.decode("ascii"))
    assert man["version"] == 37 and len(man["files"]) == 25
    assert man["common_block_sha256"] == V36_COMMON_BLOCK_SHA256
    fh = _load("fleet_headless")
    assert (fh.KIT_VERSION, fh.KIT_PATCH) == (37, 0)
    for name, want in V36_FILE_SHA256.items():
        assert man["files"][name] == want, name
    checked = 0
    for name, want in man["files"].items():
        assert hashlib.sha256((KIT / name).read_bytes()).hexdigest() == want, name
        checked += 1
    assert checked == 25
    assert fh.conformance(ROOT) == []


def test_the_common_block_is_unchanged_from_v34():
    text = (ROOT / "CLAUDE.md").read_bytes().decode("ascii")
    block = text[text.index(BEGIN) + len(BEGIN):text.index(END)]
    assert block.encode("ascii") == (KIT / "FLEET-COMMON.md").read_bytes()
    assert hashlib.sha256(block.encode("ascii")).hexdigest() == V36_COMMON_BLOCK_SHA256


def test_claude_md_and_the_adoption_doc_name_this_guard():
    claude = (ROOT / "CLAUDE.md").read_text(encoding="ascii")
    rules = claude[claude.index(END):]
    assert "**KIT v36 (MAIN 2026-12-04 2105" in rules
    assert "tests/test_fleet_kit_v36.py" in rules
    doc = (ROOT / "docs" / "FLEET_KIT_ADOPTION.md").read_text(encoding="ascii")
    assert "## KIT v36 (MAIN 2026-12-04 2105" in doc


# ------------------------------------------------------------------ conftest pins


def test_conftest_pins_the_kit_machine_state_away_from_the_suite():
    claims = os.environ.get("FLEET_ROLLOUT_CLAIMS_DIR", "")
    assert claims, "FLEET_ROLLOUT_CLAIMS_DIR must be pinned by tests/conftest.py"
    assert Path(claims).name == "fleet_rollout_claims"
    quiet = str(os.environ.get("FLEET_QUIET_WINDOW"))
    roots = str(os.environ.get("FLEET_SESSION_ROOTS"))
    assert quiet == ""
    assert roots == ""
    assert _load("fleet_headless").quiet_path() is None
    assert _load("fleet_inbox").rollout_claims_dir() == Path(claims)


# ------------------------------------------------------------------------- v35


def test_v35_suite_gate_acquire_takes_a_deadline_and_rows_every_refusal():
    sg = _load("fleet_suite_gate")
    params = inspect.signature(sg.acquire).parameters
    for kw in ("deadline", "hold_s", "detail"):
        assert kw in params and params[kw].default is None, kw
    src = inspect.getsource(sg)
    assert '"refused": True' in src
    assert "free_commit_mb" in src
    assert "--deadline" in src and "FLEET_SUITE_DEADLINE" in src


def test_v35_hop_reads_a_mid_line_hop_but_never_a_quoted_one():
    fi = _load("fleet_inbox")
    assert fi.hop("RULING to RC. HOP: 2. TERMINAL, no reply needed.\n") == 2
    assert fi.hop("HOP: 3\n") == 3
    assert fi.hop("> HOP: 4\nbody\n") == 1
    assert fi.hop("see `HOP: 5` here\n") == 1


def test_v35_rollout_claim_is_live_only_for_its_note_until_its_end(tmp_path):
    fi = _load("fleet_inbox")
    note = "2026-12-04-2105-from-MAIN-ORDER-to-ALL-TEN-FLEET-KIT-v36-cumulative-ONE-ANSWER"
    (tmp_path / "RC.json").write_text(
        json.dumps({"note": note + ".md", "version": 36, "until": 2000.0}), encoding="ascii")
    assert fi.rollout_claim_live("RC", note + ".md", now=1000.0, base=tmp_path) is True
    assert fi.rollout_claim_live("rc", "inbox " + note, now=1000.0, base=tmp_path) is True
    assert fi.rollout_claim_live("RC", note, now=2000.0, base=tmp_path) is False
    assert fi.rollout_claim_live("RC", "some-other-note.md", now=1000.0, base=tmp_path) is False
    assert fi.rollout_claim_live("CS", note, now=1000.0, base=tmp_path) is False
    (tmp_path / "RC.json").write_text("{not json", encoding="ascii")
    assert fi.rollout_claim_live("RC", note, now=1000.0, base=tmp_path) is False
    fh = _load("fleet_headless")
    assert fh.ROLLOUT_CLAIM_CODE == "rollout-claim"


# ------------------------------------------------------------------------- v36


def _epoch(y, mo, d, h, mi):
    return time.mktime((y, mo, d, h, mi, 0, 0, 0, -1))


def _window(path, owner="SS", start="2026-12-06T01:00:00", end="2026-12-06T03:00:00"):
    path.write_text(json.dumps({"owner": owner, "start": start, "end": end,
                                "reason": "night bench"}), encoding="ascii")
    return path


def test_v36_quiet_path_is_none_when_named_empty_or_under_pytest_unset():
    fh = _load("fleet_headless")
    assert fh.QUIET_CODE == "quiet-window" and fh.QUIET_ENV == "FLEET_QUIET_WINDOW"
    assert fh.quiet_path({"FLEET_QUIET_WINDOW": ""}) is None
    assert fh.quiet_path({"PYTEST_CURRENT_TEST": "x"}) is None
    assert fh.quiet_path({"FLEET_QUIET_WINDOW": "C:/w/q.json"}) == Path("C:/w/q.json")


def test_v36_quiet_window_active_only_inside_its_bounds(tmp_path):
    fh = _load("fleet_headless")
    p = _window(tmp_path / "quiet_window.json")
    inside = _epoch(2026, 12, 6, 2, 0)
    win = fh.quiet_window(now=inside, path=p, owners=["SS"])
    assert win is not None and win["owner"] == "SS"
    assert win["start"] <= inside < win["end"]
    assert fh.quiet_window(now=_epoch(2026, 12, 6, 3, 30), path=p, owners=["SS"]) is None
    assert fh.quiet_window(now=inside, path=p, owners=["RC"]) is None  # owner not listed
    assert fh.quiet_window(now=inside, path=tmp_path / "absent.json", owners=["SS"]) is None


@pytest.mark.parametrize(("start", "end", "why"), [
    ("2026-12-06T00:00:00", "2026-12-06T03:30:00", "longer than 3 h"),
    ("2026-12-06T02:00:00", "2026-12-06T04:30:00", "ends after 03:55 local"),
])
def test_v36_an_out_of_bounds_window_fails_open_and_is_logged_once(tmp_path, start, end, why):
    fh = _load("fleet_headless")
    p = _window(tmp_path / "quiet_window.json", start=start, end=end)
    now = _epoch(2026, 12, 6, 2, 30)
    assert fh.quiet_window(now=now, path=p, owners=["SS"]) is None
    assert fh.quiet_window(now=now, path=p, owners=["SS"]) is None
    rows = [json.loads(x) for x in (tmp_path / fh.QUIET_LOG_NAME).read_text(
        encoding="ascii").splitlines()]
    assert [r["why"] for r in rows if r["event"] == "invalid"] == [why]


def test_v36_check_quiet_window_refuses_only_a_new_non_owner_build_run(tmp_path):
    fh = _load("fleet_headless")
    p = _window(tmp_path / "quiet_window.json")
    now = _epoch(2026, 12, 6, 2, 0)
    root = tmp_path / "tree"
    root.mkdir()
    kw = {"now": now, "path": p, "owners": ["SS"]}
    for kind in ("inbox", "triage", "order", "report", "probe"):
        fh.check_quiet_window(root, "RC", "lane-s144-repo", kind, **kw)
    fh.check_quiet_window(root, "RC", "kit-rollout v36", "build", **kw)
    fh.check_quiet_window(root, "RC", "MAIN FIX 2026-12-04", "build", **kw)
    fh.check_quiet_window(root, "SS", "lane-ss-bench", "build", **kw)
    with pytest.raises(fh.Refused) as exc:
        fh.check_quiet_window(root, "RC", "lane-s144-repo", "build", **kw)
    assert exc.value.code == "quiet-window"
    rows = [json.loads(x) for x in (tmp_path / fh.QUIET_LOG_NAME).read_text(
        encoding="ascii").splitlines()]
    assert any(r["event"] == "refused" and r["tree"] == "RC" for r in rows)


def test_v36_lanes_know_the_quiet_reason_and_the_owners_key(tmp_path):
    fl = _load("fleet_lanes")
    assert "quiet" in fl.PAUSE_REASONS
    assert {"budget", "limit", "operator", "error", "usd_ceiling"} <= set(fl.PAUSE_REASONS)
    assert fl.QUIET_OWNERS_KEY == "quiet_window_owners"
    cfg_path = tmp_path / "lanes.json"
    cfg_path.write_text(json.dumps({"quiet_window_owners": ["ss", "bad code!"]}),
                        encoding="ascii")
    cfg = fl.load_config(cfg_path)
    assert fl.quiet_window_owners(cfg) == ["SS"]
    assert not any("unknown" in e and "quiet_window_owners" in e for e in cfg["errors"])
    assert fl.quiet_window_owners({}) == []


def test_v36_tokens_carry_the_busy_state():
    tok = json.loads((KIT / "tokens.json").read_text(encoding="ascii"))
    busy = tok["states"]["busy"]
    assert busy["token"] == "warn" and busy["row"] == "[*]" and busy["word"] == "busy"


def test_v36_statusline_busy_text_is_silent_below_eight():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not on PATH")
    script = ("const s=require(process.argv[1]);"
              "console.log(JSON.stringify([s.LIVE_WARN,s.busyText(7),s.busyText(8),"
              "s.busyText(120),s.sessionRoots({FLEET_SESSION_ROOTS:''})]))")
    out = subprocess.run([node, "-e", script, str(KIT / "fleet_statusline.js")],
                         capture_output=True, text=True, encoding="utf-8", timeout=60,
                         check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    warn, below, at, capped, roots = json.loads(out.stdout.strip().splitlines()[-1])
    assert warn == 8 and below == "" and at == "BUSY8" and capped == "BUSY99"
    assert roots == []
