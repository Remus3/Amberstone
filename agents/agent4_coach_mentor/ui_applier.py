"""Round 42 - deterministic applier for UI proposals filed by Agent 7.

Consumes ``ui-proposal`` tasks produced by
``agents.agent7_context.ui_feedback.UIFeedbackParser``. Each proposal
names one or more files under a hard whitelist (the live dashboard
shell + the per-panel JS/CSS ESM modules) and carries the replacement
content. This module validates the paths, runs a brace/paren sanity
smoke test on any ``.js`` file (catches gross truncation - browsers,
not Python, run the file), atomically writes the new content, and
reports the result back to the task.

Out of scope by design: anything that isn't pixel/layout/behavioral UI.
The whitelist is intentionally narrow so a misfired ``ui_feedback``
intent can never touch coach logic, analyzer code, or secrets.

s236 (dashboard.js quarantine): the allowlist was repointed off the
dead ``web/js/dashboard.js`` / ``web/css/dashboard.css`` aggregator /
``web/js/sim.js`` (sim removed s218) onto the live UI - ``index.html``,
the ``main.js`` ESM entrypoint, and the per-panel ``web/js/panels/*``
+ ``web/css/panels/*`` modules (s133 ESM split; ``panels/base.css``
holds the ``:root`` palette + base font tokens).

s144 true-audit cycle 153 (RM-1900..RM-1907). The payload is untrusted
(part of it can come from an LLM answer on the ui_feedback path), so:

- every malformed payload, change, path or content raises
  ``UIApplyError`` - the one class the supervisor converts into a task
  failure - never AttributeError / TypeError / UnicodeEncodeError;
- ``_is_path_allowed`` returns False for a non-str instead of raising
  (ui_feedback calls it on the LLM path), and a panel stem must be ASCII
  ``[A-Za-z0-9_-]`` and not a Windows reserved device name (con, nul, ...);
- containment is checked against the WHITELISTED path itself, not just
  the project root: a symlink or junction anywhere on the way (for example
  ``web/js/panels`` linked to ``coaches/``) makes the resolved target differ
  from the lexical one and the proposal is refused;
- one proposal may not name the same file twice (case-insensitively on
  Windows);
- a target that exists but is not a regular file is refused before any
  write, and a write that fails part-way ROLLS BACK every file already
  written (prior bytes restored, newly created files removed), so a
  proposal is applied whole or not at all;
- content must encode as UTF-8 and carry no NUL; CRLF / CR are written as
  LF (every live target is LF-only, the repo rule).

s144 true-audit cycle 649 (second pass, S144-T-554 / S144-T-2645..2647):

- the ``.js`` smoke test matches ``{}``, ``()`` and ``[]`` as a stack
  outside comments and string / template / regex literals and requires
  them to close exactly; the old raw count allowed a difference of two
  (a truncated module with two open blocks was written) and miscounted
  braces inside literals in both directions;
- a ``.css`` target gets the same structural check (it had none);
- a rejected path is echoed at most 120 characters into the error;
- content over twice the size cap is refused before it is normalised
  and encoded.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from core.polled_json import atomic_write_bytes

logger = logging.getLogger("agent4.ui_applier")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# Strict whitelist per round 42 scope decision, repointed to the live
# UI (s236). Paths are relative to the project root. Exact files first;
# the per-panel module dirs are prefix-allowed (flat, one extension).
ALLOWED_PATHS: frozenset[str] = frozenset({
    "web/index.html",
    "web/js/main.js",
})
# (prefix, required-suffix) for the live per-panel ESM/CSS modules. The
# panels dirs are flat (no sub-subdirs) - _is_path_allowed enforces it.
ALLOWED_DIR_PREFIXES: tuple[tuple[str, str], ...] = (
    ("web/js/panels/", ".js"),
    ("web/css/panels/", ".css"),
)

MAX_FILE_BYTES = 512 * 1024     # 512 KiB cap - main.js is the largest live target
MAX_CHANGES = 4

_STEM_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
)
# Windows device names: "<name>.<anything>" opens the device, not a file.
_RESERVED_STEMS = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)


class UIApplyError(RuntimeError):
    """Raised when a proposal fails validation or the write errors."""


def _is_path_allowed(rel_path: Any) -> bool:
    if not isinstance(rel_path, str):
        return False
    if rel_path in ALLOWED_PATHS:
        return True
    for prefix, suffix in ALLOWED_DIR_PREFIXES:
        if rel_path.startswith(prefix):
            # Flat module dir only - no sub-subdirs, single fixed suffix.
            remainder = rel_path[len(prefix):]
            if not remainder.endswith(suffix):
                return False
            stem = remainder[: -len(suffix)]
            if not stem or len(stem) > 64:
                return False
            if stem.lower() in _RESERVED_STEMS:
                return False
            # ASCII-only charset also excludes "/", "\\" and ".".
            return all(c in _STEM_CHARS for c in stem)
    return False


def _norm(p: Path) -> str:
    return os.path.normcase(str(p))


def _resolve_target(rel_path: str) -> Path:
    """Resolve + validate the target.

    The resolved path must stay under the project root (defense in depth
    against ``..``) AND must equal the lexical ``root / rel_path``: a
    symlink or junction on any component would redirect the write to a
    file the whitelist never named, so it is refused (RM-1904)."""
    root = _PROJECT_ROOT.resolve()
    p = (root / rel_path).resolve()
    try:
        p.relative_to(root)
    except ValueError as exc:
        raise UIApplyError(f"path escapes project root: {rel_path}") from exc
    if _norm(p) != _norm(root / rel_path):
        raise UIApplyError(
            f"path {rel_path!r} resolves through a link outside its whitelisted dir"
        )
    return p


def _atomic_write(target: Path, content: bytes) -> None:
    """Write via ``.tmp`` + ``os.replace``. Same atomic-write invariant
    overlays rely on per CLAUDE.md."""
    atomic_write_bytes(target, content)


_PAIRS = {"{": "}", "(": ")", "[": "]"}
_CLOSERS = {v: k for k, v in _PAIRS.items()}
# A "/" after one of these (or at the start) opens a regex literal, not a
# division. A heuristic, not a parser: "x++ / 2" reads as a regex - the
# safe direction (that proposal is refused, nothing is written).
_REGEX_AFTER_PUNCT = frozenset("(,=:[!&|?{};+-*%<>~^")
_REGEX_AFTER_WORD = frozenset({
    "return", "typeof", "instanceof", "in", "of", "new", "delete", "void",
    "throw", "case", "do", "else", "yield", "await",
})
_MAX_REPORTED_PATH = 120


def _clip(text: str) -> str:
    """repr() of an untrusted string, capped so an error message stays small."""
    if len(text) > _MAX_REPORTED_PATH:
        text = text[:_MAX_REPORTED_PATH] + "..."
    return repr(text)


def _skip_quoted(s: str, i: int, quote: str) -> int:
    """Return the index past the string literal at ``i``, or -1 if unterminated."""
    # Unterminated = end of text, or a raw newline (a JS / CSS string is one line).
    j, n = i + 1, len(s)
    while j < n:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == quote:
            return j + 1
        if c == "\n":
            return -1
        j += 1
    return -1


def _skip_template(s: str, i: int, stack: list[str]) -> int:
    """Scan a template-literal body from ``i``; -1 if the text ends inside it."""
    # On the closing backtick pop its frame and return the index past it; on
    # ``${`` push a ``${`` frame and return the index past it.
    n = len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if c == "`":
            stack.pop()
            return i + 1
        if c == "$" and s.startswith("${", i):
            stack.append("${")
            return i + 2
        i += 1
    return -1


def _skip_regex(s: str, i: int) -> int:
    """Return the index past the regex literal at ``i``, or -1 if unterminated."""
    j, n, in_class = i + 1, len(s), False
    while j < n:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "\n":
            return -1
        if c == "[":
            in_class = True
        elif c == "]":
            in_class = False
        elif c == "/" and not in_class:
            return j + 1
        j += 1
    return -1


def _pop_closer(stack: list[str], c: str, i: int) -> str | None:
    """Pop the frame closer ``c`` ends; return a problem string or None."""
    if not stack:
        return f"unmatched {c!r} at offset {i}"
    top = stack.pop()
    if top != _CLOSERS[c]:
        return f"{top!r} closed by {c!r} at offset {i}"
    return None


def _js_literal_end(
    s: str, i: int, stack: list[str], *, regex_ok: bool,
) -> tuple[int, str] | None:
    """Return (end index or -1, kind) for a comment / literal at ``i``, or None."""
    c = s[i]
    if s.startswith("//", i):
        j = s.find("\n", i)
        return (len(s) if j < 0 else j), "comment"
    if s.startswith("/*", i):
        j = s.find("*/", i + 2)
        return (j + 2 if j >= 0 else -1), "comment"
    if c in "'\"":
        return _skip_quoted(s, i, c), "string"
    if c == "`":
        stack.append("`")
        return _skip_template(s, i + 1, stack), "template literal"
    if c == "/" and regex_ok:
        return _skip_regex(s, i), "regex literal"
    return None


def _js_close(s: str, i: int, stack: list[str]) -> tuple[int, str | None]:
    """Handle the closer at ``i``: return (next index, problem or None)."""
    if s[i] == "}" and stack and stack[-1] == "${":
        stack.pop()  # a ``${...}`` ends: the template body resumes
        j = _skip_template(s, i + 1, stack)
        if j < 0:
            return j, f"unterminated template literal at offset {i}"
        return j, None
    return i + 1, _pop_closer(stack, s[i], i)


def _word_end(s: str, i: int) -> int:
    """Return the index past the identifier / number run at ``i`` (``i`` if none)."""
    j = i
    while j < len(s) and (s[j].isalnum() or s[j] in "_$"):
        j += 1
    return j


def _js_balance_problem(s: str) -> str | None:
    """Return the first structural problem in JS source ``s``, or None."""
    # Brackets are matched as a stack OUTSIDE comments, string, template and
    # regex literals, so a brace inside ``"{"`` neither hides nor fakes damage,
    # and any truncation that leaves a block, call, array, string, template or
    # comment open is caught (S144-T-554: the old raw count let up to two
    # unclosed blocks through). ``prev`` / ``word`` are the last significant
    # token, read only to tell a regex ``/`` from a division.
    stack: list[str] = []
    i, prev, word = 0, "", ""
    while i < len(s):
        c = s[i]
        if c in " \t\r\n":
            i += 1
            continue
        regex_ok = (prev == "" or prev in _REGEX_AFTER_PUNCT
                    or word in _REGEX_AFTER_WORD)
        hit = _js_literal_end(s, i, stack, regex_ok=regex_ok)
        if hit is not None:
            j, kind = hit
            if j < 0:
                return f"unterminated {kind} at offset {i}"
            if kind != "comment":  # a comment leaves the regex context as is
                prev, word = "a", ""
            i = j
            continue
        if c in _PAIRS:
            stack.append(c)
            i, prev, word = i + 1, c, ""
            continue
        if c in _CLOSERS:
            i, problem = _js_close(s, i, stack)
            if problem:
                return problem
            prev, word = ("a" if s[i - 1] == "`" else c), ""
            continue
        j = _word_end(s, i)
        word, prev = s[i:j], ("a" if j > i else c)
        i = max(j, i + 1)
    if stack:
        return f"{len(stack)} unclosed {stack[-1]!r} at end of file"
    return None


def _css_balance_problem(s: str) -> str | None:
    """Return the first structural problem in CSS source ``s``, or None."""
    # Brackets matched as a stack outside comments and strings, so a truncated
    # rule block, an open ``url(`` / ``var(`` or an unterminated comment is caught.
    stack: list[str] = []
    i = 0
    while i < len(s):
        c = s[i]
        if s.startswith("/*", i):
            j = s.find("*/", i + 2)
            if j < 0:
                return f"unterminated comment at offset {i}"
            i = j + 2
            continue
        if c in "'\"":
            j = _skip_quoted(s, i, c)
            if j < 0:
                return f"unterminated string at offset {i}"
            i = j
            continue
        if c in _PAIRS:
            stack.append(c)
        elif c in _CLOSERS and (problem := _pop_closer(stack, c, i)):
            return problem
        i += 1
    if stack:
        return f"{len(stack)} unclosed {stack[-1]!r} at end of file"
    return None


def _validate_js_sanity(content: str, rel_path: str) -> None:
    """Refuse a structurally damaged .js file or a truncated main.js."""
    _validate_structure(content, rel_path)
    # Detect accidental truncation of the main ESM entrypoint - it is
    # always well over 2 KB, so a tiny payload means a truncated write.
    # Small per-panel modules legitimately exist, so this guard is
    # scoped to main.js only.
    if rel_path.endswith("/main.js") and len(content) < 2_000:
        raise UIApplyError(
            f"{rel_path}: suspiciously short ({len(content)} bytes)"
        )


def _validate_structure(content: str, rel_path: str) -> None:
    # A structural smoke test, not a parser: brackets / comments / literals
    # must close. .html is left to the browser's tolerance.
    if rel_path.endswith(".js"):
        problem = _js_balance_problem(content)
    elif rel_path.endswith(".css"):
        problem = _css_balance_problem(content)
    else:
        problem = None
    if problem:
        raise UIApplyError(
            f"{rel_path}: unbalanced source ({problem})"
        )


def _validate_content(rel_path: str, content: str) -> bytes:
    """Validate ``content`` and return the exact bytes to write."""
    # CRLF -> LF can at most halve the length, so anything over twice the
    # cap can never fit: refuse it before copying a huge string around.
    if len(content) > 2 * MAX_FILE_BYTES:
        raise UIApplyError(
            f"{rel_path}: exceeds {MAX_FILE_BYTES} bytes"
        )
    if "\x00" in content:
        raise UIApplyError(f"{rel_path}: content carries a NUL character")
    content = content.replace("\r\n", "\n").replace("\r", "\n")
    try:
        data = content.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise UIApplyError(
            f"{rel_path}: content is not encodable as UTF-8 "
            f"(position {exc.start})"
        ) from exc
    if len(data) > MAX_FILE_BYTES:
        raise UIApplyError(f"{rel_path}: exceeds {MAX_FILE_BYTES} bytes")
    if rel_path.endswith(".js"):
        _validate_js_sanity(content, rel_path)
    else:
        _validate_structure(content, rel_path)
    return data


def _read_prior(target: Path, rel: str) -> bytes | None:
    """Current bytes of ``target`` (None when absent), for rollback."""
    try:
        if not target.exists():
            return None
        if not target.is_file():
            raise UIApplyError(f"{rel}: target exists and is not a regular file")
        return target.read_bytes()
    except OSError as exc:
        raise UIApplyError(
            f"{rel}: cannot read current file ({type(exc).__name__})"
        ) from exc


def _rollback(done: list[tuple[Path, str, bytes | None]]) -> list[str]:
    """Undo already-applied writes, newest first. Returns the rel paths
    that could NOT be restored (logged at ERROR)."""
    failed: list[str] = []
    for target, rel, prior in reversed(done):
        try:
            if prior is None:
                target.unlink(missing_ok=True)
            else:
                _atomic_write(target, prior)
        except OSError:
            logger.exception("ui_applier rollback failed for %s", rel)
            failed.append(rel)
    return failed


def apply_ui_proposal(payload: dict[str, Any]) -> dict[str, Any]:
    """Apply one proposal's ``changes`` atomically, all or nothing.

    Payload shape::

        {
          "changes": [
            {"file": "web/css/panels/base.css", "content": "...full new file..."},
            ...
          ]
        }

    Each change carries FULL file content (not a diff). Simpler to
    validate and roll back than textual patches - the parser is
    responsible for producing correct complete files. Tasks with zero
    or >4 changes are rejected (sanity bound). Every rejection and every
    write failure raises ``UIApplyError``; a write failure first restores
    every file this call already wrote.

    Returns a result dict the dispatcher stores on the task.
    """
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise UIApplyError(
            f"proposal payload must be an object, got {type(payload).__name__}"
        )
    changes = payload.get("changes") or []
    if not isinstance(changes, list):
        raise UIApplyError(
            f"proposal 'changes' must be a list, got {type(changes).__name__}"
        )
    if not (1 <= len(changes) <= MAX_CHANGES):
        raise UIApplyError(
            f"proposal must carry 1-{MAX_CHANGES} changes, got {len(changes)}"
        )

    # Validate EVERYTHING before writing anything - so we never half-apply.
    # (target, rel_path, data, prior bytes or None)
    validated: list[tuple[Path, str, bytes, bytes | None]] = []
    seen: set[str] = set()
    for i, ch in enumerate(changes):
        if not isinstance(ch, dict):
            raise UIApplyError(f"change[{i}]: must be an object")
        raw_rel = ch.get("file")
        if raw_rel is None:
            raw_rel = ""
        if not isinstance(raw_rel, str):
            raise UIApplyError(f"change[{i}]: 'file' must be a string")
        rel = raw_rel.strip()
        content = ch.get("content")
        if not rel:
            raise UIApplyError(f"change[{i}]: missing 'file'")
        if not isinstance(content, str):
            raise UIApplyError(f"change[{i}]: 'content' must be a string")
        if not _is_path_allowed(rel):
            raise UIApplyError(
                f"change[{i}]: path {_clip(rel)} not in UI whitelist"
            )
        data = _validate_content(rel, content)
        target = _resolve_target(rel)
        key = _norm(target)
        if key in seen:
            raise UIApplyError(f"change[{i}]: {rel!r} named twice in one proposal")
        seen.add(key)
        validated.append((target, rel, data, _read_prior(target, rel)))

    written: list[dict[str, Any]] = []
    done: list[tuple[Path, str, bytes | None]] = []
    for target, rel, data, prior in validated:
        try:
            # atomic_write_bytes replaces in one step and removes its own
            # scratch file on failure, so a failed write left ``target``
            # as it was: only the EARLIER files need restoring.
            _atomic_write(target, data)
        except OSError as exc:
            unrestored = _rollback(done)
            msg = (
                f"{rel}: write failed ({type(exc).__name__}); "
                f"rolled back {len(done) - len(unrestored)} earlier file(s)"
            )
            if unrestored:
                msg += f"; COULD NOT restore {', '.join(unrestored)}"
            raise UIApplyError(msg) from exc
        done.append((target, rel, prior))
        try:
            new_size = target.stat().st_size
        except OSError:
            new_size = len(data)
        prev_size = None if prior is None else len(prior)
        written.append({
            "file": rel,
            "prev_bytes": prev_size,
            "new_bytes": new_size,
            "delta_bytes": (new_size - (prev_size or 0)),
        })
        logger.info(
            "ui_applier wrote %s (%s -> %s bytes)",
            rel, prev_size, new_size,
        )
    return {
        "applied": True,
        "files": written,
        "count": len(written),
    }
