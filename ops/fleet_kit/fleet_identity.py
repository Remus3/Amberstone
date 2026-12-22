# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 the operator - the kit's owner and sole copyright holder. See NOTICE.
"""Fleet kit v14 - NO AI OR BOT ATTRIBUTION (FLEET-COMMON 17; GH-HYGIENE rulings
2026-10-08 and 2026-10-09).

Vendored byte-for-byte at ops/fleet_kit/ and pinned by MANIFEST.json. Do NOT
edit a vendored copy: report the defect to MAIN.

v19 (CS FIX 2026-10-18-1213 item 2): pre-push scans a NEW remote ref against
what `git ls-remote <remote>` really advertises (shas present locally), not
the local remote-tracking refs; ls-remote failing refuses the push.

v22 (CS FIX 2026-10-23-2023, CS-1345): an UPDATE of an existing ref also
excludes the remote's advertised shas (`<lsha> ^<rsha> ^a ^b ...`), so a PR
branch that merged already-published upstream commits is not refused for
their authors. ls-remote failing on an update-only push falls back to the v19
`rsha..lsha` range (stricter, never looser); a new ref still refuses.

v28 (KIT-PREPUSH-REWRITE, RSC ANSWER 2026-11-01-0150 KIT DEFECT 2): after a
history rewrite the remote's old tip is absent from the local object store and
`^rsha` made git log fail, so a clean force-push was refused with "could not
list the pushed commits". An absent old tip is now scanned like a NEW ref:
every commit of lsha except what the remote advertises and this clone holds
(wider than an update's range, never looser). ls-remote failing with an absent
old tip refuses, as for a new ref: nothing would bound the range.

v32 (KIT-ID-GUARD, survey 2026-11-16): the local hooks cannot see a merge made
in GitHub's web UI (a Dependabot squash-merge put a bot author on a default
branch). `ci-check <base> <head> [--event push|pull_request]` is the SERVER
side: the vendored workflow fleet_identity_guard.yml runs it on every pull
request and every push to the default branch, as a required status check.
CI has no operator identity (local config never reaches a runner), so it
checks the bot / AI rules only: an author or committer that is_ai_or_bot(),
and every forbidden message line (a trailer naming one, ...). The GitHub
web-UI merge committer fails on --event push only (a web-UI merge reached the
default branch); on a pull request it prints as a notice. Range: `<head>
^<base>`; an empty, all-zero or absent base scans the whole history of head
(stricter, never looser). Exit 0 clean, 1 violation, 2 listing failure.

Why: GitHub lists a contributor for every identity in default-branch history,
including co-author trailers. Claude and bot identities entered through
harness trailers, Claude-authored commits, Dependabot merges and workflow
pushes; settings alone did not stop them.

    python fleet_identity.py commit-msg <msgfile>     git commit-msg hook
    python fleet_identity.py pre-push <remote> <url>  git pre-push hook (stdin)
    python fleet_identity.py check <rev-range>        CI backstop / by hand
    python fleet_identity.py check --history [--by-class] [REF]   survey (v14)
    python fleet_identity.py ci-check <base> <head> [--event push|pull_request]  (v32)

commit-msg: STRIPS forbidden attribution lines (a co-author / sign-off /
  co-developed trailer naming Claude, Anthropic or a bot, any `Claude-*:`
  trailer, a "generated with" line naming the Claude tool, a bare claude.ai
  session URL line) and logs one line with the count to
  ops/loop/control/identity.jsonl. (v14, SS 0025 1a-1: no stripped string
  appears verbatim in this file, so a tree's own attribution gate over its
  tracked bytes passes the vendored copy; the patterns are assembled.)
  It never rejects: a headless lane must not fail a commit over a trailer.
pre-push: REFUSES (exit 1) when any commit in a pushed range has an author or
  committer outside the operator identity set, or a forbidden attribution
  line. The operator set is read ONLY from the tree's LOCAL git config key
  `fleet.operatorIdent` (multi-valued; each value an address or
  `Name <address>`), never from a tracked file. No value set = refuse, and
  (v14, SS 0025 1a-2) the refusal NAMES the missing key and the command that
  sets it, on stderr AND stdout, and logs "pre-push-no-operator-ident": a
  fresh clone must run `git config --local --add fleet.operatorIdent
  "Name <address>"` once before its first push.
check: the same test over `git rev-list <rev-range>`; exit 1 on a violation.
  Plain `check` and pre-push stay WIDE: every class below refuses.
check --history [--by-class] [REF] (v14, ruling 2026-10-09): the survey over
  the full history of REF (default: the remote default branch, else HEAD).
  Prints, per class, the number of distinct commits (--by-class), the
  distinct total, the distinct TRIGGER-tier total and the oldest depth (1 =
  the tip, in topo order) per tier. Exit 1 ONLY when a trigger-tier class is
  present; ride-along classes print as RECORD. Never a name or an address.
  Tiers:  TRIGGER    ai-or-bot-author, non-operator-author,
                     ai-or-bot-committer, trailer
          RIDE-ALONG claude-trailer, by-trailer (v34), session-url,
                     generated-line, web-merge-committer,
                     non-operator-committer
  web-merge-committer (v14) = the committer GitHub's web UI writes on a UI
  merge (name GitHub, its noreply address); checked before
  non-operator-committer. Forbidden going forward like any non-operator
  committer: no PR is merged with the GitHub UI or gh pr merge.

Wiring (each tree's hooks path; MAIN keeps its refuse-every-push pre-push and
chains this inside its override branch):
    commit-msg:  python "<kit>/fleet_identity.py" commit-msg "$1" || true
    pre-push:    python "<kit>/fleet_identity.py" pre-push "$@" || exit 1
v14 wiring notes (SS 0025 1a): pre-push reads the pushed ref list on STDIN.
A pre-push hook that already reads stdin itself must capture it ONCE and
replay it, e.g.  refs=$(cat); printf '%s\n' "$refs" | python ... pre-push "$@"
|| exit 1  - otherwise this check sees an empty list and scans nothing (or
HEAD), not the pushed range. A fresh clone has no fleet.operatorIdent (local
config is never cloned): set it before the first push.
fleet_gitlock.py imports is_ai_or_bot() / operator_idents() and refuses a
commit whose resolved author or committer is a Claude or bot identity.
Messages name a commit by short hash and a class, never an address or name.
v39 (KIT-ID-TAGS, AL REPORT 2026-11-29 item 4 rest): pre-push also reads every
pushed refs/tags/* whose object is an annotated tag (`git cat-file -t`): the
tagger must be the operator (classes ai-or-bot-tagger / non-operator-tagger)
and the tag message is checked like a commit message. A tag that cannot be
read refuses the push (fail closed). Lightweight tags carry no tagger.
v40 (AL FIX 2026-12-20-1034): an AI or bot NAME is refused before the
operator address is asked (tagger, author, committer), so an AI name on the
operator's address no longer passes; a nested tag is followed to its end and
every tagger and message is checked; an unreadable link refuses. A human
co-author trailer is still never a violation (ruling 2026-10-09 item 1).
Pure stdlib. No machine path, account id, address or repo name in this file.
"""

import contextlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

LOG_REL = Path("ops/loop/control/identity.jsonl")
CONFIG_KEY = "fleet.operatorIdent"
ZERO = re.compile(r"^0+$")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0

# An identity (name or address) that is Claude / Anthropic or a bot / tool.
AI_RX = re.compile(r"claude|anthropic", re.IGNORECASE)
BOT_RX = re.compile(r"\[bot\]|dependabot|github-actions|renovate|copilot|"
                    r"(?:^|[\s<._+-])bot(?:$|[\s>@._+-])", re.IGNORECASE)
# Forbidden attribution lines in a commit message or PR body.
_TRAILER = re.compile(r"^\s*(?:co-authored-by|signed-off-by|co-developed-by)\s*:\s*(.*)$", re.IGNORECASE)
# v34 (AL item 4): any `<Key>-by:` trailer (Reviewed-by, Tested-by, Helped-by ...)
_BY_TRAILER = re.compile(r"^\s*[A-Za-z][A-Za-z0-9-]*-by\s*:\s*(.*)$", re.IGNORECASE)
_CLAUDE_TRAILER = re.compile(r"^\s*claude-[a-z0-9-]+\s*:", re.IGNORECASE)
_GENERATED = re.compile(r"generated\s+(?:with|by)\s+\[?" + "cla" + r"ude(?:\s+code)?\]?", re.IGNORECASE)
_SESSION_URL = re.compile(r"^\s*<?https?://claude\.ai/code/\S*>?\s*$", re.IGNORECASE)


def is_ai_or_bot(ident):
    """True when a name / address / `Name <address>` is Claude, Anthropic or a bot."""
    s = str(ident or "")
    return bool(AI_RX.search(s) or BOT_RX.search(s))


def forbidden_line(line):
    """The class of a forbidden attribution line, else ''."""
    m = _TRAILER.match(line)
    if m and is_ai_or_bot(m.group(1)):
        return "trailer"
    m = _BY_TRAILER.match(line)
    if m and is_ai_or_bot(m.group(1)):
        return "by-trailer"
    if _CLAUDE_TRAILER.match(line):
        return "claude-trailer"
    if _GENERATED.search(line):
        return "generated-line"
    if _SESSION_URL.match(line):
        return "session-url"
    return ""


def strip_message(text):
    """(new text, number of lines removed). Trailing blank lines collapse to
    one final newline; everything else is kept byte for byte."""
    lines = text.split("\n")
    keep = [ln for ln in lines if not forbidden_line(ln)]
    removed = len(lines) - len(keep)
    if not removed:
        return text, 0
    while keep and not keep[-1].strip():
        keep.pop()
    return ("\n".join(keep) + "\n") if keep else "", removed


# v14 tiers (ruling 2026-10-09). TRIGGER classes may start an approved rewrite;
# RIDE-ALONG classes are fixed only inside one already triggered.
TRIGGER = ("ai-or-bot-author", "non-operator-author", "ai-or-bot-committer", "trailer")
RIDE_ALONG = ("claude-trailer", "by-trailer", "session-url", "generated-line", "web-merge-committer",
              "non-operator-committer")
WEB_MERGE_NAME = "github"
WEB_MERGE_ADDR = "noreply" + "@" + "github.com"


def tier(cls):
    return "trigger" if cls in TRIGGER else "ride-along"


def is_web_merge(name, addr):
    """The committer GitHub's web UI writes on a UI merge."""
    return (str(name or "").strip().lower() == WEB_MERGE_NAME
            and str(addr or "").strip().lower() == WEB_MERGE_ADDR)


def message_violations(text):
    return sorted({c for c in (forbidden_line(ln) for ln in text.split("\n")) if c})


# ---------------------------------------------------------------- operator set

def _git(cwd, *args, timeout=60):
    git = os.environ.get("FLEET_GIT") or "git"
    try:
        r = subprocess.run([git, "-C", str(cwd), *args], capture_output=True, timeout=timeout,
                           creationflags=_NO_WINDOW, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


def operator_idents(cwd, reader=None):
    """Lower-cased operator idents from LOCAL git config only. Each value adds
    itself and, for `Name <address>`, the bare address."""
    out = reader(cwd) if reader else _git(cwd, "config", "--local", "--get-all", CONFIG_KEY)
    found = set()
    for v in (out or "").splitlines():
        v = v.strip().lower()
        if not v:
            continue
        found.add(v)
        m = re.search(r"<([^>]+)>", v)
        if m:
            found.add(m.group(1).strip())
    return found


def is_operator(name, addr, idents):
    a = str(addr or "").strip().lower()
    full = "{} <{}>".format(str(name or "").strip().lower(), a)
    return bool(idents) and (full in idents or (bool(a) and a in idents))


# ---------------------------------------------------------------- commit scan

_SEP, _END = "\x00", "\x1e"


def _git_in(cwd, args, text, timeout=60, env=None):
    """_git with stdin text and an optional env overlay (v19)."""
    git = os.environ.get("FLEET_GIT") or "git"
    full = dict(os.environ, **env) if env else None
    try:
        r = subprocess.run([git, "-C", str(cwd), *args], input=text.encode("utf-8"),
                           capture_output=True, timeout=timeout, env=full,
                           creationflags=_NO_WINDOW, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


STDIN_REVS = 32  # v19: a longer rev list goes to `git log --stdin` (argv cap)


def commits(cwd, rev_args, runner=None):
    """[{sha, an, ae, cn, ce, msg}] for `git log <rev_args>`."""
    fmt = "%H%x00%an%x00%ae%x00%cn%x00%ce%x00%B%x1e"
    if runner:
        out = runner(rev_args)
    elif len(rev_args) > STDIN_REVS and not any(a.startswith("--") for a in rev_args):
        out = _git_in(cwd, ["log", "--format=" + fmt, "--stdin"],
                      "\n".join(rev_args) + "\n", timeout=300)
    else:
        out = _git(cwd, "log", "--format=" + fmt, *rev_args, timeout=300)
    if out is None:
        return None
    rows = []
    for chunk in out.split(_END):
        chunk = chunk.lstrip("\n")
        if not chunk:
            continue
        parts = chunk.split(_SEP, 5)
        if len(parts) < 6:
            continue
        rows.append(dict(zip(("sha", "an", "ae", "cn", "ce", "msg"), parts)))
    return rows


def violations(rows, idents):
    """[(short sha, class)] - classes: author, committer, ai-author, ...,
    plus the message line classes. Never an address or a name."""
    out = []
    for r in rows:
        short = r["sha"][:10]
        for role, n, a in (("author", r["an"], r["ae"]), ("committer", r["cn"], r["ce"])):
            # v40 (AL FIX 2026-12-20-1034 item 3): the NAME is asked before the
            # operator address, so an AI or bot name on the operator's address fails.
            if is_ai_or_bot(n):
                out.append((short, "ai-or-bot-" + role))
                continue
            if is_operator(n, a, idents):
                continue
            if role == "committer" and is_web_merge(n, a):
                out.append((short, "web-merge-committer"))
            elif is_ai_or_bot(n) or is_ai_or_bot(a):
                out.append((short, "ai-or-bot-" + role))
            else:
                out.append((short, "non-operator-" + role))
        for c in message_violations(r["msg"]):
            out.append((short, c))
    return out


def push_ranges(stdin_text, remote, advertised=None, absent=()):
    """git rev-list argument lists for each pushed ref (deletes skipped).
    v19 (CS FIX 2026-10-18-1213 item 2): with advertised (the shas the remote
    really advertises, present locally) a NEW ref excludes only those
    (`<sha> ^a ^b ...`), never the local remote-tracking refs, which can
    still name pre-rewrite commits after a remote is deleted and recreated.
    v28: absent = remote old tips missing from the local object store; such an
    update is ranged like a new ref (the caller refuses it without advertised)."""
    ranges = []
    for ln in (stdin_text or "").splitlines():
        parts = ln.split()
        if len(parts) != 4:
            continue
        _lref, lsha, _rref, rsha = parts
        if ZERO.match(lsha):
            continue
        if rsha in absent and advertised is not None:
            ranges.append([lsha] + ["^" + s for s in advertised if s != rsha])
        elif ZERO.match(rsha):
            if advertised is not None:
                ranges.append([lsha] + ["^" + s for s in advertised])
            else:
                ranges.append([lsha, "--not", "--remotes=" + remote] if remote else [lsha])
        elif advertised is not None:
            # v22 (CS FIX 2026-10-23-2023, CS-1345): an existing-branch update
            # excludes every commit the remote already has, as a new ref does,
            # so already-published foreign commits merged into a PR branch are
            # not scanned. Without the advertisement: the v19 rsha..lsha range.
            ranges.append([lsha, "^" + rsha] + ["^" + s for s in advertised])
        else:
            ranges.append([rsha + ".." + lsha])
    return ranges


# ---------------------------------------------------------------- log

def _main_checkout(cwd):
    p = Path(cwd).resolve()
    for top in (p, *p.parents):
        dg = top / ".git"
        if dg.is_dir():
            return top
        if dg.is_file():
            try:
                raw = dg.read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError):  # v15 (RC 1925 a)
                return top
            gd = Path(raw.split(":", 1)[1].strip()) if raw.startswith("gitdir:") else None
            if gd is not None and not gd.is_absolute():
                gd = (top / gd).resolve()
            return gd.parents[2] if gd is not None and gd.parent.name == "worktrees" else top
    return p


def _log(cwd, row):
    try:
        path = _main_checkout(cwd) / LOG_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="ascii", errors="replace", newline="\n") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")
    except OSError:
        pass


def _say(msg):
    try:
        sys.stderr.write(msg + "\n")
        sys.stderr.flush()
    except (OSError, ValueError, AttributeError):
        pass


# ---------------------------------------------------------------- hooks

def commit_msg(msgfile, cwd=None):
    """Strip in place; always returns 0."""
    cwd = cwd or os.getcwd()
    try:
        raw = Path(msgfile).read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return 0
    new, removed = strip_message(text)
    if removed:
        try:
            Path(msgfile).write_bytes(new.encode("utf-8"))
        except OSError:
            return 0
        _log(cwd, {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": "commit-msg-strip",
                   "lines": removed})
    return 0


def _report(found, what):
    for short, cls in found[:20]:
        _say(f"IDENTITY: {short} {cls}")
    _say(f"IDENTITY: {what} refused - {len(found)} violation(s); no AI or bot "
         f"attribution and only the operator identity (local git config {CONFIG_KEY}) "
         "may reach a remote")


def _no_operator(cwd, what):
    """v14 (SS 0025 1a-2): name the missing key and the fix, loudly."""
    msg = (f"IDENTITY: {what} refused - git config key {CONFIG_KEY} is NOT SET in this clone's LOCAL "
           "git config (a fresh clone never carries it). Set it once: git config --local "
           f"--add {CONFIG_KEY} \"Name <address>\"")
    _say(msg)
    with contextlib.suppress(OSError, ValueError):
        print(msg)
    _log(cwd, {"at": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "event": f"{what}-no-operator-ident"})


_SHA = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")


def remote_advertised(cwd, remote, reader=None):
    """v19: the shas `git ls-remote <remote>` advertises that exist locally
    (sorted, unique), or None when ls-remote fails (fail closed)."""
    out = reader(remote) if reader else _git_in(
        cwd, ["ls-remote", "--", remote], "", timeout=120,
        env={"GIT_TERMINAL_PROMPT": "0"})
    if out is None:
        return None
    shas = sorted({ln.split()[0] for ln in out.splitlines()
                   if ln.split() and _SHA.match(ln.split()[0])})
    if not shas or reader:
        return shas
    have = _git_in(cwd, ["cat-file", "--batch-check=%(objectname) %(objecttype)"],
                   "\n".join(shas) + "\n")
    if have is None:
        return None
    return sorted({ln.split()[0] for ln in have.splitlines()
                   if len(ln.split()) == 2 and ln.split()[1] in ("commit", "tag")})


def _has_pushed_ref(stdin_text):
    """v22: any non-delete ref (new or update) - the advertisement is read for
    both; only a NEW ref refuses when it cannot be read."""
    for ln in (stdin_text or "").splitlines():
        parts = ln.split()
        if len(parts) == 4 and not ZERO.match(parts[1]):
            return True
    return False


def _has_new_ref(stdin_text):
    for ln in (stdin_text or "").splitlines():
        parts = ln.split()
        if len(parts) == 4 and not ZERO.match(parts[1]) and ZERO.match(parts[3]):
            return True
    return False


def absent_old_tips(cwd, stdin_text):
    """v28: the remote old tips of the pushed updates that this clone's object
    store does not hold. Empty when git cannot tell: the listing then fails and
    the push is refused, so an unknown answer is never looser."""
    olds = set()
    for ln in (stdin_text or "").splitlines():
        parts = ln.split()
        if len(parts) == 4 and not ZERO.match(parts[1]) and not ZERO.match(parts[3]):
            olds.add(parts[3])
    if not olds:
        return set()
    out = _git_in(cwd, ["cat-file", "--batch-check=%(objectname) %(objecttype)"],
                  "\n".join(sorted(olds)) + "\n")
    if out is None:
        return set()
    return {ln.split()[0] for ln in out.splitlines()
            if len(ln.split()) == 2 and ln.split()[1] == "missing"} & olds


_TAGGER = re.compile(r"^tagger (.*?) <([^>]*)>")


def pushed_tags(stdin_text):
    """v39: the local shas of the pushed refs/tags/* (deletes skipped)."""
    out = []
    for ln in (stdin_text or "").splitlines():
        parts = ln.split()
        if (len(parts) == 4 and not ZERO.match(parts[1])
                and (parts[0].startswith("refs/tags/") or parts[2].startswith("refs/tags/"))):
            out.append(parts[1])
    return out


TAG_DEPTH_MAX = 16  # v40: a deeper chain of nested tags refuses (fail closed)


def _tag_body(cwd, sha):
    """{sha, tn, te, msg, obj, otype} for one annotated tag object, None when
    git cannot read it."""
    body = _git(cwd, "cat-file", "tag", sha)
    if body is None:
        return None
    head, _, msg = body.partition("\n\n")
    tn = te = obj = otype = ""
    for ln in head.split("\n"):
        m = _TAGGER.match(ln)
        if m:
            tn, te = m.group(1), m.group(2)
        elif ln.startswith("object "):
            obj = ln[7:].strip()
        elif ln.startswith("type "):
            otype = ln[5:].strip()
    return {"sha": sha, "tn": tn, "te": te, "msg": msg, "obj": obj, "otype": otype}


def read_tag(cwd, sha):
    """v39: {sha, tn, te, msg} for an annotated tag object, {} for a
    lightweight tag (a commit or other object), None when git cannot tell.
    v40 (AL FIX 2026-12-20-1034 item 2): a tag that points at another tag is
    followed ("object" while "type" is tag); every inner tag goes in "inner"
    and is checked like the outer one. Any unreadable link, or a chain deeper
    than TAG_DEPTH_MAX, returns None (the push refuses)."""
    kind = _git(cwd, "cat-file", "-t", sha)
    if kind is None:
        return None
    if kind.strip() != "tag":
        return {}
    tag = _tag_body(cwd, sha)
    if tag is None:
        return None
    inner, cur = [], tag
    while cur["otype"] == "tag":
        if len(inner) >= TAG_DEPTH_MAX or not cur["obj"]:
            return None
        nxt = _tag_body(cwd, cur["obj"])
        if nxt is None:
            return None
        inner.append({k: nxt[k] for k in ("sha", "tn", "te", "msg")})
        cur = nxt
    out = {k: tag[k] for k in ("sha", "tn", "te", "msg")}
    out["inner"] = inner
    return out


def _one_tag_violations(tag, idents):
    out = []
    short = str(tag.get("sha") or "")[:10]
    n, a = tag.get("tn"), tag.get("te")
    # v40 (AL FIX 2026-12-20-1034 item 1): the name before the operator address.
    if is_ai_or_bot(n):
        out.append((short, "ai-or-bot-tagger"))
    elif not is_operator(n, a, idents):
        out.append((short, "ai-or-bot-tagger" if is_ai_or_bot(a) else "non-operator-tagger"))
    out += [(short, c) for c in message_violations(tag.get("msg") or "")]
    return out


def tag_violations(tag, idents):
    """v39: [(short sha, class)] for one annotated tag; a tag with no tagger
    line reads as non-operator-tagger. v40: every nested tag in "inner" too."""
    out = _one_tag_violations(tag, idents)
    for t in tag.get("inner") or ():
        out += _one_tag_violations(t, idents)
    return out


def pre_push(remote, stdin_text, cwd=None, idents=None, runner=None, advertised_reader=None,
             tag_reader=None):
    cwd = cwd or os.getcwd()
    idents = operator_idents(cwd) if idents is None else idents
    if not idents:
        _no_operator(cwd, "pre-push")
        return 1
    advertised = None
    if remote and _has_pushed_ref(stdin_text):
        advertised = remote_advertised(cwd, remote, advertised_reader)
        if advertised is None and _has_new_ref(stdin_text):
            _say("IDENTITY: push refused - could not read the remote's advertised refs "
                 "(git ls-remote); a new ref is never scanned against local tracking refs")
            return 1
    # A runner is a test double with no object store behind it.
    absent = set() if runner else absent_old_tips(cwd, stdin_text)
    if absent and advertised is None:
        _say("IDENTITY: push refused - the remote's old tip is not in this clone and its "
             "advertised refs could not be read (git ls-remote); nothing bounds the scan")
        return 1
    found = []
    for rng in push_ranges(stdin_text, remote, advertised, absent):
        rows = commits(cwd, rng, runner)
        if rows is None:
            _say("IDENTITY: push refused - could not list the pushed commits")
            return 1
        found += violations(rows, idents)
    # v39 KIT-ID-TAGS: a runner (test double) has no object store; tag_reader stands in
    reader = tag_reader or (None if runner else (lambda sha: read_tag(cwd, sha)))
    for sha in pushed_tags(stdin_text) if reader else ():
        tag = reader(sha)
        if tag is None:
            _say("IDENTITY: push refused - could not read a pushed tag object")
            return 1
        if tag:
            found += tag_violations(tag, idents)
    if found:
        _report(found, "push")
        _log(cwd, {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": "pre-push-refused",
                   "violations": len(found)})
        return 1
    return 0


def check(rev_range, cwd=None, idents=None, runner=None):
    cwd = cwd or os.getcwd()
    idents = operator_idents(cwd) if idents is None else idents
    if not idents:
        _no_operator(cwd, "check")
        return 1
    rows = commits(cwd, [rev_range], runner)
    if rows is None:
        _say(f"IDENTITY: could not list {rev_range}")
        return 1
    found = violations(rows, idents)
    if found:
        _report(found, "check")
        return 1
    print(f"IDENTITY: {len(rows)} commit(s) clean")
    return 0


# ---------------------------------------------------------------- history survey (v14)

def tier_summary(rows, idents):
    """Per-class distinct commit counts, distinct totals and the oldest depth
    per tier. rows are newest first (topo order); depth 1 = the tip."""
    classes, depth, flagged, trig = {}, {}, set(), set()
    for k, r in enumerate(rows, 1):
        found = {c for _, c in violations([r], idents)}
        if not found:
            continue
        flagged.add(r["sha"])
        for c in found:
            classes[c] = classes.get(c, 0) + 1
            t = tier(c)
            depth[t] = k
            if t == "trigger":
                trig.add(r["sha"])
    return {"commits": len(rows), "classes": classes, "distinct": len(flagged),
            "distinct_trigger": len(trig),
            "distinct_ride_along_only": len(flagged - trig),
            "oldest_depth": {"trigger": depth.get("trigger"),
                             "ride-along": depth.get("ride-along")}}


def default_ref(cwd):
    """The remote default branch (origin/HEAD) when known, else HEAD."""
    out = _git(cwd, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")
    return out.strip() if out and out.strip() else "HEAD"


def history(cwd=None, ref=None, by_class=False, idents=None, runner=None, out=None):
    """check --history: exit 1 only on trigger-tier classes."""
    cwd = cwd or os.getcwd()
    out = out or sys.stdout
    idents = operator_idents(cwd) if idents is None else idents
    if not idents:
        _no_operator(cwd, "check")
        return 1
    ref = ref or default_ref(cwd)
    rows = commits(cwd, ["--topo-order", ref], runner)
    if rows is None:
        _say("IDENTITY: could not list the history")
        return 1
    s = tier_summary(rows, idents)
    if by_class:
        for c in TRIGGER + RIDE_ALONG:
            n = s["classes"].get(c, 0)
            print("CLASS {:<24} {:>7}  {}".format(c, n, "TRIGGER" if tier(c) == "trigger"
                                                   else "RECORD"), file=out)
    od = s["oldest_depth"]
    print("HISTORY commits {} | distinct flagged {} | distinct trigger {} | ride-along "
          "only {} | oldest depth trigger {} ride-along {}".format(
              s["commits"], s["distinct"], s["distinct_trigger"],
              s["distinct_ride_along_only"], od["trigger"] or "-", od["ride-along"] or "-"),
          file=out)
    if s["distinct_trigger"]:
        print("RESULT: TRIGGER tier present - a rewrite needs the operator's approval "
              "(fleet_rewrite.py plan)", file=out)
        return 1
    print("RESULT: no trigger tier; ride-along classes are RECORD only", file=out)
    return 0


# ---------------------------------------------------------------- server side (v32)

CI_EVENTS = ("push", "pull_request")


def ci_violations(rows, web_merge_fails=True):
    """(failures, notices) as [(short sha, class)] for the CI guard. No
    operator set: only bot / AI identities and forbidden message lines fail;
    the web-UI merge committer fails when web_merge_fails, else is a notice."""
    fail, note = [], []
    for r in rows:
        short = r["sha"][:10]
        for role, n, a in (("author", r["an"], r["ae"]), ("committer", r["cn"], r["ce"])):
            if role == "committer" and is_web_merge(n, a):
                (fail if web_merge_fails else note).append((short, "web-merge-committer"))
            elif is_ai_or_bot(n) or is_ai_or_bot(a):
                fail.append((short, "ai-or-bot-" + role))
        for c in message_violations(r["msg"]):
            fail.append((short, c))
    return fail, note


def _no_base(cwd, base, runner=None):
    """True when base names no usable commit (empty, all-zero, or absent)."""
    b = str(base or "").strip()
    if not b or b == "-" or ZERO.match(b):
        return True
    if runner:
        return False
    return _git(cwd, "cat-file", "-e", b + "^{commit}") is None


def ci_check(base, head, event="push", cwd=None, runner=None, out=None):
    """The server-side guard: exit 0 clean, 1 violation, 2 listing failure."""
    cwd = cwd or os.getcwd()
    out = out or sys.stdout
    if (event not in CI_EVENTS or not str(head or "").strip()
            or str(head).strip().startswith("-")):
        print("IDENTITY ci-check: usage ci-check <base> <head> [--event push|pull_request]",
              file=out)
        return 2
    whole = _no_base(cwd, base, runner)
    rng = [head] if whole else [head, "^" + str(base).strip()]
    rows = commits(cwd, rng, runner)
    if rows is None:
        print("::error::IDENTITY ci-check could not list the commits", file=out)
        return 2
    fail, note = ci_violations(rows, web_merge_fails=(event == "push"))
    for short, cls in note[:20]:
        print(f"::notice::IDENTITY {short} {cls} (fails on a push to the default branch)", file=out)
    for short, cls in fail[:50]:
        print(f"::error::IDENTITY {short} {cls}", file=out)
    scope = "whole history" if whole else "range"
    if fail:
        print(f"IDENTITY ci-check: {len(fail)} violation(s) in {len(rows)} commit(s) ({event}, {scope}); no AI or bot "
              "author, committer or attribution may reach the default branch (FLEET-COMMON "
              "17). A Dependabot PR is never merged on GitHub: re-apply it locally."
              , file=out)
        return 1
    print(f"IDENTITY ci-check: {len(rows)} commit(s) clean ({event}, {scope})",
          file=out)
    return 0


def main(argv=None, stdin=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["ci-check"]:
        rest = argv[1:]
        event = "push"
        if "--event" in rest:
            i = rest.index("--event")
            if i + 1 >= len(rest):
                print(__doc__)
                return 2
            event = rest[i + 1]
            rest = rest[:i] + rest[i + 2:]
        if len(rest) != 2:
            print(__doc__)
            return 2
        return ci_check(rest[0], rest[1], event)
    if argv[:2] == ["check", "--history"]:
        rest = argv[2:]
        by_class = "--by-class" in rest
        refs = [a for a in rest if a != "--by-class"]
        if len(refs) > 1 or any(a.startswith("-") for a in refs):
            print(__doc__)
            return 2
        return history(ref=refs[0] if refs else None, by_class=by_class)
    if argv[:1] == ["commit-msg"] and len(argv) == 2:
        return commit_msg(argv[1])
    if argv[:1] == ["pre-push"]:
        remote = argv[1] if len(argv) > 1 else ""
        return pre_push(remote, (stdin or sys.stdin).read())
    if argv[:1] == ["check"] and len(argv) == 2:
        return check(argv[1])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
