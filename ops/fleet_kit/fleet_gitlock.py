# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 the operator - the kit's owner and sole copyright holder. See NOTICE.
"""Fleet kit v37 - RACE GUARDS: the per-tree commit/push lock (FLEET-COMMON 16, 17).

Vendored byte-for-byte at ops/fleet_kit/ and pinned by MANIFEST.json. Do NOT
edit a vendored copy: report the defect to MAIN.

Why: nothing serialized commits in a tree's main checkout. An interactive
session, an inbox responder, /done and lane landings could commit at the same
moment, and no tree handled a leftover .git/index.lock.

    python fleet_gitlock.py run --owner <session_id>.<agent_id> [--timeout S] -- git commit ...
    python fleet_gitlock.py run --owner <session_id>.<agent_id> -- git push ...
    python fleet_gitlock.py status [DIR]

OWNER (v13, one rule): the caller's own claim owner id, exactly as the
fleet_claims hook computes it - `<session_id>.<agent_id>` for a sub-agent,
`<session_id>.main` in the main thread. The claims PreToolUse hook DENIES a
`run` whose --owner differs and its reason names the right id; it is also the
id the claim check below excludes. Env FLEET_CLAIM_OWNER is the default for
callers that run outside a hook (a lane landing, a script).

`run`:
  1. acquires <main checkout>/ops/loop/control/locks/git.lock (main checkout =
     the git common dir's parent, so every worktree of a tree shares one lock)
     by exclusive create, holder {pid, pid_started, owner, verb, start}. A
     holder whose pid is dead or provably reused is broken at once; a holder
     whose pid is ALIVE and unreused only past the hung-holder ceiling
     STALE_MIN (120 min, v16). A break happens ONCE per acquire and is logged
     to ops/loop/control/gitlock.jsonl; otherwise it waits up to --timeout
     (default 300 s) with a progress line on stderr, then fails (exit 3)
     naming the holder's pid, owner, verb and age, so the waiter retries;
  2. checks the worktree's index.lock (v14, RC 0001 sec 9c): removed when it
     is older than 60 s and the git probe says no git process is alive, or,
     whatever the probe says, when it is older than INDEX_LOCK_STALE_S (10 min;
     we hold the tree's git lock, so no routed git writes it); otherwise
     waited for, then exit 3. A FAILED probe (tasklist / pgrep error, e.g. a
     DLL-init exit) means UNKNOWN and counts as "git alive" (v14 KIT-14);
  3. for `commit`: refuses (exit 3) when the staged set - plus the tracked
     modifications for -a/--all and any pathspec - holds a path claimed in
     fleet_claims by a live owner other than --owner (env FLEET_CLAIM_OWNER),
     and during a merge conclusion a path outside the merge diff that
     --owner has not claimed (v17, below);
  4. v13 (FLEET-COMMON 17): for `commit`, refuses (exit 3) when the resolved
     author or committer ident (`git var GIT_AUTHOR_IDENT` /
     `GIT_COMMITTER_IDENT`, or a --author argument) is a Claude or bot
     identity (fleet_identity.is_ai_or_bot) and not in the tree's local
     `fleet.operatorIdent` set; an ident git cannot resolve is not refused
     here (the pre-push hook is the hard gate);
  5. runs the git command, releases the lock, exits with git's code.

v16 FIX (CS 0718, ruling 2026-10-10-cs-0718-gitlock-stale): the age limit
was 15 min and applied to a LIVE holder, so a push whose gated pre-push
suite held 20-25 min had its lock broken under it and a second committer ran
beside it (4 breaks in one day). A live, unreused holder is now stale only
past STALE_MIN = 120 min (about 5x the slowest measured gated push), reason
"holder pid alive but older than 120 min (hung)". The start stamp is not
refreshed (no heartbeat); release() is unchanged.

v17 FIX (GITLOCK-SWEEP, ruling 2026-10-10-gitlock-sweep): a merge-concluding
commit recorded files another agent had edited by shell and staged into the
shared index during the open merge; no claim existed, so step 3 passed.
fleet_claims now claims shell write targets and `git add` paths (item 1). As
defence in depth for edits no hook can parse (script rewrites), step 3 also
refuses, while .git/MERGE_HEAD exists, a commit path that is neither in
`git diff --name-only HEAD MERGE_HEAD` nor claimed by --owner, with the
message "... was staged by someone else during your merge" (item 2,
check_merge_sweep). A merger's own extra file passes once it holds a claim
(edit it with an edit tool, or `git add` it by name).

v14: the git child and every probe start with CREATE_NO_WINDOW when this
process has no visible console (quiet_inherit()), passing its own stdio
explicitly so output still arrives; in a visible terminal nothing changes.

v16 (KIT-16, RC 1925 c): `run` also accepts `git merge`, `git reset` and
`git revert` - LOCK ONLY: steps 1, 2 and 5 (the tree's git lock and the
index.lock check), no claim check and no identity check (a merge or revert
commit is still screened by the commit-msg / pre-push identity hooks). The
claims hook still denies only a bare commit / push (its bare_git_write is
unchanged, so v15 hooks stay compatible); routing a merge / reset / revert
through `run` is the recommended form. rebase and cherry-pick stay out.
Reverses to lock-only as v15.x if an unlocked merge/reset corrupts an index
or ref.

v37 FIX (RC FIX 2026-12-07, staged-sweep race): the claim check was a
snapshot taken before `git commit` re-read the shared index, so a `git add`
by another agent (not a locked verb) in between entered the commit. Under
the lock `run` now copies the worktree's index to a private file
(<gitdir>/index.gitlock-snapshot-<pid>) and runs BOTH the check and git
commit with GIT_INDEX_FILE on that copy: the commit records exactly the set
checked. Afterwards each entry the commit changed is carried into the real
index where the real entry is still the snapshot's; an entry restaged
meanwhile is left staged (stderr line). A pathspec commit (`-- <paths>`
without -i/-a) is checked on the paths git records (`git diff --name-only
HEAD -- <paths>`), not the whole staged set. Staged paths with no claim by
--owner are reported on stderr and logged (event unowned-staged, v39 with
kind lane|agent|main and a sample of the first 5 paths), not refused, and a read-back after the commit warns on any path the check did
not see (event commit-extra-paths). `cherry-pick` runs lock only and claims
for --owner every index entry it changed; filter-repo / filter-branch /
rebase / replace are refused (history rewrites go through fleet_rewrite.py
on MAIN's ORDER). --owner must have the shape <session>.<agent> (refused
otherwise); one naming another session than CLAUDE_CODE_SESSION_ID warns.

Python callers (e.g. a lane landing) use `with git_lock(dir, owner): ...`.
Messages name a path relative to its tree, never an account or email.
Pure stdlib plus the sibling kit files fleet_claims.py and fleet_identity.py.
"""

import contextlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

LOCKS_REL = Path("ops/loop/control/locks")
LOG_REL = Path("ops/loop/control/gitlock.jsonl")
LOCK_NAME = "git.lock"
STALE_MIN = 120.0
WAIT_S = 300.0
INDEX_LOCK_AGE_S = 60.0
INDEX_LOCK_STALE_S = 600.0
INDEX_WAIT_S = 90.0
HALF_WRITTEN_GRACE_S = 30.0
PROGRESS_EVERY_S = 15.0
POLL_S = 0.25
VERBS = ("commit", "push")
LOCK_ONLY_VERBS = ("merge", "reset", "revert", "cherry-pick")
REWRITE_VERBS = ("filter-repo", "filter-branch", "rebase", "replace")
OWNER_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\.[A-Za-z0-9_-]{1,64}$")
ENV_SESSION = "CLAUDE_CODE_SESSION_ID"
SNAP_PREFIX = "index.gitlock-snapshot-"
SYNC_TRIES = 40
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


class LockRefused(RuntimeError):
    """The lock, the index.lock or the claim check refused the run."""


def _sibling(name):
    key = "fleet_kit_" + name
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, Path(__file__).with_name(name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


claims = _sibling("fleet_claims")
identity = _sibling("fleet_identity")


# ---------------------------------------------------------------- processes

def pid_alive(pid):
    """True if pid is live; a pid we cannot query counts as ALIVE."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    import ctypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return k32.GetLastError() != 87
    try:
        code = ctypes.c_ulong()
        if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
            return True
        return code.value == 259
    finally:
        k32.CloseHandle(h)


def proc_started(pid):
    """Process creation time (epoch s) or None when it cannot be read."""
    if sys.platform != "win32":
        return None
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return None
    try:
        t = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
            return None
        return ((t[0].dwHighDateTime << 32) | t[0].dwLowDateTime) / 1e7 - 11644473600.0
    finally:
        k32.CloseHandle(h)


def holder_gone(rec, now, stale_min=STALE_MIN, alive=pid_alive, started=proc_started):
    """Why a lock holder record is stale ('' = it is not)."""
    pid = rec.get("pid")
    if not alive(pid):
        return "holder pid dead"
    want, have = rec.get("pid_started"), started(pid)
    if want is not None and have is not None and abs(float(want) - have) > 1.0:
        return "holder pid reused"
    try:
        if now - float(rec.get("start", now)) > stale_min * 60.0:
            return f"holder pid alive but older than {int(stale_min)} min (hung)"
    except (TypeError, ValueError):
        return "holder record unreadable"
    return ""


def _console_window():
    """The handle of this process's VISIBLE console window (0 = none)."""
    if sys.platform != "win32":
        return 1
    try:
        import ctypes
        return int(ctypes.windll.kernel32.GetConsoleWindow() or 0)
    except (OSError, AttributeError, ValueError):
        return 0


def quiet_inherit(console=None):
    """subprocess kwargs for a child that shares this process's stdio (v14,
    LW 0000). With no visible console the child would open a window, so it
    gets CREATE_NO_WINDOW and this process's std handles explicitly (a new
    hidden console would otherwise swallow its output). In a visible terminal
    the child simply shares it: creationflags 0, nothing else changes."""
    console = _console_window() if console is None else console
    if sys.platform != "win32" or console:
        return {"creationflags": 0}
    kw = {"creationflags": _NO_WINDOW}
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(sys, name, None)
        try:
            if name != "stdin":
                stream.flush()
            kw[name] = stream.fileno()
        except (AttributeError, OSError, ValueError):
            kw[name] = subprocess.DEVNULL
    return kw


def git_alive(runner=None):
    """True when a git process is (or may be) running on the box. A probe that
    fails - cannot start, times out, or exits with an error such as
    0xc0000142 - is UNKNOWN and answers True: keep the lock (v14 KIT-14)."""
    runner = runner or subprocess.run
    try:
        if sys.platform == "win32":
            r = runner(["tasklist", "/FI", "IMAGENAME eq git.exe", "/NH", "/FO", "CSV"],
                       capture_output=True, text=True, timeout=10, creationflags=_NO_WINDOW)
            if r.returncode != 0:
                return True
            return "git.exe" in (r.stdout or "").lower()
        r = runner(["pgrep", "-x", "git"], capture_output=True, text=True, timeout=10,
                   creationflags=_NO_WINDOW)
        if r.returncode not in (0, 1):  # pgrep: 0 match, 1 none, else error
            return True
        return bool((r.stdout or "").strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return True


# ---------------------------------------------------------------- paths

def tree(cwd):
    t = claims.tree_of(cwd)
    if t is None:
        raise LockRefused("GITLOCK: not inside a git tree")
    return t


def lock_path(cwd):
    return Path(tree(cwd)[2]) / LOCKS_REL / LOCK_NAME


def _log(main, row):
    try:
        p = Path(main) / LOG_REL
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="ascii", errors="replace", newline="\n") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")
    except OSError:
        pass


def _say(msg):
    try:
        sys.stderr.write(msg + "\n")
        sys.stderr.flush()
    except (OSError, ValueError, AttributeError):
        pass


# ---------------------------------------------------------------- the lock

def _create(path, rec):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except OSError:
        return None
    raw = json.dumps(rec, sort_keys=True).encode("ascii")
    try:
        os.write(fd, raw)
    finally:
        os.close(fd)
    return raw


def _raw(path):
    try:
        return path.read_bytes()
    except OSError:
        return None


def acquire(cwd, owner=None, verb="", timeout=WAIT_S, stale_min=STALE_MIN,
            clock=time.time, sleep=time.sleep, alive=pid_alive, started=proc_started,
            pid=None):
    """Take the tree's git lock. Returns (path, raw) for release()."""
    path = lock_path(cwd)
    main = tree(cwd)[2]
    pid = os.getpid() if pid is None else pid
    rec = {"pid": pid, "pid_started": started(pid), "owner": owner or "", "verb": verb,
           "start": clock()}
    begin, broke, said = clock(), False, clock()
    while True:
        rec["start"] = clock()
        raw = _create(path, rec)
        if raw is not None:
            return path, raw
        held = _raw(path)
        try:
            doc = json.loads(held) if held else None
        except ValueError:
            doc = None
        now = clock()
        if isinstance(doc, dict):
            why = holder_gone(doc, now, stale_min, alive, started)
        else:
            try:
                age = now - path.stat().st_mtime
            except OSError:
                continue
            why = (f"unreadable lock older than {int(HALF_WRITTEN_GRACE_S)}s"
                   if age > HALF_WRITTEN_GRACE_S else "")
        if why and not broke:
            broke = True
            if _raw(path) == held:
                with contextlib.suppress(OSError):
                    path.unlink()
                _log(main, {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": "stale-break",
                            "why": why, "by_pid": pid,
                            "holder_pid": doc.get("pid") if isinstance(doc, dict) else None})
                _say(f"gitlock: broke a stale lock ({why})")
            continue
        if now - begin >= timeout:
            d = doc if isinstance(doc, dict) else {}
            try:
                age = f"{int((now - float(d['start'])) / 60.0)} min"
            except (KeyError, TypeError, ValueError):
                age = "?"
            raise LockRefused(f"GITLOCK: lock still held after {int(timeout)}s "
                              f"(holder pid {d.get('pid', '?')}, owner {d.get('owner') or '?'}, "
                              f"verb {d.get('verb') or '?'}, age {age}); not running git - "
                              "retry later, a live holder is not broken before "
                              f"{int(stale_min)} min")
        if now - said >= PROGRESS_EVERY_S:
            said = now
            _say(f"gitlock: waiting for the tree's git lock "
                 f"({int(now - begin)}s of {int(timeout)}s)")
        sleep(POLL_S)


def release(path, raw):
    """Unlink the lock only while it still holds our own bytes."""
    if raw is not None and _raw(path) == raw:
        with contextlib.suppress(OSError):
            path.unlink()


@contextlib.contextmanager
def git_lock(cwd, owner=None, verb="", **kw):
    path, raw = acquire(cwd, owner, verb, **kw)
    try:
        yield path
    finally:
        release(path, raw)


def clear_index_lock(cwd, clock=time.time, sleep=time.sleep, alive_git=git_alive,
                     wait=INDEX_WAIT_S, min_age=INDEX_LOCK_AGE_S,
                     stale_age=INDEX_LOCK_STALE_S):
    """Make sure no leftover index.lock blocks the run. Returns 'none',
    'removed' or 'cleared' (it went away while we waited). Staleness is judged
    per tree by age (v14): any git elsewhere on the box no longer pins it."""
    _top, gitdir, main = tree(cwd)
    il = Path(gitdir) / "index.lock"
    begin, seen = clock(), False
    while True:
        try:
            age = clock() - il.stat().st_mtime
        except OSError:
            return "cleared" if seen else "none"
        seen = True
        if age >= stale_age or (age >= min_age and not alive_git()):
            try:
                il.unlink()
            except OSError:
                pass
            else:
                _log(main, {"at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                            "event": "index-lock-removed", "age_s": int(age)})
                return "removed"
        if clock() - begin >= wait:
            raise LockRefused(f"GITLOCK: index.lock present for {int(age)}s and a git "
                              f"process is alive or it is younger than {int(min_age)}s; "
                              "not running git")
        sleep(1.0)


# ---------------------------------------------------------------- claim check

def _git_out(top, *args):
    git = os.environ.get("FLEET_GIT") or "git"
    r = subprocess.run([git, "-C", str(top), *args], capture_output=True, text=True,
                       timeout=60, creationflags=_NO_WINDOW, check=False)
    return [ln for ln in r.stdout.splitlines() if ln.strip()] if r.returncode == 0 else []


def _commit_flags(commit_args):
    """(all, include, pathspec) of a commit's arguments."""
    flags = [a for a in (commit_args[:commit_args.index("--")] if "--" in commit_args
                         else commit_args) if a.startswith("-")]
    every = any(a in ("-a", "--all") or (re.fullmatch(r"-[A-Za-z]+", a) and "a" in a)
                for a in flags)
    include = any(a in ("-i", "--include") for a in flags)
    spec = commit_args[commit_args.index("--") + 1:] if "--" in commit_args else []
    return every, include, spec


def commit_paths(top, commit_args, lister=None):
    """Absolute paths the commit would record. v37 (RC FIX 2026-12-07 D): a
    pathspec after `--` without -i/--include records ONLY those paths (git's
    --only), so the set is `git diff --name-only HEAD -- <pathspec>`, not the
    whole staged set (the v36 union refused a path git would leave out)."""
    lister = lister or (lambda *a: _git_out(top, *a))
    every, include, spec = _commit_flags(commit_args)
    if spec and not include and not every:
        only = list(lister("diff", "--name-only", "HEAD", "--", *spec))
        rel = only or list(spec)
        return [Path(top) / r for r in rel]
    rel = list(lister("diff", "--cached", "--name-only"))
    if every:
        rel += list(lister("diff", "--name-only"))
    rel += spec
    return [Path(top) / r for r in rel]


def unowned_staged(top, paths, owner):
    """v37 (RC FIX 2026-12-07 gap two): commit paths with no live claim by
    owner - staged by an edit no hook parsed or left by a finished agent.
    Reported (one stderr line and the log), not refused, in v37."""
    t = claims.tree_of(top)
    if t is None or not owner:
        return []
    doc = claims.owners(t[2]).get(owner) or {}
    mine = set(doc.get("paths") or {}) if isinstance(doc.get("paths"), dict) else set()
    out = []
    for p in paths:
        n = claims.norm(p)
        if n in mine or any(n.startswith(m.rstrip("/") + "/") for m in mine):
            continue
        if claims.exempt(claims.rel_in(p, top)):
            continue
        out.append(p)
    return out


UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
UNOWNED_SAMPLE = 5


def owner_kind(owner):
    """v39 (KIT-V39-UNOWNED-REVIEW, ruling 2026-12-19-kit-v38-unowned-strict):
    'main' when the agent part is main, 'agent' for <uuid>.<agent>, else 'lane'."""
    sess, _, agent = str(owner or "").partition(".")
    if agent == "main":
        return "main"
    if UUID_RE.match(sess) and agent:
        return "agent"
    return "lane"


def unowned_row(top, owner, loose):
    """The unowned-staged log row: v37 fields plus v39 kind and sample."""
    rel = [claims.rel_in(p, top) for p in loose]
    return {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": "unowned-staged",
            "owner": owner, "kind": owner_kind(owner), "count": len(loose),
            "first": rel[0], "sample": rel[:UNOWNED_SAMPLE]}


def check_claims(top, commit_args, owner, lister=None, now=None):
    paths = commit_paths(top, commit_args, lister)
    hits = claims.foreign_claims(paths, owner, now)
    if hits:
        raise LockRefused(f"GITLOCK: {claims.rel_in(hits[0][0], top)} is claimed by another "
                          "live agent; unstage it "
                          "(git restore --staged <path>) or wait for that agent")
    check_merge_sweep(top, paths, owner, lister)
    return paths


def check_merge_sweep(top, paths, owner, lister=None):
    """v17 (GITLOCK-SWEEP fix item 2): during a merge conclusion (.git/MERGE_HEAD
    exists) refuse a commit path that is neither in the merge diff
    (`git diff --name-only HEAD MERGE_HEAD`) nor claimed by owner - an edit
    the claims hook could not see, staged by another agent into the shared
    index. Separable from check_claims: drop this call to ship without it."""
    t = claims.tree_of(top)
    if t is None or not (Path(t[1]) / "MERGE_HEAD").is_file():
        return
    lister = lister or (lambda *a: _git_out(top, *a))
    diff = lister("diff", "--name-only", "HEAD", "MERGE_HEAD")
    merged = {claims.norm(Path(top) / r) for r in diff}
    doc = claims.owners(t[2]).get(owner or "") or {}
    mine = set(doc.get("paths") or {}) if isinstance(doc.get("paths"), dict) else set()
    for p in paths:
        n = claims.norm(p)
        if n in merged or n in mine or claims.exempt(claims.rel_in(p, top)):
            continue
        raise LockRefused(f"GITLOCK: {claims.rel_in(p, top)} was staged by someone else "
                          "during your merge (not in "
                          "the merge diff, not claimed by --owner); unstage it (git restore "
                          "--staged <path>) or claim it by editing it yourself")


# ---------------------------------------------------------------- index snapshot (v37)

def _stage_map(top, index_file=None):
    """{path: ((mode, sha, stage), ...)} from `git ls-files -s` of an index."""
    env = dict(os.environ)
    env.pop("GIT_INDEX_FILE", None)
    if index_file is not None:
        env["GIT_INDEX_FILE"] = str(index_file)
    git = os.environ.get("FLEET_GIT") or "git"
    r = subprocess.run([git, "-C", str(top), "ls-files", "-s", "-z"], capture_output=True,
                       check=False, timeout=120, env=env, creationflags=_NO_WINDOW)
    if r.returncode != 0:
        return None
    out = {}
    for rec in r.stdout.split(b"\0"):
        if not rec:
            continue
        head, _, path = rec.partition(b"\t")
        mode, sha, stage = head.decode("ascii", "replace").split()
        key = path.decode("utf-8", "surrogateescape")
        out[key] = tuple(sorted((*out.get(key, ()), (mode, sha, stage))))
    return out


def snapshot_index(gitdir, clock=time.time, sleep=time.sleep):
    """Copy <gitdir>/index to a private file (v37, RC FIX 2026-12-07). The
    claim check and `git commit` both read the copy (GIT_INDEX_FILE), so
    the commit records exactly the set the check saw; a `git add` another
    agent runs meanwhile lands in the real index only. None = no index yet."""
    real = Path(gitdir) / "index"
    if not real.is_file():
        return None
    copy = Path(gitdir) / f"{SNAP_PREFIX}{os.getpid()}"
    begin = clock()
    while True:
        try:
            data = real.read_bytes()
            copy.write_bytes(data)
            return copy
        except OSError:
            if clock() - begin >= 10.0:
                raise LockRefused("GITLOCK: could not snapshot the index; "
                                  "not running git") from None
            sleep(0.2)


@contextlib.contextmanager
def _index_env(copy):
    old = os.environ.get("GIT_INDEX_FILE")
    if copy is not None:
        os.environ["GIT_INDEX_FILE"] = str(copy)
    try:
        yield
    finally:
        if copy is not None:
            if old is None:
                os.environ.pop("GIT_INDEX_FILE", None)
            else:
                os.environ["GIT_INDEX_FILE"] = old


def sync_index(top, gitdir, before, copy, sleep=time.sleep):
    """After the commit ran on the copy: carry each entry the commit changed
    into the real index when the real entry is still what the snapshot held;
    an entry another agent restaged meanwhile is left as they staged it (it
    stays staged against the new HEAD). Returns (synced, kept) path lists."""
    after = _stage_map(top, copy)
    if before is None or after is None:
        return [], []
    changed = [p for p in set(before) | set(after) if before.get(p) != after.get(p)]
    if not changed:
        return [], []
    git = os.environ.get("FLEET_GIT") or "git"
    env = dict(os.environ)
    env.pop("GIT_INDEX_FILE", None)
    for _ in range(SYNC_TRIES):
        now = _stage_map(top)
        if now is None:
            break
        synced = [p for p in changed if now.get(p) == before.get(p)]
        kept = sorted(p for p in changed if now.get(p) != before.get(p))
        lines = []
        for p in synced:
            for _mode, _sha, stage in now.get(p, ()):
                if stage != "0":
                    lines.append(f"0 {'0' * 40} {stage}\t{p}")
            ents = after.get(p)
            if ents:
                lines += [f"{m} {s} {st}\t{p}" for m, s, st in ents]
            else:
                lines.append(f"0 {'0' * 40}\t{p}")
        if not lines:
            return [], kept
        r = subprocess.run([git, "-C", str(top), "update-index", "--index-info"],
                           input=("\n".join(lines) + "\n").encode("utf-8", "surrogateescape"),
                           capture_output=True, check=False, timeout=120, env=env,
                           creationflags=_NO_WINDOW)
        if r.returncode == 0:
            return sorted(synced), kept
        sleep(0.25)
    _say("GITLOCK: the commit landed but the real index could not be updated (index.lock "
         "busy); run `git status` and `git reset -q` the committed paths if they show staged")
    return [], sorted(changed)


def committed_paths(top, base, lister=None):
    """Paths the new HEAD changed against the HEAD before the commit."""
    lister = lister or (lambda *a: _git_out(top, *a))
    return list(lister("diff", "--name-only", base, "HEAD"))


def check_owner(owner, env=None):
    """v37 (RC FIX 2026-12-05 item 2): --owner must have the claim-owner shape
    <session_id>.<agent_id> (or .main); one naming another session than this
    process's CLAUDE_CODE_SESSION_ID is reported, not refused (a /clear can
    leave a stale variable). None stays allowed: every live claim is foreign."""
    if owner is None:
        return None
    if not OWNER_RE.match(owner):
        raise LockRefused(f"GITLOCK: --owner {owner[:80]!r} is not an owner id "
                          "(<session_id>.<agent_id> "
                          "or <session_id>.main, letters digits _ -)")
    env = os.environ if env is None else env
    sess = claims._SAFE.sub("", str(env.get(ENV_SESSION) or ""))[:64]
    if sess and owner.split(".", 1)[0] != sess:
        _say("gitlock: --owner names another session than this process's; use your own id")
        return "foreign-session"
    return None


def claim_new_staged(top, owner, before, now=None):
    """v37: after a cherry-pick through `run`, claim for owner each index
    entry the cherry-pick changed, so a later commit check sees them as
    owner's (RC FIX 2026-12-05 item 1, RC FIX 2026-12-07 sec 4 c)."""
    t = claims.tree_of(top)
    after = _stage_map(top)
    if t is None or not owner or before is None or after is None:
        return []
    got = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    for p in got:
        claims.claim(t[2], owner, Path(top) / p, now)
    return got


# ---------------------------------------------------------------- identity (v13)

def _git_var(top, name):
    git = os.environ.get("FLEET_GIT") or "git"
    try:
        r = subprocess.run([git, "-C", str(top), "var", name], capture_output=True, text=True,
                           timeout=30, creationflags=_NO_WINDOW, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _ident_parts(ident):
    """(name, address) from `Name <address> <time> <tz>` or `Name <address>`."""
    m = re.match(r"^(.*?)\s*<([^>]*)>", ident or "")
    return (m.group(1), m.group(2)) if m else (ident or "", "")


def check_identity(top, commit_args, var=None, idents=None):
    """Refuse a commit whose author or committer is a Claude or bot identity."""
    var = var or (lambda name: _git_var(top, name))
    idents = identity.operator_idents(top) if idents is None else idents
    seen = []
    for role, name in (("author", "GIT_AUTHOR_IDENT"), ("committer", "GIT_COMMITTER_IDENT")):
        v = var(name)
        if v:
            seen.append((role, v))
    for k, a in enumerate(commit_args):
        if a.startswith("--author="):
            seen.append(("author", a.split("=", 1)[1]))
        elif a == "--author" and k + 1 < len(commit_args):
            seen.append(("author", commit_args[k + 1]))
    for role, v in seen:
        n, addr = _ident_parts(v)
        if identity.is_ai_or_bot(n) or identity.is_ai_or_bot(addr):
            if identity.is_operator(n, addr, idents):
                continue
            raise LockRefused(f"GITLOCK: the commit {role} is a Claude or bot identity; commit as "
                              "the operator (FLEET-COMMON 17)")


# ---------------------------------------------------------------- CLI

def parse(argv):
    if "--" not in argv:
        raise LockRefused("GITLOCK: usage: run [--owner O] [--timeout S] -- "
                          "git commit|push|merge|reset|revert|cherry-pick ...")
    k = argv.index("--")
    opts, cmd = argv[:k], argv[k + 1:]
    owner, timeout = os.environ.get(claims.ENV_OWNER) or None, WAIT_S
    i = 0
    while i < len(opts):
        if opts[i] == "--owner" and i + 1 < len(opts):
            owner, i = opts[i + 1], i + 2
        elif opts[i].startswith("--owner="):
            owner, i = opts[i].split("=", 1)[1], i + 1
        elif opts[i] == "--timeout" and i + 1 < len(opts):
            timeout, i = float(opts[i + 1]), i + 2
        else:
            raise LockRefused(f"GITLOCK: unknown option {opts[i]}")
    g = claims._git_verb(cmd)
    if g is not None and g[0] in REWRITE_VERBS:
        raise LockRefused(f"GITLOCK: git {g[0]} rewrites history; a rewrite runs only on MAIN's "
                          "ORDER through fleet_rewrite.py (FLEET-COMMON 17)")
    if g is None or g[0] not in VERBS + LOCK_ONLY_VERBS:
        raise LockRefused("GITLOCK: the command must be git commit or git push "
                          "(or merge / reset / revert / cherry-pick, lock only)")
    return owner, timeout, cmd, g


def run(argv, cwd=None, runner=None, **kw):
    cwd = Path(cwd or os.getcwd())
    owner, timeout, cmd, (verb, args, cdir) = parse(argv)
    check_owner(owner)
    where = (cwd / cdir) if cdir and not Path(cdir).is_absolute() else Path(cdir or cwd)
    runner = runner or (lambda c: subprocess.run(c, cwd=str(cwd), check=False, **quiet_inherit()).returncode)
    with git_lock(where, owner, verb, timeout=timeout, **kw):
        clear_index_lock(where)
        if verb == "cherry-pick":
            top = tree(where)[0]
            before = _stage_map(top) if owner else None
            rc = runner(cmd)
            claim_new_staged(top, owner, before)
            return rc
        if verb != "commit":
            return runner(cmd)
        top, gitdir, main = tree(where)
        copy = snapshot_index(gitdir)
        try:
            before = _stage_map(top, copy) if copy is not None else None
            with _index_env(copy):
                checked = check_claims(top, args, owner) or []
                check_identity(top, args)
                loose = unowned_staged(top, checked, owner)
                if loose:
                    first = claims.rel_in(loose[0], top)
                    _say(f"gitlock: {len(loose)} commit path(s) not claimed by --owner "
                         f"(first: {first}); "
                         "commit with a pathspec or `git add` your own files by name")
                    _log(main, unowned_row(top, owner, loose))
                head0 = _git_out(top, "rev-parse", "HEAD")
                rc = runner(cmd)
            if copy is not None:
                kept = sync_index(top, gitdir, before, copy)[1]
                if kept:
                    _say(f"gitlock: {len(kept)} path(s) were restaged by someone else during the "
                         "commit "
                         f"and stay staged (first: {kept[0]})")
            if rc == 0 and head0 and _git_out(top, "rev-parse", "HEAD") != head0:
                want = {claims.norm(p) for p in checked}
                extra = [r for r in committed_paths(top, head0[0])
                         if claims.norm(Path(top) / r) not in want]
                if extra:
                    _say(f"GITLOCK WARNING: the commit recorded {len(extra)} path(s) the claim "
                         "check did not "
                         f"see (first: {extra[0]}); read back with git show --name-only HEAD")
                    _log(main, {"at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                "event": "commit-extra-paths", "owner": owner,
                                "count": len(extra), "first": extra[0]})
            return rc
        finally:
            if copy is not None:
                with contextlib.suppress(OSError):
                    copy.unlink()
                with contextlib.suppress(OSError):
                    Path(str(copy) + ".lock").unlink()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv[:1] == ["run"]:
            return run(argv[1:])
        if argv[:1] == ["status"]:
            p = lock_path(argv[1] if len(argv) > 1 else os.getcwd())
            raw = _raw(p)
            print("free" if raw is None else "held " + raw.decode("ascii", "replace"))
            return 0
    except LockRefused as exc:
        _say(str(exc))
        return 3
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
