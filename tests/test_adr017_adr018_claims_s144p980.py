"""S144-P-980 - the hook-tool and engine-package claims in ADR-017 and ADR-018 are pinned against the tree.

``docs/adr/README.md`` sends every session to the ADRs before it re-litigates a choice. Read against the tree
(2026-11-14), both pages were accurate in their Decision and had stale or incomplete supporting sentences:

  * ADR-017's "Watch for" lists ``tools/stop_claim_gate.py`` as a tool a git hook calls. No git hook calls it (it is a
    Claude Stop hook), and the list omits the gate scripts the hooks DO call from the checkout
    (``scripts/precommit_pycompile.py``, ``scripts/precommit_msg_check.py``, ``tools/gen_archmap.py``,
    ``tools/gen_state_schema.py``) and the kit's identity gate, which is cwd-relative (``ops/fleet_kit/``), not
    ``$ROOT``-prefixed.
  * ADR-017 never says that pre-push guards the sibling sweep and the credential scan with ``if [ -f ... ]``: a
    checkout that DELETES either file skips that gate silently, while a missing pre-commit / commit-msg tool fails.
  * ADR-018's "Watch for" asked for a guard that now exists (``tests/test_tft_engine_guards.py``), says the engine
    works "over a local SQLite store" (the engine opens nothing: ``milestones`` imports ``sqlite3`` only for its error
    class, the store is ``tft/rounds/store.py``), and says every UI label reads the name from the constant (no web file
    reads the engine routes yet).
  * s182 amendment (ADR-018 Update 2026-12-06): the Comp Book adds ``solver.py`` and ``compbook.py`` to the engine and
    two web cards that read the compbook GET / select routes. The no-web-reader pin became an allow-list: only the
    two cards (and their tests) may name an engine route, only the two compbook routes, and no web file spells the
    engine name.

Pinned here, every fact read from the tree and never from the record: each ADR carries the dated Update and keeps its
original body; the exact set of tool scripts each git hook calls and how it addresses them; the ``-f`` guards in
pre-push and their absence in pre-commit / commit-msg; the post-* hooks calling nothing; the kit identity line; the
engine file set, the ``sqlite3`` use, the absence of ``open`` calls and the route registrations; and that no web file
mentions an engine route (with a planted positive control).

Not pinned (named so a gap is not read as covered): the value of ``core.hooksPath`` on any one box (per-clone), the CI
tree-arm sweep, ADR-018's licence-line reasoning and every TFT_PROGRAM.md slice row.
"""
from __future__ import annotations

import ast
import json
import re

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_ADR17 = "docs/adr/ADR-017-worktree-relative-hook-tools.md"
_ADR18 = "docs/adr/ADR-018-tft-engine-separate-from-daemon-slayer.md"
_HOOKS = ".githooks"
_ENGINE_FILES = ("__init__.py", "comps.py", "compare.py", "compbook.py", "milestones.py", "recommend.py", "solver.py")
# s182 Comp Book (ADR-018 Update 2026-12-06): the ONLY engine routes a web file may name, and the only files that
# may name them. Any other engine route in web/ (recommend, milestones, planner, pairs) stays refused (ruling R1).
_WEB_ENGINE_ROUTES = frozenset({"/api/tft/engine/compbook", "/api/tft/engine/compbook/select"})
_WEB_ENGINE_READERS = frozenset({
    "web/js/lib/overlay_tft_comps.js", "web/js/lib/overlay_tft_comps.test.mjs",
    "web/js/panels/tft_comps.js", "web/js/panels/tft_comps.test.mjs",
})
# ADR-018 Update 2026-12-20 (RM-2240): the post-match card reads the pairs route, which is withheld during a game.
_WEB_PAIRS_READER = "web/js/panels/tft_postmatch.js"
_WEB_PAIRS_ROUTES = frozenset({"/api/tft/engine/pairs"})
_ENGINE_ROUTE_RE = re.compile(r"/?api/tft/engine[A-Za-z0-9_/-]*")

# hook -> the checkout scripts it addresses through "$ROOT/...", read from the hook bodies.
_ROOT_CALLS = {
    "pre-commit": {"tools/precommit_gate.py", "scripts/precommit_pycompile.py", "tools/gen_archmap.py",
                   "tools/gen_state_schema.py"},
    "commit-msg": {"tools/precommit_gate.py", "scripts/precommit_msg_check.py"},
    "pre-push": {"tools/sibling_name_sweep.py", "tools/credential_history_scan.py"},
}
_ROOT_CALL = re.compile(r'"?\$ROOT/((?:tools|scripts)/[\w./-]+\.py)"?')


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _code_lines(hook: str) -> str:
    """A hook body without its comment lines (comments name tools that are not called)."""
    return "\n".join(ln for ln in _read(f"{_HOOKS}/{hook}").splitlines() if not ln.lstrip().startswith("#"))


def _update(text: str) -> str:
    """The dated Update section with whitespace folded, so a phrase may wrap across lines."""
    m = re.search(r"^## Update 2026-11-14 \(S144-P-980\)", text, re.M)
    return " ".join(text[m.start():].split()) if m else ""


@pytest.mark.parametrize("rel", [_ADR17, _ADR18])
def test_each_adr_carries_the_dated_update_and_keeps_its_body(rel):
    text = _read(rel)
    upd = _update(text)
    assert upd, f"{rel} has no `## Update 2026-11-14 (S144-P-980)` section"
    assert "## Decision" in text.split("## Update 2026-11-14 (S144-P-980)")[0], "the original body must stay above the Update"
    assert "tests/test_adr017_adr018_claims_s144p980.py" in upd


# ------------------------------------------------------------------ ADR-017


def test_hook_set_is_exactly_the_six_the_adr_reasons_about():
    """A seventh hook file would escape the per-hook scans above."""
    names = {p.name for p in (REPO_ROOT / _HOOKS).iterdir() if p.is_file()}
    assert names == {"pre-commit", "commit-msg", "pre-push", "post-checkout", "post-commit", "post-merge"}


@pytest.mark.parametrize("hook", sorted(_ROOT_CALLS))
def test_hook_calls_exactly_these_checkout_scripts_through_root(hook):
    code = _code_lines(hook)
    assert set(_ROOT_CALL.findall(code)) == _ROOT_CALLS[hook]
    upd = _update(_read(_ADR17))
    for script in _ROOT_CALLS[hook]:
        assert f"`{script}`" in upd, f"{script} (called by {hook}) is not named in the ADR-017 Update"


def test_no_git_hook_calls_stop_claim_gate():
    for hook in ("pre-commit", "commit-msg", "pre-push", "post-checkout", "post-commit", "post-merge"):
        assert "stop_claim_gate" not in _read(f"{_HOOKS}/{hook}"), hook
    upd = _update(_read(_ADR17))
    assert "stop_claim_gate" in upd and "Stop hook" in upd


def test_post_hooks_call_no_tool():
    for hook in ("post-checkout", "post-commit", "post-merge"):
        code = _code_lines(hook)
        assert ".py" not in code and "python" not in code and "$PY" not in code, hook


def test_kit_identity_gate_is_cwd_relative_not_root_prefixed():
    for hook, verb in (("commit-msg", "commit-msg"), ("pre-push", "pre-push")):
        code = _code_lines(hook)
        assert f'python "ops/fleet_kit/fleet_identity.py" {verb} ' in code, hook
        assert "$ROOT/ops/fleet_kit" not in code, hook
    manifest = json.loads(_read("ops/fleet_kit/MANIFEST.json"))
    assert "fleet_identity.py" in json.dumps(manifest)
    upd = _update(_read(_ADR17))
    assert "ops/fleet_kit/fleet_identity.py" in upd and "MANIFEST.json" in upd


def test_pre_push_gates_skip_silently_when_their_file_is_absent_but_pre_commit_does_not():
    pre_push = _code_lines("pre-push")
    for tool in ("sibling_name_sweep", "credential_history_scan"):
        assert f'if [ -f "$ROOT/tools/{tool}.py" ]; then' in pre_push, tool
    for hook in ("pre-commit", "commit-msg"):
        assert "[ -f" not in _code_lines(hook), hook
    upd = _update(_read(_ADR17))
    assert "if [ -f" in upd and "silently" in upd


def test_hook_scan_would_see_a_planted_unlisted_call():
    """Positive control: the extraction regex fires on a planted call and ignores a comment."""
    planted = 'x=1\n"$PY" "$ROOT/tools/new_gate.py" || exit 1\n# "$ROOT/tools/commented.py"\n'
    body = "\n".join(ln for ln in planted.splitlines() if not ln.lstrip().startswith("#"))
    assert set(_ROOT_CALL.findall(body)) == {"tools/new_gate.py"}
    assert set(_ROOT_CALL.findall('"$PY" $ROOT/tools/bare.py')) == {"tools/bare.py"}


# ------------------------------------------------------------------ ADR-018


def test_engine_package_file_set_is_exact():
    got = {p.name for p in (REPO_ROOT / "tft" / "engine").glob("*.py")}
    assert got == set(_ENGINE_FILES)


def test_engine_uses_sqlite3_only_for_its_error_class_and_opens_nothing():
    for name in _ENGINE_FILES:
        tree = ast.parse(_read(f"tft/engine/{name}"))
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                 and isinstance(n.value, ast.Name) and n.value.id == "sqlite3"}
        importers = {n.names[0].name for n in ast.walk(tree) if isinstance(n, ast.Import)}
        if name == "milestones.py":
            assert "sqlite3" in importers and attrs == {"Error"}
        else:
            assert "sqlite3" not in importers, name
        calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        assert "open" not in calls, name
    assert "sqlite3.connect" in _read("tft/rounds/store.py")


def test_engine_routes_are_registered_and_the_guard_the_adr_asked_for_exists():
    routes = _read("dashboard/routes_tft.py")
    for leaf in ("recommend", "milestones", "planner"):
        assert f'equals("/api/tft/engine/{leaf}")' in routes, leaf
    guard = _read("tests/test_tft_engine_guards.py")
    for fn in ("test_engine_name_lives_in_exactly_one_source_file", "test_name_sweep_fires_on_a_planted_copy"):
        assert f"def {fn}" in guard
    assert "agents" in guard and "BANNED_IMPORT_ROOTS" in guard


def _web_engine_route_refs(root=REPO_ROOT):
    """Web file -> the set of engine route paths it names (normalised to a leading slash)."""
    refs = {}
    for path in repo_files(root, ("*.js", "*.mjs", "*.html")):
        rel = relative_posix(path, root)
        if not rel.startswith("web/"):
            continue
        found = {"/" + m.lstrip("/").rstrip("/") for m in _ENGINE_ROUTE_RE.findall(
            path.read_text(encoding="utf-8", errors="replace"))}
        if found:
            refs[rel] = found
    return refs


def test_only_the_comp_book_cards_read_an_engine_route_and_only_the_compbook_routes():
    seen = [relative_posix(p) for p in repo_files(REPO_ROOT, ("*.js",)) if relative_posix(p).startswith("web/js/")]
    assert len(seen) > 50, f"enumeration collapsed: {len(seen)} web js files"
    refs = _web_engine_route_refs()
    # Anchor: the two cards exist and do read the book (an empty map would otherwise pass).
    assert {"web/js/lib/overlay_tft_comps.js", "web/js/panels/tft_comps.js"} <= set(refs), refs
    assert refs.pop(_WEB_PAIRS_READER) == _WEB_PAIRS_ROUTES
    assert set(refs) <= _WEB_ENGINE_READERS, f"unexpected web reader of an engine route: {sorted(set(refs) - _WEB_ENGINE_READERS)}"
    for rel, routes in refs.items():
        assert routes <= _WEB_ENGINE_ROUTES, f"{rel} names a refused engine route: {sorted(routes - _WEB_ENGINE_ROUTES)}"
    routes = _read("dashboard/routes_tft.py")
    for route in sorted(_WEB_ENGINE_ROUTES | _WEB_PAIRS_ROUTES):
        assert f'equals("{route}")' in routes, route
    upd = _update_2026_12_06(_read(_ADR18))
    assert "only these two" in upd and "`solver.py`" in upd and "`compbook.py`" in upd
    assert "Update 2026-12-20 (RM-2240 post-match pairs)" in upd and _WEB_PAIRS_READER in upd


def test_no_web_code_file_spells_the_engine_name():
    """Code files only: the ui_mock JSON is a copy of a route payload, whose ``engine`` field carries the name by design
    (``engine_meta()``); the cards never render that field (their own tests pin it)."""
    from tft.engine import ENGINE_NAME
    hits = [relative_posix(p) for p in repo_files(REPO_ROOT, ("*.js", "*.mjs", "*.html", "*.css"))
            if relative_posix(p).startswith("web/")
            and ENGINE_NAME.lower() in p.read_text(encoding="utf-8", errors="replace").lower()]
    assert hits == []


def _update_2026_12_06(text: str) -> str:
    m = re.search(r"^## Update 2026-12-06 \(s182 Comp Book\)", text, re.M)
    return " ".join(text[m.start():].split()) if m else ""


def test_web_route_scan_fires_on_a_planted_reader(tmp_path):
    web = tmp_path / "web" / "js"
    web.mkdir(parents=True)
    (web / "planted.js").write_text("fetch('/api/tft/engine/planner')\n", encoding="utf-8", newline="\n")
    (web / "book.js").write_text("const U = '/api/tft/engine/compbook/select';\n", encoding="utf-8", newline="\n")
    import subprocess
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    refs = _web_engine_route_refs(tmp_path)
    assert refs == {"web/js/planted.js": {"/api/tft/engine/planner"},
                    "web/js/book.js": {"/api/tft/engine/compbook/select"}}
    # The planted planner reader is refused: outside the readers and outside the allowed routes.
    assert "web/js/planted.js" not in _WEB_ENGINE_READERS
    assert not refs["web/js/planted.js"] <= _WEB_ENGINE_ROUTES
