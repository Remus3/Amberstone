"""RM-1736 - a library module whose only consumers are tests is a NAMED, shrinking set.

Several `core/` modules were written ahead of their wiring (a Match-V5 substitute, a
replay seeker, a highlight clipper, a Mayhem magnitude source). Each is documented and
tested, but nothing in the shipped code imports it, so the next reader cannot tell
"parked on purpose" from "orphaned and rotting" without redoing the grep. That grep
was done by hand in the past (ORPHAN_SUITE_AUDIT, the item-195 / RM-227 script
orphans); this makes it a ratchet.

Rule: every tracked `.py` module under the library packages below must have its module
NAME (a whole-word match of the file stem) in at least one tracked non-test code file
(`.py`, `.ps1`, `.bat`, `.cmd`, `.sh`, `.yml`, `.yaml`, `.toml`) other than itself, or
sit in `_TEST_ONLY_BASELINE`. In a `.py` file only CODE counts: comments and module /
class / function docstrings are dropped (S144-P-1237 - an importer-list docstring
hid core/meta_crawl.py), while a string literal in code (a dynamic import path)
still counts. A non-Python launcher drops its full-line comments (`#`, a .ps1
`<# ... #>` block, REM / :: in .bat / .cmd; S144-P-1239). The match is otherwise
deliberately loose (a bare word, not an import statement), so a name collision
can only HIDE an unwired module, never invent one: every baseline row is
genuinely unreferenced by shipped code. A new module that nothing ships a
reference to fails `test_no_new_test_only_modules`; a baseline row that gains a
consumer (or is deleted) fails `test_baseline_is_exact` until it is dropped.
The set only shrinks. Documented-as-unwired is a state, not a licence to delete:
removal needs the prove-it-dead bar and the owner row (see the reason per row).

Measured 2026-11-06 at local main plus this lane's commits: 9 modules. Re-measured
2026-12-16 with the code-only scan (S144-P-1237): 19 modules; unchanged once the
launchers' full-line comments were dropped too (S144-P-1239).
"""
from __future__ import annotations

import ast
import io
import re
import tokenize

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_LIBRARY_PACKAGES = (
    "core", "coaches", "modes", "dashboard", "tft", "game_reader", "lcu", "app",
    "lib", "vision_server", "coach_integration",
)
_CODE_PATTERNS = ("*.py", "*.ps1", "*.bat", "*.cmd", "*.sh", "*.yml", "*.yaml", "*.toml")
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# module -> why it has no shipped consumer yet. Only shrinks.
# S144-P-1237 (2026-12-16): the scan stopped counting comments and docstrings, so
# twelve modules named ONLY in shipped prose (an importer-list docstring, a
# cross-reference comment) joined the set; each reason below was read in the
# module's own docstring or in the prose that names it.
_TEST_ONLY_BASELINE = {
    "coaches/champ_pool_recommender.py": "no production caller since item 186 retired its route (own docstring); tools/amberstone.spec only bundles it",
    "coaches/voice_coach.py": "POST /api/speak left in RM-762; kept for a future in-process caller (BACKLOG F1)",
    "core/aftergame_summary.py": "zero production importers, reachable only via its own __main__ (core/coaching_data_lock.py)",
    "core/anthropic_client.py": "tracked_anthropic shim; shipped call sites record via cost_tracker directly",
    "core/build_planner_legality.py": "DS legality predicate for core/build_planner/relax.py; no caller builds it yet",
    "core/data_retention.py": "RM-117 report-first CLI (python -m core.data_retention); nothing in RC calls it",
    "core/highlight_reel.py": "RM-639 death-reel clipper; ffmpeg is an external binary the operator installs",
    "core/lcu_mastery.py": "key-free champion mastery for any PUUID via the LCU; consumer not wired",
    "core/mayhem_augment_source.py": "RM-866 Mayhem augment magnitudes from CommunityDragon; surfaces not wired",
    "core/meta_crawl.py": "participant-graph crawler for event-mode stats; kill-switch gated, not scheduled",
    "core/precomputed_replay_narrative.py": "shadow-only replay narrative builder; the replay coach it shadows is dormant",
    "core/pro_match_index.py": "marked unwired in its own docstring (RM-1732)",
    "core/provider_cascade.py": "marked unwired in its own docstring (RM-1732)",
    "core/replay_camera.py": "/replay/render back-projection; core/replay_analysis.py cites it in a comment only",
    "core/replay_narrative_shadow.py": "shadow recorder, not wired into any served route (own docstring)",
    "core/replay_seek.py": "second producer of replay_analysis.Timeline; no live caller yet",
    "core/sgp_client.py": "SGP event-mode match history; three shipped files cite it in comments, none imports it",
    "core/vision_atlas_precompute.py": "offline build-time atlas generator run via its own __main__",
    "core/vod_retention.py": "RM-640 report-first CLI (python -m core.vod_retention); nothing in RC calls apply()",
}


def _is_test_code(rel: str) -> bool:
    return (rel.startswith(("tests/", "tools/tests/", "agents/agent3_testing/suite/"))
            or "/tests/" in rel)


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text))


def _docstring_starts(tree: ast.Module) -> set[tuple[int, int]]:
    """(line, column) of every module / class / function docstring literal."""
    starts = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                starts.add((first.value.lineno, first.value.col_offset))
    return starts


def _code_words(text: str) -> set[str]:
    """Words of a .py source with comments and docstrings dropped.

    Unparseable source falls back to the loose whole-text scan: that can only
    hide an unwired module, never report a wired one. A docstring's ast column
    and its token column agree because indentation is ASCII.
    """
    try:
        docs = _docstring_starts(ast.parse(text))
        words: set[str] = set()
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT or (
                    tok.type == tokenize.STRING and tok.start in docs):
                continue
            words.update(_WORD.findall(tok.string))
    except (SyntaxError, ValueError, tokenize.TokenError):
        return _words(text)
    return words


_BATCH_COMMENT = re.compile(r"\s*@?(?:rem\b|::)", re.IGNORECASE)


def _launcher_words(rel: str, text: str) -> set[str]:
    """Words of a non-Python launcher with its FULL-LINE comments dropped.

    `#` lines in .ps1 / .sh / .yml / .yaml / .toml, a .ps1 `<# ... #>` block
    opened at a line start (code after its `#>` stays), REM / @REM / :: lines in
    .bat / .cmd (S144-P-1239). A trailing comment after code is kept: telling it
    from a `#` inside a quoted string needs a per-language parser, and keeping it
    can only hide an unwired module, never invent one.
    """
    ext = rel.rsplit(".", 1)[-1].lower()
    kept: list[str] = []
    in_block = False
    for line in text.splitlines():
        if in_block:
            if "#>" in line:
                in_block = False
                kept.append(line.split("#>", 1)[1])
            continue
        stripped = line.lstrip()
        if ext in ("bat", "cmd"):
            if _BATCH_COMMENT.match(line):
                continue
        elif ext == "ps1" and stripped.startswith("<#"):
            rest = stripped[2:]
            if "#>" in rest:
                kept.append(rest.split("#>", 1)[1])
            else:
                in_block = True
            continue
        elif stripped.startswith("#"):
            continue
        kept.append(line)
    return _words("\n".join(kept))


def _unreferenced(modules: list[str], corpus: dict[str, set[str]]) -> list[str]:
    """Modules whose file stem is a word in no OTHER corpus file."""
    out = []
    for mod in modules:
        stem = mod.rsplit("/", 1)[-1][:-3]
        if not any(stem in words for rel, words in corpus.items() if rel != mod):
            out.append(mod)
    return sorted(out)


def _tree() -> tuple[list[str], dict[str, set[str]]]:
    modules: list[str] = []
    corpus: dict[str, set[str]] = {}
    for path in repo_files(REPO_ROOT, _CODE_PATTERNS):
        rel = relative_posix(path)
        if _is_test_code(rel):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        corpus[rel] = _code_words(text) if rel.endswith(".py") else _launcher_words(rel, text)
        if (rel.endswith(".py") and rel.split("/", 1)[0] in _LIBRARY_PACKAGES
                and "/" in rel and not rel.endswith("__init__.py")):
            modules.append(rel)
    assert len(corpus) > 300 and len(modules) > 100, (
        f"the tracked-file walk collapsed ({len(corpus)} files, {len(modules)} modules)")
    return modules, corpus


def test_scanner_reads_a_whole_word_reference_in_another_file_only():
    corpus = {
        "core/a.py": _words("import b_mod\nx = 1"),
        "core/b_mod.py": _words("def f(): pass"),
        "core/c_mod.py": _words("c_mod_helper = 1  # c_mod_x"),
        "app/run.ps1": _words("python -m core.b_mod"),
    }
    mods = ["core/b_mod.py", "core/c_mod.py"]
    # b_mod is named by a.py and run.ps1; c_mod only by itself (and as a prefix of
    # other words, which is not a whole-word hit).
    assert _unreferenced(mods, corpus) == ["core/c_mod.py"]
    # A mention in the module itself does not count.
    corpus["core/c_mod.py"] = _words("c_mod = 1")
    assert _unreferenced(mods, corpus) == ["core/c_mod.py"]


def test_a_comment_or_docstring_mention_is_not_a_consumer():
    # S144-P-1237: an importer-list docstring hid core/meta_crawl.py. Prose in a
    # .py file (comments, module / class / function docstrings) names a module
    # without consuming it; a string literal in code (a dynamic import path) and
    # a non-Python launcher still count.
    src_prose = (
        '"""Importers: core/d_mod.py."""\n'
        "# d_mod is cited here too\n"
        "class K:\n"
        '    """See d_mod."""\n'
        "    def f(self):\n"
        '        """d_mod again."""\n'
        "        return 1\n")
    src_dynamic = 'import importlib\nm = importlib.import_module("core.e_mod")\n'
    words = _code_words(src_prose)
    assert "d_mod" not in words and {"class", "K", "f"} <= words
    corpus = {
        "core/a.py": _code_words(src_prose),
        "core/b.py": _code_words(src_dynamic),
        "core/d_mod.py": _code_words("x = 1\n"),
        "core/e_mod.py": _code_words("y = 2\n"),
        "core/f_mod.py": _code_words("z = 3\n"),
        "ops/run.ps1": _words("# launches f_mod\npython -m core.f_mod"),
    }
    mods = ["core/d_mod.py", "core/e_mod.py", "core/f_mod.py"]
    assert _unreferenced(mods, corpus) == ["core/d_mod.py"]
    # Unparseable source falls back to the loose word scan (hides, never invents).
    assert "g_mod" in _code_words("def (:\n  g_mod\n")


def test_a_launcher_comment_line_is_not_a_consumer():
    # S144-P-1239: a non-Python launcher drops its FULL-LINE comments only (`#` in
    # .ps1 / .sh / .yml / .yaml / .toml, a `<# ... #>` block opened at a line start
    # in .ps1, REM / @REM / :: in .bat / .cmd). A trailing comment after code stays
    # in the scan, so a `#` inside a quoted string can never drop a real launch.
    ps1 = ("# runs h_mod\n<# help: h_mod\n   still h_mod #> $x = 1\n"
           "python -m core.i_mod  # i_mod tail\n$s = \"a #b core.j_mod\"\n")
    bat = "REM h_mod\n@rem h_mod\n:: h_mod\npython -m core.k_mod\n"
    yml = "  # h_mod\nrun: python -m core.l_mod\n"
    words = _launcher_words("ops/run.ps1", ps1)
    assert "h_mod" not in words and {"i_mod", "j_mod", "x"} <= words
    assert "h_mod" not in _launcher_words("scripts/run.bat", bat)
    assert "k_mod" in _launcher_words("scripts/run.cmd", bat)
    assert "h_mod" not in _launcher_words(".github/workflows/ci.yml", yml)
    assert "l_mod" in _launcher_words(".github/workflows/ci.yml", yml)
    # A `#` line in a .bat file is code, not a comment; REM in a .sh file is code.
    assert "h_mod" in _launcher_words("scripts/run.bat", "# h_mod\n")
    assert "h_mod" in _launcher_words("scripts/run.sh", "REM h_mod\n")
    corpus = {
        "ops/run.ps1": _launcher_words("ops/run.ps1", ps1),
        "scripts/run.bat": _launcher_words("scripts/run.bat", bat),
        "core/h_mod.py": _code_words("x = 1\n"),
        "core/k_mod.py": _code_words("y = 2\n"),
    }
    assert _unreferenced(["core/h_mod.py", "core/k_mod.py"], corpus) == ["core/h_mod.py"]


def test_no_new_test_only_modules():
    modules, corpus = _tree()
    extra = sorted(set(_unreferenced(modules, corpus)) - set(_TEST_ONLY_BASELINE))
    assert not extra, (
        "library modules named by no shipped code file (only tests, if anything): "
        f"{extra}. Wire a consumer, or add a row to _TEST_ONLY_BASELINE with the reason.")


def test_baseline_is_exact():
    modules, corpus = _tree()
    found = set(_unreferenced(modules, corpus))
    stale = sorted(set(_TEST_ONLY_BASELINE) - found)
    assert not stale, f"baseline rows that now have a consumer or are gone - drop them: {stale}"
