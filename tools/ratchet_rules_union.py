"""Lint a lane's touched files with every rule the isolated ruff ratchet tests hold, and report what is NEW.

Why (S144-Q-238): about 140 tests under tests/ each run ``ruff check --isolated --select <rules>`` over the tree
and hold a rule family at zero (or at a baseline). A lane cycle runs only the tests covering what it touched, so a
lane commit that adds, say, a PT012 or SIM300 finding stays red until a whole suite runs. S144-Q-237 found six
such findings that had sat on lane/queue for several cycles.

This helper reads the rule selections out of those ratchet tests with the AST (never a hand-kept list, so a new
ratchet joins the union by existing), groups them by the flags that change what ruff reports (``--preview``,
``--line-length``, ``--ignore``), runs one ruff pass per group over each file, and compares against the same
file at the merge base of ``--base`` and HEAD. Only a rule whose count in a file went UP is reported, so a
finding a ratchet baselines on the base does not reappear. Each finding names the ratchet test files holding
its rule: run those to confirm.

It is a superset check. The union applies every rule to every file, while a ratchet may scope a rule to tests/
or exclude a path, so a reported finding can be one no ratchet would fail on; the named holder settles it.
Rule selections a ratchet builds at runtime in a shape the reader does not resolve are listed by
``--list-rules`` and fail tests/test_ratchet_rules_union_s144q238.py.

Usage:
  python tools/ratchet_rules_union.py                 changed .py files vs the merge base with main
  python tools/ratchet_rules_union.py <path> ...      those files only
  python tools/ratchet_rules_union.py --base <ref>    another base ref
  python tools/ratchet_rules_union.py --all           every finding, not only the net-new ones
  python tools/ratchet_rules_union.py --list-rules    the union, by group, with holders
Exit 0 = nothing new, 1 = net-new findings, 2 = usage or tool error.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET_VERSION = "py39"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_TOKEN = re.compile(r"^[A-Z]{1,5}[0-9]{0,4}$")
_GIT_SCOPE_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")


@dataclass(frozen=True)
class Group:
    """The ruff flags a ratchet passes that change which findings a rule reports."""

    preview: bool
    line_length: int | None
    ignore: tuple[str, ...]


@dataclass(frozen=True)
class Finding:
    path: str
    row: int
    col: int
    code: str
    message: str
    holders: tuple[str, ...] = ()


@dataclass
class Table:
    """Rule union read from the ratchet tests: group -> rule -> ratchet files holding it."""

    groups: dict[Group, dict[str, set[str]]] = field(default_factory=dict)
    unresolved: list[str] = field(default_factory=list)

    def holders(self, code: str) -> tuple[str, ...]:
        """Ratchet files holding CODE exactly; failing that, holding a prefix of it (``B`` for ``B006``)."""
        exact: set[str] = set()
        prefixed: set[str] = set()
        for rules in self.groups.values():
            for rule, files in rules.items():
                if rule == code:
                    exact.update(files)
                elif code.startswith(rule) and not code[len(rule)].isalpha():
                    prefixed.update(files)
        return tuple(sorted(exact or prefixed))


def _run(cmd: list[str], cwd: Path, stdin: str | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in _GIT_SCOPE_VARS}
    return subprocess.run(cmd, cwd=cwd, input=stdin, capture_output=True, text=True, encoding="utf-8",
                          timeout=300, check=False, env=env, creationflags=_NO_WINDOW)


@lru_cache(maxsize=1)
def _rule_index() -> tuple[frozenset[str], frozenset[str]]:
    proc = _run([sys.executable, "-m", "ruff", "rule", "--all", "--output-format", "json"], ROOT)
    if proc.returncode != 0:
        raise RuntimeError(f"ruff rule --all failed: {proc.stderr.strip()}")
    # ruff 0.17 lists a few rules with "code": null (pytest-fixture-autouse, unnecessary-regular-expression-compile
    # in 0.17.2); one None in the set crashed _is_rule's startswith scan (S144-Q-240).
    rows = [r for r in json.loads(proc.stdout) if isinstance(r.get("code"), str) and r["code"]]
    return (frozenset(r["code"] for r in rows), frozenset(r["code"] for r in rows if r.get("preview")))


def known_codes() -> frozenset[str]:
    return _rule_index()[0]


def _is_rule(token: str, codes: frozenset[str]) -> bool:
    return bool(_TOKEN.match(token)) and any(code.startswith(token) for code in codes)


def _strings(node: ast.AST | None, env: dict[str, list[str]]) -> list[str] | None:
    """The comma-split string values NODE evaluates to, or None when the reader cannot tell."""
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [part.strip() for part in node.value.split(",") if part.strip()]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        out: list[str] = []
        for elt in node.elts:
            got = _strings(elt, env)
            if got is None:
                return None
            out.extend(got)
        return out
    if isinstance(node, ast.Dict):
        return _strings(ast.Tuple(elts=[k for k in node.keys if k is not None]), env)
    if isinstance(node, ast.Name):
        return env.get(node.id)
    if isinstance(node, ast.Call) and node.args:
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "join":
            return _strings(node.args[0], env)
        if isinstance(func, ast.Name) and func.id in ("tuple", "list", "set", "frozenset", "sorted"):
            return _strings(node.args[0], env)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.BitOr)):
        left, right = _strings(node.left, env), _strings(node.right, env)
        return None if left is None or right is None else left + right
    return None


def _assignments(tree: ast.Module) -> dict[str, list[str]]:
    env: dict[str, list[str]] = {}
    for _ in range(2):  # a second pass resolves names assigned from names defined later in the walk
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                targets, value = [node.target], node.value
            else:
                continue
            got = _strings(value, env)
            if got is None:
                continue
            for target in targets:
                if isinstance(target, ast.Name):
                    merged = env.setdefault(target.id, [])
                    merged.extend(s for s in got if s not in merged)
    return env


_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _params(fn: ast.AST) -> list[str]:
    return [a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs]


def _owners(tree: ast.Module) -> dict[int, ast.AST]:
    """Node id -> the innermost function containing it (ast.walk visits an outer def before its inner ones)."""
    owner: dict[int, ast.AST] = {}
    for fn in ast.walk(tree):
        if isinstance(fn, _FUNCS):
            for inner in ast.walk(fn):
                if inner is not fn:
                    owner[id(inner)] = fn
    return owner


def _probe_names(fn: ast.AST | None) -> set[str]:
    """Names bound once per probe: loop and comprehension targets in FN, and a pytest test function's parameters.

    A ``--select`` taking one of these is a ratchet's per-rule probe (does ruff still report this rule on a
    known-bad snippet), not a scan of the tree, so it adds nothing to the union.
    """
    if fn is None:
        return set()
    names = set(_params(fn)) if fn.name.startswith("test") else set()
    for node in ast.walk(fn):
        if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            names.update(t.id for t in ast.walk(node.target) if isinstance(t, ast.Name))
    return names


def _scope_env(env: dict[str, list[str]], fn: ast.AST | None,
               values: dict[tuple[int, str], list[str]]) -> dict[str, list[str]]:
    """ENV as seen inside FN: its parameters take the values its callers pass, never a same-named global."""
    if fn is None:
        return env
    local = dict(env)
    for param in _params(fn):
        local.pop(param, None)
        if (id(fn), param) in values:
            local[param] = values[(id(fn), param)]
    return local


def _param_values(tree: ast.Module, env: dict[str, list[str]],
                  owner: dict[int, ast.AST]) -> dict[tuple[int, str], list[str]]:
    """For each (id of a function, parameter name), the strings the calls of that function pass.

    Followed through helper chains (``_counts(rules)`` calling ``_ruff(rules, ...)``) to a fixpoint. A call
    passing a value the reader cannot resolve (a ratchet's probe call passes its parametrize argument) is skipped;
    the key is absent only when no call resolves, and the caller reports that as unresolved.
    """
    defs = {node.name: node for node in ast.walk(tree) if isinstance(node, _FUNCS)}
    calls = [c for c in ast.walk(tree) if isinstance(c, ast.Call)]
    out: dict[tuple[int, str], list[str]] = {}
    for _ in range(6):
        changed = False
        for call in calls:
            name = call.func.id if isinstance(call.func, ast.Name) else (
                call.func.attr if isinstance(call.func, ast.Attribute) else None)
            fn = defs.get(name or "")
            if fn is None:
                continue
            local = _scope_env(env, owner.get(id(call)), out)
            passed: dict[str, ast.AST] = dict(zip([a.arg for a in fn.args.posonlyargs + fn.args.args], call.args))
            passed.update({kw.arg: kw.value for kw in call.keywords if kw.arg})
            for param, value in passed.items():
                bucket = out.setdefault((id(fn), param), [])
                for item in _strings(value, local) or []:
                    if item not in bucket:
                        bucket.append(item)
                        changed = True
        if not changed:
            break
    return {k: v for k, v in out.items() if v}


def _flags(elts: list[ast.expr], env: dict[str, list[str]]) -> tuple[bool, int | None, list[str]]:
    preview, line_length, ignore = False, None, []
    for i, elt in enumerate(elts):
        if not (isinstance(elt, ast.Constant) and isinstance(elt.value, str)):
            continue
        nxt = elts[i + 1] if i + 1 < len(elts) else None
        if elt.value == "--preview":
            preview = True
        elif elt.value == "--line-length":
            got = _strings(nxt, env) or []
            if got and got[0].isdigit():
                line_length = int(got[0])
        elif elt.value.startswith("--line-length="):
            line_length = int(elt.value.split("=", 1)[1])
        elif elt.value == "--ignore":
            ignore.extend(_strings(nxt, env) or [])
        elif elt.value.startswith("--ignore="):
            ignore.extend(p for p in elt.value.split("=", 1)[1].split(",") if p)
    return preview, line_length, ignore


def _is_isolated_list(node: ast.AST) -> bool:
    return isinstance(node, (ast.List, ast.Tuple)) and any(
        isinstance(e, ast.Constant) and e.value == "--isolated" for e in node.elts)


def _merged_flags(lists: list[ast.AST], env: dict[str, list[str]]) -> tuple[bool, int | None, list[str]]:
    """The OR of --preview, the first --line-length and the union of --ignore over LISTS."""
    preview, line_length, ignore = False, None, []
    for node in lists:
        p, length, ign = _flags(node.elts, env)
        preview = preview or p
        line_length = line_length if line_length is not None else length
        ignore.extend(ign)
    return preview, line_length, ignore


def _call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    return call.func.attr if isinstance(call.func, ast.Attribute) else None


def _helper_isolated_lists(node: ast.AST, parents: dict[int, ast.AST],
                           defs: dict[str, ast.AST]) -> list[ast.AST]:
    """The isolated command lists of the in-file helper NODE is passed to, or [] when there is none to follow.

    NODE must be a direct argument of the call (positional or keyword). A helper holding no isolated list itself
    is followed through the in-file functions it calls (``_scan(args)`` calling ``_ruff([*args, ...])``).
    """
    parent = parents.get(id(node))
    if isinstance(parent, ast.keyword):
        parent = parents.get(id(parent))
    if not isinstance(parent, ast.Call) or node is parent.func:
        return []
    fn = defs.get(_call_name(parent) or "")
    seen: set[int] = set()
    frontier = [fn] if fn is not None else []
    while frontier:
        lists: list[ast.AST] = []
        callees: list[ast.AST] = []
        for current in frontier:
            if id(current) in seen:
                continue
            seen.add(id(current))
            lists.extend(n for n in ast.walk(current) if _is_isolated_list(n))
            callees.extend(defs[name] for c in ast.walk(current) if isinstance(c, ast.Call)
                           for name in [_call_name(c)] if name in defs)
        if lists:
            return lists
        frontier = callees
    return []


def extract_source(source: str, codes: frozenset[str]) -> tuple[list[tuple[Group, set[str]]], list[str]]:
    """Every ``--select`` in a ratchet test's source, as (group, rules), plus the ones it cannot resolve.

    A select outside an isolated command list takes the flags of the in-file helper it is passed to (S144-Q-240
    (c)); only when there is no helper to follow does it take the file-wide OR / union of every isolated list.
    """
    tree = ast.parse(source)
    isolated = [n for n in ast.walk(tree) if _is_isolated_list(n)]
    if not isolated:
        return [], []
    env = _assignments(tree)
    owner = _owners(tree)
    params = _param_values(tree, env, owner)
    parents = {id(child): parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    defs = {node.name: node for node in ast.walk(tree) if isinstance(node, _FUNCS)}
    file_flags = _merged_flags(isolated, env)
    occurrences: list[tuple[Group, set[str]]] = []
    unresolved: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.List, ast.Tuple)):
            continue
        for i, elt in enumerate(node.elts):
            if not (isinstance(elt, ast.Constant) and isinstance(elt.value, str)):
                continue
            if elt.value == "--select":
                arg = node.elts[i + 1] if i + 1 < len(node.elts) else None
                scope = owner.get(id(node))
                if isinstance(arg, ast.Name) and arg.id in _probe_names(scope):
                    continue
                got = _strings(arg, _scope_env(env, scope, params))
            elif elt.value.startswith("--select="):
                got = _strings(ast.Constant(elt.value.split("=", 1)[1]), env)
            else:
                continue
            rules = {t for t in (got or []) if _is_rule(t, codes)}
            if not rules:
                unresolved.append(f"line {elt.lineno}: {ast.unparse(node)[:120]}")
                continue
            own_preview, own_length, own_ignore = _flags(node.elts, env)
            if _is_isolated_list(node):
                group = Group(own_preview, own_length, tuple(sorted(set(own_ignore))))
            else:
                helper = _helper_isolated_lists(node, parents, defs)
                outer_preview, outer_length, outer_ignore = (
                    _merged_flags(helper, env) if helper else file_flags)
                group = Group(own_preview or outer_preview, own_length if own_length is not None else outer_length,
                              tuple(sorted(set(own_ignore) | set(outer_ignore))))
            occurrences.append((group, rules))
    return occurrences, unresolved


def ratchet_files(root: Path) -> list[Path]:
    """Test files under tests/ (top level, where every ruff ratchet lives) that build an isolated ruff command."""
    out = []
    for path in sorted((root / "tests").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if '"--isolated"' in text or "'--isolated'" in text:
            out.append(path)
    return out


def collect(root: Path = ROOT, codes: frozenset[str] | None = None) -> Table:
    codes = known_codes() if codes is None else codes
    table = Table()
    for path in ratchet_files(root):
        rel = path.relative_to(root).as_posix()
        occurrences, unresolved = extract_source(path.read_text(encoding="utf-8"), codes)
        table.unresolved.extend(f"{rel} {u}" for u in unresolved)
        for group, rules in occurrences:
            bucket = table.groups.setdefault(group, {})
            for rule in rules:
                bucket.setdefault(rule, set()).add(rel)
    return table


def preview_only_rules(table: Table) -> set[str]:
    """Rules ruff marks preview that the union holds only under --preview."""
    preview_codes = _rule_index()[1]
    held_stable = {r for g, rules in table.groups.items() if not g.preview for r in rules}
    return {r for g, rules in table.groups.items() if g.preview for r in rules
            if r in preview_codes and r not in held_stable}


_INERT_SELECTION = re.compile(r"Selection `([^`]+)` has no effect")


def inert_rules(warnings: set[str]) -> set[str]:
    """Rules ruff's WARNINGS say it selected but ran as no-ops (a preview rule selected without --preview)."""
    return {m.group(1) for line in warnings for m in [_INERT_SELECTION.search(line)] if m}


def lint_source(source: str, filename: str, table: Table, root: Path = ROOT,
                warnings: set[str] | None = None) -> list[Finding]:
    """Every finding of the union over SOURCE, linted as FILENAME (repo-relative), one ruff pass per group.

    Each ``warning:`` line ruff prints on stderr is added to WARNINGS when given (S144-Q-240 (a)): a rule ruff
    reports as having no effect fires nothing, so a clean result says nothing about it.
    """
    seen: dict[tuple[int, int, str], Finding] = {}
    for group, rules in sorted(table.groups.items(), key=lambda kv: repr(kv[0])):
        cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", TARGET_VERSION,
               "--no-fix", "--no-cache", "--output-format", "json", "--select", ",".join(sorted(rules))]
        if group.preview:
            cmd.append("--preview")
        if group.line_length is not None:
            cmd += ["--line-length", str(group.line_length)]
        if group.ignore:
            cmd += ["--ignore", ",".join(group.ignore)]
        cmd += ["--stdin-filename", filename, "-"]
        proc = _run(cmd, root, stdin=source)
        if proc.returncode not in (0, 1):
            raise RuntimeError(f"ruff failed on {filename}: {proc.stderr.strip()}")
        if warnings is not None:
            warnings.update(line.strip() for line in (proc.stderr or "").splitlines()
                            if line.strip().lower().startswith("warning:"))
        for row in json.loads(proc.stdout or "[]"):
            code = row.get("code") or "invalid-syntax"
            loc = row.get("location") or {}
            key = (loc.get("row", 0), loc.get("column", 0), code)
            seen.setdefault(key, Finding(filename, key[0], key[1], code, row.get("message", ""),
                                         table.holders(code)))
    return sorted(seen.values(), key=lambda f: (f.row, f.col, f.code))


def net_new(current: str, base: str, filename: str, table: Table, root: Path = ROOT,
            warnings: set[str] | None = None) -> list[Finding]:
    """Findings of every rule whose count in FILENAME rose from BASE to CURRENT."""
    now = lint_source(current, filename, table, root, warnings)
    before = Counter(f.code for f in lint_source(base, filename, table, root)) if base else Counter()
    risen = {code for code, n in Counter(f.code for f in now).items() if n > before[code]}
    return [f for f in now if f.code in risen]


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return _run(["git", *args], repo)


def _merge_base(repo: Path, base: str) -> str:
    proc = _git(repo, "merge-base", base, "HEAD")
    if proc.returncode != 0:
        raise ValueError(f"cannot resolve the merge base of {base!r} and HEAD: {proc.stderr.strip()}")
    return proc.stdout.strip()


def changed_files(repo: Path, base_sha: str) -> list[str]:
    tracked = _git(repo, "diff", "--name-only", "--diff-filter=d", base_sha, "--").stdout.split("\n")
    untracked = _git(repo, "ls-files", "--others", "--exclude-standard").stdout.split("\n")
    names = {n.strip() for n in tracked + untracked if n.strip().endswith(".py")}
    return sorted(n for n in names if (repo / n).is_file())


def _base_text(repo: Path, base_sha: str, rel: str) -> str:
    proc = _git(repo, "show", f"{base_sha}:{rel}")
    return proc.stdout if proc.returncode == 0 else ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("paths", nargs="*", help="repo-relative files (default: changed .py files vs the base)")
    parser.add_argument("--base", default="main", help="base ref; compared at its merge base with HEAD")
    parser.add_argument("--repo", default=str(ROOT), help="checkout to lint (rules always come from this tree)")
    parser.add_argument("--all", action="store_true", help="report every finding, not only the net-new ones")
    parser.add_argument("--list-rules", action="store_true", help="print the rule union and exit")
    args = parser.parse_args(argv)
    try:
        table = collect(ROOT)
    except RuntimeError as exc:
        print(f"ratchet-rules: {exc}", file=sys.stderr)
        return 2
    if args.list_rules:
        for group, rules in sorted(table.groups.items(), key=lambda kv: repr(kv[0])):
            print(f"{group}: {','.join(sorted(rules))}")
        for item in table.unresolved:
            print(f"UNRESOLVED {item}")
        return 0
    repo = Path(args.repo).resolve()
    try:
        base_sha = _merge_base(repo, args.base)
    except ValueError as exc:
        print(f"ratchet-rules: {exc}", file=sys.stderr)
        return 2
    paths = [p.replace("\\", "/") for p in args.paths] or changed_files(repo, base_sha)
    findings: list[Finding] = []
    warnings: set[str] = set()
    try:
        for rel in paths:
            target = repo / rel
            if not target.is_file():
                print(f"ratchet-rules: no such file {rel}", file=sys.stderr)
                return 2
            current = target.read_text(encoding="utf-8")
            if args.all:
                findings.extend(lint_source(current, rel, table, repo, warnings))
            else:
                findings.extend(net_new(current, _base_text(repo, base_sha, rel), rel, table, repo, warnings))
    except RuntimeError as exc:
        print(f"ratchet-rules: {exc}", file=sys.stderr)
        return 2
    for line in sorted(warnings):
        print(f"ratchet-rules: ruff {line}", file=sys.stderr)
    inert = sorted(inert_rules(warnings))
    if inert:
        # The ratchets holding these rules run the same ruff, so they are blind too; a clean result is not a pass.
        print(f"ratchet-rules: ruff ran {len(inert)} selected rule(s) as no-ops: {','.join(inert)} "
              f"(is the running ruff the CI pin? see tests/test_running_ruff_is_the_ci_pin_s144q239.py)",
              file=sys.stderr)
    for f in findings:
        print(f"{f.path}:{f.row}:{f.col}: {f.code} {f.message} (held by {', '.join(f.holders) or 'no ratchet'})")
    holders = sorted({h for f in findings for h in f.holders})
    if holders:
        # The union is a superset (a ratchet may scope its rule to some paths); the holders settle each finding.
        print(f"confirm: python -m pytest {' '.join(holders)} -q")
    kind = "finding(s)" if args.all else "net-new finding(s)"
    rule_count = len({r for rules in table.groups.values() for r in rules})
    holder_count = len({h for rules in table.groups.values() for files in rules.values() for h in files})
    print(f"ratchet-rules: {len(findings)} {kind} in {len({f.path for f in findings})} of {len(paths)} file(s); "
          f"{rule_count} rules from {holder_count} ratchet test files")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
