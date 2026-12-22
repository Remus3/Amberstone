"""Repo-root pytest hooks - apply to BOTH suites (`tests/` and the DS suite).

`tests/conftest.py` only covers `tests/`, but the `subTest` channel defect
this installs a gate for has instances in `agents/daemon_slayer/tests/` too
(`462f1255` fixed one there). A rootdir conftest is the only place a single
installation reaches both.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# MAIN ORDER 2026-10-25 2045 item 2 (RM-907): one BLAS thread per test
# process. Measured on this 16-thread box: `import numpy` (OpenBLAS) commits
# ~496 MB of private memory per process for per-thread buffers, 14 MB with
# OPENBLAS_NUM_THREADS=1. Every xdist worker and every python child a test
# spawns inherits os.environ, so set it before any numpy import. setdefault:
# an explicit caller value still wins. Pinned by
# tests/test_suite_blas_threads_rm907.py.
for _blas_var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_blas_var, "1")

sys.path.insert(0, str(Path(__file__).parent))

from tests._subtest_channel_guard import install as _install_subtest_guard
# MAIN FIX TEMP-1: refuse an ad-hoc --basetemp inside a session scratchpad.
# RM-878: claim a per-run temp root (configure) and release it (unconfigure),
# so a concurrent run's sweep of the shared pytest-of-<user> root cannot reach it.
from tests._basetemp_guard import pytest_configure, pytest_unconfigure  # noqa: F401
# ENV-APIKEY: the shared Anthropic key lookup must never reach the real
# <repo>/API-Key-Claude.txt, including at COLLECTION (vision_server resolves
# the key at import). Installed here, before either suite is collected.
from tests._anthropic_key_guard import install as _install_anthropic_key_guard
# RM-2037: under CI (or RC_FAIL_FAST_NAMES=1) the controlling process prints
# "RC-FAIL <when> <nodeid> :: <error>" the moment a test fails, so a run killed
# before its summary (a step ceiling, a job kill) still names every failure.
from tests._fail_fast_names import pytest_sessionstart  # noqa: F401

_install_subtest_guard()
_install_anthropic_key_guard()

# RM-2132: a test class's setUpClass state (408 `cls.snap = DataSnapshot.load()`
# sites in the DS suite) is released when that class's tests are done, instead
# of living on in the worker for the rest of the session. Registered by name
# (a rootdir conftest may declare pytest_plugins) rather than re-exported.
# tests._suite_shard: the --rc-shard / --rc-suite-report options CI runs the
# full suite with; both are inert unless given.
# tests._suite_memory: --rc-mem-log=auto records each worker's memory per test
# file (RM-2132); nothing is registered without it.
# tests._named_files_only: a run that names test files skips the files nobody
# named (S144-R-220); it does nothing when a folder is named.
pytest_plugins = ["tests._class_state_release", "tests._httperror_close", "tests._suite_shard",
                  "tests._suite_memory", "tests._tracked_db", "tests._named_files_only"]
