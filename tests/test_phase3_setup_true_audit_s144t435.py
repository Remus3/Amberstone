"""True-audit of ops/phase3_setup.py (s144 lane true-audit, cycle 435).

S144-T-1557: a re-run that could not READ the existing locked-decision
register (a transient PermissionError from a poller holding it, a truncated
or hand-mangled file) fell back to ``existing = None`` and rewrote the TRACKED
register with an empty ``decisions`` array and the generator's version - the
exact wipe the 2026-06-28 idempotency fix was meant to stop, now reached
through the error path. A UTF-8 BOM (what PowerShell 5.1 ``Set-Content
-Encoding UTF8`` writes) took the same path. Now an unusable register is left
byte-for-byte untouched and the run exits 1 naming it; a BOM is decoded and
the register is preserved (the rewrite drops the BOM, a repair).

S144-T-1558: undecodable bytes (UnicodeDecodeError), a top-level JSON list
(AttributeError), a deeply nested document (RecursionError) escaped as a
traceback, and a non-list ``decisions`` or non-string ``version`` was copied
into the rewrite as if it were valid. Each is now the S144-T-1557 refusal.

S144-T-1559: the register was always listed as ``created``, even when an
existing one was refreshed; it is now ``refreshed`` unless it was absent.

S144-T-1560: ``merge_resolved_decisions`` returned a shallow copy, so on a
fresh seed ``payload["decisions"]`` WAS the module-level list and every nested
block was shared with ``RESOLVED_DECISIONS``; a caller mutating the payload
rewrote the generator itself. The payload is now independent.

S144-T-1561: a FOLDERS entry occupied by a regular file was counted as
"skipped" and the stub write under it then raised a raw traceback; a stub
write the OS refused did the same, and ``main`` returned 0 on every path that
did not raise. A blocked folder or stub is now reported, the rest of the run
still completes, and ``main`` returns 1.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from ops import phase3_setup
from ops.phase3_setup import RESOLVED_DECISIONS, merge_resolved_decisions

DECISIONS_REL = Path("agents") / "state" / "resolved_decisions.json"

_REGISTER = {
    "version": "phase3-1.1",
    "locked_at": "2026-06-28",
    "decisions": [{"id": "phase3-d001"}, {"id": "phase3-d025"}],
}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(phase3_setup, "ROOT", tmp_path)
    return tmp_path


def _seed(root: Path, raw: bytes) -> Path:
    p = root / DECISIONS_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(raw)
    return p


def _good_bytes() -> bytes:
    return (json.dumps(_REGISTER, indent=2) + "\n").encode("utf-8")


# -- S144-T-1557 / 1558: an unusable register is never wiped ------------------

_UNUSABLE = {
    "truncated_json": b'{"version": "phase3-1.1", "decisions": [{"id": "phase3-d0',
    "empty_file": b"",
    "not_utf8": b'{"version": "\xff\xfe", "decisions": []}',
    "top_level_list": b'[{"id": "phase3-d001"}]',
    "deeply_nested": b"[" * 200000 + b"]" * 200000,
    "decisions_not_a_list": b'{"version": "phase3-1.1", "decisions": {"id": "x"}}',
    "version_not_a_string": b'{"version": 2, "decisions": []}',
    "locked_at_not_a_string": b'{"locked_at": null, "decisions": []}',
}


@pytest.mark.parametrize("case", sorted(_UNUSABLE))
def test_unusable_register_is_left_untouched_and_exit_is_1(
        root: Path, case: str, capsys: pytest.CaptureFixture[str]) -> None:
    raw = _UNUSABLE[case]
    p = _seed(root, raw)
    rc = phase3_setup.main()
    out = capsys.readouterr()
    assert rc == 1, case
    assert p.read_bytes() == raw, f"{case}: the register was rewritten"
    assert "resolved_decisions.json" in out.err
    assert "left untouched" in out.err
    # The rest of the scaffold still ran.
    assert (root / "agents" / "state" / "task_queue.jsonl").is_file()
    assert (root / "logs" / "agents" / "agent7.log").is_file()


def test_unreadable_register_is_left_untouched(
        root: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    # A poller holding the file on Windows surfaces as PermissionError.
    p = _seed(root, _good_bytes())
    real_read_bytes = Path.read_bytes

    def locked(self: Path) -> bytes:
        if self.name == "resolved_decisions.json":
            raise PermissionError(13, "The process cannot access the file")
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", locked)
    rc = phase3_setup.main()
    monkeypatch.setattr(Path, "read_bytes", real_read_bytes)
    err = capsys.readouterr().err
    assert rc == 1
    assert p.read_bytes() == _good_bytes()
    assert "cannot be read" in err


def test_register_path_that_is_a_directory_is_reported(
        root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (root / DECISIONS_REL).mkdir(parents=True)
    rc = phase3_setup.main()
    assert rc == 1
    assert (root / DECISIONS_REL).is_dir()
    assert "resolved_decisions.json" in capsys.readouterr().err


def test_bom_register_is_preserved_and_the_bom_dropped(
        root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    p = _seed(root, b"\xef\xbb\xbf" + _good_bytes())
    assert phase3_setup.main() == 0
    capsys.readouterr()
    after = p.read_bytes()
    assert not after.startswith(b"\xef\xbb\xbf")
    doc = json.loads(after.decode("utf-8"))
    assert [d["id"] for d in doc["decisions"]] == ["phase3-d001", "phase3-d025"]
    assert doc["locked_at"] == "2026-06-28"


def test_absent_register_is_seeded(
        root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert phase3_setup.main() == 0
    capsys.readouterr()
    doc = json.loads((root / DECISIONS_REL).read_text(encoding="utf-8"))
    assert doc["decisions"] == []
    assert doc["version"] == RESOLVED_DECISIONS["version"]


def test_valid_register_still_preserved_through_main(
        root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    p = _seed(root, _good_bytes())
    assert phase3_setup.main() == 0
    capsys.readouterr()
    doc = json.loads(p.read_text(encoding="utf-8"))
    assert doc["decisions"] == _REGISTER["decisions"]
    assert doc["topology"] == RESOLVED_DECISIONS["topology"]


# -- S144-T-1559: refreshed, not created --------------------------------------

def test_existing_register_is_reported_refreshed_not_created(
        root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _seed(root, _good_bytes())
    phase3_setup.main()
    out = capsys.readouterr().out
    assert "~ agents/state/resolved_decisions.json" in out
    assert "+ agents/state/resolved_decisions.json" not in out
    assert "refreshed=1" in out


def test_absent_register_is_reported_created(
        root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    phase3_setup.main()
    out = capsys.readouterr().out
    assert "+ agents/state/resolved_decisions.json" in out
    assert "refreshed=0" in out


# -- S144-T-1560: the payload never aliases the generator ---------------------

def test_fresh_payload_does_not_alias_the_generator() -> None:
    before = copy.deepcopy(RESOLVED_DECISIONS)
    out = merge_resolved_decisions(None)
    out["decisions"].append({"id": "poison"})
    out["topology"]["runtime_hosts"].append("poison")
    out["agents"]["7"]["model"] = "poison"
    assert RESOLVED_DECISIONS == before


def test_merged_payload_does_not_alias_the_generator_or_the_input() -> None:
    before = copy.deepcopy(RESOLVED_DECISIONS)
    existing = copy.deepcopy(_REGISTER)
    out = merge_resolved_decisions(existing)
    out["decisions"][0]["id"] = "poison"
    out["panels"]["roster"].append("poison")
    assert RESOLVED_DECISIONS == before
    assert existing == _REGISTER


# -- S144-T-1561: a blocked folder or stub is reported, rc 1 ------------------

def test_folder_occupied_by_a_file_is_reported_and_run_completes(
        root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    blocker = root / "logs" / "agents"
    blocker.parent.mkdir(parents=True)
    blocker.write_bytes(b"not a dir")
    rc = phase3_setup.main()
    out = capsys.readouterr()
    assert rc == 1
    assert blocker.read_bytes() == b"not a dir"
    assert "logs/agents" in out.err
    # Everything not under the blocked folder still got made.
    assert (root / DECISIONS_REL).is_file()
    assert (root / "logs" / "ws" / "push.log").is_file()
    assert (root / "logs" / "scrapers" / "site_d.log").is_file()


def test_folder_with_no_stubs_under_it_is_still_reported(
        root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # No stub write lands under data/coach_cache, so only the folder check
    # itself can report it - this is the case a "skip it" regression hides.
    blocker = root / "data" / "coach_cache"
    blocker.parent.mkdir(parents=True)
    blocker.write_bytes(b"x")
    rc = phase3_setup.main()
    err = capsys.readouterr().err
    assert rc == 1
    assert "data/coach_cache: the path is held by a non-directory" in err
    assert blocker.read_bytes() == b"x"


def test_refused_stub_write_is_reported_not_raised(
        root: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    real_write_text = Path.write_text

    def refuse(self: Path, *a, **k):
        if self.name == "lockfile":
            raise PermissionError(13, "Access is denied")
        return real_write_text(self, *a, **k)

    monkeypatch.setattr(Path, "write_text", refuse)
    rc = phase3_setup.main()
    monkeypatch.setattr(Path, "write_text", real_write_text)
    err = capsys.readouterr().err
    assert rc == 1
    assert "agents/state/lockfile" in err
    assert (root / "logs" / "agents" / "agent0.log").is_file()


def test_clean_run_returns_0_and_rerun_is_all_skipped(
        root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert phase3_setup.main() == 0
    capsys.readouterr()
    assert phase3_setup.main() == 0
    out = capsys.readouterr()
    assert "created=0" in out.out
    assert "problems=0" in out.out
    assert out.err == ""
