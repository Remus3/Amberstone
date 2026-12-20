"""FLEET-KIT v33 (MAIN 2026-11-27 1618 ORDER to all nine, cumulative v32 + v33).

RC was at v32 (landed s169), so only the v33 items applied: note_pause stores
its epoch unrounded (RC FIX 2026-11-26-1200 item 1), FLEET-COMMON 16a carries
the per-agent commit-message file rule (RM-2121, RC FIX item 2), fleet_inbox
INBOX_VERSION 5 with forbids_reply() and a trailing HOP read (SS-FIX-1959),
the E: root sidecar paths (E-ROOT-KIT K1 / K2), the guard workflow filtered at
the trigger with no job-level `if` (G3 ruling 2026-11-27), and the AL chart
slot 10. These pin the vendored bytes and the kit behaviour RC leans on.
CLAUDE.md carries the RC "KIT v33" rules line naming this guard; long form in
docs/FLEET_KIT_ADOPTION.md.
"""
from __future__ import annotations

import hashlib
import importlib.util
import inspect
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "ops" / "fleet_kit"
WORKFLOW = ROOT / ".github" / "workflows" / "fleet-identity-guard.yml"
V33_MANIFEST_SHA256 = "5ab033e6c7c668b9d89b1c2b8861d6aaa31d6631b82c389875dcf3313e9bd013"
V33_COMMON_BLOCK_SHA256 = "2d68f193cdb12a41418b09eba8080768807308a03aac4b1725ca8cfa4bdc3ca4"
V33_GUARD_YML_SHA256 = "a8660e387be2def80472c142330877ce83a5923a05058e2f04399b6697da677f"
BEGIN, END = "<!-- FLEET-COMMON BEGIN -->\n", "<!-- FLEET-COMMON END -->"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"rc_v33_probe_{name}", KIT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _block():
    text = (ROOT / "CLAUDE.md").read_bytes().decode("ascii")
    return text[text.index(BEGIN) + len(BEGIN):text.index(END)]


def test_the_vendored_kit_is_the_v33_order_bytes_and_conforms():
    raw = (KIT / "MANIFEST.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == V33_MANIFEST_SHA256
    man = json.loads(raw.decode("ascii"))
    assert man["version"] == 39 and len(man["files"]) == 25
    assert man["common_block_sha256"] == V33_COMMON_BLOCK_SHA256
    fh = _load("fleet_headless")
    assert (fh.KIT_VERSION, fh.KIT_PATCH) == (39, 0)
    for name, want in man["files"].items():
        assert hashlib.sha256((KIT / name).read_bytes()).hexdigest() == want, name
    assert fh.conformance(ROOT) == []


def test_the_common_block_is_re_embedded_with_the_16a_message_file_rule():
    block = _block()
    assert block.encode("ascii") == (KIT / "FLEET-COMMON.md").read_bytes()
    i16, i17 = block.index("\n16. RACE GUARDS"), block.index("\n17. ")
    item16 = block[i16:i17]
    assert "commitmsg-<session_id>.<agent_id>-<task>.txt" in item16
    assert "git diff --cached --stat" in item16


def test_the_guard_workflow_is_the_kit_copy_filtered_at_the_trigger():
    raw = WORKFLOW.read_bytes()
    assert raw == (KIT / "fleet_identity_guard.yml").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == V33_GUARD_YML_SHA256
    text = raw.decode("ascii")
    assert "branches: [main]" in text
    jobs = text[text.index("\njobs:"):]
    assert not [ln for ln in jobs.splitlines() if ln.startswith("    if:")]


def test_inbox_v5_forbids_reply_and_reads_a_trailing_hop():
    fi = _load("fleet_inbox")
    assert fi.INBOX_VERSION == 6  # v34 KIT-DEFECT-ESCALATE; forbids_reply() unchanged
    name = "2026-11-27-1618-from-MAIN-ORDER-to-RC-x.md"
    assert fi.forbids_reply(name, "ORDER.\nNo reply needed.\n")
    assert fi.forbids_reply("2026-11-27-from-MAIN-ORDER-to-RC-x-TERMINAL.md", "")
    assert not fi.forbids_reply(name, "ORDER.\nHOP: 1\n")
    assert not fi.forbids_reply(name, "> No reply needed.\n")
    assert fi.hop("ORDER (exempt). HOP: 0\n") == 0
    assert fi.hop("> HOP: 3\n") == 1


def test_note_pause_no_longer_rounds_its_epoch():
    src = inspect.getsource(_load("fleet_lanes").note_pause)
    assert "round(now, 3)" not in src


def test_the_chart_palette_gains_al_in_slot_ten():
    tok = json.loads((KIT / "tokens.json").read_text(encoding="ascii"))
    assert tok["chart_order"][9] == "AL" and len(tok["chart_order"]) == 12  # v39 added GT, TOW
    css = (KIT / "tokens.css").read_text(encoding="ascii")
    assert "--fk-chart-10: #b5651d;" in css and "--fk-chart-10: #c4752c;" in css
