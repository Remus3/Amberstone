"""S144-P-753 - ruff S104 / S106 / S107 are held at zero in production code and pinned as an exact census in test code.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select S104,S106,S107`` over every tracked ``.py``
minus the vendored ``ops/fleet_kit`` and the agent3 suite: zero production findings, 43 test findings in 22 files (re-pinned at the s180 repo landing).

- S104 (a string literal that is an all-interfaces address) - 11 test files, 21 sites: fixtures that ASSERT on a wildcard
  value (a bind that must be refused, a config that must be downgraded, a host that must be rewritten).
- S106 (a hardcoded password as an argument or keyword) - 13 test files, 22 sites: a dummy token / password handed to the
  code under test, or a ``token_header=`` keyword whose value is a header NAME, not a secret.
- S107 (a hardcoded password as a parameter default) - none anywhere.

The rule's advice does not fit those test sites (the literal IS the input under test), so they are counted, not
rewritten (the S144-P-745 LOG001 precedent). Production code holding zero keeps ADR-011 honest at the lint level too:
a new wildcard bind or a literal secret in a production call cannot enter without a deliberate edit here.
tests/test_wildcard_bind_census_s144p333.py stays the AST census for wildcard binds ruff cannot see ("::", an empty
host); this file adds the two rules it does not cover.

Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
census test, so the table never carries a dead or stale row. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "S104,S106,S107"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# (rule, test file) -> exact finding count. S107 has no row: it is zero everywhere.
_TEST_CENSUS = {
    ("S104", "tests/test_codeql_redos_bind_fixes_rm908.py"): 3,
    ("S104", "tests/test_dashboard_bind_profile_pkg.py"): 2,
    ("S104", "tests/test_host_allowlist_rm759.py"): 1,
    ("S104", "tests/test_local_hosts_config.py"): 1,
    # s185 C35: the listener lock feeds wildcards to every listener to prove they are ignored.
    ("S104", "tests/test_loopback_only_listeners_s185c35.py"): 8,
    # s201 landing merge: re-measured on the merged tree (process_inventory fixtures name the all-interfaces address as DATA fed to a port parser; nothing binds)
    ("S104", "tests/test_process_inventory_true_audit_s144t674.py"): 3,
    ("S104", "tests/test_perf_harness_rel8a.py"): 5,
    ("S104", "tests/test_phase3_bind_loopback_rm231.py"): 2,
    ("S104", "tests/test_port_handoff_residuals_rm834.py"): 1,
    # s185 C46: the positive control binds a real 0.0.0.0 listener; the fake loop must refuse that host.
    ("S104", "tests/test_release_qa_rel8.py"): 2,
    ("S104", "tests/test_remote_lcu_control_ruling_2026_12_08.py"): 1,
    ("S104", "tests/test_replay_session.py"): 2,
    ("S104", "tests/test_vision_bind_host_alert66.py"): 2,
    ("S104", "tests/test_vision_server_bind_rm150.py"): 1,
    ("S104", "tests/test_vision_server_main_true_audit_s144t260.py"): 2,
    ("S104", "tests/test_wildcard_bind_census_s144p333.py"): 1,
    ("S106", "tests/test_archetype_mismatch.py"): 1,
    ("S106", "tests/test_control_endpoint_auth.py"): 2,
    ("S106", "tests/test_control_endpoint_membership_rm296c.py"): 1,
    ("S106", "tests/test_dashboard_bind_profile_pkg.py"): 4,
    ("S106", "tests/test_decision_posts_control_auth_rm240.py"): 1,
    ("S106", "tests/test_gated_g313_mayhem_aug.py"): 1,
    ("S106", "tests/test_gated_g314_tower_input.py"): 1,
    ("S106", "tests/test_handler_trust_boundary_hygiene.py"): 1,
    ("S106", "tests/test_keybind_listener_true_audit_s144.py"): 1,
    ("S106", "tests/test_mission_control_server.py"): 1,
    ("S106", "tests/test_obs_frame_source_true_audit_s144.py"): 2,
    ("S106", "tests/test_obs_publisher_audit.py"): 2,
    ("S106", "tests/test_sgp_client.py"): 6,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULES, *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if not t.startswith(_OUT_OF_SCOPE)}
    assert len(held) > 500, "the tracked-file walk returned almost nothing"
    return held


def _findings() -> list[tuple[str, str, int]]:
    held = _held()
    return sorted(
        (d["code"], rel, d["location"]["row"])
        for d in _ruff(["."])
        if (rel := relative_posix(Path(d["filename"]).resolve())) in held
    )


def _is_test_code(rel: str) -> bool:
    return rel.startswith("tests/") or "/tests/" in rel or rel.rsplit("/", 1)[-1].startswith("test_")


def test_production_code_holds_zero_s104_s106_s107():
    found = [(c, rel, row) for c, rel, row in _findings() if not _is_test_code(rel)]
    assert not found, (
        "a wildcard-address literal (S104) or a hardcoded secret (S106 / S107) entered production code; bind to "
        f"loopback or read the secret from the environment / a key file: {found}"
    )


def test_test_code_census_is_exact():
    got = Counter((c, rel) for c, rel, _ in _findings() if _is_test_code(rel))
    assert dict(got) == _TEST_CENSUS, (
        "S104 / S106 / S107 census in test code moved: "
        f"new or changed {sorted(set(got.items()) ^ set(_TEST_CENSUS.items()))}"
    )


def test_census_files_are_tracked():
    held = _held()
    gone = sorted(rel for _, rel in _TEST_CENSUS if rel not in held)
    assert not gone, f"census rows name files that are no longer tracked: {gone}"


def test_s107_is_zero_everywhere():
    assert not [f for f in _findings() if f[0] == "S107"]


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ("import socket\ns = socket.socket()\ns.bind(('0.0.0.0', 80))\n", "S104"),
        ("def f(client):\n    return client.login(password='hunter2')\n", "S106"),
        ("def f(password='hunter2'):\n    return password\n", "S107"),
    ],
)
def test_probe_is_live(source, code):
    """The isolated run reports each shape the ratchet is about, so an empty result is a real scan."""
    found = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=source)
    assert code in [d["code"] for d in found]
