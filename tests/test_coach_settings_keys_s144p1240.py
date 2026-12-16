"""S144-P-1240 - every top-level config/coach_settings.json key a reader reads is declared.

``config/coach_settings.json`` is gitignored and machine-local; the boot-time validator's
``core/config_validator.py`` ``_COACH_SETTINGS_SPEC`` is the only thing that type-checks it, and
only for the keys it lists. tests/test_rc_config_keys_s144p1234.py ties ops/rc_config.json's
readers to its spec; nothing did the same here.

Measured 2026-12-16 on lane/repo (AST census below). Six modules name the file in code, not
prose; each reads it as a dict:

- ``coach_integration/_coach.py`` (the live SR coach): ``debounce_seconds``, ``timeout_seconds``
  and ``model`` off ``cfg``.
- ``tft/tft_coach_engine.py`` ``TftCoachEngine._apply_config``: ``model`` off ``cfg`` and
  ``debounce_seconds`` / ``timeout`` / ``max_tokens`` through its ``_num(key, ...)`` helper.
- ``core/cost_tracker.py``: ``disabled_coaches`` (its census and owner rule:
  tests/test_cost_tracker_config_keys_s144p1235.py).
- ``core/live_metrics.py`` ``_config_enabled``: ``live_metrics_enabled`` (``_CFG_KEY``).
- ``core/obs_publisher.py`` ``_load_obs_config`` and ``core/highlight_reel.py``
  ``locate_ffmpeg``: the ``obs`` block (core/obs_recorder.py and core/obs_frame_source.py read it
  through the publisher's loader).

Three read keys were declared by no spec, so a wrong type was never reported at boot: ``obs``
(the tracked config/coach_settings.example.json ships it, an object) and ``live_metrics_enabled``
(read as ``is True``, so a quoted "true" left capture off with no report) are now optional typed
keys of the spec, its schema doc and the config/CONFIG_AUTHORITY.md Owns: list.
``timeout_seconds`` is NOT declared: the declared (required) key is ``timeout``, which the TFT
engine reads, and the SR coach reading ``timeout_seconds`` instead is a key mismatch - an
operator's ``timeout`` never reaches the SR coach. Its fix belongs to that file's owner (filed
S144-P-1241), so it sits in ``_UNDECLARED_BASELINE``, which only shrinks.

The other three code mentions are not readers: the validator itself, tools/bootstrap_env_check.py
(an existence check) and tools/build_portable.py (its host-config list). ``tft_pbe`` is declared
and read by nothing on purpose (RM-292 b: a tolerated legacy key, pinned by
tests/test_rm292b_pbe_coach_retired.py).
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from core import config_validator as cv
from tests._repo_walk import REPO_ROOT, iter_repo_files, relative_posix
from tests.test_cost_tracker_config_keys_s144p1235 import _OWNERS, cost_tracker_reads

_COACH_FILE = "config/coach_settings.json"
_COACH_EXAMPLE = "config/coach_settings.example.json"
_COACH_SCHEMA = "config/schema/coach_settings.schema.json"
_AUTHORITY_DOC = "config/CONFIG_AUTHORITY.md"

_SR_COACH = "coach_integration/_coach.py"
_TFT_ENGINE = "tft/tft_coach_engine.py"
_LIVE_METRICS = "core/live_metrics.py"
_OBS_PUBLISHER = "core/obs_publisher.py"
_HIGHLIGHT_REEL = "core/highlight_reel.py"
_COST_TRACKER = "core/cost_tracker.py"

# Code (not prose) mentions of the file that are not readers of its keys.
_NOT_READERS = frozenset({"core/config_validator.py", "tools/bootstrap_env_check.py", "tools/build_portable.py"})

# Read, and declared by no spec. Only shrinks. S144-P-1241: the SR coach reads `timeout_seconds`
# where the spec (and the TFT engine) say `timeout`.
_UNDECLARED_BASELINE: frozenset[str] = frozenset({"timeout_seconds"})

# Declared, read by nothing, on purpose (RM-292 b).
_TOLERATED_UNREAD = frozenset({"tft_pbe"})

# S144-P-1240: the two keys this slice declared, with their types.
_NEW_KEYS = {"obs": "object", "live_metrics_enabled": "boolean"}


def _tree(rel: str) -> ast.Module:
    return ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))


def _consts(tree: ast.Module) -> dict[str, str]:
    out: dict[str, str] = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            out[node.targets[0].id] = node.value.value
    return out


def _key(node: ast.AST, consts: dict[str, str]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return consts.get(node.id)
    return None


def _reads(scope: ast.AST, receiver: str, consts: dict[str, str]) -> set[str]:
    """Keys read off a Name receiver: ``r.get(k)``, ``r[k]`` (load) and ``k in r``; k a literal or constant."""
    keys: set[str] = set()
    for node in ast.walk(scope):
        key = None
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == receiver
            and node.args
        ):
            key = _key(node.args[0], consts)
        elif (
            isinstance(node, ast.Subscript)
            and isinstance(node.ctx, ast.Load)
            and isinstance(node.value, ast.Name)
            and node.value.id == receiver
        ):
            key = _key(node.slice, consts)
        elif (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and isinstance(node.ops[0], (ast.In, ast.NotIn))
            and isinstance(node.comparators[0], ast.Name)
            and node.comparators[0].id == receiver
        ):
            key = _key(node.left, consts)
        if key is not None:
            keys.add(key)
    return keys


def _helper_keys(scope: ast.AST, helper: str) -> set[str]:
    """First-argument literal keys of calls to a local key-reading helper (``_num("timeout", ...)``)."""
    return {
        node.args[0].value
        for node in ast.walk(scope)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == helper
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    }


def _fn(tree: ast.AST, name: str) -> ast.AST:
    found = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    assert len(found) == 1, f"function {name} is defined {len(found)} times, expected once"
    return found[0]


def _census() -> dict[str, set[str]]:
    sr = _tree(_SR_COACH)
    tft = _tree(_TFT_ENGINE)
    apply_config = _fn(tft, "_apply_config")
    lm = _tree(_LIVE_METRICS)
    pub = _tree(_OBS_PUBLISHER)
    reel = _tree(_HIGHLIGHT_REEL)
    coach_owned = {k for k, (owner, _t) in _OWNERS.items() if owner == _COACH_FILE}
    return {
        _SR_COACH: _reads(sr, "cfg", _consts(sr)),
        f"{_TFT_ENGINE}::_apply_config": _reads(apply_config, "cfg", _consts(tft))
        | _helper_keys(apply_config, "_num"),
        f"{_LIVE_METRICS}::_config_enabled": _reads(_fn(lm, "_config_enabled"), "data", _consts(lm)),
        f"{_OBS_PUBLISHER}::_load_obs_config": _reads(_fn(pub, "_load_obs_config"), "full", _consts(pub)),
        f"{_HIGHLIGHT_REEL}::locate_ffmpeg": _reads(_fn(reel, "locate_ffmpeg"), "doc", _consts(reel)),
        _COST_TRACKER: cost_tracker_reads() & coach_owned,
    }


def _read_keys() -> set[str]:
    return set().union(*_census().values())


def _spec_keys() -> set[str]:
    spec = cv._COACH_SETTINGS_SPEC
    return set(spec.required_keys) | set(spec.optional_keys)


def _code_mentions(root: Path = REPO_ROOT) -> set[str]:
    """Tracked non-test .py files holding a ``coach_settings.json`` string constant that is not a docstring."""
    out: set[str] = set()
    for path in iter_repo_files(root, ("*.py",)):
        rel = relative_posix(path, root)
        if rel.startswith(("tests/", "ops/fleet_kit/")) or "/tests/" in rel:
            continue
        source = path.read_text(encoding="utf-8")
        if "coach_settings.json" not in source:
            continue
        tree = ast.parse(source)
        docs = {
            id(n.body[0].value)
            for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and n.body
            and isinstance(n.body[0], ast.Expr)
            and isinstance(n.body[0].value, ast.Constant)
        }
        if any(
            isinstance(n, ast.Constant) and isinstance(n.value, str) and "coach_settings.json" in n.value
            and id(n) not in docs
            for n in ast.walk(tree)
        ):
            out.add(rel)
    return out


def test_census_is_anchored() -> None:
    """Each reader yields the keys it is known to read; an empty or mis-scoped census would pass the set checks."""
    census = _census()
    assert {"debounce_seconds", "model"} <= census[_SR_COACH]
    assert census[f"{_TFT_ENGINE}::_apply_config"] == {"model", "debounce_seconds", "timeout", "max_tokens"}
    assert census[f"{_LIVE_METRICS}::_config_enabled"] == {"live_metrics_enabled"}
    assert census[f"{_OBS_PUBLISHER}::_load_obs_config"] == {"obs"}
    assert census[f"{_HIGHLIGHT_REEL}::locate_ffmpeg"] == {"obs"}
    assert census[_COST_TRACKER] == {"disabled_coaches"}


def test_every_code_mention_is_a_census_reader_or_a_named_non_reader() -> None:
    """A new module that opens the file must join the census (or name why it reads no key)."""
    readers = {name.split("::", 1)[0] for name in _census()}
    mentions = _code_mentions()
    assert {_SR_COACH, _TFT_ENGINE, _LIVE_METRICS} <= mentions, "mention scan anchor"
    assert mentions - readers - _NOT_READERS == set(), sorted(mentions - readers - _NOT_READERS)
    assert _NOT_READERS <= mentions, f"a named non-reader no longer names the file: {sorted(_NOT_READERS - mentions)}"


def test_every_read_key_is_declared() -> None:
    undeclared = _read_keys() - _spec_keys() - _UNDECLARED_BASELINE
    assert not undeclared, f"read from {_COACH_FILE} but not declared in _COACH_SETTINGS_SPEC: {sorted(undeclared)}"


def test_undeclared_baseline_is_exact() -> None:
    """A baseline key that left every reader, or was declared, must leave the baseline."""
    assert _read_keys() - _spec_keys() == _UNDECLARED_BASELINE


def test_every_declared_key_is_read() -> None:
    assert _spec_keys() - _read_keys() == _TOLERATED_UNREAD


@pytest.mark.parametrize(("key", "type_name"), sorted(_NEW_KEYS.items()))
def test_new_key_is_an_optional_typed_key(key: str, type_name: str) -> None:
    spec = cv._COACH_SETTINGS_SPEC
    assert key in spec.optional_keys
    assert spec.field_types[key] == type_name
    schema = json.loads((REPO_ROOT / _COACH_SCHEMA).read_text(encoding="utf-8"))
    assert key in schema["optional_keys"]
    assert schema["field_types"][key] == type_name
    assert key in schema["_notes"], f"{_COACH_SCHEMA} _notes has no entry for {key!r}"


def _owns_list() -> set[str]:
    text = (REPO_ROOT / _AUTHORITY_DOC).read_text(encoding="utf-8")
    match = re.search(
        r"^### config/coach_settings\.json[^\n]*\n\s*Owns:\n(.*?)\n\n", text, flags=re.MULTILINE | re.DOTALL,
    )
    assert match, f"{_AUTHORITY_DOC} lost the Owns: list of its config/coach_settings.json section"
    return set(re.findall(r"`([a-z_]+)`", match.group(1)))


def test_authority_doc_owns_every_declared_key() -> None:
    missing = _spec_keys() - _owns_list()
    assert not missing, f"{_AUTHORITY_DOC}: declared keys missing from the coach_settings.json Owns: list: {sorted(missing)}"


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(data).encode("utf-8"))


def _issues_for(result: cv.ValidationResult, key: str) -> list[str]:
    return [issue for issue in result.issues if f"'{key}'" in issue]


def test_shipped_example_validates_clean(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The tracked example (which ships an ``obs`` block) validates with no issue once declared."""
    monkeypatch.setattr(cv, "APP_DIR", tmp_path)
    data = json.loads((REPO_ROOT / _COACH_EXAMPLE).read_text(encoding="utf-8"))
    assert isinstance(data.get("obs"), dict), "example anchor: it ships an obs object"
    _write(tmp_path / _COACH_FILE, data)
    assert cv._validate_coach_settings().issues == []


@pytest.mark.parametrize(
    ("key", "good", "bad"),
    [("obs", {"enabled": False}, "off"), ("live_metrics_enabled", True, "true")],
)
def test_a_mistyped_new_key_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, good: object, bad: object,
) -> None:
    monkeypatch.setattr(cv, "APP_DIR", tmp_path)
    data = json.loads((REPO_ROOT / _COACH_EXAMPLE).read_text(encoding="utf-8"))
    data[key] = good
    _write(tmp_path / _COACH_FILE, data)
    assert _issues_for(cv._validate_coach_settings(), key) == []
    data[key] = bad
    _write(tmp_path / _COACH_FILE, data)
    assert _issues_for(cv._validate_coach_settings(), key), f"a {type(bad).__name__} {key!r} was not reported"


def test_census_reads_every_shape() -> None:
    """Positive control: literal and constant keys, the helper's first argument; no store, no other receiver."""
    tree = ast.parse(
        "K = 'k'\n"
        "def f(cfg, other):\n"
        "    cfg.get('a', 1)\n"
        "    cfg['b']\n"
        "    'c' in cfg\n"
        "    cfg.get(K)\n"
        "    cfg['e'] = 1\n"
        "    other.get('f')\n"
        "    _num('g', 1)\n"
        "    _num(K, 1)\n",
    )
    assert _reads(tree, "cfg", _consts(tree)) == {"a", "b", "c", "k"}
    assert _helper_keys(tree, "_num") == {"g"}


def test_mention_scan_skips_docstrings_and_test_code(tmp_path: Path) -> None:
    """Positive control for the mention scan: code counts; a docstring and test code do not."""
    for rel, body in (
        ("core/doc_only.py", '"""Reads config/coach_settings.json."""\n'),
        ("core/code.py", 'P = "config/coach_settings.json"\n'),
        ("tests/test_x.py", 'P = "config/coach_settings.json"\n'),
    ):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(body.encode("ascii"))
    assert _code_mentions(tmp_path) == {"core/code.py"}
