"""S144-Q-431: name the census / ratchet tests a touched module can turn red.

Each S144-Q row that edited tools/stop_claim_gate.py moved census pins
(D213, PLR0911, PLR0915, PLR2004 and the shape histograms) that no
touched test ran, so the red reached the merger's gated suite instead of
the cycle that caused it (q487 found ten). tools/census_pins_for.py prints
the census / ratchet test files to add to a Tier-1 run:

- NAMED: a census / ratchet file that carries the touched path as a whole
  quoted literal (the per-file row that moves when the count moves);
- RULE: for a touched .py, every ruff code whose count in that file moved
  against the base (``--isolated --preview --select ALL``), mapped to the
  census / ratchet files that carry the code in their name or as a quoted
  literal, because a NEW finding in a file a census does not name yet is a
  new row that census refuses.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools import census_pins_for as cpf

REPO = Path(__file__).resolve().parent.parent

_needs_ruff = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("test_ann001_unannotated_census_ratchet_s144p853.py", True),
        ("test_plr0911_ratchet_s144p1.py", True),
        ("test_logger_census.py", True),
        ("test_prodcensus_ratchets_s1.py", True),  # wide on purpose: a substring
        ("test_stop_claim_gate_s144q426.py", False),
        ("_census_helpers.py", False),
        ("test_census_notes.txt", False),
    ],
)
def test_is_pin_file(name: str, expected: bool) -> None:
    assert cpf.is_pin_file(Path(name)) is expected


def test_named_pins_match_the_whole_quoted_path_only(tmp_path: Path) -> None:
    hit_dq = _write(tmp_path, "tests/test_a_census_s1.py", '_C = {\n    "tools/foo.py": 3,\n}\n')
    hit_sq = _write(tmp_path, "tests/test_b_ratchet_s1.py", "_C = {'tools/foo.py': 1}\n")
    _write(tmp_path, "tests/test_c_census_s1.py", '_C = {"tools/foo.pyc": 1, "x/tools/foo.py": 2}\n')
    _write(tmp_path, "tests/test_d_census_s1.py", "# tools/foo.py is not pinned here\n")
    not_pin = _write(tmp_path, "tests/test_e_s1.py", '_C = {"tools/foo.py": 3}\n')
    files = cpf.pin_files(tmp_path)
    assert not_pin not in files
    assert cpf.named_pins("tools/foo.py", files) == [hit_dq, hit_sq]


def test_rule_pins_match_name_token_or_quoted_code(tmp_path: Path) -> None:
    by_name = _write(tmp_path, "tests/test_plr2004_magic_census_ratchet_s1.py", "X = 1\n")
    by_text = _write(tmp_path, "tests/test_shape_census_s1.py", '_RULE = "PLR2004"\n')
    _write(tmp_path, "tests/test_plr20045_census_s1.py", '_RULE = "PLR20045"\n')
    _write(tmp_path, "tests/test_prose_census_s1.py", "# sibling of PLR2004, not pinned\n")
    files = cpf.pin_files(tmp_path)
    assert cpf.rule_pins({"PLR2004"}, files) == {by_name: {"PLR2004"}, by_text: {"PLR2004"}}
    assert cpf.rule_pins(set(), files) == {}


@_needs_ruff
def test_rule_delta_names_codes_whose_count_moved() -> None:
    base = '"""Doc."""\n\nX = 1\n'
    head = base + "\n\ndef f(x):\n    return x == 7\n"
    delta = cpf.rule_delta(base, head, "tools/foo.py")
    assert {"PLR2004", "ANN001"} <= delta
    assert cpf.rule_delta(head, head, "tools/foo.py") == set()
    assert {"PLR2004", "ANN001"} <= cpf.rule_delta("", head, "tools/foo.py")


@_needs_ruff
def test_rule_delta_sees_the_rules_select_all_drops() -> None:
    # ALL keeps D212 over D213 and D211 over D203; both dropped rules have a census.
    head = '"""Doc."""\n\n\nclass C:\n    """Summary.\n\n    Body.\n    """\n'
    assert {"D203", "D213"} <= cpf.rule_delta("", head, "tools/foo.py")


def test_changed_paths_reads_diff_and_untracked(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "core.hooksPath=", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
            cwd=tmp_path, check=True, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    git("init", "-q")
    _write(tmp_path, "tools/a.py", "A = 1\n")
    _write(tmp_path, "tools/b.py", "B = 1\n")
    git("add", "tools/a.py", "tools/b.py")
    git("commit", "-q", "-m", "base")
    _write(tmp_path, "tools/a.py", "A = 2\n")
    _write(tmp_path, "tools/new.py", "N = 1\n")
    assert cpf.changed_paths("HEAD", tmp_path) == ["tools/a.py", "tools/new.py"]


def test_changed_paths_gives_the_real_name_of_a_path_git_would_quote(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "core.hooksPath=", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
            cwd=tmp_path, check=True, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    letter = chr(0xE9)  # git writes it as "\303\251", in quotes, unless it is asked not to
    gone, new = f"docs/qa/{letter}.md", f"docs/qa/new {letter}.md"
    git("init", "-q")
    git("config", "core.quotepath", "true")
    _write(tmp_path, gone, "x\n")
    git("add", gone)
    git("commit", "-q", "-m", "base")
    (tmp_path / gone).unlink()
    _write(tmp_path, new, "x\n")
    assert cpf.changed_paths("HEAD", tmp_path) == sorted([gone, new])


def test_real_tree_names_the_stop_claim_gate_census_files() -> None:
    picked = cpf.select(["tools/stop_claim_gate.py"], root=REPO, base="HEAD", rules=False)
    assert "tests/test_ann001_unannotated_parameter_prod_census_ratchet_s144p853.py" in picked
    # q487 counted 51 census / ratchet files pinning it; more is fine, few is a broken match.
    assert len(picked) >= 40
    assert all(cpf.is_pin_file(Path(rel)) for rel in picked)
    # It is a row of a tests/guard_data store as well, so two files load it there (RM-2282).
    loads = "loads tests/guard_data/atomic_write, which holds tools/stop_claim_gate.py"
    assert all(set(reasons) <= {"named tools/stop_claim_gate.py", loads} for reasons in picked.values())
    assert sum(loads in reasons for reasons in picked.values()) == 2


def test_main_prints_one_path_per_line(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cpf.main(["--no-rules", "--root", str(REPO), "tools/stop_claim_gate.py"])
    out = capsys.readouterr().out.splitlines()
    assert rc == 0
    assert out == sorted(out)
    assert "tests/test_ann001_unannotated_parameter_prod_census_ratchet_s144p853.py" in out
    rc = cpf.main(["--no-rules", "--why", "--root", str(REPO), "tools/stop_claim_gate.py"])
    why = capsys.readouterr().out.splitlines()
    assert rc == 0
    assert all(line.endswith(" named tools/stop_claim_gate.py") or "  # loads tests/guard_data/" in line for line in why)


def test_cli_output_is_lf_only_for_shell_consumption() -> None:
    proc = subprocess.run(
        [sys.executable, str(REPO / "tools" / "census_pins_for.py"), "--no-rules",
         "tools/stop_claim_gate.py"],
        cwd=REPO, capture_output=True, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.endswith(b".py\n")
    assert b"\r" not in proc.stdout


def test_cli_prints_a_reason_the_console_cannot_spell(tmp_path: Path) -> None:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    _write(tmp_path, "tests/test_adr017_adr018_claims_s144p980.py", "")
    for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "base"]):
        subprocess.run(
            ["git", "-c", "core.hooksPath=", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
            cwd=tmp_path, check=True, capture_output=True, creationflags=flags,
        )
    _write(tmp_path, f"tft/engine/{chr(0x101)}.py", "")  # cp1252, the code page of a Windows pipe, lacks this letter
    proc = subprocess.run(
        [sys.executable, str(REPO / "tools" / "census_pins_for.py"), "--why", "--base", "HEAD", "--root", str(tmp_path)],
        cwd=REPO, capture_output=True, check=False, env={**os.environ, "PYTHONIOENCODING": "cp1252"}, creationflags=flags,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == (
        b"tests/test_adr017_adr018_claims_s144p980.py  # lists the folder of tft/engine/\\u0101.py\n")
