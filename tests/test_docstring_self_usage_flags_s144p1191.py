"""Guard: a docstring line that runs its own module names only flags its parser has.

``tools/hz_shadow_arena_contamination.py`` documented its report run as
``python tools/hz_shadow_arena_contamination.py --report``, but its parser
defines no ``--report`` (a run without ``--flag`` is the report), so the
documented command exited 2 on "unrecognized arguments" (S144-P-1191).

For every tracked production ``.py`` file that calls ``add_argument``, each
line of its module docstring that invokes the file itself
(``python <path>`` or ``python -m <dotted module>``) may name only option
strings that file passes to ``add_argument``. ``--help`` is argparse's own,
and tokens after a bare ``--`` belong to a child command. A non-raw docstring
joins a backslash-continued usage line into one line, which is the line read
here. Flags a file takes from a helper in another module are not read; a
usage line naming one fails here until the guard learns that helper.
"""
from __future__ import annotations

import ast
import re

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_FLAG = re.compile(r"(?<![\w-])(--[a-z][a-z0-9-]*)")
_ARGPARSE_OWN = frozenset({"--help"})


def _is_test_code(rel: str) -> bool:
    return rel.startswith("tests/") or "/tests/" in rel


def _defined_flags(tree: ast.Module) -> set[str] | None:
    """Option strings passed to add_argument, or None when the file has none."""
    flags: set[str] = set()
    seen = False
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_argument"):
            seen = True
            flags.update(a.value for a in node.args
                         if isinstance(a, ast.Constant) and isinstance(a.value, str))
    return flags if seen else None


def _self_invocation(rel: str) -> re.Pattern[str]:
    module = rel.removesuffix(".py").replace("/", ".")
    return re.compile(
        r"\bpython(?:\.exe)?\s+(?:-m\s+" + re.escape(module) + r"|"
        + re.escape(rel) + r")(?![\w.])"
    )


def _usage_problems(rel: str, source: str) -> tuple[list[str], int]:
    """(problems, self-invocation lines read) for one file's module docstring."""
    tree = ast.parse(source)
    flags = _defined_flags(tree)
    doc = ast.get_docstring(tree)
    if flags is None or not doc:
        return [], 0
    pattern = _self_invocation(rel)
    problems: list[str] = []
    lines = 0
    for line in doc.splitlines():
        match = pattern.search(line)
        if match is None:
            continue
        lines += 1
        own = line[match.end():].split(" -- ", 1)[0]
        problems.extend(
            f"{rel}: docstring usage names {flag}, which its parser does not define"
            for flag in _FLAG.findall(own)
            if flag not in flags and flag not in _ARGPARSE_OWN
        )
    return problems, lines


def _scan() -> tuple[list[str], int, int]:
    problems: list[str] = []
    files = lines = 0
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if _is_test_code(rel) or rel.startswith("ops/fleet_kit/"):
            continue
        try:
            found, read = _usage_problems(rel, path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        files += 1
        lines += read
        problems.extend(found)
    return problems, files, lines


def test_every_self_usage_line_names_only_defined_flags():
    problems, files, lines = _scan()
    # Anchors: an empty walk or a pattern that matched no usage line would
    # pass the check below vacuously.
    assert files >= 1000, files
    assert lines >= 50, lines
    assert problems == [], "\n".join(problems)


def test_the_check_reads_the_hz_shadow_tool():
    rel = "tools/hz_shadow_arena_contamination.py"
    source = (REPO_ROOT / rel).read_text(encoding="utf-8")
    problems, lines = _usage_problems(rel, source)
    assert problems == []
    assert lines >= 2


def test_positive_control_the_old_report_line_is_caught():
    rel = "tools/hz_shadow_arena_contamination.py"
    source = (REPO_ROOT / rel).read_text(encoding="utf-8")
    usage = f"    python {rel}\n"
    assert usage in source
    old = source.replace(usage, f"    python {rel} --report\n", 1)
    problems, _ = _usage_problems(rel, old)
    assert problems == [
        f"{rel}: docstring usage names --report, which its parser does not define"
    ]


def test_positive_control_module_form_child_command_and_help():
    rel = "tools/example_cli.py"
    source = (
        '"""Example.\n\n'
        "    python -m tools.example_cli --known --missing\n"
        "    python tools/example_cli.py --help -- child --owner x\n"
        "    python tools/example_cli_other.py --elsewhere\n"
        '"""\n'
        "import argparse\n"
        "ap = argparse.ArgumentParser()\n"
        'ap.add_argument("--known")\n'
    )
    problems, lines = _usage_problems(rel, source)
    assert lines == 2
    assert problems == [
        f"{rel}: docstring usage names --missing, which its parser does not define"
    ]


def test_a_file_without_add_argument_is_not_read():
    source = '"""Doc.\n\n    python tools/x.py --anything\n"""\n'
    assert _usage_problems("tools/x.py", source) == ([], 0)
