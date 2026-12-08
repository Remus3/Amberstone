"""RM-2163 (docs/AMBERSTONE_PUBLIC_APP.md section 2a RULING D): the distribution guard.

A distributable (public) bundle must not carry the in-game TFT opponent scouting
(tft/tft_scouting.py, served at GET /api/tft/scouting) nor the League per-player
rank fan-out (POST /api/scouting: dashboard/routes_scouting.py +
core/opening_tendency.py). `tools/build_portable.py --distribution` drops them,
refuses a bundle that still carries one or registers either route, and the import
closure must still hold without them. The default (own-box) build is unchanged.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from core import distribution  # noqa: E402
from tools import build_portable as bp  # noqa: E402

GATED = (
    "tft/tft_scouting.py",
    "dashboard/routes_scouting.py",
    "core/opening_tendency.py",
    "dashboard/routes_tft_scouting.py",
)


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True)


def _write(root: Path, rel: str, text: str = "") -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def _commit(root: Path) -> None:
    nohooks = root.parent / "nohooks"
    nohooks.mkdir(exist_ok=True)
    _git(root, "add", "-A")
    _git(root, "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
         "-c", f"core.hooksPath={nohooks}", "-c", "commit.gpgsign=false",
         "commit", "-q", "--allow-empty", "-m", "fixture")


FAKE = {
    "main.py": "import web_dashboard\n",
    "web_dashboard.py": "from dashboard import server\n",
    "moon_vision_server.py": "",
    "core/__init__.py": "",
    "core/helper.py": "X = 1\n",
    "core/opening_tendency.py": "from core import helper\n",
    "tft/__init__.py": "",
    "tft/tft_scouting.py": "from core import helper\n",
    "dashboard/__init__.py": "",
    "dashboard/server.py": ("try:\n    from tft.tft_scouting import start\n"
                            "except ImportError:\n    start = None\n"),
    "dashboard/routes_scouting.py": ("from core import opening_tendency\n"
                                     "POST_ROUTES = [(equals('/api/scouting'), None)]\n"),
    "dashboard/routes_tft_scouting.py": "from tft import tft_scouting\n",
    "tools/__init__.py": "",
    "tools/lcu_agent.py": "",
    "tools/liveclient_relay.py": "",
    "tools/hotkey_listener.py": "",
    "tools/start_daemon_slayer.py": "",
    "ops/__init__.py": "",
    "ops/rc_supervisor.py": "",
    "requirements.txt": "x==1 \\\n    --hash=sha256:" + "0" * 64 + "\n",
    ".gitignore": "logs/\n",
}


@pytest.fixture
def fake_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    for rel, text in FAKE.items():
        _write(root, rel, text)
    _git(root, "init", "-q")
    _commit(root)
    return root


# --------------------------------------------------------------------------- #
# The policy seam
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("rel", GATED)
def test_own_box_policy_keeps_the_gated_files(rel):
    assert bp.exclusion_reason(rel) is None
    assert bp.exclusion_reason(rel, distribution=False) is None


@pytest.mark.parametrize("rel", GATED)
def test_distribution_policy_names_each_gated_file(rel):
    reason = bp.exclusion_reason(rel, distribution=True)
    assert reason and reason == bp.R_DISTRIBUTION


def test_gated_set_is_exactly_the_ruling_d_modules():
    assert set(bp.DISTRIBUTION_GATED) == set(GATED)


def test_distribution_policy_does_not_widen_the_exclusions():
    for rel in ("web_dashboard.py", "dashboard/routes_tft.py", "tft/tft_rounds.py",
                "core/riot_api.py", "web/index.html"):
        assert bp.exclusion_reason(rel, distribution=True) == bp.exclusion_reason(rel)


def test_marker_name_is_shared_with_the_runtime_reader():
    assert bp.DISTRIBUTION_MARKER == distribution.MARKER_NAME
    assert bp.DISTRIBUTION_MARKER in bp.GENERATED_FILES


# --------------------------------------------------------------------------- #
# The route-registration scan
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("src", [
    "R = [(equals('/api/scouting'), f)]\n",
    'R = [(equals("/api/tft/scouting"), f)]\n',
])
def test_route_scan_finds_a_registration(tmp_path, src):
    _write(tmp_path, "dashboard/x.py", src)
    hits = bp.gated_route_hits(tmp_path, ["dashboard/x.py"])
    assert hits == ["dashboard/x.py"]


def test_route_scan_ignores_prose_and_log_labels(tmp_path):
    _write(tmp_path, "dashboard/x.py",
           '"""GET /api/tft/scouting is documented here."""\n'
           'log.warning("api/scouting: failed")\n')
    assert bp.gated_route_hits(tmp_path, ["dashboard/x.py"]) == []


@pytest.mark.parametrize(("src", "hit"), [
    ("from tft import tft_scouting\n", True),
    ("import tft.tft_scouting\n", True),
    ("from tft.tft_scouting import start\n", True),
    ("def f():\n    from core import opening_tendency\n", True),
    ("try:\n    from tft.tft_scouting import start\nexcept ImportError:\n    start = None\n", False),
    ("try:\n    from tft import tft_scouting\nexcept Exception:\n    pass\n", False),
    ("try:\n    from tft import tft_scouting\nexcept (OSError, ImportError):\n    pass\n", False),
    ("try:\n    pass\nexcept ImportError:\n    from tft import tft_scouting\n", True),
    ("try:\n    from tft import tft_scouting\nexcept ValueError:\n    pass\n", True),
    ("from tft import tft_rounds\n", False),
])
def test_unguarded_import_scan(tmp_path, src, hit):
    _write(tmp_path, "dashboard/x.py", src)
    got = bp.unguarded_gated_imports(tmp_path, ["dashboard/x.py"])
    assert bool(got) is hit, got


def test_unguarded_import_scan_resolves_relative_imports(tmp_path):
    _write(tmp_path, "dashboard/x.py", "from . import routes_scouting\n")
    assert bp.unguarded_gated_imports(tmp_path, ["dashboard/x.py"]) == [
        "dashboard/x.py: dashboard.routes_scouting"]


# --------------------------------------------------------------------------- #
# Build behaviour on a fixture repo
# --------------------------------------------------------------------------- #
def test_own_box_build_is_unchanged(fake_repo, tmp_path):
    out = tmp_path / "own"
    assert bp.build(fake_repo, out, embed="none") == 0
    for rel in GATED:
        assert (out / rel).is_file(), rel
    assert not (out / bp.DISTRIBUTION_MARKER).exists()
    man = json.loads((out / "BUILD_MANIFEST.json").read_text(encoding="utf-8"))
    assert man["distribution"] is False
    assert bp.verify_bundle(out) == []


def test_distribution_build_drops_the_gated_files_and_marks_the_bundle(fake_repo, tmp_path):
    out = tmp_path / "dist"
    assert bp.build(fake_repo, out, embed="none", distribution=True) == 0
    for rel in GATED:
        assert not (out / rel).exists(), rel
    assert (out / bp.DISTRIBUTION_MARKER).is_file()
    assert (out / "dashboard" / "server.py").is_file()
    man = json.loads((out / "BUILD_MANIFEST.json").read_text(encoding="utf-8"))
    assert man["distribution"] is True
    assert set(man["excluded_named"][bp.R_DISTRIBUTION]) == set(GATED)
    assert bp.verify_bundle(out) == []
    assert distribution.is_distribution(out) is True


def test_verify_bundle_refuses_a_distribution_bundle_carrying_a_gated_file(fake_repo, tmp_path):
    out = tmp_path / "dist"
    assert bp.build(fake_repo, out, embed="none", distribution=True) == 0
    _write(out, "tft/tft_scouting.py", "")
    problems = bp.verify_bundle(out)
    assert any("tft/tft_scouting.py" in p and bp.R_DISTRIBUTION in p for p in problems)


def test_verify_bundle_refuses_a_distribution_bundle_registering_a_route(fake_repo, tmp_path):
    out = tmp_path / "dist"
    assert bp.build(fake_repo, out, embed="none", distribution=True) == 0
    _write(out, "dashboard/other.py", "R = [(equals('/api/scouting'), f)]\n")
    problems = bp.verify_bundle(out)
    assert any("dashboard/other.py" in p and "/api/" in p for p in problems)


def test_a_tracked_file_registering_the_route_refuses_the_distribution_build(
        fake_repo, tmp_path):
    _write(fake_repo, "dashboard/leaky.py", "R = [(equals('/api/tft/scouting'), f)]\n")
    _commit(fake_repo)
    out = tmp_path / "dist"
    assert bp.build(fake_repo, out, embed="none", distribution=True) == 1
    assert not out.exists()
    # the same tree is fine as an own-box build
    assert bp.build(fake_repo, tmp_path / "own", embed="none") == 0


def test_distribution_refuses_when_a_kept_module_needs_a_gated_one(fake_repo, tmp_path):
    """A hard (unguarded) import of a gated module would crash a public
    bundle at start-up, so the closure must still refuse it."""
    _write(fake_repo, "dashboard/server.py", "from tft import tft_scouting\n")
    _commit(fake_repo)
    assert bp.build(fake_repo, tmp_path / "dist", embed="none", distribution=True) == 1


def test_package_step_inherits_the_marker_check(fake_repo, tmp_path):
    out = tmp_path / "dist"
    assert bp.build(fake_repo, out, embed="none", distribution=True) == 0
    (out / "core" / "opening_tendency.py").parent.mkdir(parents=True, exist_ok=True)
    (out / "core" / "opening_tendency.py").write_text("", encoding="utf-8")
    assert bp.verify_bundle(out)  # auto-detected from the marker, no flag needed


# --------------------------------------------------------------------------- #
# The real tree
# --------------------------------------------------------------------------- #
def test_real_tree_own_box_plan_still_ships_the_gated_files():
    index = bp.git_index_files(REPO)
    assert len(index) > 1000
    plan = bp.plan_bundle(REPO, index)
    for rel in GATED:
        assert rel in plan.include, rel


def test_real_tree_distribution_plan_drops_them_and_the_closure_holds():
    index = bp.git_index_files(REPO)
    assert len(index) > 1000
    plan = bp.plan_bundle(REPO, index, distribution=True)
    included = set(plan.include) | set(plan.lfs_pointers)
    for rel in GATED:
        assert rel not in included, rel
        assert plan.excluded[bp.R_DISTRIBUTION].count(rel) == 1
    universe = bp.distribution_universe(frozenset(index))
    closure = bp.import_closure(REPO, bp.closure_roots(REPO, universe), universe)
    assert len(closure.files) > 100
    assert not (closure.files - included), sorted(closure.files - included)
    assert not set(GATED) & closure.files
    assert bp.gated_route_hits(REPO, sorted(included)) == []


def test_real_tree_own_box_registers_both_routes():
    hits = bp.gated_route_hits(REPO, ["dashboard/routes_scouting.py",
                                      "dashboard/routes_tft_scouting.py"])
    assert hits == ["dashboard/routes_scouting.py", "dashboard/routes_tft_scouting.py"]


def test_real_tree_distribution_dry_run_builds(tmp_path):
    rc = bp.build(REPO, tmp_path / "never_written", embed="none",
                  dry_run=True, distribution=True, allow_dirty=True,
                  skip_lfs_pointers=True)
    assert rc == 2


# --------------------------------------------------------------------------- #
# Runtime: the dashboard still serves with the gated modules absent
# --------------------------------------------------------------------------- #
_PROBE = r"""
import sys, json
for name in ("tft.tft_scouting", "dashboard.routes_scouting",
             "dashboard.routes_tft_scouting", "core.opening_tendency"):
    sys.modules[name] = None  # import raises ImportError, as if the file is absent
from dashboard import _dispatch, routes_tft
get = [m for m, _f in _dispatch._gather_get()]
post = [m for m, _f in _dispatch._gather_post()]
out = {
    "get_scouting": any(m("/api/tft/scouting") for m in get),
    "post_scouting": any(m("/api/scouting") for m in post),
    "get_live": any(m("/api/tft/live") for m in get),
    "post_export": any(m("/api/tft/match/m-1/export") for m in post),
    "build_scouting": routes_tft.build_scouting is not None,
}
print(json.dumps(out))
"""


def test_dispatcher_registers_neither_route_when_the_modules_are_absent():
    proc = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(REPO)!r})\n"
                           + _PROBE], cwd=str(REPO), capture_output=True, text=True, timeout=120, check=False)
    assert proc.returncode == 0, proc.stderr[-2000:]
    got = json.loads(proc.stdout.strip().splitlines()[-1])
    assert got == {"get_scouting": False, "post_scouting": False, "get_live": True,
                   "post_export": True, "build_scouting": False}


def test_dispatcher_registers_both_routes_in_the_own_box_tree():
    from dashboard import _dispatch
    assert any(m("/api/tft/scouting") for m, _f in _dispatch._gather_get())
    assert any(m("/api/scouting") for m, _f in _dispatch._gather_post())


# --------------------------------------------------------------------------- #
# The runtime reader
# --------------------------------------------------------------------------- #
def test_is_distribution_reads_the_marker_and_the_env(tmp_path, monkeypatch):
    monkeypatch.delenv(distribution.ENV_FLAG, raising=False)
    assert distribution.is_distribution(tmp_path) is False
    (tmp_path / distribution.MARKER_NAME).write_text("1\n", encoding="utf-8")
    assert distribution.is_distribution(tmp_path) is True
    (tmp_path / distribution.MARKER_NAME).unlink()
    monkeypatch.setenv(distribution.ENV_FLAG, "1")
    assert distribution.is_distribution(tmp_path) is True
    monkeypatch.setenv(distribution.ENV_FLAG, "0")
    assert distribution.is_distribution(tmp_path) is False
