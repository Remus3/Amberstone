"""caveman_default.py - per-repo SessionStart hook: declare CAVEMAN ULTRA as the
default output dialect for Claude Code sessions opened in THIS repo (operator
2026-06-27). It is not machine-wide: it runs only where this repo's project
.claude/settings.json wires it (template: ops/claude_settings.example.json), so
a session in another tree or another machine does not get it (MAIN FIX
2026-10-21 1254 item 20).

Wired in .claude/settings.json SessionStart hooks (the prior file was missing, so
the fleet caveman-default was silently dead - revived here). stdout is injected as
session context. Must be fast (timeout 5) and must NEVER raise - a crashing hook
would noise every session start. Pairs with tools/caveman.md (the skill body).

The banner says what tools/caveman.md says. It names no reduction target: the
"80-90 percent" it carried until 2026-12-24 pushed replies past the point where
they could be read one way only.
"""
from __future__ import annotations

import sys

_BANNER = (
    "# Output dialect: CAVEMAN ULTRA (default, operator 2026-06-27)\n"
    "\n"
    "Write chat in terse plain English, 7-bit ASCII: result first, drop articles "
    "and filler, short clauses, no hedging. Use full sentences when the operator "
    "asks a question, when an error needs context to act on, and whenever the "
    "short form could be read two ways. Compress the prose around a literal, never "
    "the literal: file paths, commands, code, identifiers and machine-parsed tokens "
    "stay byte-exact. Committed files stay in normal ASCII English. Reference: "
    "tools/caveman.md.\n"
)


def main() -> int:
    try:
        sys.stdout.write(_BANNER)
    except Exception:  # noqa: BLE001 - a hook must never break session start
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
