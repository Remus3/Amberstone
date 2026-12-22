"""Skip the files nobody named when pytest is given test FILES (S144-R-220).

WHY. `Session.collect` lists the folder of a named file again for every named
file and builds a node for each test file in it. `tests/` holds about 3500, so
375 named files took 178 s to collect. pytest issues 15187 and 15221 describe
it; no release up to 9.2.0 has a fix.

WHAT. `pytest_ignore_collect` answers True for a path that is neither named nor
a folder above a named file. Only such a path can be matched by a file argument,
so the same tests are collected, in the same order.

WHEN IT DOES NOTHING. When nothing or a folder is named, with `--pyargs`, and
when a name is not the one its folder lists (a Windows short name) or the file
has a second hard link: there pytest matches by file identity, not by name.

THE GAIN is only for runs that name MANY files: the docs-guards job, the push
slice in ci.yml, a Tier-1 selection. A whole suite names folders and is not
faster.

Wiring: the rootdir conftest.py lists this module in `pytest_plugins`. Pinned by
tests/test_named_files_collect_s144r220.py, which also fails when a pytest
release makes the hook unnecessary or useless.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

_KEEP = pytest.StashKey["frozenset[Path] | None"]()


def _listed(folder: Path) -> set[Path]:
    """Return the entries of ``folder`` as it spells them."""
    return set(folder.iterdir())


def named_paths(config) -> frozenset[Path] | None:
    """Return the named files and every folder above them, or None to do nothing."""
    if not config.args or config.option.pyargs:
        return None
    files = {
        Path(os.path.normpath(config.invocation_params.dir / arg.partition("[")[0].split("::")[0]))
        for arg in config.args
    }
    keep = files.union(*(path.parents for path in files))
    try:
        for path in files:
            found = path.lstat()
            if not stat.S_ISREG(found.st_mode) or found.st_nlink > 1:
                return None
        for folder in {path.parent for path in keep}:
            children = {path for path in keep if path.parent == folder and path != folder}
            if not children <= _listed(folder):
                return None
    except OSError:
        return None
    return frozenset(keep)


@pytest.hookimpl(tryfirst=True)
def pytest_ignore_collect(collection_path: Path, config) -> bool | None:
    keep = config.stash.get(_KEEP, False)
    if keep is False:
        keep = config.stash[_KEEP] = named_paths(config)
    return True if keep is not None and collection_path not in keep else None
