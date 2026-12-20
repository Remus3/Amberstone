"""S144-Q-494: the DS patch pointer's bytes are one bare patch name.

``data/daemon_slayer/current.txt`` names the active DS patch directory. About
140 test-side helpers read it as plain utf-8 (re-count with the grep in the
S144-Q-494 filing). A PowerShell 5.1 ``-Encoding UTF8`` write leaves a UTF-8
BOM, which a plain utf-8 read keeps inside the token, so a BOM'd working copy
fails dozens of tests with mismatches that point away from the pointer.

Adjudicated shape (guard, not sweep): one guard pins the pointer's bytes to a
bare patch name - no BOM, ASCII digits and dots only, at most one trailing LF
or CRLF. Every plain ``read_text(encoding="utf-8").strip()`` is then correct
by construction, and a BOM turns into ONE named failure here instead of a
scatter of unrelated-looking mismatches. Converting each call site would not
do that, and every new helper would re-open the class.

The guard reads the WORKING COPY bytes, because that is what the plain
readers read. The mutation test stages a BOM'd pointer under tmp_path and
proves the live guard goes red on it; the live pointer is never written.

Synthetic patch names only (RM-906).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_POINTER = _ROOT / "data" / "daemon_slayer" / "current.txt"

_BOM = b"\xef\xbb\xbf"
# Bytes pattern: \d matches ASCII digits only, so no other script's digits pass.
_CANONICAL = re.compile(rb"\d+\.\d+\.\d+(?:\r?\n)?")
_PATCH_NAME = re.compile(r"\d+\.\d+\.\d+")


def _violation(raw: bytes) -> str | None:
    """Return why ``raw`` is not one bare patch name, or None when it is."""
    if raw.startswith(_BOM):
        return "starts with a UTF-8 BOM (a PowerShell 5.1 -Encoding UTF8 write)"
    if _CANONICAL.fullmatch(raw) is None:
        return (
            f"bytes {raw[:40]!r} are not one bare patch name "
            "(digits.digits.digits, at most one trailing LF or CRLF)"
        )
    return None


def test_live_ds_pointer_is_one_bare_patch_name() -> None:
    raw = _POINTER.read_bytes()
    problem = _violation(raw)
    assert problem is None, (
        f"data/daemon_slayer/current.txt {problem}. Rewrite it as the bare "
        "patch name with no BOM (for example from Python: "
        "path.write_bytes(b'16.24.1')); about 140 test helpers read it as "
        "plain utf-8 and would each fail on it with an unrelated mismatch."
    )


def test_live_guard_goes_red_on_a_staged_bom_pointer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutation: point the live guard at a BOM'd pointer; it must fail."""
    staged = tmp_path / "current.txt"
    staged.write_bytes(_BOM + b"90.4.1")
    monkeypatch.setattr(sys.modules[__name__], "_POINTER", staged)
    with pytest.raises(AssertionError, match="UTF-8 BOM"):
        test_live_ds_pointer_is_one_bare_patch_name()


def test_live_guard_goes_red_on_a_staged_non_patch_pointer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutation: a path-segment token is not a patch name; it must fail."""
    staged = tmp_path / "current.txt"
    staged.write_bytes(b"../90.4.1")
    monkeypatch.setattr(sys.modules[__name__], "_POINTER", staged)
    with pytest.raises(AssertionError, match="not one bare patch name"):
        test_live_ds_pointer_is_one_bare_patch_name()


@pytest.mark.parametrize(
    "raw",
    [b"90.4.1", b"90.4.1\n", b"90.4.1\r\n", b"123.45.6789"],
    ids=["bare", "lf", "crlf", "wide"],
)
def test_accepted_bytes_read_the_same_plain_and_bom_tolerant(raw: bytes) -> None:
    """Correct by construction: a plain utf-8 read equals a utf-8-sig read."""
    assert _violation(raw) is None
    plain = raw.decode("utf-8").strip()
    tolerant = raw.decode("utf-8-sig").strip()
    assert plain == tolerant
    assert _PATCH_NAME.fullmatch(plain)


@pytest.mark.parametrize(
    "raw",
    [
        _BOM + b"90.4.1",
        _BOM + b"90.4.1\n",
        b"",
        b"\n",
        b"90.4",
        b"90.4.1.2",
        b" 90.4.1",
        b"90.4.1 ",
        b"90.4.1\n\n",
        b"90.4.1\r",
        b"90.4.1\n90.5.1",
        b"../evil",
        b"evil/90.4.1",
        b"C:90.4.1",
        b"90.4.1\x00",
        "90.4.1".encode("utf-16"),
        "\u0669\u0660.4.1".encode(),
    ],
    ids=[
        "bom",
        "bom-lf",
        "empty",
        "lf-only",
        "two-parts",
        "four-parts",
        "lead-space",
        "trail-space",
        "two-lf",
        "bare-cr",
        "two-lines",
        "dotdot",
        "slash",
        "drive",
        "nul",
        "utf16",
        "non-ascii-digits",
    ],
)
def test_rejected_bytes_name_a_reason(raw: bytes) -> None:
    assert _violation(raw) is not None
