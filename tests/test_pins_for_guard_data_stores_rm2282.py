"""RM-2282: census_pins_for follows a row in tests/guard_data/ to the test that loads it.

An edit of ``web/css/panels/home.css`` turned test_web_ascii_sweep.py red, and the
selector did not name it: the path is a row in a data file, not in the test.
"""
from __future__ import annotations

import importlib
import re
from pathlib import Path

import pytest

from tests import guard_data
from tools import census_pins_for as cpf
from tools import web_ascii_sweep

REPO = Path(__file__).resolve().parent.parent
_SWEEP = "tests/test_web_ascii_sweep.py"
# Store -> the guard that judges its rows, and the repo paths those rows hold.
# The excluded prefixes of atomic_write are folders, so no touched path equals one.
# Loaded by name: an import here would make this file one more reader of each store.
_ATOMIC = importlib.import_module("tests.guard_data.atomic_write").load()
_WEB_ROWS = importlib.import_module("tests.guard_data.web_live_half").load()
_STORES = {
    "web_live_half": (_SWEEP, set(_WEB_ROWS)),
    "atomic_write": (
        "tests/test_atomic_write_guard_rm258_rm261.py",
        {rel for rel, _function in _ATOMIC.sanctioned} | _ATOMIC.runtime_tools | _ATOMIC.tools_unclassified,
    ),
}


def test_every_store_is_covered_here() -> None:
    assert set(_STORES) == set(guard_data.GUARDS) == set(cpf.store_readers(REPO))


def test_an_edited_style_sheet_names_the_guard_that_pins_it() -> None:
    picked = cpf.select(["web/css/panels/home.css"], root=REPO, base="HEAD")
    assert picked[_SWEEP] == ["loads tests/guard_data/web_live_half, which holds web/css/panels/home.css"]


@pytest.mark.parametrize("store", sorted(_STORES))
def test_every_row_of_a_store_names_its_guard(store: str) -> None:
    guard, rows = _STORES[store]
    assert len(rows) > 20, "the store lost its rows"
    readers = cpf.store_readers(REPO)
    missed = [rel for rel in sorted(rows) if REPO / guard not in cpf.store_pins(rel, REPO, readers)]
    assert missed == []


@pytest.mark.parametrize("store", sorted(_STORES))
def test_an_edited_data_file_names_its_guard(store: str) -> None:
    folder = REPO / cpf.STORE_ROOT / store
    data = min(p.name for p in folder.iterdir() if p.is_file() and p.name != "__init__.py")
    picked = cpf.select([f"{cpf.STORE_ROOT}/{store}/{data}"], root=REPO, base="HEAD", rules=False)
    assert _STORES[store][0] in picked


@pytest.mark.parametrize("rel", [
    "css/panels/home.css",  # the tail of a row
    "web/css/panels/home",  # the start of one
    "web/css/panels/",
    "core/no_such_module.py",
    "tests/test_web_ascii_sweep.py",  # named in the comment on top of each data file
])
def test_a_path_with_no_row_names_no_guard(rel: str) -> None:
    assert cpf.store_pins(rel, REPO, cpf.store_readers(REPO)) == {}


def test_a_reader_is_known_by_its_import(tmp_path: Path) -> None:
    store = tmp_path / cpf.STORE_ROOT / "a"
    store.mkdir(parents=True)
    (store / "__init__.py").write_text("", encoding="utf-8")
    sources = {
        "test_one.py": "from tests.guard_data import a\n",
        "test_two.py": "from tests.guard_data.a import load\n",
        "test_three.py": "import tests.guard_data.a as rows\n",
        "test_other.py": "from tests.guard_data import b\n",
        "test_prose.py": "# from tests.guard_data import a\n",
    }
    for name, text in sources.items():
        (tmp_path / "tests" / name).write_text(text, encoding="utf-8")
    names = [path.name for path in cpf.store_readers(tmp_path)["a"]]
    assert names == ["test_one.py", "test_three.py", "test_two.py"]


@pytest.mark.parametrize("suffix", [".js", ".css", ".html"])
def test_a_new_web_source_names_the_guard_that_wants_a_row(suffix: str) -> None:
    assert web_ascii_sweep.lang_for_path(Path("x" + suffix)) is not None
    picked = cpf.path_pins(f"web/js/lib/no_such{suffix}", cpf.pin_files(REPO))
    assert _SWEEP in {path.relative_to(REPO).as_posix() for path in picked}


def test_the_new_file_row_knows_every_language_of_the_sweep() -> None:
    pattern = cpf._PATH_PINS["test_web_ascii_sweep.py"][0]
    assert web_ascii_sweep._LANGS
    assert all(re.fullmatch(pattern, "web/x" + suffix, re.IGNORECASE) for suffix in web_ascii_sweep._LANGS)
