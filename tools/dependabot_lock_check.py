#!/usr/bin/env python3
"""Read a Dependabot lock diff and say SPLICE-OK or REGENERATE (RM-2230)."""
#
# Dependabot path B step 2 (docs/OPERATIONS.md): a hashed pip lock is never taken
# whole from the bot (its resolve is single-environment). Either the bumped pins
# and their hash blocks are spliced byte for byte into the lock on main, or the
# lock is regenerated locally with its own header command. This tool reads the
# bot's lock against the base lock and says which one applies. The rule was
# measured by replaying 12 past bot PRs both ways (23 lock diffs, 23 agreements);
# the evidence is in docs/OPERATIONS.md, path B step 2.
#
# REGENERATE when, per lock:
#   - a package is in the bot lock and not in the base lock (dependency added);
#   - a package is in the base lock with an unmarked pin and not in the bot lock
#     (dependency dropped);
#   - either lock has no parseable pin, the bot lock has lines that are not pins,
#     hashes, comments or blanks, or no pin moved ("no bump detected"): fail closed;
#   - a marker-gated pin moved and the bumped set is unknown, or the bumped
#     package itself is marker-gated.
# Otherwise SPLICE-OK: take every unmarked pin whose version moved (the bumped
# package and companions such as pydantic-core), never a marker-gated pin the
# bot moved as a side effect, and never the bot's `# via` rewrite. A `# via`
# difference that survives path-prefix normalisation is printed as a note only
# (the bot also prunes via lines, so it over-reports): the pins agree, a comment
# may go stale, and the CI install-set check ignores it.
#
#     python tools/dependabot_lock_check.py --base main --bot refs/remotes/pr/40 \
#         [--bumped pyyaml,pytest-xdist] [--lock PATH ...] [--repo DIR]
#
# Default locks: requirements.txt and the two .github/ci hashed locks. Exit 0
# SPLICE-OK, 1 REGENERATE, 2 usage / git failure. The last stdout line is the
# verdict. Read-only: no file is written.
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_LOCKS = (
    "requirements.txt",
    ".github/ci/requirements-ci.txt",
    ".github/ci/requirements-docs-guards.txt",
)

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0

_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.\-]*)==([^\s;\\]+)(?:\s*;\s*(.*?))?\s*\\?$")


@dataclass
class Pin:
    """One name==version pin of a lock, with its env marker and `# via` tokens."""

    name: str
    ver: str
    marker: str
    via: list[str] = field(default_factory=list)


@dataclass
class Verdict:
    """The decision for one lock: verdict, reasons, pins to take, via notes."""

    verdict: str
    reasons: list[str]
    take: list[str]
    via_notes: list[str]


def parse_lock(text: str) -> list[Pin]:
    """Pin entries of a uv lock: name, version, env marker, `# via` tokens."""
    pins: list[Pin] = []
    for line in text.splitlines():
        m = _PIN.match(line) if line[:1].isalnum() else None
        if m:
            pins.append(Pin(m.group(1).lower(), m.group(2), (m.group(3) or "").strip()))
            continue
        s = line.strip()
        if pins and s.startswith("#"):
            tok = s.lstrip("#").strip()
            if tok.startswith("via"):
                tok = tok[3:].strip()
            tok = tok.replace(".github/ci/../../", "").replace("../../", "").replace(".github/ci/", "")
            for part in tok.split(","):
                if part.strip():
                    pins[-1].via.append(part.strip())
    return pins


def _by_name(pins: list[Pin]) -> dict[str, list[Pin]]:
    out: dict[str, list[Pin]] = {}
    for p in pins:
        out.setdefault(p.name, []).append(p)
    return out


def _unrecognised(text: str) -> list[str]:
    """Lines that are not a pin, a hash, a comment or blank."""
    return [
        ln for ln in text.splitlines()
        if ln.strip() and not ln.lstrip().startswith(("#", "--hash=")) and not _PIN.match(ln)
    ]


def decide(base_text: str, bot_text: str, bumped: set[str] | None) -> Verdict:
    """Classify one lock: SPLICE-OK or REGENERATE, with reasons and the pins to take."""
    base = _by_name(parse_lock(base_text))
    bot = _by_name(parse_lock(bot_text))
    reasons: list[str] = []
    if not base or not bot:
        return Verdict("REGENERATE", ["no parseable name==version pins on one side"], [], [])
    junk = _unrecognised(bot_text)
    if junk:
        reasons.append(f"unrecognised lines in the bot lock (first: {junk[0][:40]!r})")
    added = sorted(set(bot) - set(base))
    if added:
        reasons.append("dependency added: " + ",".join(added))
    dropped = [n for n in sorted(set(base) - set(bot)) if any(not p.marker for p in base[n])]
    if dropped:
        reasons.append("dependency dropped: " + ",".join(dropped))
    moved = sorted(n for n in bot if n in base and {p.ver for p in bot[n]} != {p.ver for p in base[n]})
    gated = [n for n in moved if any(p.marker for p in base[n])]
    if gated:
        if bumped is None:
            reasons.append("marker-gated pin moved, bumped set unknown (pass --bumped): " + ",".join(gated))
        elif set(gated) & bumped:
            reasons.append("bumped pin is marker-gated: " + ",".join(sorted(set(gated) & bumped)))
    take = [n for n in moved if n not in gated]
    if not take:
        reasons.append("no bump detected")
    notes = sorted(
        n for n in bot if n in base and n not in take
        and {v for p in bot[n] for v in p.via} != {v for p in base[n] for v in p.via}
    )
    return Verdict("REGENERATE" if reasons else "SPLICE-OK", reasons, take, notes)


def _say(msg: str) -> None:
    """Write one line to stdout."""
    sys.stdout.write(msg + "\n")


def _show(repo: str, rev: str, path: str) -> str | None:
    """Return `path` at `rev` as LF text, or None when git cannot show it."""
    r = subprocess.run(["git", "-C", repo, "show", f"{rev}:{path}"], capture_output=True,
                       timeout=120, creationflags=_NO_WINDOW, check=False)
    if r.returncode != 0:
        return None
    return r.stdout.decode("utf-8").replace("\r\n", "\n")


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; return the exit code (0 SPLICE-OK, 1 REGENERATE, 2 usage / git failure)."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", required=True, help="revision holding the lock on main")
    ap.add_argument("--bot", required=True, help="revision holding the bot's lock (PR head)")
    ap.add_argument("--lock", action="append", help="lock path (repeatable); default: the three hashed locks")
    ap.add_argument("--bumped", help="comma list of the packages the PR names")
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent))
    ns = ap.parse_args(argv)
    bumped = {s.strip().lower() for s in ns.bumped.split(",") if s.strip()} if ns.bumped else None
    verdicts: list[str] = []
    for lock in ns.lock or list(DEFAULT_LOCKS):
        base_text, bot_text = _show(ns.repo, ns.base, lock), _show(ns.repo, ns.bot, lock)
        if base_text is None or bot_text is None:
            if ns.lock:
                missing = ns.base if base_text is None else ns.bot
                _say(f"error: git show {missing}:{lock} failed")
                return 2
            continue  # a default lock absent on one side is not in this PR
        if base_text == bot_text:
            continue
        res = decide(base_text, bot_text, bumped)
        verdicts.append(res.verdict)
        _say(f"{lock}: {res.verdict}; take: {','.join(res.take) or '-'}")
        for why in res.reasons:
            _say(f"  {why}")
        if res.via_notes:
            _say("  note, # via differs (the bot also prunes via lines, so this is an upper bound"
                  " on stale comments): " + ",".join(res.via_notes))
    if not verdicts:
        _say("error: no lock differs between the two revisions")
        return 2
    final = "REGENERATE" if "REGENERATE" in verdicts else "SPLICE-OK"
    _say(final)
    return 1 if final == "REGENERATE" else 0


if __name__ == "__main__":
    sys.exit(main())
