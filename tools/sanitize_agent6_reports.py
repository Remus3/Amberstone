# arch: 7-bit ASCII normalizer for cloud-routine audit reports | section=tools | frozen=no
"""Normalize ``agents/agent6_auditor/reports/`` to 7-bit ASCII.

WHY THIS EXISTS, AND WHY ``strip_smart_quotes.py`` IS NOT ENOUGH.

The files in that directory are authored by CLOUD SCHEDULED ROUTINES that
commit straight to main (author ``weekly-rc-health@anthropic-routines`` /
``weekly-ddragon-audit@anthropic-routines``). Those routines run in a fresh
clone where ``core.hooksPath`` is unset, so ``.githooks/`` and
``tools/precommit_gate.py`` never fire - CI is the only gate that ever sees
them, and by then the commit is already on main.

``tests/test_smart_quote_hygiene.py::test_agent6_reports_are_ascii`` is that
gate, and it has now gone red three times:

  * 2026-07-27 - three reports carrying U+2713, U+2014 and U+00D7 (58
    non-ASCII bytes), found by eye during an audit.
  * 2026-08-04 - one report shipping 24 U+2713 in a status column, which
    turned ``docs-guards`` RED on main.
  * 2026-08-25 - one report shipping 1 U+2014 and 8 U+2713 (27 bytes), which
    turned ``docs-guards`` red on the push and ``nightly-full-suite`` red on
    every scheduled run for the next four days.

The remediation the guard pointed at was ``tools/strip_smart_quotes.py
--apply``. That tool rewrites dashes, smart quotes, the ellipsis and NBSP -
and it does NOT know U+2713, which is the DOMINANT glyph these routines
emit (24 of 24 in the second incident, 8 of 9 distinct in the third). So the
prescribed fix could never actually clear the guard, and each occurrence was
repaired by hand. That is the defect this module closes: a mechanical fix
that covers the glyphs the routines really produce.

Scope is deliberately NARROW. These are generated status reports, not
authored prose, so ANY non-ASCII byte in this directory is a defect and a
mechanical normalisation is always correct here. Do not point this tool at
the wider repo - ``tools/strip_smart_quotes.py`` owns that, and it has the
mojibake context-sensitivity this one does not need.

Replacement happens in three tiers, most specific first:

  1. An explicit map for the decorative glyphs status reports actually use
     (check marks, ballot crosses, arrows, bullets, box drawing, warning
     signs, dashes, quotes). A check mark becomes ``OK`` and a cross becomes
     ``FAIL``, which is what the charter tells the routines to write.
  2. Unicode compatibility decomposition (NFKD) for anything else that has a
     faithful ASCII spelling - this catches accented letters, ligatures and
     the fullwidth forms without needing an entry each.
  3. Anything still non-ASCII is DROPPED, and every drop is reported by
     codepoint so a genuinely new glyph class is visible rather than silent.

Tier 2 never changes what a number says: a vulgar fraction after a digit
gets a space ("1 1/2", not "112"), a superscript digit run becomes one
exponent ("10^12", not "1012"), and the micro sign is an explicit "u" (a
drop would turn "5 us" into "5 s").

``--apply`` rewrites only a regular UTF-8 file that really lives under the
reports dir. A file that is not UTF-8 (a cp1252 save, a binary), a link, an
entry reached through a junction out of the dir, an unreadable file and a
refused write are each listed, left untouched and make the run exit 1, so a
fix by hand is never hidden behind a "rewrote" line.

This module keeps ITSELF 7-bit ASCII by spelling every glyph as ``chr(...)``
rather than the literal character, so it is not its own exclusion.

Usage:
    python tools/sanitize_agent6_reports.py            # report only
    python tools/sanitize_agent6_reports.py --check    # exit 1 if dirty (CI)
    python tools/sanitize_agent6_reports.py --apply    # rewrite in place
"""

from __future__ import annotations

import argparse
import sys
import unicodedata
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import polled_json  # noqa: E402

REPORTS_DIR = REPO_ROOT / "agents" / "agent6_auditor" / "reports"

# Not __doc__: ``python -OO`` strips it to None.
_DESCRIPTION = "Normalize agents/agent6_auditor/reports/ to 7-bit ASCII."

# Tier 1: explicit spellings for the decoratives these routines emit.
# Keyed by codepoint so this file stays 7-bit ASCII.
GLYPH_MAP: dict[str, str] = {
    chr(0x2713): "OK",      # CHECK MARK           - the charter says write OK
    chr(0x2714): "OK",      # HEAVY CHECK MARK
    chr(0x2705): "OK",      # WHITE HEAVY CHECK MARK
    chr(0x2717): "FAIL",    # BALLOT X
    chr(0x2718): "FAIL",    # HEAVY BALLOT X
    chr(0x274C): "FAIL",    # CROSS MARK
    chr(0x26A0): "WARN",    # WARNING SIGN
    chr(0x00D7): "x",       # MULTIPLICATION SIGN  - "3 x 4", not a cross
    chr(0x2014): " - ",     # EM DASH
    chr(0x2013): " - ",     # EN DASH
    chr(0x2212): "-",       # MINUS SIGN
    chr(0x201C): '"',       # LEFT DOUBLE QUOTATION MARK
    chr(0x201D): '"',       # RIGHT DOUBLE QUOTATION MARK
    chr(0x2018): "'",       # LEFT SINGLE QUOTATION MARK
    chr(0x2019): "'",       # RIGHT SINGLE QUOTATION MARK
    chr(0x2026): "...",     # HORIZONTAL ELLIPSIS
    chr(0x00A0): " ",       # NO-BREAK SPACE
    chr(0x2192): "->",      # RIGHTWARDS ARROW
    chr(0x2190): "<-",      # LEFTWARDS ARROW
    chr(0x2194): "<->",     # LEFT RIGHT ARROW
    chr(0x2022): "-",       # BULLET
    chr(0x00B7): "-",       # MIDDLE DOT
    chr(0x2500): "-",       # BOX DRAWINGS LIGHT HORIZONTAL
    chr(0x2502): "|",       # BOX DRAWINGS LIGHT VERTICAL
    chr(0x2264): "<=",      # LESS-THAN OR EQUAL TO
    chr(0x2265): ">=",      # GREATER-THAN OR EQUAL TO
    chr(0x2248): "~=",      # ALMOST EQUAL TO
    chr(0x00B1): "+/-",     # PLUS-MINUS SIGN
    chr(0x00B5): "u",       # MICRO SIGN           - "5 us", never "5 s"
    chr(0x03BC): "u",       # GREEK SMALL LETTER MU (the same prefix)
    chr(0x2215): "/",       # DIVISION SLASH       - "1/2", never "12"
}

# Tier 2 keeps the FRACTION SLASH (bare, or inside a precomposed fraction)
# that NFKD would otherwise leave non-ASCII and drop: U+00BD reads "1/2",
# never "12".
_FRACTION_SLASH = chr(0x2044)


def _super_digit(ch: str) -> bool:
    """Tell whether ``ch`` is one superscript digit (U+00B2, U+2070 ...)."""
    return (len(ch) == 1 and ch.isdigit()
            and unicodedata.decomposition(ch).startswith("<super>"))


def _fold(ch: str, prev_ch: str, prev_out: str) -> str:
    """Tier 2: the NFKD spelling of ``ch`` that keeps a number's meaning."""
    folded = unicodedata.normalize("NFKD", ch).replace(_FRACTION_SLASH, "/")
    text = "".join(c for c in folded if c.isascii())
    if not text:
        return ""
    if (unicodedata.decomposition(ch).startswith("<fraction>")
            and prev_out.isdigit()):
        return " " + text           # "1" + U+00BD -> "1 1/2", never "11/2"
    if _super_digit(ch) and not _super_digit(prev_ch):
        return "^" + text           # "10" + U+00B3 -> "10^3", never "103"
    return text


def sanitize_text(text: str) -> tuple[str, dict[str, int], dict[str, int]]:
    """Return (ascii_text, mapped_counts, dropped_counts).

    ``mapped_counts`` and ``dropped_counts`` are keyed by ``U+XXXX`` so a
    caller can report exactly what moved without re-scanning.
    """
    mapped: dict[str, int] = {}
    dropped: dict[str, int] = {}
    out: list[str] = []
    prev_ch = ""
    for ch in text:
        prev_out = out[-1][-1:] if out else ""
        before, prev_ch = prev_ch, ch
        if ch.isascii():
            out.append(ch)
            continue
        key = f"U+{ord(ch):04X}"
        # Tier 1: explicit spelling.
        if ch in GLYPH_MAP:
            out.append(GLYPH_MAP[ch])
            mapped[key] = mapped.get(key, 0) + 1
            continue
        # Tier 2: compatibility decomposition down to ASCII.
        ascii_folded = _fold(ch, before, prev_out)
        if ascii_folded:
            out.append(ascii_folded)
            mapped[key] = mapped.get(key, 0) + 1
            continue
        # Tier 3: no faithful ASCII spelling - drop, but never silently.
        dropped[key] = dropped.get(key, 0) + 1
    return "".join(out), mapped, dropped


def _shown(p: Path) -> str:
    """``p`` relative to the repo where it can be, as printable 7-bit ASCII."""
    try:
        rel = p.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        # REPORTS_DIR can be pointed outside the repo (tests do this);
        # fall back to the absolute path rather than raising.
        rel = p.as_posix()
    # A cp1252 stdout cannot print every report name; escape, never raise.
    return rel.encode("ascii", "backslashreplace").decode("ascii")


def _scan(root: Path) -> tuple[list[tuple[Path, bytes]], list[tuple[Path, str]]]:
    """Return (dirty files with their bytes, entries left untouched and why)."""
    real_root = root.resolve()
    dirty: list[tuple[Path, bytes]] = []
    untouched: list[tuple[Path, str]] = []
    for p in sorted(root.rglob("*")):
        # A link is never followed: reading it would pull an outside file's
        # text into the report dir on --apply.
        if p.is_symlink():
            untouched.append((p, "a link, never followed"))
            continue
        if not p.is_file():
            continue
        try:
            # rglob descends into a Windows junction; its files are outside.
            if not p.resolve().is_relative_to(real_root):
                untouched.append((p, "outside the reports dir, never read"))
                continue
            raw = p.read_bytes()
        except OSError as exc:
            untouched.append((p, f"unreadable ({type(exc).__name__})"))
            continue
        if not raw.isascii():
            dirty.append((p, raw))
    return dirty, untouched


def _handle(p: Path, raw: bytes, *, apply: bool) -> bool:
    """Report one dirty file and rewrite it under --apply; False = left as is."""
    n_bad = sum(1 for b in raw if b > 127)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        # errors="replace" here once DROPPED every undecodable byte on
        # --apply (a cp1252 e-acute, a whole binary): never rewrite it.
        print(f"  {_shown(p)}: {n_bad} non-ASCII byte(s), not valid UTF-8 at "
              f"byte {exc.start}; left untouched (fix by hand)")
        return False
    clean, mapped, dropped = sanitize_text(text)
    detail = ", ".join(f"{k} x{v}" for k, v in sorted(mapped.items()))
    suffix = f" [{detail}]" if detail else ""
    print(f"  {_shown(p)}: {n_bad} non-ASCII byte(s){suffix}")
    if dropped:
        print("     DROPPED (no ASCII spelling): "
              + ", ".join(f"{k} x{v}" for k, v in sorted(dropped.items())))
    if not apply:
        return True
    try:
        # Atomic write through the shared writer (fsync, WinError 5 retry,
        # no scratch left behind). Only non-ASCII codepoints are touched,
        # so CRLF line endings survive intact.
        polled_json.atomic_write_bytes(p, clean.encode("ascii"))
    except OSError as exc:
        print(f"     NOT rewritten ({type(exc).__name__}); the prior file is kept")
        return False
    print("     rewritten -> 7-bit ASCII")
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=_DESCRIPTION)
    ap.add_argument("--apply", action="store_true",
                    help="rewrite offending files in place (atomic)")
    ap.add_argument("--check", action="store_true",
                    help="exit 1 if any file carries a non-ASCII byte")
    args = ap.parse_args(argv)

    if not REPORTS_DIR.is_dir():
        print(f"sanitize_agent6_reports: {_shown(REPORTS_DIR)} missing")
        return 0

    dirty, untouched = _scan(REPORTS_DIR)
    if not dirty and not untouched:
        print("sanitize_agent6_reports: clean - all reports are 7-bit ASCII")
        return 0

    for p, why in untouched:
        print(f"  {_shown(p)}: left untouched - {why}")
    done = [_handle(p, raw, apply=args.apply) for p, raw in dirty]
    left = len(untouched) + done.count(False)

    if args.apply:
        print(f"sanitize_agent6_reports: rewrote {done.count(True)} file(s), "
              f"{left} left for a fix by hand")
        return 1 if left else 0

    print(f"sanitize_agent6_reports: {len(dirty) + len(untouched)} file(s) "
          "carry non-ASCII or could not be checked. "
          "Fix with: python tools/sanitize_agent6_reports.py --apply")
    return 1 if args.check else 0


if __name__ == "__main__":
    sys.exit(main())
