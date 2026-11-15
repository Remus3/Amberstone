"""The tracked hand-off stays at or under the kit's mark cap (S144-R-55).

`ops/fleet_kit/fleet_done.py` `mark --status done` FAILS on a hand-off over
`HANDOFF_WARN_BYTES` (30 KB, the raw on-disk size), and `tools/done.md`
section 0 measures the draft before its write. Those are the only checks: no
test, git hook or CI job read the TRACKED `RC-NEXT-SESSION.txt`, so an edit
made after /done (5a88fcd5b put it at 30,690 B, 30 B under the cap) could
push it over with nothing failing until the next /done refused to mark.

This module reads the tracked file and holds it to the kit's own constant and
predicate (`size_reason`), loaded read-only the way tests/test_fleet_kit_v30.py
loads the kit; it never restates 30720 and never edits the kit. It does NOT
assert RM-709's 24576 B target or the kit's 27,648 B soon line: the hand-off
sits above both, and RM-709 owns that trim.

`.gitattributes` gives the file `eol=lf`, so the on-disk size the kit reads is
the same in every checkout (main tree, lane worktree, CI). A hand-off-only push
is a `.txt` change, which `.github/workflows/ci.yml`'s `**/*.md` paths-ignore
does not skip, so the full suite (this module included) runs on it; that is
why `tools/md_guard_selector.py` (the `.md`-only complement) need not select it.

Reverses if: the kit adds its own check of the tracked hand-off in a test or a
hook (then this module is a duplicate), or another test reading the tracked
file's size lands.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "ops" / "fleet_kit"
HANDOFF = "RC-NEXT-SESSION.txt"
TRIM = ("trim it per tools/done.md section 0 (\"Pre-flight: hand-off size\"): "
        "`python ops/fleet_kit/fleet_done.py archive` then `archive --apply` "
        "for framed CLOSED blocks, history VERBATIM to docs/handoff-archive/, "
        "duplicates to pointers, every unacted item still carried")


def _fleet_done():
    spec = importlib.util.spec_from_file_location(
        "rc_handoff_cap_probe_fleet_done", KIT / "fleet_done.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cap_failure(path, fd):
    """Why `path` would fail the kit's mark on size, else None.

    The direct comparison and the kit's own `size_reason` must agree, so a kit
    predicate that drifts from its constant is caught here too."""
    size = Path(path).stat().st_size
    over = size > fd.HANDOFF_WARN_BYTES
    reason = fd.size_reason(size)
    assert over == (reason is not None), (size, fd.HANDOFF_WARN_BYTES, reason)
    if not over:
        return None
    cap = fd.HANDOFF_WARN_BYTES
    return (f"{Path(path).name} is {size} B, over the kit cap "
            f"HANDOFF_WARN_BYTES = {cap} B ({reason}); {TRIM}")


@pytest.fixture(scope="module")
def fd():
    return _fleet_done()


def test_the_kit_names_the_tracked_handoff_at_the_root(fd):
    assert (ROOT / HANDOFF).is_file()
    assert fd.find_handoff(ROOT) == HANDOFF


def test_the_tracked_handoff_is_at_or_under_the_kit_cap(fd):
    path = ROOT / HANDOFF
    failure = _cap_failure(path, fd)
    assert failure is None, failure
    assert path.stat().st_size <= fd.HANDOFF_WARN_BYTES


def test_one_byte_over_the_cap_fails_and_the_cap_itself_passes(fd, tmp_path):
    body = (ROOT / HANDOFF).read_bytes()
    at_cap = tmp_path / "at" / HANDOFF
    over = tmp_path / "over" / HANDOFF
    for p, n in ((at_cap, fd.HANDOFF_WARN_BYTES), (over, fd.HANDOFF_WARN_BYTES + 1)):
        p.parent.mkdir()
        p.write_bytes((body + b"x" * n)[:n])
        assert p.stat().st_size == n
    assert _cap_failure(at_cap, fd) is None
    message = _cap_failure(over, fd)
    assert message is not None
    assert str(fd.HANDOFF_WARN_BYTES + 1) in message
    assert "tools/done.md section 0" in message
