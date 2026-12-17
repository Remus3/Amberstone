"""s144 true-audit cycle 649: agents/agent4_coach_mentor/ui_applier.py, second pass.

First pass: cycle 153 (tests/test_ui_applier_true_audit_s144t153.py). Every
test here points the module at a tmp project root, so nothing under the real
web/ tree is written; the live-corpus tests only READ web/.

Findings pinned (provisional S144-T ids, the merger mints RM ids):
- S144-T-554 (filed by cycle 182): the .js smoke test counted raw braces and
  parens and allowed a difference of two, so a truncated panel module with
  up to two unclosed blocks was written; a brace inside a string, regex or
  comment both hid and faked damage, and brackets were never counted.
- S144-T-2645: a .css target had no structural check at all, so a truncated rule
  block or an unterminated comment was written as is.
- S144-T-2646: a rejected path was echoed whole into the error message (the
  supervisor stores it on the task), so an LLM-made megabyte path became a
  megabyte task error.
- S144-T-2647: content far over the size cap was copied by the CRLF normalisation
  and fully UTF-8 encoded before the cap refused it.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from agents.agent4_coach_mentor import ui_applier
from agents.agent4_coach_mentor.ui_applier import (
    MAX_FILE_BYTES,
    UIApplyError,
    _css_balance_problem,
    _js_balance_problem,
    apply_ui_proposal,
)

_REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def root(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setattr(ui_applier, "_PROJECT_ROOT", tmp_path)
    (tmp_path / "web" / "js" / "panels").mkdir(parents=True)
    (tmp_path / "web" / "css" / "panels").mkdir(parents=True)
    return tmp_path


def _one(file: str, content: str) -> dict:
    return {"changes": [{"file": file, "content": content}]}


def _live(pattern: str) -> list[Path]:
    files = sorted((_REPO / "web").glob(pattern))
    assert files, f"no live files for {pattern} - the corpus check proves nothing"
    return files


# -- S144-T-554: JS structure -------------------------------------------------

def test_two_unclosed_blocks_are_refused_and_nothing_written(root: Path) -> None:
    # The exact failing-test design cycle 182 filed: 2 extra "{" passed.
    src = "export function a() {\n  if (x) {\n    return 1;\n"
    with pytest.raises(UIApplyError, match="unbalanced source"):
        apply_ui_proposal(_one("web/js/panels/x.js", src))
    assert not (root / "web/js/panels/x.js").exists()


@pytest.mark.parametrize("src", [
    'const a = "}";\nfunction f() {\n',      # raw count 1/1: looked balanced
    "const r = /\\}/;\nif (x) {\n",           # regex brace hid the open block
    "// }\nfunction f() {\n",                # comment brace hid the open block
    "const t = `${a}`;\nfoo(bar[1);\n",      # bracket closed by a paren
    "const s = 'abc;\n",                     # unterminated string
    "const t = `abc ${x}\n",                 # unterminated template
    "/* never closed\nexport const a = 1;\n",  # unterminated comment
    "const r = /abc\n;\n",                   # unterminated regex
    "const r = /abc\nconst y = a / 2;\n",    # regex may not span a line
    "const a = [1, 2);\nf(3];\n",            # swapped closers, counts equal
    "x());\n",                               # stray closer
])
def test_damaged_js_is_refused(root: Path, src: str) -> None:
    with pytest.raises(UIApplyError, match="unbalanced source"):
        apply_ui_proposal(_one("web/js/panels/x.js", src))


@pytest.mark.parametrize("src", [
    'const a = "{{{";\nconst b = \'(((\';\n',
    "const r = /\\{(\\w+)\\}/g;\nconst c = /[}/]/;\n",
    "const t = `a ${ {x: 1}.x } b ${f(`inner ${y}`)} {`;\n",
    "// {{{ (\n/* }}} ) */\nexport const ok = [1, (2), {a: 3}];\n",
    "const half = a / b / c;\nconst n = (x) / 2;\n",
    "function f() { return /x{2}/.test(s); }\n",
])
def test_literals_and_comments_do_not_fake_damage(root: Path, src: str) -> None:
    res = apply_ui_proposal(_one("web/js/panels/x.js", src))
    assert res["applied"] is True
    assert (root / "web/js/panels/x.js").read_bytes() == src.encode()


def test_every_live_js_module_passes_the_scan() -> None:
    # No false positive on the real corpus the applier exists to edit.
    files = _live("js/main.js") + _live("js/panels/*.js")
    bad = {f.name: _js_balance_problem(f.read_text(encoding="utf-8"))
           for f in files}
    assert {k: v for k, v in bad.items() if v} == {}


def test_truncated_live_modules_are_mostly_caught() -> None:
    # Cut every live panel module at 20 points; a truncation at a top-level
    # statement boundary is undetectable by structure, but the old raw count
    # caught 83 of 1428 measured cuts and the scan must catch far more.
    caught = total = 0
    for f in _live("js/panels/*.js"):
        lines = f.read_text(encoding="utf-8").split("\n")
        step = max(1, len(lines) // 20)
        for k in range(1, len(lines), step):
            total += 1
            if _js_balance_problem("\n".join(lines[:k])):
                caught += 1
    assert total > 100
    assert caught / total > 0.5, (caught, total)


# -- S144-T-2645: CSS structure ----------------------------------------------------

@pytest.mark.parametrize("src", [
    ".a { color: red;\n",
    ".a { color: red; }\n/* open comment\n",
    ".a { background: url(x.png; }\n",
    '.a { content: "}\n',
    "}\n.a { color: red; }\n",
])
def test_damaged_css_is_refused(root: Path, src: str) -> None:
    with pytest.raises(UIApplyError, match="unbalanced source"):
        apply_ui_proposal(_one("web/css/panels/base.css", src))
    assert not (root / "web/css/panels/base.css").exists()


def test_css_braces_in_strings_and_comments_pass(root: Path) -> None:
    src = ('.a::before { content: "}{"; }\n/* } { */\n'
           ".b { width: calc((100% - 2px) / 2); }\n")
    res = apply_ui_proposal(_one("web/css/panels/base.css", src))
    assert res["applied"] is True


def test_every_live_css_module_passes_the_scan() -> None:
    files = _live("css/panels/*.css")
    bad = {f.name: _css_balance_problem(f.read_text(encoding="utf-8"))
           for f in files}
    assert {k: v for k, v in bad.items() if v} == {}


def test_html_is_still_unchecked(root: Path) -> None:
    # Out of scope by design: the browser tolerates partial HTML.
    res = apply_ui_proposal(_one("web/index.html", "<div>{ ( [\n"))
    assert res["applied"] is True


# -- S144-T-2646: bounded error text -----------------------------------------------

def test_rejected_path_is_clipped_in_the_error(root: Path) -> None:
    rel = "web/js/panels/" + "a" * 100_000 + ".py"
    with pytest.raises(UIApplyError) as exc:
        apply_ui_proposal(_one(rel, "x"))
    msg = str(exc.value)
    assert "not in UI whitelist" in msg
    assert len(msg) < 300, len(msg)


def test_short_rejected_path_is_echoed_whole(root: Path) -> None:
    with pytest.raises(UIApplyError) as exc:
        apply_ui_proposal(_one("coaches/evil.py", "x"))
    assert "'coaches/evil.py'" in str(exc.value)


# -- S144-T-2647: early size refusal -----------------------------------------------

def test_content_over_twice_the_cap_is_refused_before_normalising(
        root: Path, monkeypatch) -> None:
    class Spy(str):
        __slots__ = ()

        def replace(self, *a, **k):  # noqa: ANN002, ANN003, ANN202
            raise AssertionError("normalised before the size refusal")

    with pytest.raises(UIApplyError, match="exceeds"):
        apply_ui_proposal(_one("web/css/panels/base.css",
                               Spy("a" * (2 * MAX_FILE_BYTES + 1))))


def test_crlf_content_that_halves_under_the_cap_is_accepted(root: Path) -> None:
    # The early cut is 2x, not 1x: CRLF pairs collapse to LF before the
    # real byte cap is applied, so this payload is legal.
    src = "\r\n" * (MAX_FILE_BYTES // 2 + 10)
    assert len(src) > MAX_FILE_BYTES
    res = apply_ui_proposal(_one("web/css/panels/base.css", src))
    assert res["files"][0]["new_bytes"] == MAX_FILE_BYTES // 2 + 10
