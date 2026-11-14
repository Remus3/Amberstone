"""S144-P-923 - the claims in ``config/FEATURE_POLICY.md`` are pinned against ``core/feature_policy.py``.

``config/FEATURE_POLICY.md`` is the policy matrix reference and had no test naming it (measured 2026-11-14: no file
under ``tests/`` mentions it). Read against the code it was stale in four places:
  * it never mentioned ``vod_record`` (RM-637, ADR-016), a feature in every mode's known set whose safe default is
    DISABLED, nor the top-level ``_vod_record_queues`` allowlist, and it said "all decisions default to allow" and "no
    existing feature is disabled by default";
  * its fallback table said a JSON parse error at startup reports status ``missing``; ``_PolicyCache._initial_load``
    reports ``invalid_reload_retained`` (with an "Initial load failed" warning);
  * its status table described ``default`` as the no-file state, which is ``missing``; ``default`` is only the
    constructor's initial value, overwritten by ``_initial_load`` before anything can read it, and the ``error``
    status ``get_policy_state`` returns on an internal failure was not listed;
  * it said a reload is rejected for bad JSON, a non-object top level or a bad decision value, but a known mode block
    that is not an object is rejected too.

Pinned here, each value read from the source (parsed with ``ast``, never trusting the doc) or measured by driving a
real ``_PolicyCache`` over a temp file:
  * the doc is 7-bit ASCII with LF only, and the paths and symbols it names are tracked / defined;
  * the mode keys and feature names the doc lists equal ``_KNOWN_FEATURES``; the default-off set equals
    ``_DEFAULT_OFF_FEATURES`` and the doc names each member and the queue-allowlist key;
  * the status table lists every ``_STATUS_*`` constant plus ``error``;
  * every row of the two fallback tables states the status a real cache reports in that condition;
  * the shipped ``config/feature_flags.json`` decides only known mode / feature pairs, all ``allow``;
  * the coaching gates named under "When disabled" exist in the files the doc names;
  * the "no consumer" claim holds: nothing outside ``core/metrics_cache.py`` reads the policy fields or calls
    ``get_summary``, and the doc's 5 s refresh equals ``REFRESH_INTERVAL_S``.
"""
from __future__ import annotations

import ast
import json
import re
import subprocess

from tests._repo_walk import REPO_ROOT

_DOC = "config/FEATURE_POLICY.md"
_RAW = (REPO_ROOT / _DOC).read_bytes()
_TEXT = _RAW.decode("utf-8")
_FP = "core/feature_policy.py"


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _tracked() -> set[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    return {p for p in out.split("\0") if p}


def _assigned(rel: str, name: str) -> ast.expr:
    for node in ast.parse(_read(rel)).body:
        target = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        elif isinstance(node, ast.AnnAssign):
            target = node.target
        if isinstance(target, ast.Name) and target.id == name:
            return node.value  # type: ignore[return-value]
    raise AssertionError(f"{rel} has no top-level {name}")


def _known_features() -> dict[str, set[str]]:
    node = _assigned(_FP, "_KNOWN_FEATURES")
    assert isinstance(node, ast.Dict)
    out: dict[str, set[str]] = {}
    for k, v in zip(node.keys, node.values):
        assert isinstance(k, ast.Constant) and isinstance(v, ast.Set)
        out[k.value] = {e.value for e in v.elts}  # type: ignore[attr-defined]
    return out


def _default_off() -> set[str]:
    node = _assigned(_FP, "_DEFAULT_OFF_FEATURES")
    assert isinstance(node, ast.Call), "expected frozenset({...})"
    inner = node.args[0]
    assert isinstance(inner, ast.Set)
    return {e.value for e in inner.elts}  # type: ignore[attr-defined]


def _status_constants() -> set[str]:
    out = set()
    for node in ast.parse(_read(_FP)).body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id.startswith("_STATUS_")
                and isinstance(node.value, ast.Constant)):
            out.add(node.value.value)
    return out


def _section(heading: str) -> str:
    """Text from ``heading`` to the next ``## `` heading (or the end)."""
    block = _TEXT.split(heading, 1)[1]
    return re.split(r"\n## ", block, maxsplit=1)[0]


def _table_rows(block: str, header_start: str) -> list[list[str]]:
    """Cells of the markdown table in ``block`` whose header row starts with ``header_start``."""
    lines = block.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith(header_start))
    rows = []
    for line in lines[start + 1:]:
        if not line.startswith("|"):
            break
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if set("".join(cells)) <= set("-: "):
            continue
        rows.append(cells)
    return rows


def _bt(cell: str) -> str:
    m = re.fullmatch(r"`([^`]+)`", cell)
    assert m, cell
    return m.group(1)


def test_doc_is_ascii_and_lf() -> None:
    assert _RAW.isascii(), "config/FEATURE_POLICY.md must be 7-bit ASCII"
    assert b"\r" not in _RAW, "config/FEATURE_POLICY.md must use LF only"


def test_named_paths_are_tracked_and_named_symbols_exist() -> None:
    tracked = _tracked()
    for rel in ("config/feature_flags.json", "core/feature_policy.py", "core/metrics_cache.py"):
        assert rel in _TEXT, rel
        assert rel in tracked, rel
    src = _read(_FP)
    for sym in ("is_allowed", "get_policy_state", "write_disabled_placeholder", "_PolicyCache"):
        assert sym in _TEXT, sym
        assert re.search(rf"^(def|class) {sym}\b", src, re.M), sym
    assert "MetricsCache._read_policy_state" in _TEXT
    assert "def _read_policy_state" in _read("core/metrics_cache.py")


def test_mode_keys_and_features_equal_the_known_set() -> None:
    known = _known_features()
    modes = {_bt(r[0]) for r in _table_rows(_section("## Supported Modes"), "| mode key")}
    assert modes == set(known), "the Supported Modes table must list exactly the modes core/feature_policy.py knows"
    shape = _section("## Matrix Shape")
    for mode in known:
        assert f'"{mode}"' in shape, mode
    heads = set(re.findall(r"^### (\w+)", _section("## Supported Features"), re.M))
    assert heads == set().union(*known.values()), "one '### <feature>' per known feature"
    for feat in heads:
        assert f'"{feat}"' in shape, f"Matrix Shape must show {feat}"
    # Per mode, the JSON block lists that mode's features minus the default-off ones (shown in prose below it).
    for mode, feats in known.items():
        m = re.search(rf'"{mode}":\s*\{{(.*?)\}}', shape, re.S)
        assert m, mode
        assert set(re.findall(r'"(\w+)":', m.group(1))) == feats - _default_off(), mode


def test_default_off_features_are_named_and_the_all_allow_claim_is_gone() -> None:
    off = _default_off()
    assert off, "the code has at least one default-off feature, so the doc must say so"
    default_section = _section("## Default Behavior")
    for feat in off:
        assert feat in default_section, f"Default Behavior must name the default-off feature {feat}"
    assert "No existing feature is disabled by default" not in _TEXT
    assert "all decisions default to `\"allow\"`" not in _TEXT
    assert "all decisions default to \"allow\"" not in _TEXT
    key = re.search(r'_VOD_RECORD_QUEUES_KEY = "([^"]+)"', _read(_FP))
    assert key, "queue allowlist key constant moved"
    assert key.group(1) in _TEXT, "the doc must name the vod_record queue allowlist key"


def test_status_table_lists_every_status_constant_plus_error() -> None:
    rows = _table_rows(_section("## Policy Source Status Values"), "| status")
    listed = {_bt(r[0]) for r in rows}
    assert listed == _status_constants() | {"error"}
    assert '"policy_source_status":  "error"' in _read(_FP)
    by = {_bt(r[0]): r[1] for r in rows}
    assert "No file" not in by["default"], "a missing file reports `missing`, not `default`"
    assert "constructor" in by["default"] or "never" in by["default"]


def _status_after(tmp_path, condition: str) -> str:
    from core import feature_policy as fp

    path = tmp_path / "feature_flags.json"
    if condition == "missing at startup":
        return fp._PolicyCache(tmp_path / "absent.json")._status
    if condition == "parse error at startup":
        path.write_text("{not json", encoding="utf-8")
        return fp._PolicyCache(path)._status
    good = {"_version": 1, "sr": {"live_coaching": "allow"}}
    path.write_text(json.dumps(good), encoding="utf-8")
    cache = fp._PolicyCache(path)
    if condition == "loaded":
        return cache._status
    if condition == "invalid reload":
        path.write_text("{not json", encoding="utf-8")
        cache._mtime = -2.0  # force the mtime comparison to see a change
        cache._check_reload()
        return cache._status
    if condition == "malformed decision":
        path.write_text(json.dumps({"sr": {"live_coaching": "maybe"}}), encoding="utf-8")
        cache._mtime = -2.0
        cache._check_reload()
        return cache._status
    if condition == "unknown key":
        path.write_text(json.dumps({"sr": {"live_coaching": "allow", "nope": "allow"}, "moon": {}}), encoding="utf-8")
        cache._mtime = -2.0
        cache._check_reload()
        return cache._status
    if condition == "disappears":
        path.unlink()
        cache._check_reload()
        return cache._status
    raise AssertionError(condition)


def test_fallback_rows_state_the_status_a_real_cache_reports(tmp_path) -> None:
    block = _section("## Fallback and Warning Behavior")
    startup = _table_rows(block, "| condition")
    runtime_block = block.split("**After a valid policy file", 1)[1]
    runtime = _table_rows(runtime_block, "| condition")
    expected_startup = {
        "File missing at startup": "missing at startup",
        "JSON parse error at startup": "parse error at startup",
        "Unknown mode key, file missing at startup": "missing at startup",
        "Unknown feature key, file missing at startup": "missing at startup",
    }
    expected_runtime = {
        "Invalid reload (bad JSON, wrong type)": "invalid reload",
        "Malformed decision value": "malformed decision",
        "Unknown mode/feature key": "unknown key",
        "File disappears after valid load": "disappears",
    }
    assert {r[0] for r in startup} == set(expected_startup)
    assert {r[0] for r in runtime} == set(expected_runtime)
    for rows, table in ((startup, expected_startup), (runtime, expected_runtime)):
        for cells in rows:
            doc_status = _bt(cells[2])
            real = _status_after(tmp_path, table[cells[0]])
            assert doc_status == real, f"{cells[0]!r}: doc says {doc_status!r}, cache reports {real!r}"


def test_startup_fallback_rows_name_the_vod_record_exception() -> None:
    block = _section("## Fallback and Warning Behavior")
    startup = block.split("**After a valid policy file", 1)[0]
    for feat in _default_off():
        assert feat in startup, f"the startup fallback must say {feat} defaults to disabled, not allow"


def test_rejected_reload_causes_match_the_validator() -> None:
    src = _read(_FP)
    assert "is not an object" in src and "mode '{key}' block is not an object" in src
    section = _section("## Hot-Reload Behavior")
    assert "mode block that is not an object" in section or "mode block is not an object" in section


def test_shipped_flags_file_decides_only_known_pairs_and_all_allow() -> None:
    known = _known_features()
    data = json.loads(_read("config/feature_flags.json"))
    for key, block in data.items():
        if key.startswith("_"):
            continue
        assert key in known, key
        for feat, dec in block.items():
            assert feat in known[key], (key, feat)
            assert dec == "allow", (key, feat)
    for feat in _default_off():
        assert not any(feat in b for k, b in data.items() if not k.startswith("_")), (
            f"the doc says the shipped file leaves {feat} unset (default off); update the doc if that changes"
        )
    assert re.search(r"shipped.*feature_flags\.json.*(allow|every)", _section("## Default Behavior"), re.S | re.I)


def test_disabled_gates_named_in_the_doc_exist() -> None:
    def defs(rel: str) -> set[str]:
        return {n.name for n in ast.walk(ast.parse(_read(rel)))
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}

    assert "_submit_coaching" in defs("core/sr_aram_worker.py")
    assert 'is_allowed("sr", "live_coaching")' in _read("core/sr_aram_worker.py")
    for mod in ("aram_coach", "arena_coach", "brawl_coach"):
        rel = f"coaches/{mod}.py"
        assert {"_run_coach", "_run_vision"} <= defs(rel), rel
        assert mod in _TEXT
        text = _read(rel)
        assert "from core.feature_policy import" in text and '"live_coaching"' in text, rel
    assert "TftWorker" in defs("core/tft_worker.py")
    tft = _read("core/tft_worker.py")
    assert 'is_allowed("tft", "tft_vision_analysis")' in tft
    assert '"live_coaching"' in tft
    assert "TftLiveAnalysis" in defs("tft/tft_live_analysis.py")
    for sym in ("SrAramWorker._submit_coaching()", "TftWorker", "TftLiveAnalysis"):
        assert sym in _TEXT, sym
    assert "SrAramWorker" in defs("core/sr_aram_worker.py")


def test_no_consumer_claim_and_refresh_interval_hold() -> None:
    assert "NO CONSUMER" in _TEXT and "RM-298a" in _TEXT
    offenders = []
    for rel in sorted(_tracked()):
        if not rel.endswith((".py", ".js", ".mjs", ".html")):
            continue
        if rel.startswith(("tests/", "docs/", "agents/daemon_slayer/tests/")):
            continue
        if rel in ("core/metrics_cache.py", _FP, "tools/run_phase2_perf.py"):
            continue
        text = _read(rel)
        if "policy_source_status" in text or ".get_summary(" in text:
            offenders.append(rel)
    assert offenders == [], (
        f"{offenders} now read the policy fields or MetricsCache.get_summary(): the 'NO CONSUMER' chain in "
        "config/FEATURE_POLICY.md (RM-298a) is stale"
    )
    web = [r for r in _tracked() if r.startswith(("dashboard/", "web/"))
           and r.endswith((".py", ".js", ".mjs", ".html", ".css"))
           and "policy_source_status" in _read(r)]
    assert web == []
    interval = re.search(r"^REFRESH_INTERVAL_S: float = ([0-9.]+)", _read("core/metrics_cache.py"), re.M)
    assert interval
    assert f"~{int(float(interval.group(1)))}s (MetricsCache refresh interval" in _TEXT
