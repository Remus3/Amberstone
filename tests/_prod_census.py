"""Which tracked files the production censuses count.

About a hundred ``*_prod_census_ratchet_*`` files each carried the same copy of
these two functions. A census keeps its own rule, table and site checks; only
the answer to "is this file production code" lives here. A census that counts a
different set of files keeps its own function.
"""
from __future__ import annotations

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

# The vendored kit is not RC's to change; the agent3 suite is test code.
OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")


def is_prod(rel: str) -> bool:
    """True for a repo-relative path that is neither test code nor out of scope."""
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(OUT_OF_SCOPE))


def held() -> set[str]:
    """Repo-relative path of every tracked production ``.py`` file."""
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    prod = {t for t in tracked if is_prod(t)}
    assert len(prod) > 300, "the tracked-file walk returned almost nothing for production code"
    return prod
