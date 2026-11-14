"""S144-P-899 - no tracked TEXT blob in the index carries a CRLF line ending.

``tests/test_text_line_endings.py`` reads the WORKING TREE: every file git normalizes to LF must be LF on disk. It
cannot see the other half of the policy, the BLOB. Under ``core.autocrlf=true`` a text file whose blob already holds CRLF
stays CRLF in the repository forever (git only converts on the way in when the blob would otherwise change), and the
suffixes ``.gitattributes`` deliberately leaves unpinned (``.bat``, ``.cmd``, ``.log``, ``.jsonl``, no extension, ``.ahk``,
``.vbs``, ``.wikitext``) are exactly where that can happen unnoticed: a Windows editor saves CRLF, the commit goes through,
and the CRLF blob then reaches every Linux clone and the CI runner. FLEET-COMMON item 8 is "LF only".

Measured 2026-11-14 over ``git ls-files -s`` (index blobs, read with ``git cat-file --batch``): every tracked blob that
holds no NUL byte in its first 8000 bytes (git's own binary heuristic) contains zero ``\\r\\n`` pairs. That includes the
14 ``.bat``, 13 ``.cmd``, the extensionless hooks, ``LICENSE`` / ``NOTICE``, the two ``.ahk`` and ``.vbs`` files, the
``.wikitext`` fixtures, the ``.log`` / ``.jsonl`` files and every ``.py`` / ``.md``. (The ``.gitattributes`` prose that
calls the ``.cmd`` files CRLF describes a Windows working tree under autocrlf, not the blob.)

Pinned: the CRLF-blob set equals ``_CRLF_BLOBS_ALLOWED``, which is EMPTY - a ratchet that only shrinks, so a new CRLF
blob fails with its path and a row added here is a conscious, reasoned exception. ``test_scanner_is_live`` runs the
scanner on probes (CRLF text flagged, LF text not, a binary payload holding CRLF skipped, a lone CR not flagged, a
truncated header-less blob refused) and the scan floors, since an empty scan passes for any reason. Blind spot: a lone CR
(old Mac line ending) and a mixed file with LF-only majority are judged only by the presence of a CRLF pair.
"""
from __future__ import annotations

import subprocess

from tests._repo_walk import REPO_ROOT

# path -> why a CRLF blob is acceptable. Empty by measurement; a row needs a reason and the consumer that requires CRLF.
_CRLF_BLOBS_ALLOWED: dict[str, str] = {}

_BINARY_PROBE_BYTES = 8000


def _index_entries() -> list[tuple[str, str]]:
    """(blob sha, path) for every tracked path, from the index."""
    raw = subprocess.run(
        ["git", "ls-files", "-s", "-z"], cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    out: list[tuple[str, str]] = []
    for rec in raw.split("\0"):
        if not rec:
            continue
        meta, _, path = rec.partition("\t")
        fields = meta.split()
        if len(fields) != 3 or fields[0] == "160000":  # 160000 = submodule gitlink, no blob here
            continue
        out.append((fields[1], path))
    return out


def _parse_batch(stream: bytes, count: int) -> list[bytes]:
    """Split ``git cat-file --batch`` output into ``count`` blob bodies; any malformed header raises."""
    bodies: list[bytes] = []
    pos = 0
    for _ in range(count):
        eol = stream.index(b"\n", pos)
        header = stream[pos:eol].split()
        if len(header) != 3 or header[1] != b"blob":
            raise ValueError(f"unexpected cat-file header {stream[pos:eol]!r}")
        size = int(header[2])
        body = stream[eol + 1:eol + 1 + size]
        if len(body) != size:
            raise ValueError("truncated cat-file stream")
        bodies.append(body)
        pos = eol + 1 + size + 1  # the trailing LF git prints after every body
    return bodies


def _is_text(body: bytes) -> bool:
    return b"\0" not in body[:_BINARY_PROBE_BYTES]


def _crlf_paths(items: list[tuple[str, bytes]]) -> list[str]:
    """Paths of the text bodies that hold a CRLF pair."""
    return sorted(path for path, body in items if _is_text(body) and b"\r\n" in body)


def _scan() -> tuple[int, int, list[str]]:
    """(entries read, text blobs scanned, paths with a CRLF blob) over the live index."""
    entries = _index_entries()
    stream = subprocess.run(
        ["git", "cat-file", "--batch"], cwd=REPO_ROOT, capture_output=True, check=True,
        input="".join(sha + "\n" for sha, _ in entries).encode("ascii"),
    ).stdout
    bodies = _parse_batch(stream, len(entries))
    items = [(path, body) for (_, path), body in zip(entries, bodies, strict=True)]
    return len(entries), sum(1 for _, b in items if _is_text(b)), _crlf_paths(items)


def test_no_tracked_text_blob_carries_crlf() -> None:
    _, _, found = _scan()
    new = [p for p in found if p not in _CRLF_BLOBS_ALLOWED]
    stale = sorted(p for p in _CRLF_BLOBS_ALLOWED if p not in found)
    assert not new, (
        f"{len(new)} tracked text blob(s) hold CRLF line endings (FLEET-COMMON item 8 is LF only): {new[:10]}. "
        "Fix: rewrite the file LF (`git add --renormalize` is not enough for an unpinned suffix; re-save with LF "
        "and stage it), or add a reasoned row to _CRLF_BLOBS_ALLOWED naming the consumer that needs CRLF."
    )
    assert not stale, f"_CRLF_BLOBS_ALLOWED rows no longer match a CRLF blob, drop them: {stale}"


def test_scanner_is_live() -> None:
    # Floors: an empty or truncated index read would pass the real test while inspecting nothing.
    entries, text_blobs, _ = _scan()
    assert entries > 5000, entries
    assert text_blobs > 4000, text_blobs
    paths = {p for _, p in _index_entries()}
    for known in (".gitattributes", "scripts/restart.bat", "tools/snapshot.cmd", ".githooks/pre-commit", "LICENSE"):
        assert known in paths, known

    probes = [
        ("crlf.txt", b"a\r\nb\r\n"),
        ("lf.txt", b"a\nb\n"),
        ("binary.dat", b"\0\x01\r\n\r\n"),
        ("lone_cr.txt", b"a\rb\r"),
        ("empty.txt", b""),
        ("mixed.txt", b"a\nb\r\nc\n"),
    ]
    assert _crlf_paths(probes) == ["crlf.txt", "mixed.txt"]

    good = b"0" * 40 + b" blob 3\nabc\n" + b"1" * 40 + b" blob 0\n\n"
    assert _parse_batch(good, 2) == [b"abc", b""]
    for bad in (b"x" * 40 + b" missing\n", b"x" * 40 + b" blob 9\nabc\n", b"x" * 40 + b" tree 3\nabc\n"):
        try:
            _parse_batch(bad, 1)
        except ValueError:
            continue
        raise AssertionError(f"malformed cat-file stream was accepted: {bad!r}")
