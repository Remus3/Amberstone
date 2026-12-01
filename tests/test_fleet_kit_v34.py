"""FLEET-KIT v34 (MAIN 2026-11-29 1808 ORDER to all nine, cumulative v33 + v34).

RC was at v33 (landed s174 `e8b8522139`), so only the v34 items applied, all
from AL REPORT 2026-11-29-1752: the suite gate reads each ticket once (a), lets
only one suite per tree hold a slot via tree_clash() (b) and keeps same-tree
waiters FIFO (c); fleet_identity's `by-trailer` class (d); fleet_claims reads a
Windows backslash as a path separator (e); fleet_inbox INBOX_VERSION 6 escalates
a defect report to WORK (f). FLEET-COMMON.md is unchanged (no re-embed).
These pin the vendored bytes and the kit behaviour RC leans on. CLAUDE.md
carries the RC "KIT v34" rules line naming this guard; long form in
docs/FLEET_KIT_ADOPTION.md.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "ops" / "fleet_kit"
V34_MANIFEST_SHA256 = "f5c1a58e6cbc56e0c8cb43cc7009a5d3bcbe58390df1b40f122eb7bd05860e4f"
V34_COMMON_BLOCK_SHA256 = "2d68f193cdb12a41418b09eba8080768807308a03aac4b1725ca8cfa4bdc3ca4"
V34_CHANGED = ("fleet_suite_gate.py", "fleet_identity.py", "fleet_claims.py",
               "fleet_inbox.py", "fleet_headless.py")
BEGIN, END = "<!-- FLEET-COMMON BEGIN -->\n", "<!-- FLEET-COMMON END -->"


def _load(name):
    if str(KIT) not in sys.path:
        sys.path.insert(0, str(KIT))  # fleet_suite_gate imports fleet_gitlock
    spec = importlib.util.spec_from_file_location(f"rc_v34_probe_{name}", KIT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_vendored_kit_is_the_v34_order_bytes_and_conforms():
    raw = (KIT / "MANIFEST.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == V34_MANIFEST_SHA256
    man = json.loads(raw.decode("ascii"))
    assert man["version"] == 34 and len(man["files"]) == 25
    assert man["common_block_sha256"] == V34_COMMON_BLOCK_SHA256
    assert set(V34_CHANGED) <= set(man["files"])
    fh = _load("fleet_headless")
    assert (fh.KIT_VERSION, fh.KIT_PATCH) == (34, 0)
    checked = 0
    for name, want in man["files"].items():
        assert hashlib.sha256((KIT / name).read_bytes()).hexdigest() == want, name
        checked += 1
    assert checked == 25
    assert fh.conformance(ROOT) == []


def test_the_common_block_is_unchanged_from_v33():
    text = (ROOT / "CLAUDE.md").read_bytes().decode("ascii")
    block = text[text.index(BEGIN) + len(BEGIN):text.index(END)]
    assert block.encode("ascii") == (KIT / "FLEET-COMMON.md").read_bytes()
    assert hashlib.sha256(block.encode("ascii")).hexdigest() == V34_COMMON_BLOCK_SHA256


def _slot(d, k, tree, pid, start):
    raw = json.dumps({"tree": tree, "pid": pid, "pid_started": None, "start": start,
                      "n": 2}, sort_keys=True).encode("ascii")
    (d / f"slot-{k}.lock").write_bytes(raw)
    return raw


def test_suite_gate_tree_clash_yields_the_later_same_tree_taker(tmp_path):
    sg = _load("fleet_suite_gate")
    alive, started = (lambda pid: True), (lambda pid: None)
    early = _slot(tmp_path, 0, "RC", 100, 1.0)
    late = _slot(tmp_path, 1, "RC", 200, 2.0)
    assert sg.tree_clash(tmp_path, 1, late, "RC", alive, started) is True
    assert sg.tree_clash(tmp_path, 0, early, "RC", alive, started) is False
    other = _slot(tmp_path, 1, "AL", 200, 2.0)
    assert sg.tree_clash(tmp_path, 1, other, "AL", alive, started) is False
    assert sg.tree_clash(tmp_path, 1, other, "", alive, started) is False
    # a dead same-tree holder never forces a yield
    assert sg.tree_clash(tmp_path, 1, late, "RC", lambda pid: pid != 100, started) is False


def test_suite_gate_reads_each_ahead_ticket_once_and_keeps_same_tree_fifo():
    import inspect
    sg = _load("fleet_suite_gate")
    acq = inspect.getsource(sg.acquire)
    assert "_rec(a) and _rec(a).get(" not in acq
    assert "(_rec(a) or {}).get(\"exclusive\")" in acq
    assert acq.count("tree_clash(") == 2
    ahead = inspect.getsource(sg.tickets_ahead)
    assert "doc.get(\"tree\") == mine" in ahead


def test_identity_by_trailer_class_names_an_ai_or_bot_only():
    fi = _load("fleet_identity")
    assert fi.forbidden_line("Reviewed-by: Claude") == "by-trailer"
    assert fi.forbidden_line("Tested-by: dependabot[bot]") == "by-trailer"
    assert fi.forbidden_line("Helped-by: Anthropic") == "by-trailer"
    assert fi.forbidden_line("Reviewed-by: Jane Doe") == ""
    assert "by-trailer" in fi.RIDE_ALONG and "by-trailer" not in fi.TRIGGER
    text, removed = fi.strip_message("feat: x\n\nbody\n\nReviewed-by: Claude\n")
    assert removed == 1 and "Reviewed-by" not in text
    assert fi.message_violations("x\n\nTested-by: some-bot\n") == ["by-trailer"]


def test_claims_reads_a_windows_backslash_as_a_path_separator():
    fc = _load("fleet_claims")
    assert fc._words(r"cd C:\work\tree") == ["cd", "C:/work/tree"]
    assert fc._words(r"git add src\pkg\mod.py") == ["git", "add", "src/pkg/mod.py"]
    assert fc._words('git commit -m "a b"') == ["git", "commit", "-m", "a b"]


def test_inbox_v6_escalates_a_defect_report_to_work():
    fi = _load("fleet_inbox")
    assert fi.INBOX_VERSION == 6
    named = "2026-11-29-1752-from-AL-REPORT-to-RC-kit-v33-DEFECTS.md"
    d = fi.classify(named, "RC", "REPORT.\nNo reply needed.\n")
    assert (d.action, d.reason) == (fi.WORK, "defect report escalates")
    plain = "2026-11-29-1752-from-AL-REPORT-to-RC-kit-notes.md"
    d = fi.classify(plain, "RC", "## 2. Gate race (FIX)\n")
    assert d.action == fi.WORK
    assert fi.classify(plain, "RC", "> ## 2. Gate race (FIX)\n").reason != (
        "defect report escalates")
    assert not fi.defect_report("2026-11-29-from-AL-ANSWER-to-RC-DEFECTS.md", "ANSWER")
