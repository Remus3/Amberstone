"""Is this argv a :8889 vision-server process? One structural predicate.

Two killers ask it before they kill: vision_server/_reap.py (a fresh server
reaping orphaned instances before it binds) and dashboard/_vision_watchdog.py
(RC taskkilling a hung :8889 holder). Both used a SUBSTRING test over the
space-joined command line, which matched anything that merely MENTIONED the
name - an editor with the file open, a grep for it, a shell running a launch
string, every `python -m vision_server_<x>`. Cycle 75 of the s144 true-audit
lane replaced the reap's test; cycle 76 moved it here so the watchdog asks the
SAME question without importing vision_server into the RC process (its
_config resolves the vision token and configures logging at import).

Dependency-free on purpose: only `re`. Nothing from RC, nothing from psutil.

The rule: argv[0] is a Python interpreter, and its first non-option argument
is a script named moon_vision_server.py / .pyw (any directory, any case), or
its module option is exactly `-m vision_server`. The file form is the real
launch (dashboard/_vision_watchdog.spawn_vision runs [sys.executable,
<app>/moon_vision_server.py]). The module form is matched for safety only:
the package has no __main__.py, so `-m vision_server` cannot start a server.
The `py.exe` launcher is deliberately NOT matched: it only waits on a real
interpreter child, which is matched itself.

Two refinements from the second pass (s144 true-audit cycle 701), each
measured against CPython 3.14 on Windows:
- An EXIT option before the program (-h, -?, -V in any cluster, or --help,
  --version, --help-env, --help-xoptions, --help-all) makes CPython print and
  exit without running anything, so that argv is not a launch (False). After
  the program the same letters belong to the program's own argv.
- Win32 path normalisation drops trailing dots and spaces from the last path
  component, so `python.exe.` and `moon_vision_server.py. ` both RUN; the
  basename is compared with those trimmed. A leading dot or space is kept,
  and the `-m` module name is never trimmed (an import name is not a path).
Unknown options are still tolerated (CPython rejects them and exits 2): a
false positive on a process that is already exiting costs nothing, while a
strict parser would go blind to a real server on a newer CPython.
"""
from __future__ import annotations

import re

# The script name of the file-path launch, and the module of the `-m` form.
SCRIPT_NAMES = frozenset({"moon_vision_server.py", "moon_vision_server.pyw"})
MODULE = "vision_server"

# python.exe, pythonw.exe, python3, python3.14.exe, the free-threaded
# python3.14t.exe and the debug python_d.exe (never py.exe, see above).
_INTERPRETER_RE = re.compile(r"\Apythonw?(\d+(\.\d+)*)?t?(_d)?(\.exe)?\Z",
                             re.IGNORECASE)

# Short options that take an argument (glued, "-Xutf8", or as the next token).
_OPTS_WITH_ARG = frozenset("XWQ")

# Tokens that end the scan with "no server": "-" (the program is stdin, what
# follows is ITS argv) and the long options that print help / version and
# exit before any program runs.
_NO_SERVER_TOKENS = frozenset({"-", "--help", "--version", "--help-env",
                               "--help-xoptions", "--help-all"})

# Short options that end the scan with "no server": -c (the program is a code
# string) and -h / -? / -V (print and exit, run nothing).
_NO_SERVER_SHORT = frozenset("chV?")


def _basename(path: str) -> str:
    """Return the last path component as Win32 opens it (trailing . and space dropped)."""
    return re.split(r"[\\/]", path)[-1].rstrip(". ")


def is_vision_server_argv(argv) -> bool:
    """True when `argv` (a list of strings) launches a vision server.

    argv[0] must be a Python interpreter; the first non-option argument must
    be moon_vision_server.py / .pyw (any directory, any case), or the module
    option must be exactly ``-m vision_server``. Anything else - a non-list,
    an empty list, a non-string element, ``-c`` code, an exit option (``-h``,
    ``-?``, ``-V``, ``--help``, ``--version``, ``--help-*``) before the
    program - is False. Path basenames are compared as Win32 opens them,
    trailing dots and spaces dropped. Never raises.
    """
    if not isinstance(argv, (list, tuple)) or not argv:
        return False
    if not all(isinstance(a, str) for a in argv):
        return False
    if not _INTERPRETER_RE.match(_basename(argv[0])):
        return False
    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok == "--check-hash-based-pycs":
            i += 2          # the one long option that takes a separate value
            continue
        if tok in _NO_SERVER_TOKENS:
            return False    # stdin program, or help / version then exit
        if tok == "--":
            # Option parsing ends; the next token is the script, dash or not.
            return (i + 1 < len(argv)
                    and _basename(argv[i + 1]).lower() in SCRIPT_NAMES)
        if tok.startswith("--"):
            i += 1          # any other long option (--help, --version ...)
            continue
        if not tok.startswith("-"):
            return _basename(tok).lower() in SCRIPT_NAMES
        # A short-option cluster, e.g. "-B", "-Xutf8", "-Im", "-Bmvision_server".
        consumed_next = False
        for j, ch in enumerate(tok[1:], start=1):
            rest = tok[j + 1:]
            if ch == "m":
                target = rest or (argv[i + 1] if i + 1 < len(argv) else "")
                return target == MODULE
            if ch in _NO_SERVER_SHORT:
                return False    # -c code, or -h / -? / -V then exit
            if ch in _OPTS_WITH_ARG:
                consumed_next = not rest
                break
        i += 2 if consumed_next else 1
    return False
