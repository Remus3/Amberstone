"""Credential-shape detector for RC's write-time hook. VALUES ARE NEVER EMITTED.

Closes defect D1/D2 of
`docs/specs/2026-09-20-shared-git-root-bucket-rc-share-scan.md`, which measured
that RC evaluates NO credential pattern against ANY file population: not the
staged set, not the push range, not the working tree. This module supplies the
patterns; `tools/edit_lint_check.py` (PostToolUse `Edit|Write`, registered as
the ``edit_lint_check`` entry of the gitignored `.claude/settings.json`, whose
tracked template is `ops/claude_settings.example.json`) supplies the only RC
population that already includes UNTRACKED files - the exact file an agent just
wrote.

THE CONTRACT, in order of importance:

1. **A matched value NEVER leaves this module.** A `Finding` has three fields -
   line number, pattern class, arm - and no field in which a value could be
   carried. `format_findings` renders those three and nothing else. A gate that
   prints the secret it caught has copied that secret somewhere new, which is
   strictly worse than not catching it.
2. **O(file), no I/O beyond one read, no subprocess, no network.** This runs on
   every agent write. Each family whose trigger literal is present is run once
   over the text, plus a narrow second pass over wrapped lines.
3. **Shape only.** Nothing here proves a literal is live, and nothing here
   probes anything. A hit means "this looks like a credential", which is the
   right signal for a write-time advisory.

LINE-WRAP EVASION - the deliberate decision, recorded rather than assumed.
A literal split across a wrap is invisible to a whole-token search, and that
class has already bitten this repository in a different guard (the sibling
name sweep needed a split-form positive control). So this module DOES dewrap,
but NARROWLY: only a backslash continuation, and only a quote-to-quote
adjacency where a line ends on a quote and the next line begins with the SAME
quote character. Those two forms are how a secret actually survives a wrap in
source, and neither can splice two unrelated lines into a false positive - an
ordinary pair of neighbouring statements does not pair its quotes that way. The
two may meet (a closed literal, then a backslash, then the next literal). A run
longer than the join cap is scanned in overlapping blocks, so a split at a block
edge is still seen.
A wider "strip all newlines" dewrap was rejected: on a write-time hook it would
manufacture false hits from adjacent unrelated lines, and a noisy gate is a
gate that gets disabled.

NAME CONTEXT (RM-781). A parent openai match that is a lowercase kebab-case
name glued onto a lowercase word (a file, branch or decision name) is not
reported; `_is_name_context` holds the allowlist and its reversal. It is a
conjunction with the parent pattern, so it only ever removes a finding.

PRAGMA. A line carrying `rc-credential-scan: allow-fixture` is exempt. It is
line-scoped, never file-scoped, so an exemption cannot silently widen, and it
is visible in the source it exempts. It exists for test fixtures and for docs
that must show a credential SHAPE.

LEAK CLASSES (MAIN 2246 ORDER sections 3-4). Network and machine identity -
private-LAN IPv4, tailnet addresses and DNS names, Windows host names, the
per-host values in the gitignored `ops/local_hosts.json`, user-profile and
checkout paths - live behind a SEPARATE entry point, `scan_leaks`, so
`scan_text` (the write-time credential arm and the `--all` history audit)
keeps its exact population. `tools/credential_history_scan.py --pre-push`
runs both. Same contract: a leak finding carries line, class and arm only.
"""
from __future__ import annotations

import ipaddress
import re
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Iterator

PRAGMA = "rc-credential-scan: allow-fixture"

# Above this the head is scanned and the caller is told it was truncated. The
# hook budget is 15s; an uncapped scan of a multi-hundred-MB write would eat it.
MAX_SCAN_BYTES = 8_000_000

# Bound on a dewrapped join, so a pathological file of quote-paired lines
# cannot turn the join into quadratic work.
_MAX_JOIN_CHARS = 4096
# How much text two consecutive blocks of one over-long run share. A token cut
# by the end of a block is whole in the next one when it is no longer than this.
_JOIN_OVERLAP_CHARS = 512
# How much of a file's head decides whether it is UTF-16 without a BOM.
_ENCODING_SAMPLE_BYTES = 4096


class Finding(NamedTuple):
    """A hit. Deliberately has NO field able to carry the matched value."""

    line_no: int
    pattern_class: str
    arm: str


# Each family is matched on its own, so overlapping families never hide one
# another. `anthropic_admin` has its own row so an admin key is reported under
# its own name. The report
# recorded that RC's only prior admin coverage was accidental prefix-sharing
# inside an output redactor, and that accidental coverage is not coverage.
_FAMILIES = (
    ("anthropic_admin", r"sk-ant-admin[A-Za-z0-9_\-]{8,}"),
    ("anthropic", r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    ("openai", r"sk-(?!ant-)(?:proj-)?[A-Za-z0-9_\-]{24,}"),
    (
        "aws_access_key_id",
        r"(?<![A-Z0-9])(?:AKIA|ASIA|AROA|AIDA|ANPA|ANVA|APKA)[A-Z0-9]{16}(?![A-Z0-9])",
    ),
    ("github_pat", r"(?<![A-Za-z0-9_])github_pat_[A-Za-z0-9_]{40,}"),
    ("github_token", r"(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9]{30,}"),
    (
        "google_api_key",
        r"(?<![A-Za-z0-9_\-])AIza[A-Za-z0-9_\-]{35}(?![A-Za-z0-9_\-])",
    ),
    ("google_oauth", r"(?<![A-Za-z0-9_\-])ya29\.[A-Za-z0-9._\-]{20,}"),
    ("slack_token", r"(?<![A-Za-z0-9_\-])xox[abprsoe]-[A-Za-z0-9\-]{10,}"),
    ("riot_api_key", r"(?<![A-Za-z0-9_\-])RGAPI-[A-Za-z0-9\-]{20,}"),
    ("private_key_pem", r"-----BEGIN (?:[A-Z0-9 ]{1,32} )?PRIVATE KEY-----"),
    (
        "jwt",
        r"(?<![A-Za-z0-9_\-])eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\."
        r"[A-Za-z0-9_\-]{8,}",
    ),
    ("bearer_token", r"[Bb]earer[ \t]+[A-Za-z0-9._~+/=\-]{24,}"),
    (
        "connection_string_password",
        r"[A-Za-z][A-Za-z0-9+.\-]{1,31}://[^\s:/@\"']{1,64}:[^\s:/@\"']{1,128}@",
    ),
    (
        "generic_secret_assignment",
        # The inner (?: ) is NOT redundant and must not be "tidied" away.
        # A scoped case-insensitive group whose body starts with a backslash
        # escape puts a letter, a colon and a backslash next to each other, and
        # the sibling-name sweep's STRUCT_DRIVE_ROOT arm reads that trio as a
        # Windows drive root and HALTS the push. That is a false positive in the
        # sweep, but erring toward firing is correct for a structural arm, so
        # the fix belongs here rather than in the guard. The extra group keeps
        # the scoped case-insensitivity and the semantics identical while
        # putting an open paren after the colon instead of a backslash.
        # Do NOT write the offending trio into this comment to explain it - the
        # first version of this note did, and the comment then tripped the very
        # arm it was describing.
        # The optional quote after the name is the JSON / dict-literal form.
        r"(?i:(?:\b(?:api[_\-]?key|secret[_\-]?key|secret|password|passwd|pwd"
        r"|access[_\-]?token|auth[_\-]?token|token)\b))"
        r"[\"']?[ \t]*[:=][ \t]*[\"'][^\"'\s]{16,}[\"']",
    ),
)

PATTERN_CLASSES = tuple(name for name, _ in _FAMILIES)

_COMPILED = tuple((name, re.compile(pattern)) for name, pattern in _FAMILIES)

# Cheap prefilter. Each entry is a set of LOWERCASE literals of which at least
# one MUST appear inside any possible match of that family - so a family whose
# literals are all absent cannot match, and its regex can be skipped outright.
# `str.lower` plus `in` are C-speed substring searches; the lookbehind-bearing
# regexes are not. Measured on a clean 1 MB buffer: prefilter about 9 ms,
# full regex sweep about 280 ms. Getting one of these literals WRONG silently
# blinds a whole family, so widening a pattern means revisiting its row here.
_TRIGGERS = {
    "anthropic_admin": ("sk-ant-admin",),
    "anthropic": ("sk-ant-",),
    "openai": ("sk-",),
    "aws_access_key_id": ("akia", "asia", "aroa", "aida", "anpa", "anva", "apka"),
    "github_pat": ("github_pat_",),
    "github_token": ("ghp_", "gho_", "ghu_", "ghs_", "ghr_"),
    "google_api_key": ("aiza",),
    "google_oauth": ("ya29.",),
    "slack_token": ("xox",),
    "riot_api_key": ("rgapi-",),
    "private_key_pem": ("private key-----",),
    "jwt": ("eyj",),
    "bearer_token": ("bearer",),
    "connection_string_password": ("://",),
    "generic_secret_assignment": (
        "key",
        "secret",
        "password",
        "passwd",
        "pwd",
        "token",
    ),
}

# Only the generic-assignment family gets a placeholder filter. The prefixed
# families carry their own evidence in the prefix, so filtering them on body
# shape would just punch a hole in the detector.
_PLACEHOLDER_MARKERS = (
    "example",
    "changeme",
    "change_me",
    "placeholder",
    "redacted",
    "your_",
    "your-",
    "yourkey",
    "insert_",
    "replace_",
    "dummy",
    "notarealkey",
    "xxxx",
    "<",
    ">",
    "...",
)

_GENERIC = "generic_secret_assignment"

# NAME CONTEXT (RM-781; MAIN FIX 2026-10-21 1254 item 6). The openai shape has
# no left edge, so a file, branch or decision name such as a "disk-" or
# "task-" slug read as a key. Two rounds of EXCLUDING the characters that
# "cannot" precede a real key leaked (ANSI / CSI, hex / octal escapes, cmd ^,
# C1 controls), because a left context is open-ended. This is the opposite: an
# ALLOWLIST of what a name looks like, asked ONLY about a parent match, so it
# can remove a finding and never add one. A parent openai match is dropped
# when all of these hold:
#   - glue: the character before it is a lowercase ASCII letter or a digit
#     (the sk- is the tail of a lowercase word);
#   - name: the match is sk- plus two or more hyphen-joined words, each 1 to
#     16 lowercase letters or digits (no uppercase, no underscore, no empty
#     word);
#   - words: at least two of those words carry a letter outside a-f, so hex
#     or UUID groups are not a name.
# Real keys are mixed case (and base64url ones carry underscores), so the left
# context no longer decides anything. The anthropic shapes keep the parent
# pattern: no false hit was measured on them. Reverses if: a measured real
# credential shape is lowercase kebab-case words (then that family loses this
# filter), or a name false hit is measured on an anthropic shape.
_NAME_FAMILIES = frozenset({"openai"})
_NAME_GLUE = frozenset("abcdefghijklmnopqrstuvwxyz0123456789")
_NAME_SPAN = re.compile(r"sk-[a-z0-9]{1,16}(?:-[a-z0-9]{1,16})+")
_NAME_WORD = re.compile(r"[a-z0-9]*[g-z][a-z0-9]*")


def _is_name_context(text: str, start: int, end: int) -> bool:
    """True when the parent match ``text[start:end]`` is an allowlisted name."""
    if start <= 0 or text[start - 1] not in _NAME_GLUE:
        return False
    span = text[start:end]
    if _NAME_SPAN.fullmatch(span) is None:
        return False
    words = span[3:].split("-")
    return sum(1 for word in words if _NAME_WORD.fullmatch(word)) >= 2


def _is_placeholder(matched: str) -> bool:
    low = matched.lower()
    if any(marker in low for marker in _PLACEHOLDER_MARKERS):
        return True
    quote = max(low.rfind('"'), low.rfind("'"))
    if quote <= 0:
        return False
    opener = max(low.rfind('"', 0, quote), low.rfind("'", 0, quote))
    body = low[opener + 1 : quote]
    return bool(body) and len(set(body)) <= 1


def _matches(text: str) -> Iterator[tuple[str, int]]:
    # (class, start) of every credential shape; never the matched text.
    lowered = text.lower()
    for name, rx in _COMPILED:
        if not any(literal in lowered for literal in _TRIGGERS[name]):
            continue
        for match in rx.finditer(text):
            if name == _GENERIC and _is_placeholder(match.group()):
                continue
            if name in _NAME_FAMILIES and _is_name_context(
                text, match.start(), match.end()
            ):
                continue
            yield name, match.start()


_LINE_END = re.compile(r"\r\n|\r|\n")


# The lines of one text: where each starts, its number, its exemption. A line
# ends at LF, CRLF or a lone CR, so a PRAGMA never reaches past the end of its
# own line. The NUMBER counts LF only, which is what git, grep and the pre-push
# added-line list count; other separators (form feed, U+2028) are ordinary
# characters.
class _Lines:
    def __init__(self, text: str) -> None:
        self._text = text
        self._starts = [0]
        self._numbers = [1]
        number = 1
        for match in _LINE_END.finditer(text):
            if match.group() != "\r":
                number += 1
            self._starts.append(match.end())
            self._numbers.append(number)
        self._exempt: dict[int, bool] = {}

    def number(self, index: int) -> int:
        # 1-based.
        return self._numbers[index]

    def index_at(self, position: int) -> int:
        return bisect_right(self._starts, position) - 1

    def _end(self, index: int) -> int:
        following = index + 1
        return self._starts[following] if following < len(self._starts) else len(self._text)

    def is_exempt(self, index: int) -> bool:
        # The line is searched once, however many matches sit on it.
        if index not in self._exempt:
            self._exempt[index] = (
                self._text.find(PRAGMA, self._starts[index], self._end(index)) != -1
            )
        return self._exempt[index]

    def texts(self) -> list[str]:
        # Without the terminators.
        return [
            self._text[start : self._end(index)].rstrip("\r\n")
            for index, start in enumerate(self._starts)
        ]


def _join_step(current: str, following: str) -> str | None:
    """Join `current` onto `following` if and only if `current` is WRAPPED.

    Two narrow forms, and nothing else:
      - a trailing backslash continuation;
      - a trailing quote whose partner opens the next line (an adjacent or
        `+`-concatenated string literal), with or without a backslash after it.
    """
    head = current.rstrip()
    continued = head.endswith("\\")
    literal = head[:-1].rstrip() if continued else head
    if literal.endswith("+"):
        literal = literal[:-1].rstrip()
    tail = following.lstrip()
    if literal and literal[-1] in ('"', "'") and tail.startswith(literal[-1]):
        return literal[:-1] + tail[1:]
    if continued:
        return head[:-1] + following.strip()
    return None


def _overlap_start(lines: list[str], index: int, last: int) -> int:
    # Walks back from `last` until the two blocks share enough text, and always
    # moves past `index` so the caller makes progress.
    start, shared = last, len(lines[last].strip())
    while start > index + 1 and shared < _JOIN_OVERLAP_CHARS:
        start -= 1
        shared += len(lines[start].strip())
    return start


def _wrapped_blocks(lines: list[str]) -> list[tuple[int, int, str]]:
    """Return (start_index, end_index, joined_text) for each wrapped run."""
    # A run whose join would pass the cap is returned as several blocks that
    # overlap. Two neighbours too long to join whole are joined at their edges
    # only: the rest of each is on one line, which the per-line arm reads.
    blocks: list[tuple[int, int, str]] = []
    total = len(lines)
    index = 0
    while index < total:
        joined: str | None = None
        last = index
        overflow = False
        while last + 1 < total:
            step = _join_step(lines[index] if joined is None else joined, lines[last + 1])
            if step is None:
                break
            if len(step) > _MAX_JOIN_CHARS:
                overflow = True
                break
            joined = step
            last += 1
        if joined is not None:
            blocks.append((index, last, joined))
            index = _overlap_start(lines, index, last) if overflow else last + 1
            continue
        if overflow:
            edge = _join_step(
                lines[index].rstrip()[-_JOIN_OVERLAP_CHARS:],
                lines[index + 1].lstrip()[:_JOIN_OVERLAP_CHARS],
            )
            if edge is not None:
                blocks.append((index, index + 1, edge))
        index += 1
    return blocks


def scan_text(text: str) -> list[Finding]:
    r"""Scan `text`. Returns line/class/arm records only - never a value.

    The per-line arm runs over the whole buffer, not one regex call per line:
    no family here can span a newline (every whitespace class in `_FAMILIES` is
    a literal space, `[ \t]`, or excludes `\s`), so the two are equivalent.
    """
    findings: list[Finding] = []
    seen: set[tuple[int, str]] = set()
    lines = _Lines(text)
    for name, position in _matches(text):
        index = lines.index_at(position)
        key = (lines.number(index), name)
        if key in seen or lines.is_exempt(index):
            continue
        seen.add(key)
        findings.append(Finding(*key, "line"))
    findings.sort(key=lambda f: (f.line_no, f.pattern_class))

    for start, end, joined in _wrapped_blocks(lines.texts()):
        if any(lines.is_exempt(i) for i in range(start, end + 1)):
            continue
        for name, _position in _matches(joined):
            key = (lines.number(start), name)
            if key in seen:
                continue
            seen.add(key)
            findings.append(Finding(*key, "dewrap"))
    return findings


def decode_bytes(data: bytes) -> str:
    """Decode file or blob bytes as UTF-16 or UTF-8. Never raises."""
    # Windows PowerShell 5.1 `>` and `Out-File` write UTF-16. Read as UTF-8
    # such a file has a NUL after every ASCII character, so no pattern can
    # match. A BOM decides; without one, text is UTF-16 when at least half of
    # one byte column of the head is NUL and at most a tenth of the other is.
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    sample = data[:_ENCODING_SAMPLE_BYTES]
    half = len(sample) // 2
    even, odd = sample[::2].count(0), sample[1::2].count(0)
    if 2 * max(even, odd) >= half > 0 and 10 * min(even, odd) <= half:
        codec = "utf-16-le" if odd > even else "utf-16-be"
        return data.decode(codec, errors="replace")
    return data.decode("utf-8", errors="replace")


def scan_file(path: Path | str) -> list[Finding]:
    """Scan one file. Any read or decode problem yields no findings, not a raise."""
    # Only the first MAX_SCAN_BYTES are scanned; `was_truncated` tells the
    # caller when that left a tail unread.
    try:
        data = Path(path).read_bytes()
    except OSError:
        return []
    return scan_text(decode_bytes(data[:MAX_SCAN_BYTES]))


def was_truncated(path: Path | str) -> bool:
    """True when the file is larger than the scan budget. Advisory only."""
    try:
        return Path(path).stat().st_size > MAX_SCAN_BYTES
    except OSError:
        return False


def format_findings(label: str, findings: list[Finding]) -> list[str]:
    """Render findings as file:line + class + arm. NO VALUE, BY CONSTRUCTION."""
    return [
        f"  {label}:{f.line_no}  class={f.pattern_class} arm={f.arm}"
        for f in findings
    ]


# ---------------------------------------------------------------------------
# LEAK CLASSES - network and machine identity, not credentials.
#
# MAIN 2246 ORDER section 3 finding 1 ("add the class to the pre-push leak
# sweep") and section 4's replace list (the home-network IPv4 class and the
# machine host name class). HEAD was scrubbed in LEDGER 1699; this is the
# prevention half, so the count cannot regrow.
#
# GATE classes halt a push. ADVISORY classes are reported and never halt:
# HEAD still carries them in files other work is rewriting or moving, and the
# push diff runs `--no-renames`, so a halting class would block the very
# commits that remove them. Promote one to GATE once its HEAD count is 0.
#
# checkout_path PROMOTED (PUBREPO 1f, MAIN ORDER 2026-10-15): `--leak-sweep
# HEAD` counted 0 lines outside test/fixture paths. Its regex drops the drive
# letter, so BOTH spellings of a junctioned checkout root halt (pinned by
# tests/test_junction_drive_spellings_pubrepo_f.py). user_profile_path stays
# advisory: HEAD still carries it and MAIN ruled those lines placeholders.
#
# Shapes are written so the pattern SOURCE never matches itself, and no
# drive-rooted literal appears in this file (the sibling-name sweep's
# structural arm reads one as an undeclared project).
# ---------------------------------------------------------------------------

_OCTET = r"(?:25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])"
# A digit or dot on the left, or a digit / dot-digit on the right, means the
# text is a longer dotted number (a version, a five-part string), not an IPv4.
_IP_LEFT = r"(?<![0-9.])"
_IP_RIGHT = r"(?![0-9]|\.[0-9])"
_HOST_LEFT = r"(?<![A-Za-z0-9_\-])"
_HOST_RIGHT = r"(?![A-Za-z0-9_\-])"
# RM-780. The WSL UNC lead: Windows-side text reaches a distro's filesystem as
# a two-separator lead (four when the backslashes are doubled), an optional
# Win32 long-path `?` + `UNC` step, the host `wsl$` or `wsl.localhost`, and
# the distro name. A path arm's own left edge is a non-word char, and the
# distro name sits right before the mount (or the POSIX root), so without
# this lead a drive path spelled through a distro passed every path arm. It is
# only ever ADDED as a further alternative or an optional prefix, so no shape
# the earlier arms matched can be lost (monotone by construction).
# RM-813: the step takes the Win32 DEVICE `.` as well as the long-path `?`
# (`<lead>.<sep>UNC<sep>wsl$...`); with single separators it was not read as a
# lead at all. `tools/sibling_name_sweep.py` carries the same string, pinned
# equal by tests/test_rm813_push_gate_mount_spellings.py.
_WSL_UNC_LEAD = (
    r"[\\/]{2,4}(?:[?.][\\/]{1,2}unc[\\/]{1,2})?wsl(?:\$|\.localhost)"
    r"[\\/]{1,2}[^\\/\s]{1,64}"
)

_LEAK_FAMILIES = (
    (
        # RFC 1918: 10/8, 172.16/12, 192.168/16.
        "private_lan_ipv4",
        _IP_LEFT
        + r"(?:10\."
        + _OCTET
        + r"|192\.168|172\.(?:1[6-9]|2[0-9]|3[01]))\."
        + _OCTET
        + r"\."
        + _OCTET
        + _IP_RIGHT,
    ),
    (
        # 100.64.0.0/10 (shared address space; every tailnet node address).
        # 100.64.0.0/24 is the tree's documented placeholder block and is
        # excluded, as RFC 5737 is for the LAN class.
        "tailnet_ipv4",
        _IP_LEFT
        + r"100\.(?!64\.0\.)(?:6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\."
        + _OCTET
        + r"\."
        + _OCTET
        + _IP_RIGHT,
    ),
    (
        # The tailnet DNS name the coordination server generates. A custom
        # tailnet name has no shape; it is caught by the values arm instead.
        "tailnet_dns_name",
        r"(?i:" + _HOST_LEFT + r"tail[0-9a-f]{6}\.ts\.net" + _HOST_RIGHT + r")",
    ),
    (
        # Windows-generated computer names. At least one digit is required in
        # the random part, which keeps all-letter words (a WIN- prefixed
        # feature name, say) out.
        "windows_host_name",
        r"(?i:"
        + _HOST_LEFT
        + r"(?:(?:desktop|laptop)-(?=[a-z]{0,6}[0-9])[a-z0-9]{7}"
        + r"|win-(?=[a-z]{0,10}[0-9])[a-z0-9]{11})"
        + _HOST_RIGHT
        + r")",
    ),
    (
        # ADVISORY. A profile path names the account. Drive form, forward-slash
        # form, the POSIX-shell form and (RM-780) the WSL UNC mount form; the
        # stock non-account profiles and any placeholder (<user>, %USERNAME%,
        # $USER) are not a hit.
        "user_profile_path",
        r"(?i:(?<![A-Za-z0-9_])(?:[a-z]:[\\/]{1,2}|/mnt/[a-z]/|/[a-z]/|"
        + _WSL_UNC_LEAD
        + r"[\\/]{1,2}mnt[\\/]{1,2}[a-z][\\/]{1,2})users[\\/]{1,2}"
        r"(?!(?:public|default|default user|all users)(?![A-Za-z0-9_.\-])"
        r"|example|your)"
        r"[A-Za-z0-9_.\-]*[A-Za-z0-9])",
    ),
)

LEAK_PATTERN_CLASSES = (
    "private_lan_ipv4",
    "tailnet_ipv4",
    "tailnet_dns_name",
    "windows_host_name",
    "local_host_value",
    "checkout_path",
)
ADVISORY_LEAK_CLASSES = ("user_profile_path",)

_LEAK_COMPILED = tuple((name, re.compile(pattern)) for name, pattern in _LEAK_FAMILIES)

# Same prefilter idea as _TRIGGERS: a LOWERCASE literal that must occur inside
# any match of the family. Getting one wrong blinds the family.
_LEAK_TRIGGERS = {
    "private_lan_ipv4": ("10.", "192.168.", "172."),
    "tailnet_ipv4": ("100.",),
    "tailnet_dns_name": (".ts.net",),
    "windows_host_name": ("desktop-", "laptop-", "win-"),
    "user_profile_path": ("users/", "users\\"),
}

# Values arm. Placeholders the tree already uses, loopback, the unspecified
# address and the documentation blocks are never a leak, so a config that
# carries one cannot turn every doc in the tree into a hit.
_PLACEHOLDER_HOSTS = frozenset(
    {"localhost", "rc-host", "peer-host", "work-host", "windows-host"}
)
_NON_LEAK_NETS = tuple(
    ipaddress.ip_network(net)
    for net in (
        "192.0.2.0/24",  # RFC 5737 TEST-NET-1
        "198.51.100.0/24",  # RFC 5737 TEST-NET-2
        "203.0.113.0/24",  # RFC 5737 TEST-NET-3
        "100.64.0.0/24",  # the tree's tailnet placeholder block
        "127.0.0.0/8",
        "0.0.0.0/8",
    )
)
_MIN_VALUE_CHARS = 4
_VALUE_LEFT = r"(?<![A-Za-z0-9_\-])(?<![0-9]\.)"
_VALUE_RIGHT = r"(?![A-Za-z0-9_\-]|\.[0-9])"
_PATH_LEFT = r"(?<![A-Za-z0-9_])"
_PATH_RIGHT = r"(?![A-Za-z0-9_\-])"

# Test code and fixtures are exempt (the order's acceptance is "outside
# tests/fixtures"). A directory component, a test-file name, or one named
# pytest package that lives outside tests/ and carries its own conftest.py.
LEAK_EXEMPT_DIRS = frozenset({"tests", "test", "fixtures", "testdata", "__tests__"})
LEAK_EXEMPT_PREFIXES = ("agents/agent3_testing/suite/",)
_TEST_FILE = re.compile(
    r"(?:test_.*\.py|.*_test\.py|conftest\.py|.*\.(?:test|spec)\.[cm]?[jt]sx?)$"
)


def usable_leak_value(value: object) -> bool:
    """True when ``value`` may be searched for as a literal host value."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if len(text) < _MIN_VALUE_CHARS or any(ch.isspace() for ch in text):
        return False
    low = text.lower()
    if low in _PLACEHOLDER_HOSTS or "example" in low:
        return False
    try:
        addr = ipaddress.ip_address(low.split("/", 1)[0])
    except ValueError:
        return True
    if addr.is_loopback or addr.is_unspecified:
        return False
    return not any(addr in net for net in _NON_LEAK_NETS if net.version == addr.version)


def checkout_path_variants(path: str) -> tuple[str, ...]:
    """The spellings an absolute checkout path takes in text.

    Native (backslash), forward-slash, and the POSIX-shell drive form. Values
    shorter than the minimum are dropped, so a root of "/" never matches.
    """
    base = str(path).strip().rstrip("\\/")
    forward = base.replace("\\", "/")
    out: list[str] = []
    candidates = [base.replace("/", "\\"), forward]
    if len(base) >= 2 and base[1] == ":" and base[0].isalpha():
        candidates.append("/" + base[0].lower() + forward[2:])
    else:
        candidates = [forward]
    for item in candidates:
        if len(item) >= _MIN_VALUE_CHARS and item not in out:
            out.append(item)
    return tuple(out)


def is_leak_exempt(path: str) -> bool:
    """True for test code and fixtures, the one population allowed a leak shape."""
    norm = str(path).replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    parts = [p for p in norm.lower().split("/") if p]
    if not parts:
        return False
    if any(part in LEAK_EXEMPT_DIRS for part in parts[:-1]):
        return True
    if "/".join(parts).startswith(LEAK_EXEMPT_PREFIXES):
        return True
    return bool(_TEST_FILE.match(parts[-1]))


def is_advisory(finding: Finding) -> bool:
    """True when the finding is reported but never halts."""
    return finding.pattern_class in ADVISORY_LEAK_CLASSES


@lru_cache(maxsize=256)
def _value_rx(value: str) -> re.Pattern:
    return re.compile(_VALUE_LEFT + re.escape(value) + _VALUE_RIGHT, re.IGNORECASE)


@lru_cache(maxsize=64)
def _checkout_rx(value: str) -> tuple[str, re.Pattern] | None:
    """(prefilter literal, regex) for one checkout path, or None.

    The drive is NOT part of the identity: a checkout that moved drives is
    still cited under its old drive in older text, so any drive letter (the
    POSIX-shell drive form and the WSL mount form `/mnt/<letter>` included)
    matches, with either separator. A WSL-resolved checkout value
    (`/mnt/<letter>/...`) is read as drive-rooted too, so the drive
    spellings of the same root still match it. Only a ONE-letter mount
    segment is a drive; `/mnt/<word>/...` is an ordinary POSIX directory.

    MONOTONE against the pre-WSL code: a mount value used to be matched as a
    literal path with either separator, so the mount head takes either
    separator too, and a mount value whose remainder is too short to stand
    alone keeps the old literal form.

    RM-780: the WSL UNC spelling (``_WSL_UNC_LEAD``) is a LAST alternative of
    the drive head (lead + mount + letter) and an optional prefix of a
    drive-free value, so every match of the earlier head is still a match.
    """
    norm = value.strip().replace("\\", "/").rstrip("/")
    has_drive = False
    mount = re.match(r"/mnt/[A-Za-z](?=/|$)", norm, re.IGNORECASE)
    rest = norm[mount.end():] if mount else ""
    if len(norm) >= 2 and norm[1] == ":" and norm[0].isalpha():
        has_drive, norm = True, norm[2:]
    elif mount and len("/".join(s for s in rest.split("/") if s)) >= _MIN_VALUE_CHARS:
        has_drive, norm = True, rest
    elif re.match(r"/[A-Za-z](?:/|$)", norm):
        has_drive, norm = True, norm[2:]
    segments = [seg for seg in norm.split("/") if seg]
    if not segments or len("/".join(segments)) < _MIN_VALUE_CHARS:
        return None
    if has_drive:
        head = (
            r"(?:[A-Za-z]:|[\\/]{1,2}mnt[\\/]{1,2}[A-Za-z]|/[A-Za-z]|"
            + _WSL_UNC_LEAD
            + r"[\\/]{1,2}mnt[\\/]{1,2}[A-Za-z])"
        )
    else:
        head = r"(?:" + _WSL_UNC_LEAD + r")?"
    body = "".join(r"[\\/]{1,2}" + re.escape(seg) for seg in segments)
    return segments[-1].lower(), re.compile(
        _PATH_LEFT + head + body + _PATH_RIGHT, re.IGNORECASE
    )


def scan_leaks(
    text: str,
    values: tuple[str, ...] | list[str] = (),
    checkout_paths: tuple[str, ...] | list[str] = (),
) -> list[Finding]:
    """Scan ``text`` for the leak classes. Line/class/arm records only.

    ``values`` are this host's literal identity values (gitignored config plus
    the live computer name), reported as ``local_host_value``.
    ``checkout_paths`` are the absolute checkout path spellings, reported as
    the GATE class ``checkout_path`` under any drive letter. Arms: ``leak``
    (shape), ``value`` (literal).
    The line PRAGMA exempts a line, as for credentials. Path exemption is the
    CALLER's job (``is_leak_exempt``): this function sees text, not paths.
    """
    lowered = text.lower()
    jobs: list[tuple[str, str, re.Pattern]] = []
    for name, rx in _LEAK_COMPILED:
        if any(literal in lowered for literal in _LEAK_TRIGGERS[name]):
            jobs.append((name, "leak", rx))
    for value in values:
        if usable_leak_value(value) and value.strip().lower() in lowered:
            jobs.append(("local_host_value", "value", _value_rx(value.strip())))
    path_patterns: set[str] = set()
    for path in checkout_paths:
        compiled = _checkout_rx(path) if isinstance(path, str) else None
        if compiled is None or compiled[1].pattern in path_patterns:
            continue
        path_patterns.add(compiled[1].pattern)
        if compiled[0] in lowered:
            jobs.append(("checkout_path", "value", compiled[1]))
    if not jobs:
        return []
    lines = _Lines(text)
    findings: list[Finding] = []
    seen: set[tuple[int, str]] = set()
    for name, arm, rx in jobs:
        for match in rx.finditer(text):
            index = lines.index_at(match.start())
            key = (lines.number(index), name)
            if key in seen or lines.is_exempt(index):
                continue
            seen.add(key)
            findings.append(Finding(*key, arm))
    findings.sort(key=lambda f: (f.line_no, f.pattern_class))
    return findings
