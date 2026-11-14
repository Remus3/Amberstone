"""S144-P-918 - what the prose in ``.gitattributes`` says is pinned against the tree it describes.

``.gitattributes`` is a public, outsider-read file and half of it is comments: the reasons for each EOL pin, the
tests that guard them and a "DELIBERATELY NOT PINNED" block that tells a maintainer not to finish the job. The rules
are guarded (``tests/test_text_line_endings.py``, ``tests/test_githooks_eol_lf.py``, the post-mortem launcher test);
the PROSE was not, and it had drifted. Measured 2026-11-14 over ``git ls-files``: 14 tracked ``.bat`` and 13 tracked
``.cmd`` while the block said "The 15 tracked .bat ... the 12 .cmd are CRLF". Both counts were wrong, and "CRLF" was
true only of a Windows working tree under ``core.autocrlf=true``: every ``.bat`` / ``.cmd`` blob in the index is LF
(``git ls-files --eol`` reports ``i/lf``, S144-P-899 pins it).

Pinned here, each claim read from the file itself:
  * every repo path the comments cite exists and is tracked (a cited glob matches a tracked file); a cited
    ``module.symbol`` names a def in that module;
  * every ``tests/...`` file the comments name as a guard exists and itself mentions ``.gitattributes`` (so the cite
    points at a test about this file, not a namesake);
  * a ``<N> [tracked] .bat`` / ``.cmd`` count, if the prose carries one, equals ``git ls-files``; the block calls the
    ``.bat`` / ``.cmd`` blobs LF, and the index agrees;
  * the "warns at <N> pct" claim equals ``tools/drift_guard.py`` ``BUDGET_WARN_PCT``, and the two budgeted docs it names
    both carry a ``*_MAX`` in ``tests/test_doc_size_budget.py``;
  * the scraped-HTML rule's claim that the tree is gone from the repo: no tracked ``data/meta_build`` ``.html``.

Blind spot: prose that cites a path in a form the token reader does not see (a path with no directory part, a path
split over two comment lines) is not checked; ``test_reader_is_live`` pins what the reader does see.
"""
from __future__ import annotations

import ast
import re
import subprocess

from tests._repo_walk import REPO_ROOT

_ATTR = REPO_ROOT / ".gitattributes"
_CITE_DIRS = ("tests", "tools", "dashboard", "ops", ".github", "core", "scripts")
_TOKEN = re.compile(r"(?<![\w/.-])((?:" + "|".join(re.escape(d) for d in _CITE_DIRS) + r")/[\w./*-]*[\w*])")
_FILE_EXT = (".py", ".vbs", ".in", ".md", ".ps1", ".json", ".txt", ".yml", ".html")


def _comment_text(raw: str) -> str:
    return "\n".join(
        line.lstrip()[1:] for line in raw.replace("\r\n", "\n").split("\n") if line.lstrip().startswith("#")
    )


def _tracked(*extra: str) -> set[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z", *extra], cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    return {p for p in out.split("\0") if p}


def _cites(comments: str) -> list[str]:
    """Repo-path-looking tokens in the comments, trailing sentence dots dropped."""
    return sorted({m.group(1).rstrip(".") for m in _TOKEN.finditer(comments)})


def _split_symbol(token: str) -> tuple[str, str | None]:
    """`dashboard/_static.compute_asset_hash` -> (`dashboard/_static.py`, symbol); a file path -> (path, None)."""
    if token.endswith(_FILE_EXT) or "*" in token:
        return token, None
    stem, _, symbol = token.rpartition(".")
    return (stem + ".py", symbol) if stem and "/" in stem else (token, None)


def _count_claims(comments: str) -> list[tuple[int, str]]:
    return [(int(m.group(1)), m.group(2)) for m in re.finditer(r"\b(\d+)\s+(?:tracked\s+)?(\.bat|\.cmd)\b", comments)]


def _int_const(path: str, name: str) -> float:
    tree = ast.parse((REPO_ROOT / path).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return float(ast.literal_eval(node.value))
    raise AssertionError(f"{path} defines no {name}")


def _comments() -> str:
    comments = _comment_text(_ATTR.read_bytes().decode("utf-8"))
    assert comments.strip(), ".gitattributes carries no comments - the reader is blind"
    return comments


def test_every_cited_repo_path_exists_and_is_tracked():
    # --others --exclude-standard: this very file is cited and is untracked until the commit that adds it lands.
    tracked = _tracked("--cached", "--others", "--exclude-standard")
    cites = _cites(_comments())
    assert len(cites) >= 8, f"the reader found only {cites}"
    problems: list[str] = []
    for token in cites:
        path, symbol = _split_symbol(token)
        if "*" in path:
            if not any(t for t in tracked if _glob_match(path, t)):
                problems.append(f"{token}: the glob matches no tracked file")
        elif path not in tracked:
            problems.append(f"{token}: not a tracked path")
        elif symbol is not None and not re.search(rf"^\s*def {re.escape(symbol)}\(", (REPO_ROOT / path).read_text(
                encoding="utf-8"), re.M):
            problems.append(f"{token}: {path} has no def {symbol}")
    assert not problems, ".gitattributes comments cite things the tree does not hold:\n" + "\n".join(problems)


def _glob_match(pattern: str, path: str) -> bool:
    rx = re.escape(pattern).replace(r"\*", "[^/]*")
    return re.fullmatch(rx, path) is not None


def test_a_cited_guard_test_is_about_gitattributes():
    cited = [t for t in _cites(_comments()) if t.startswith("tests/") and t.endswith(".py")]
    assert len(cited) >= 4, f"the reader found only {cited}"
    wrong = [
        t for t in cited
        if (REPO_ROOT / t).is_file() and "gitattributes" not in (REPO_ROOT / t).read_text(encoding="utf-8")
    ]
    # tests/test_doc_size_budget.py and tests/test_web_ascii_sweep.py are cited for the size / digest they read, not
    # for the file, so only the "Guarded by tests/..." cites are held to naming .gitattributes.
    guarded = {m.group(1) for m in re.finditer(r"Guarded by\s+(?:#\s*)?(tests/[\w./-]*[\w])", _comments())}
    assert len(guarded) >= 3, f"the reader found only the Guarded-by cites {sorted(guarded)}"
    assert not [t for t in wrong if t in guarded], f"cited as guarding .gitattributes but never name it: {wrong}"


def test_tracked_bat_cmd_counts_in_the_prose_equal_git():
    tracked = _tracked()
    live = {ext: sum(1 for p in tracked if p.endswith(ext)) for ext in (".bat", ".cmd")}
    assert all(live.values()), live
    stale = [(n, ext, live[ext]) for n, ext in _count_claims(_comments()) if n != live[ext]]
    assert not stale, f"(claimed, extension, tracked) disagree: {stale}; name no count, or fix it"


def test_bat_and_cmd_blobs_are_lf_as_the_prose_says():
    comments = _comments()
    assert "ALREADY LF" in " ".join(comments.split()), "the not-pinned block lost its LF claim"
    out = subprocess.run(
        ["git", "ls-files", "--eol", "--", "*.bat", "*.cmd"], cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8").splitlines()
    assert len(out) >= 20, out
    assert [line for line in out if not line.startswith("i/lf") and not line.startswith("i/-text")] == []


def test_size_budget_claims_match_the_guards():
    comments = _comments()
    m = re.search(r"warns at (\d+) pct", comments)
    assert m, "the warns-at claim is gone from the prose"
    assert float(m.group(1)) == _int_const("tools/drift_guard.py", "BUDGET_WARN_PCT")
    names = re.search(r"(\w+\.md) and (\w+\.md) are CI size-budgeted", comments)
    assert names, "the size-budget sentence moved"
    budget_src = (REPO_ROOT / "tests/test_doc_size_budget.py").read_text(encoding="utf-8")
    for doc in names.groups():
        assert re.search(rf"^{doc.removesuffix('.md')}_MAX\s*=", budget_src, re.M), f"{doc} has no *_MAX budget"


def test_the_scraped_html_tree_is_not_tracked():
    html = [p for p in _tracked() if p.startswith("data/meta_build/") and p.endswith(".html")]
    assert html == [], f"the prose says this tree left the repo, but {html[:3]} are tracked"


def test_reader_is_live():
    comments = "see tests/a_b.py, tools/x.py. and dashboard/_static.fn plus .github/ci/requirements-*.in and /bin/sh"
    assert _cites(comments) == [".github/ci/requirements-*.in", "dashboard/_static.fn", "tests/a_b.py", "tools/x.py"]
    assert _split_symbol("dashboard/_static.fn") == ("dashboard/_static.py", "fn")
    assert _split_symbol("tests/a_b.py") == ("tests/a_b.py", None)
    assert _split_symbol(".github/ci/requirements-*.in") == (".github/ci/requirements-*.in", None)
    assert _glob_match(".github/ci/requirements-*.in", ".github/ci/requirements-ci.in")
    assert not _glob_match(".github/ci/requirements-*.in", ".github/ci/requirements-ci.txt")
    assert _count_claims("The 15 tracked .bat are fine, the 12 tracked .cmd too") == [(15, ".bat"), (12, ".cmd")]
    assert _count_claims("15 .bat files and the 12 .cmd") == [(15, ".bat"), (12, ".cmd")]
    assert _count_claims("the .bat files, 12 of them") == []
    assert _comment_text("# a\nrule\n  # b\n") == " a\n b"
