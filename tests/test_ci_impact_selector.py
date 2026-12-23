"""tools/ci_impact_selector.py - the push CI impact slice (PERF-AUDIT item 1).

MAIN's PERF-AUDIT of 2026-10-08 measured push CI running the full dual suite
(~38.5k tests, 22-45 min) on every non-.md push, with 45 pct of push runs
cancelled by a newer push. The fix keeps the fast guards on every push, runs
the full dual suite on PR / workflow_dispatch / nightly, and gives a push an
IMPACT-SELECTED slice instead: the test modules a path->test map ties to the
files the push changed.

The two error directions are not symmetric, same as tools/md_guard_selector.py:
a false positive costs a few seconds of CI, a false negative ships a red tree
that only the nightly sees. So the map errs wide, and every case where it
cannot see the coupling at all (test infrastructure, dependency pins, the CI
mechanism itself, an unresolvable push base) escalates the push to the FULL
dual suite rather than to a smaller slice.

Unit cases run on a fabricated universe; the live cases at the bottom run the
real selector against this checkout's git index, so a refactor that quietly
stops mapping a real coupling reds here rather than in a nightly.
"""
from __future__ import annotations

import functools
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[1]
_SELECTOR_PATH = _REPO / "tools" / "ci_impact_selector.py"


def _load_selector():
    spec = importlib.util.spec_from_file_location("ci_impact_selector", _SELECTOR_PATH)
    assert spec is not None and spec.loader is not None, _SELECTOR_PATH
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolve string annotations through sys.modules.
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


sel = _load_selector()
# A dozen live cases resolve the same checkout; the answer depends only on the
# arguments, so each module is parsed once per session, not once per case.
sel.disk_walks = functools.lru_cache(maxsize=None)(sel.disk_walks)
sel.disk_reader = functools.lru_cache(maxsize=None)(sel.disk_reader)


# ---------------------------------------------------------------------------
# A fabricated universe. Every test module's TEXT is given, so each case can
# say exactly which coupling it exercises.
# ---------------------------------------------------------------------------
_TEXTS = {
    "core/__init__.py": "",
    "core/game_snapshot.py": "def build():\n    return {}\n",
    "agents/daemon_slayer/dps.py": "X = 1\n",
    "tools/dps_extra.py": "Y = 2\n",
    "tests/_helpers.py": "def x():\n    return 1\n",
    "tests/conftest.py": "",
    "tests/test_snapshot_dotted.py": "from core.game_snapshot import build\n",
    "tests/test_snapshot_stem.py": "from core import game_snapshot\n",
    "tests/test_unrelated.py": "import json\n\ndef test_x():\n    assert json\n",
    "tests/test_uses_helper.py": "from tests._helpers import x\n",
    "tests/test_lane_widget.py": 'ROOT = None\nPKG = ROOT / "lane-widget" / "package.json"\n',
    "tests/test_items_feed.py": 'P = "data/daemon_slayer"\nF = "items.json"\n',
    "tests/test_only_dps_extra.py": "from tools import dps_extra\n",
    "tests/test_reads_md.py": 'DOC = "docs/X.md"\n',
    "tests/sub/test_in_sub.py": "def test_y():\n    pass\n",
    "agents/daemon_slayer/tests/test_dps.py": "from agents.daemon_slayer import dps\n",
    "lane-widget/src/new_thing.js": "module.exports = 1;\n",
    "lane-widget/package.json": "{}\n",
    "data/daemon_slayer/16.19/items.json": "{}\n",
    "docs/X.md": "# x\n",
}
_TRACKED = sorted(_TEXTS)


def _select(changed, tracked=_TRACKED, texts=_TEXTS):
    return sel.select_impacted(list(changed), list(tracked), texts.get)


# ---- test-module identification -------------------------------------------

@pytest.mark.parametrize("path,expected", [
    ("tests/test_a.py", True),
    ("tests/sub/deeper/test_b.py", True),
    ("agents/daemon_slayer/tests/test_c.py", True),
    ("tests/c_test.py", True),
    ("tests/_helpers.py", False),
    ("tests/conftest.py", False),
    ("tools/tests/test_d.py", False),          # its own CI step, not this slice
    ("agents/agent3_testing/suite/test_e.py", False),  # declared NOT wired (RM-407)
    ("core/test_like_name.py", False),
])
def test_is_test_module(path, expected):
    assert sel.is_test_module(path) is expected


# ---- the escalations -------------------------------------------------------

@pytest.mark.parametrize("path", [
    "conftest.py",
    "tests/conftest.py",
    "tests/snapshot_panels/conftest.py",
    "agents/daemon_slayer/tests/conftest.py",
    "pytest.ini",
    "requirements.in",
    "requirements.txt",
    "requirements.lock",
    ".github/ci/requirements-ci.txt",
    ".github/ci/requirements-ci.in",
    ".github/workflows/ci.yml",
    "tools/ci_impact_selector.py",
])
def test_infrastructure_paths_escalate_to_the_full_suite(path):
    assert sel.full_trigger_reason(path), path
    out = _select([path, "core/game_snapshot.py"])
    assert out.mode == sel.MODE_FULL, (path, out)
    assert out.modules == []


@pytest.mark.parametrize("path", [
    "core/game_snapshot.py",
    "tests/test_unrelated.py",
    "lane-widget/src/new_thing.js",
    ".github/workflows/docs-guards.yml",
    "docs/X.md",
])
def test_ordinary_paths_do_not_escalate(path):
    assert sel.full_trigger_reason(path) is None


def test_a_push_too_wide_to_map_escalates():
    changed = [f"core/m{i}.py" for i in range(sel.MAX_CHANGED_PATHS + 1)]
    out = _select(changed)
    assert out.mode == sel.MODE_FULL
    assert str(sel.MAX_CHANGED_PATHS) in out.detail


def _wide_universe(n_importers):
    """A universe where one source file is imported by n test modules."""
    texts = {"core/wide.py": "X = 1\n"}
    for i in range(n_importers):
        texts[f"tests/test_wide_{i}.py"] = "from core import wide\n"
    return sorted(texts), texts


def test_a_slice_over_the_module_threshold_escalates_to_full():
    """RM-1386: 1021 modules timed out the 45 min slice step (s150), so a
    slice must stay under MAX_SELECTED_MODULES or the push takes mode=full."""
    assert sel.MAX_SELECTED_MODULES < 1000
    tracked, texts = _wide_universe(sel.MAX_SELECTED_MODULES + 1)
    out = _select(["core/wide.py"], tracked, texts)
    assert out.mode == sel.MODE_FULL
    assert out.modules == []
    assert str(sel.MAX_SELECTED_MODULES) in out.detail


def test_a_slice_at_the_module_threshold_stays_a_slice():
    tracked, texts = _wide_universe(sel.MAX_SELECTED_MODULES)
    out = _select(["core/wide.py"], tracked, texts)
    assert out.mode == sel.MODE_SLICE
    assert len(out.modules) == sel.MAX_SELECTED_MODULES


def test_a_slice_just_below_the_module_threshold_stays_a_slice():
    tracked, texts = _wide_universe(sel.MAX_SELECTED_MODULES - 1)
    out = _select(["core/wide.py"], tracked, texts)
    assert out.mode == sel.MODE_SLICE


# ---- the map ---------------------------------------------------------------

def test_a_changed_test_module_selects_itself():
    out = _select(["tests/test_unrelated.py"])
    assert out.mode == sel.MODE_SLICE
    assert "tests/test_unrelated.py" in out.modules


def test_a_source_module_selects_importers_by_dotted_name_and_by_stem():
    out = _select(["core/game_snapshot.py"])
    assert out.mode == sel.MODE_SLICE
    assert "tests/test_snapshot_dotted.py" in out.modules
    assert "tests/test_snapshot_stem.py" in out.modules
    assert "tests/test_unrelated.py" not in out.modules


def test_the_stem_match_is_word_bounded():
    """`dps` must not select a module that only names `dps_extra`, and the
    reverse - an underscore is a word character, not a boundary."""
    out = _select(["agents/daemon_slayer/dps.py"])
    assert "agents/daemon_slayer/tests/test_dps.py" in out.modules
    assert "tests/test_only_dps_extra.py" not in out.modules
    out = _select(["tools/dps_extra.py"])
    assert out.modules == ["tests/test_only_dps_extra.py"]


def test_a_package_init_selects_the_package_importers():
    out = _select(["core/__init__.py"])
    assert "tests/test_snapshot_dotted.py" in out.modules
    assert "tests/test_snapshot_stem.py" in out.modules
    assert "tests/test_unrelated.py" not in out.modules


def test_a_shared_test_helper_selects_the_modules_that_import_it():
    out = _select(["tests/_helpers.py"])
    assert out.modules == ["tests/test_uses_helper.py"]


def test_an_asset_tree_file_selects_the_harness_naming_that_tree():
    """lane-widget/ holds no Python, so its coupling to tests is the PATH,
    and a brand-new file in it is named by no test at all - the tree is."""
    out = _select(["lane-widget/src/new_thing.js"])
    assert out.modules == ["tests/test_lane_widget.py"]


def test_a_data_file_selects_by_directory_and_by_basename():
    out = _select(["data/daemon_slayer/16.19/items.json"])
    assert "tests/test_items_feed.py" in out.modules
    assert "tests/test_unrelated.py" not in out.modules


def test_markdown_is_left_to_docs_guards():
    """docs-guards.yml fires on any push carrying a .md and runs every module
    that reads one, so a .md in a mixed push is not this selector's job."""
    out = _select(["docs/X.md"])
    assert out.mode == sel.MODE_NONE
    assert out.modules == []


def test_a_deleted_test_module_is_never_handed_to_pytest():
    out = _select(["tests/test_gone.py"])
    assert "tests/test_gone.py" not in out.modules
    assert out.mode == sel.MODE_NONE


def test_nothing_changed_is_none_not_full():
    out = _select([])
    assert out.mode == sel.MODE_NONE
    assert out.modules == []


def test_selection_is_only_ever_tracked_test_modules():
    every = [p for p in _TRACKED if not sel.full_trigger_reason(p)]
    out = _select(every)
    assert out.mode == sel.MODE_SLICE
    assert out.modules == sorted(set(out.modules))
    for mod in out.modules:
        assert mod in _TRACKED and sel.is_test_module(mod), mod


def test_every_selected_module_carries_a_reason():
    out = _select(["core/game_snapshot.py", "lane-widget/src/new_thing.js"])
    assert set(out.reasons) == set(out.modules)
    assert all(out.reasons[m] for m in out.modules)


# ---- RM-734: guards that walk the git index --------------------------------
# A repo-wide guard names no file, so the text map never ties it to a change.
# `07dbdc589` added ops/loop/repo_review.py and turned two such guards red while
# push CI stayed green, and a push adding only a new module selected NOTHING.
# A separate universe, so the exact-set cases above keep their meaning.

_WALK_TEXTS = dict(_TEXTS, **{
    "tests/_repo_walk.py": "def repo_files():\n    return []\n",
    "tests/test_walks_from_pkg.py": "from tests import _repo_walk  # noqa\n",
    "tests/test_walks_from_mod.py": (
        "def test_x():\n    from tests._repo_walk import repo_files\n    assert repo_files\n"),
    "tests/test_walks_import_alias.py": "from tests import json_helpers, _repo_walk as rw\n",
    "tests/test_walks_ls_files.py": (
        "import subprocess\nOUT = subprocess.run(['git', 'ls-files', '-z'])\n"),
    "tests/test_walks_unparseable.py": "from tests import _repo_walk\ndef broken(:\n",
    "tests/test_walks_via_census.py": "from tests._prod_census import held\n",
    "tests/test_mentions_walker_only.py": '"""Not a walker: see tests/_repo_walk and ls-files."""\n',
    "ops/loop/existing.py": "Z = 3\n",
})
_WALK_TRACKED = sorted(_WALK_TEXTS)
_WALKERS = [
    "tests/test_walks_from_mod.py",
    "tests/test_walks_from_pkg.py",
    "tests/test_walks_import_alias.py",
    "tests/test_walks_ls_files.py",
    "tests/test_walks_unparseable.py",
    "tests/test_walks_via_census.py",
]


def _select_walk(changed, extra_tracked=()):
    return sel.select_impacted(list(changed), _WALK_TRACKED + list(extra_tracked),
                               _WALK_TEXTS.get)


def test_a_new_module_selects_every_index_walker():
    """The RM-734 acceptance, on a hypothetical new module: nothing names it,
    so before the fix the push ran no impact slice at all."""
    new = "ops/loop/zz_new_probe.py"
    out = _select_walk([new], extra_tracked=[new])
    assert out.mode == sel.MODE_SLICE, out.detail
    assert out.modules == _WALKERS
    for mod in _WALKERS:
        assert any("walks the git index" in r for r in out.reasons[mod]), out.reasons[mod]


def test_any_python_change_adds_the_walkers_to_its_text_matches():
    out = _select_walk(["core/game_snapshot.py"])
    assert "tests/test_snapshot_dotted.py" in out.modules
    assert set(_WALKERS) <= set(out.modules)
    assert "tests/test_unrelated.py" not in out.modules
    out = _select_walk(["tests/test_unrelated.py"])
    assert set(out.modules) == {"tests/test_unrelated.py", *_WALKERS}


def test_a_mention_of_the_walker_is_not_a_walk():
    out = _select_walk(["ops/loop/existing.py"])
    assert "tests/test_mentions_walker_only.py" not in out.modules


def test_a_non_python_change_adds_no_walker():
    out = _select_walk(["lane-widget/src/new_thing.js"])
    assert out.modules == ["tests/test_lane_widget.py"]
    out = _select_walk(["data/daemon_slayer/16.19/items.json"])
    assert not set(_WALKERS) & set(out.modules)


def test_a_markdown_only_change_still_selects_nothing():
    out = _select_walk(["docs/X.md"])
    assert out.mode == sel.MODE_NONE
    assert out.modules == []


@pytest.mark.parametrize("source,expected", [
    ("from tests import _repo_walk\n", True),
    ("from tests._repo_walk import iter_repo_files, relative_posix\n", True),
    ("import tests._repo_walk\n", True),
    ("from tests import (\n    _repo_walk,\n)\n", True),
    ("x = ['git', 'ls-files', '-z']\n", True),
    ("from tests import _repo_walk\ndef broken(:\n", True),
    ("x = ['git', 'ls-files'\n", True),
    # RM-2268: tests/_prod_census.py lists the index for the module that imports it.
    ("from tests._prod_census import held\n", True),
    ("from tests._prod_census import (\n    held as h,\n)\n", True),
    ("from tests import _prod_census\n", True),
    ("import tests._prod_census as pc\n", True),
    ("from tests._prod_census import held\ndef broken(:\n", True),
    ("from tests import json_helpers, _prod_census\ndef broken(:\n", True),
    ('"""See tests/_prod_census."""\n', False),
    ("from tests import _prod_census_other\n", False),
    ("# from tests import _repo_walk\n", False),
    ('"""tests/_repo_walk (ADR-015) and git ls-files"""\n', False),
    ("from tests import _repo_walker_other\n", False),
    ("import json\n", False),
])
def test_index_walker_detection(source, expected):
    assert (sel.index_walker_reason(source) is not None) is expected, source


# ---- RM-2084: guards that walk the tree on disk -----------------------------
# The index-walker rule reads an import or an argv literal, so a guard doing
# `TESTS_DIR.rglob("*.py")` was never selected: the u5 timing guard went red on
# a push whose slice was green. A disk walk is matched to the directory and the
# pattern it covers, so a push selects only the walks that can see its paths.

_HERE = "from pathlib import Path\nROOT = Path(__file__).resolve().parents[1]\n"


def _sees(source, changed, rel="tests/test_w.py", tracked=()):
    walks = sel.disk_walks(source, rel, frozenset(tracked))
    return any(sel.walk_covers(walk, changed) for walk in walks)


@pytest.mark.parametrize(("source", "seen", "unseen"), [
    ("from pathlib import Path\nD = Path(__file__).resolve().parent\nD.rglob('*.py')\n",
     "tests/sub/test_n.py", "core/n.py"),
    (_HERE + "ROOT.rglob('*.py')\n", "core/n.py", "web/n.css"),
    ("from pathlib import Path\ndef test_a():\n    Path(__file__).parent.glob('*.py')\n", "tests/n.py", "core/n.py"),
    (_HERE + "(ROOT / 'core').glob('*.py')\n", "core/n.py", "core/sub/n.py"),
    (_HERE + "ROOT.glob('core/**/*.py')\n", "core/sub/n.py", "tools/n.py"),
    (_HERE + "ROOT.joinpath('core', 'x').iterdir()\n", "core/x/n.py", "core/n.py"),
    (_HERE + "(ROOT / 'tests' / '..' / 'core').rglob('*')\n", "core/n.py", "tests/n.py"),
    ("import os\nR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
     "for d, _, f in os.walk(os.path.join(R, 'core')):\n    pass\n", "core/a/n.py", "tools/n.py"),
    (_HERE + "import glob\nglob.glob(str(ROOT / 'core' / '*.py'))\n", "core/n.py", "core/n.txt"),
    ("import os\nos.listdir('core')\n", "core/n.py", "tools/n.py"),
    ("from pathlib import Path\nPath('core').rglob('*.py')\n", "core/n.py", "tools/n.py"),
    (_HERE + "for d in ('core', 'ops'):\n    (ROOT / d).rglob('*.py')\n", "ops/n.py", "tools/n.py"),
    (_HERE + "DIRS = ['core'] + ['ops']\nx = [p for d in DIRS for p in (ROOT / d).rglob('*.py')]\n",
     "ops/n.py", "tools/n.py"),
    (_HERE + "for d, g in (('core', '*.py'), ('web', '*.js')):\n    (ROOT / d).rglob(g)\n",
     "web/a/n.js", "tools/n.py"),
    (_HERE + "D = {'core': '*.py'}\nfor d, g in D.items():\n    (ROOT / d).glob(g)\n",
     "core/n.py", "tools/n.py"),
    (_HERE + "def scan(base):\n    return list(base.rglob('*.py'))\n"
     "def test_a():\n    scan(ROOT / 'core')\n", "core/n.py", "tools/n.py"),
    (_HERE + "def scan(*, base):\n    return list(base.rglob('*.py'))\n"
     "def test_a():\n    scan(base=ROOT / 'core')\n", "core/n.py", "tools/n.py"),
    (_HERE + "def scan(base=ROOT / 'core'):\n    return list(base.rglob('*.py'))\n",
     "core/n.py", "tools/n.py"),
    (_HERE + "def home():\n    return ROOT / 'core'\nhome().rglob('*.py')\n", "core/n.py", "tools/n.py"),
    (_HERE + "class T:\n    D = ROOT / 'core'\n    def test_a(self):\n        self.D.rglob('*.py')\n",
     "core/n.py", "tools/n.py"),
    (_HERE + "for d in (ROOT / 'core').iterdir():\n    d.rglob('*.py')\n", "core/a/n.py", "tools/n.py"),
    ("from tests._repo_walk import REPO_ROOT\n(REPO_ROOT / 'web').rglob('*.js')\n", "web/n.js", "core/n.js"),
    (_HERE + "D = ROOT / 'core' if ROOT else ROOT / 'ops'\nD.rglob('*.py')\n", "ops/n.py", "tools/n.py"),
    (_HERE + "for d, label in (('core', 'ops'),):\n    (ROOT / d).rglob('*')\n", "core/n.py", "ops/n.py"),
    (_HERE + "for d in sorted((ROOT / 'core').glob('*')):\n    d.rglob('*.py')\n", "core/a/n.py", "tools/n.py"),
    (_HERE + "(ROOT / 'core').glob('*')\n", "core/n.py", "core/sub/n.py"),
    (_HERE + "(ROOT / 'core').glob('*/n.py')\n", "core/sub/n.py", "core/n.py"),
    (_HERE + "A = ('core',)\nfor d in [*A, 'ops']:\n    (ROOT / d).rglob('*')\n", "core/n.py", "tools/n.py"),
    (_HERE + "for d in [ROOT / x for x in ('core',)]:\n    d.rglob('*')\n", "core/n.py", "tools/n.py"),
    (_HERE + "for d in sorted(('core', 'ops')):\n    (ROOT / d).rglob('*')\n", "ops/n.py", "tools/n.py"),
    (_HERE + "D = None or ROOT / 'core'\nD.rglob('*')\n", "core/n.py", "tools/n.py"),
    (_HERE + "D: Path = ROOT / 'core'\nD.rglob('*')\n", "core/n.py", "tools/n.py"),
    (_HERE + "def scan(*, base=ROOT / 'core'):\n    return list(base.rglob('*'))\n", "core/n.py", "tools/n.py"),
    ("from pathlib import Path\n(Path.cwd() / 'core').rglob('*')\n", "core/n.py", "tools/n.py"),
    # A part or a pattern the source does not spell is read wide.
    (_HERE + "import os\n(ROOT / 'data' / os.environ['P']).glob('*.json')\n", "data/16/n.json", "core/n.json"),
    (_HERE + "import os\n(ROOT / 'core').glob(os.environ['P'])\n", "core/n.py", "tools/n.py"),
])
def test_a_disk_walk_sees_the_paths_it_covers_and_no_others(source, seen, unseen):
    assert _sees(source, seen), source
    assert not _sees(source, unseen), source


def test_a_walk_from_an_imported_module_resolves_through_the_index():
    source = ("from pathlib import Path\nfrom agents.ds import dps as m\nimport agents.ds as pkg\n"
              "Path(m.__file__).resolve().parent.glob('*.py')\n")
    tracked = ("agents/ds/__init__.py", "agents/ds/dps.py")
    assert _sees(source, "agents/ds/n.py", tracked=tracked)
    assert not _sees(source, "agents/n.py", tracked=tracked)
    assert not _sees(source, "agents/ds/n.py"), "an untracked module has no known directory"
    package = source.replace("m.__file__", "pkg.__file__")
    assert _sees(package, "agents/ds/n.py", tracked=tracked)
    assert not _sees(package, "agents/n.py", tracked=tracked)


@pytest.mark.parametrize("source", [
    "def test_a(tmp_path):\n    assert not list(tmp_path.rglob('*'))\n",
    "import ast\nfor n in ast.walk(ast.parse('x')):\n    pass\n",
    "import tempfile\nfrom pathlib import Path\nPath(tempfile.mkdtemp()).rglob('*')\n",
    # `root` is the module's repo root, but the walk's own `root` is a tmp dir.
    _HERE + "root = ROOT\ndef test_a(tmp_path):\n    root = tmp_path / 'r'\n    root.rglob('*')\n",
    _HERE + "def test_a(ROOT):\n    ROOT.rglob('*')\n",
    '"""Prose: ROOT.rglob(\'*.py\') over the tree."""\n',
    "import os\nos.walk('/etc')\nos.walk('C:/x')\n",
    "x = x.parent\nx.rglob('*')\n",
    "x = sorted(x)\nfor p in x:\n    p.rglob('*')\n",
    "import os, tree\ntree.walk('core')\nassert os.walk\n",
    "import os\ndef walk(node):\n    return os.walk\nwalk('core')\n",
    _HERE + "(ROOT / '..' / 'elsewhere').rglob('*')\n",
    "for a in b:\n    for b in a:\n        b.rglob('*')\n",
    "from pathlib import Path\nT = T\nfor d, g in T.items():\n    Path(d).rglob(g)\n",
    # A key of a table is not the table.
    "from pathlib import Path\nfor T in {'core': '*'}:\n    for d, g in T.items():\n        Path(d).rglob(g)\n",
    "def broken(:\n    ROOT.rglob('*')\n",
])
def test_a_walk_outside_the_repo_is_not_a_disk_walk(source):
    assert sel.disk_walks(source, "tests/test_w.py", frozenset()) == frozenset()


# ---- S144-Q-533: a walk root another module defines -------------------------
# `from agents.ds.tests.test_a import _DS_DIR` then `_DS_DIR.glob("*.json")` was
# read as a scratch directory: the resolver stopped at the import.

_LIB = {
    "core/__init__.py": "from core.roots import CORE\n",
    "core/roots.py": ("from pathlib import Path\nfrom .leaf import DATA as DATA2, NAMES\nfrom . import leaf\n"
                      "CORE = Path(__file__).resolve().parent\nDIRS = (CORE / 'a', CORE / 'b')\n"
                      "TABLE = {'a': '*.py'}\nDATA = leaf.DATA\ndef home():\n    return CORE / 'a'\nHOME = home()\n"
                      "def local():\n    HIDDEN = CORE\n    return HIDDEN\n"
                      "for EACH in DIRS:\n    pass\n"),
    "core/leaf.py": ("from pathlib import Path\nDATA = Path(__file__).parent.parent / 'data'\nNAMES = ['a']\n"
                     "import os\nWALKED = os.walk('data')\n"),
    "core/loop_a.py": "from core.loop_b import X\nY = X\n",
    "core/loop_b.py": "from core.loop_a import Y\nX = Y\n",
    "core/broken.py": "def broken(:\n",
    "core/gone.py": None,
}


def _sees_lib(source, changed, lib=_LIB, rel="tests/test_w.py"):
    walks = sel.disk_walks(source, rel, frozenset(lib), lib.get)
    return any(sel.walk_covers(walk, changed) for walk in walks)


@pytest.mark.parametrize(("source", "seen", "unseen"), [
    ("from core.roots import CORE\nCORE.glob('*.py')\n", "core/n.py", "tests/n.py"),
    ("from core.roots import CORE as C\nC.glob('*.py')\n", "core/n.py", "tests/n.py"),
    ("from core import roots\nroots.CORE.glob('*.py')\n", "core/n.py", "tests/n.py"),
    ("import core.roots as r\nr.CORE.glob('*.py')\n", "core/n.py", "tests/n.py"),
    ("import core.roots\ncore.roots.CORE.glob('*.py')\n", "core/n.py", "tests/n.py"),
    ("from core.roots import CORE\nP = CORE.parent / 'ops'\nP.glob('*.py')\n", "ops/n.py", "core/n.py"),
    # A package that only passes the name on.
    ("from core import CORE\nCORE.glob('*.py')\n", "core/n.py", "tests/n.py"),
    # A relative import, of a name and of a module, inside the defining module.
    ("from core.roots import DATA2\nDATA2.glob('*.py')\n", "data/n.py", "core/n.py"),
    ("from core.roots import DATA\nDATA.glob('*.py')\n", "data/n.py", "core/n.py"),
    # `__file__` and a function name are the defining module's, not the importer's.
    ("from core.roots import HOME\ndef home():\n    return 'ops'\nHOME.glob('*.py')\n", "core/a/n.py", "ops/n.py"),
    # Elements of an imported sequence, table or loop target.
    ("from core.roots import DIRS\nfor d in DIRS:\n    d.glob('*.py')\n", "core/b/n.py", "core/n.py"),
    ("from core import roots\nfor d in roots.DIRS:\n    d.glob('*.py')\n", "core/b/n.py", "core/n.py"),
    ("from core.roots import CORE, TABLE\nfor d, g in TABLE.items():\n    (CORE / d).glob(g)\n",
     "core/a/n.py", "core/n.py"),
    ("from core import roots as r\nfor d, g in r.TABLE.items():\n    (r.CORE / d).glob(g)\n",
     "core/a/n.py", "core/a/n.js"),
    ("from core.roots import CORE, NAMES\nfor d in NAMES:\n    (CORE / d).glob('*')\n", "core/a/n.py", "core/b/n.py"),
    ("from core.roots import EACH\nEACH.glob('*')\n", "core/a/n.py", "core/n.py"),
    # A `walk` the importer defines says nothing about the defining module's os.walk.
    ("from pathlib import Path\nfrom core.leaf import WALKED\ndef walk(x):\n    return x\n"
     "for d in WALKED:\n    Path(d).glob('*')\n", "data/n.py", "core/n.py"),
    # A module handed to a helper under its own name is still that module.
    ("from core import roots\ndef scan(roots):\n    roots.CORE.glob('*.py')\nscan(roots)\n", "core/n.py", "tests/n.py"),
])
def test_a_walk_root_another_module_defines_is_resolved_there(source, seen, unseen):
    assert _sees_lib(source, seen), source
    assert not _sees_lib(source, unseen), source


def test_a_relative_import_in_a_test_module_resolves_from_its_own_package():
    lib = {"tests/sub/__init__.py": "", "tests/sub/roots.py": _LIB["core/roots.py"], "tests/up.py": _LIB["core/leaf.py"],
           "up.py": "DATA = 'ops'\n"}
    near = "from .roots import CORE\nCORE.glob('*.py')\n"
    assert _sees_lib(near, "tests/sub/n.py", lib, "tests/sub/test_w.py")
    assert not _sees_lib(near, "tests/n.py", lib, "tests/sub/test_w.py")
    above = "from ..up import DATA\nDATA.glob('*.py')\n"
    assert _sees_lib(above, "data/n.py", lib, "tests/sub/test_w.py")
    assert not _sees_lib(above, "ops/n.py", lib, "tests/sub/test_w.py")


@pytest.mark.parametrize("source", [
    "from core.loop_a import Y\nY.rglob('*')\n",
    "from core.broken import X\nX.rglob('*')\n",
    "from core.gone import X\nX.rglob('*')\n",
    "from core.roots import ABSENT\nABSENT.rglob('*')\n",
    "from core.roots import HIDDEN\nHIDDEN.rglob('*')\n",
    "from elsewhere import CORE\nCORE.rglob('*')\n",
    # The walk's own parameter hides the imported name.
    "from core.roots import CORE\ndef test_a(CORE):\n    CORE.rglob('*')\n",
    "from core import roots\ndef test_a(roots):\n    roots.CORE.rglob('*')\n",
    "import core.roots\ndef test_a(core):\n    core.roots.CORE.rglob('*')\n",
])
def test_an_imported_name_nothing_ties_to_the_repo_is_not_a_walk_root(source):
    assert sel.disk_walks(source, "tests/test_w.py", frozenset(_LIB), _LIB.get) == frozenset()


def test_a_push_selects_a_walker_whose_root_is_imported():
    texts = dict(_TEXTS, **{
        "core/zz_roots.py": _LIB["core/leaf.py"],
        "tests/test_walks_imported.py": "from core.zz_roots import DATA\nDATA.glob('*.json')\n",
    })
    new = "data/zz_new.json"
    out = sel.select_impacted([new], [*texts, new], texts.get)
    assert "walks data on disk (*.json)" in out.reasons.get("tests/test_walks_imported.py", []), out.reasons


def test_a_push_selects_the_disk_walkers_that_see_it():
    texts = dict(_TEXTS, **{
        "tests/test_walks_tests.py": _HERE + "(ROOT / 'tests').rglob('*.py')\n",
        "tests/test_walks_core.py": _HERE + "(ROOT / 'core').rglob('*.py')\n",
        "tests/test_walks_widget.py": _HERE + "(ROOT / 'lane-widget').rglob('*.css')\n",
    })

    def picked(new):
        out = sel.select_impacted([new], [*texts, new], texts.get)
        return {m for m, why in out.reasons.items() if any("on disk" in w for w in why)}

    assert picked("tests/zz_new_helper.py") == {"tests/test_walks_tests.py"}
    assert picked("core/zz_new.py") == {"tests/test_walks_core.py"}
    assert picked("lane-widget/zz.css") == {"tests/test_walks_widget.py"}
    assert picked("tools/zz_new.py") == set()


# ---- git plumbing and the CLI ---------------------------------------------

def _git(root, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", f"core.hooksPath={root / '.nohooks'}", *args],
        cwd=str(root), check=True, capture_output=True, text=True,
    )


def _head(root):
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(root), check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def mini_repo(tmp_path):
    root = tmp_path / "repo"
    (root / ".nohooks").mkdir(parents=True)
    _git(root, "init", "-q")
    for rel in ("core/game_snapshot.py", "tests/test_snapshot_dotted.py",
                "tests/test_unrelated.py"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(_TEXTS[rel], encoding="utf-8")
    _git(root, "add", "core", "tests")
    _git(root, "commit", "-q", "-m", "base")
    base = _head(root)
    (root / "core" / "game_snapshot.py").write_text("def build():\n    return 1\n", encoding="utf-8")
    _git(root, "commit", "-q", "-am", "change")
    return root, base, _head(root)


def test_changed_paths_reads_the_push_range(mini_repo):
    root, base, head = mini_repo
    assert sel.changed_paths(root, base, head) == ["core/game_snapshot.py"]


@pytest.mark.parametrize("base", ["", "0" * 40, "f" * 40, "not-a-sha"])
def test_an_unresolvable_base_answers_none(mini_repo, base):
    root, _base, head = mini_repo
    assert sel.changed_paths(root, base, head) is None


def test_cli_writes_the_argfile_and_the_step_output(mini_repo, tmp_path):
    root, base, head = mini_repo
    out_file, gh_out = tmp_path / "impact.txt", tmp_path / "gh_output"
    rc = sel.main(["--root", str(root), "--base", base, "--head", head,
                   "--out", str(out_file), "--github-output", str(gh_out)])
    assert rc == 0
    assert out_file.read_text(encoding="utf-8").splitlines() == ["tests/test_snapshot_dotted.py"]
    lines = gh_out.read_text(encoding="utf-8").splitlines()
    assert "mode=slice" in lines and "count=1" in lines


def test_cli_escalates_an_unresolvable_base_to_full(mini_repo, tmp_path):
    root, _base, head = mini_repo
    out_file, gh_out = tmp_path / "impact.txt", tmp_path / "gh_output"
    rc = sel.main(["--root", str(root), "--base", "0" * 40, "--head", head,
                   "--out", str(out_file), "--github-output", str(gh_out)])
    assert rc == 0
    assert "mode=full" in gh_out.read_text(encoding="utf-8").splitlines()
    assert out_file.read_text(encoding="utf-8") == ""


def test_cli_paths_mode_needs_no_git_range(mini_repo, tmp_path):
    root, _base, _head_sha = mini_repo
    gh_out = tmp_path / "gh_output"
    rc = sel.main(["--root", str(root), "--paths", "tests/test_unrelated.py",
                   "--github-output", str(gh_out)])
    assert rc == 0
    assert "mode=slice" in gh_out.read_text(encoding="utf-8").splitlines()


# ---- live: this checkout's real index ---------------------------------------

def _live(changed):
    return sel.select_impacted(changed, sel.git_tracked(_REPO), sel.disk_reader(_REPO))


def test_live_universe_is_not_vacuous():
    mods = [p for p in sel.git_tracked(_REPO) if sel.is_test_module(p)]
    assert len(mods) > 1000, len(mods)
    assert any(p.startswith("agents/daemon_slayer/tests/") for p in mods)


@pytest.mark.parametrize("changed,must_select", [
    ("tools/md_guard_selector.py", "tests/test_ci_docs_guard_coverage.py"),
    ("lane-widget/src/main.js", "tests/test_lane_widget_node_suite.py"),
    ("rc-shell/package.json", "tests/test_rc_shell_node_suite_rm342.py"),
    ("tools/sibling_sweep_ci.py", "tests/test_ci_sibling_sweep_tree_wiring.py"),
    (".githooks/pre-push", "tests/test_credential_history_scan_rm492.py"),
    (".github/workflows/docs-guards.yml", "tests/test_ci_docs_guard_coverage.py"),
])
def test_live_couplings_are_mapped(changed, must_select):
    out = _live([changed])
    assert out.mode == sel.MODE_SLICE, (changed, out.detail)
    assert must_select in out.modules, (changed, len(out.modules))


def test_live_new_module_selects_both_rm734_guards():
    """RM-734 on the real index: a brand-new module that no test names still
    runs the two guards `07dbdc589` turned red behind a green push CI."""
    new = "ops/loop/zz_rm734_new_probe.py"
    out = sel.select_impacted([new], sel.git_tracked(_REPO) + [new], sel.disk_reader(_REPO))
    assert out.mode == sel.MODE_SLICE, out.detail
    for guard in ("tests/test_atomic_write_guard_rm258_rm261.py",
                  "tests/test_no_console_flash_scheduled_tools.py"):
        assert guard in out.modules, (guard, len(out.modules))
        assert any("walks the git index" in r for r in out.reasons[guard]), out.reasons[guard]


def test_live_07dbdc589_diff_selects_both_rm734_guards():
    """The RM-734 acceptance verbatim: `07dbdc589`'s own changed paths select
    both guards it turned red, each for walking the index."""
    changed = ["docs/audits/2026-10-09-repo-review-plan.md", "ops/loop/repo_review.py",
               "tests/test_headless_env.py", "tests/test_repo_review_driver.py"]
    out = _live(changed)
    assert out.mode == sel.MODE_SLICE, out.detail
    for guard in ("tests/test_atomic_write_guard_rm258_rm261.py",
                  "tests/test_no_console_flash_scheduled_tools.py"):
        assert guard in out.modules, (guard, len(out.modules))
        assert any("walks the git index" in r for r in out.reasons[guard]), out.reasons[guard]


def test_live_new_test_file_selects_the_disk_walking_guards():
    """RM-2084 on the real index: `683aafe11` reached origin with the u5 guard
    red because no slice selected it. One guard per walk shape is listed."""
    new = "tests/test_zz_rm2084_new_probe.py"
    out = sel.select_impacted([new], [*sel.git_tracked(_REPO), new], sel.disk_reader(_REPO))
    assert out.mode == sel.MODE_SLICE, out.detail
    for guard in ("tests/test_timing_bounds_use_budget_u5.py",
                  "tests/test_asyncio_isolation_guard.py",
                  "tests/test_ci_checkout_history_depth.py",
                  "tests/test_no_environ_in_assert_operands.py",
                  "tests/test_ds_live_route_gate.py",
                  "agents/daemon_slayer/tests/test_no_cwd_relative_paths.py"):
        assert any("on disk" in r for r in out.reasons.get(guard, [])), (guard, out.reasons.get(guard))


@pytest.mark.parametrize(("new", "guard"), [
    ("data/meta_build/ddragon/99.1.1", "agents/daemon_slayer/tests/test_summoners_live_text_s144d405.py"),
    ("data/meta_build/ddragon/99.1.1", "agents/daemon_slayer/tests/test_enemy_runes_grievous_wounds_s144d403.py"),
    ("agents/daemon_slayer/zz_registry_notes.json",
     "agents/daemon_slayer/tests/test_registry_notes_quote_combo_labels_s144d453.py"),
    ("tests/guard_data/zz_new.txt", "tests/test_guard_data_split_rc2.py"),
    ("agents/daemon_slayer/zz_new.py", "tests/test_docs_ds_module_coverage_s144d71.py"),
    ("data/daemon_slayer/zz_new.json", "tests/test_silent_except_arena_augment_cache.py"),
])
def test_live_walk_rooted_in_an_imported_constant_is_seen(new, guard):
    """S144-Q-533 on the real index: the six sites RM-2084's verifier named."""
    read = sel.disk_reader(_REPO)
    walks = sel.disk_walks(read(guard), guard, frozenset(sel.git_tracked(_REPO)), read)
    assert any(sel.walk_covers(walk, new) for walk in walks), sorted(walks)


def test_live_ci_workflow_edit_runs_the_whole_tree():
    assert _live([".github/workflows/ci.yml"]).mode == sel.MODE_FULL
