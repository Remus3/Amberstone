"""FLEET-KIT v38 (MAIN 2026-12-13 1550 ORDER to all ten, cumulative v34 to v38).

RC was at v37 (`85386c2864`). v38 changes twelve kit .py files plus MANIFEST.json;
FLEET-COMMON.md is unchanged (no re-embed).
- fleet_lanes: lane disk floor. `try_acquire_lane` refuses `disk_floor` while the free
  space is below lanes.json `min_free_gb` (default 25, 0 = off), logs it and notes a
  `disk` pause; an unreadable reading admits.
- fleet_claims: a denied shell row carries the scrubbed `command`, and a SUITE-GATE deny
  names its fail-closed shape.
- fleet_done: `archive --auto` also moves old dated records, never carried items.
- every kit .py file is ruff-clean, so ruff.toml no longer exempts ops/fleet_kit.
CLAUDE.md carries the RC "KIT v38" line naming this guard; long form in
docs/FLEET_KIT_ADOPTION.md.
"""
from __future__ import annotations

import fnmatch
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "ops" / "fleet_kit"
V38_MANIFEST_SHA256 = "5ab033e6c7c668b9d89b1c2b8861d6aaa31d6631b82c389875dcf3313e9bd013"
V38_COMMON_BLOCK_SHA256 = "2d68f193cdb12a41418b09eba8080768807308a03aac4b1725ca8cfa4bdc3ca4"
# Section 1 of the ORDER: the files v38 changed since v37.
V38_CHANGED = {
    "fleet_board.py": "7ef044ec4674fc7abdb004d69f4a83a3cefcb21c38e54dc5947b7601982355cc",
    "fleet_checklist.py": "1683b539c7caa7e2138c2958e0a743056ac91496906449ab79cc57d1bf4536a0",
    "fleet_claims.py": "f892ca6d606b91bf9832cbd0bb916848f69302c58b8d8893f97062bd6d579526",
    "fleet_done.py": "a6714380c25eadc71a42125b2c8a39a783fbef07a5754c84804e34e84881bd23",
    "fleet_gitlock.py": "11f969ab866e93bf3dbbebca25e0c64040327301760b26a966d20af230adc805",
    "fleet_headless.py": "7703878346b4f962db058b30dd90448ab13cfe92c2bb58d7ea3cbfac6e93e265",
    "fleet_identity.py": "36cfe81ddf68d5393b669c9cebc49610870aa12ca4a7560af5d86022d13ac1f1",
    "fleet_inbox.py": "648af18b3b73b1520ed43eea2c1e876cc0f1b3ee44b7e5cdd8e3471052c10e8c",
    "fleet_lanes.py": "aa8386b7666ed81d472c47a4fbea9dfe0477fd27be70bb96debcb7a2c678d66b",
    "fleet_rewrite.py": "c2f4de6462c0246985c208660b46018ccaaee0795346c7ace26925316788feaf",
    "fleet_secrets.py": "b80a40b896cfb54361b7a4f309e83addecca4de6e2326ecb4718867dc3a2ef28",
    "fleet_subagent_first.py": "3401515ca89b5fb8adc5403a1633d1590dae0e12b5690b97ae808e8c7aa22069",
}
BEGIN, END = "<!-- FLEET-COMMON BEGIN -->\n", "<!-- FLEET-COMMON END -->"


def _load(name):
    if str(KIT) not in sys.path:
        sys.path.insert(0, str(KIT))  # kit modules import each other by name
    spec = importlib.util.spec_from_file_location(f"rc_v38_probe_{name}", KIT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_vendored_kit_still_carries_the_v38_files_at_v39_bytes_and_conforms():
    raw = (KIT / "MANIFEST.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == V38_MANIFEST_SHA256
    man = json.loads(raw.decode("ascii"))
    assert man["version"] == 39 and len(man["files"]) == 25
    assert man["common_block_sha256"] == V38_COMMON_BLOCK_SHA256
    for name, want in V38_CHANGED.items():
        assert man["files"][name] == want, name
    checked = 0
    for name, want in man["files"].items():
        assert hashlib.sha256((KIT / name).read_bytes()).hexdigest() == want, name
        checked += 1
    assert checked == 25
    fh = _load("fleet_headless")
    assert (fh.KIT_VERSION, fh.KIT_PATCH) == (39, 0)
    assert fh.conformance(ROOT) == []


def test_the_common_block_is_unchanged_from_v37():
    text = (ROOT / "CLAUDE.md").read_bytes().decode("ascii")
    block = text[text.index(BEGIN) + len(BEGIN):text.index(END)]
    assert block.encode("ascii") == (KIT / "FLEET-COMMON.md").read_bytes()
    assert hashlib.sha256(block.encode("ascii")).hexdigest() == V38_COMMON_BLOCK_SHA256


def test_claude_md_and_the_adoption_doc_name_this_guard():
    claude = (ROOT / "CLAUDE.md").read_text(encoding="ascii")
    rules = claude[claude.index(END):]
    line = next(ln for ln in rules.splitlines() if ln.startswith("**KIT v38 (MAIN 2026-12-13 1550"))
    for needle in ("disk_floor", "min_free_gb", "ruff", "tests/test_fleet_kit_v38.py"):
        assert needle in line, needle
    doc = (ROOT / "docs" / "FLEET_KIT_ADOPTION.md").read_text(encoding="ascii")
    assert "## KIT v38 (MAIN 2026-12-13 1550" in doc


# -------------------------------------------------------------- lane disk floor


@pytest.fixture
def lanes(tmp_path, monkeypatch):
    """The kit lane module on a throwaway tree, with a test-owned lanes.json."""
    mod = _load("fleet_lanes")
    cfg = tmp_path / "lanes.json"
    cfg.write_text("{}", encoding="ascii")
    monkeypatch.setenv(mod.CONFIG_ENV, str(cfg))
    mod.test_config = cfg
    mod.test_tree = tmp_path / "tree"
    mod.test_tree.mkdir()
    return mod


def _acquire(mod, free_gb):
    reading = {"free_ram_mb": 1e6, "cpu_pct": 0.0, "free_disk_gb": free_gb}
    return mod.try_acquire_lane(mod.test_tree, "RC", "ds", "r1", admit=lambda: reading)


def _rows(path):
    return [json.loads(ln) for ln in path.read_text(encoding="ascii").splitlines()]


def test_v38_the_disk_floor_default_is_25_gb_and_bounded(lanes):
    assert lanes.CONFIG_DEFAULTS["min_free_gb"] == 25.0
    assert lanes.CONFIG_BOUNDS["min_free_gb"][1] == 0.0
    assert lanes.load_config()["min_free_gb"] == 25.0
    assert "disk" in lanes.PAUSE_REASONS


def test_v38_a_lane_below_the_floor_is_refused_logged_and_writes_no_lock(lanes):
    res = _acquire(lanes, 24.9)
    assert res["ok"] is False and res["refused"] == "disk_floor"
    assert "24.9 GB" in res["reason"] and "25 GB" in res["reason"]
    assert not list(lanes.test_tree.rglob("*.lock"))
    (row,) = _rows(lanes.test_tree / lanes.DISK_LOG_REL)
    assert (row["event"], row["lane"], row["free_gb"], row["floor_gb"]) == (
        "disk-floor", "ds", 24.9, 25.0)
    (pause,) = _rows(lanes.test_tree / lanes.PAUSE_LOG_REL)
    assert (pause["reason"], pause["lane"]) == ("disk", "ds")


@pytest.mark.parametrize("free_gb", [25.0, 500.0, None])
def test_v38_a_lane_at_or_above_the_floor_or_unread_is_admitted(lanes, free_gb):
    res = _acquire(lanes, free_gb)
    assert res["ok"] is True, res
    assert not (lanes.test_tree / lanes.DISK_LOG_REL).exists()
    lanes.release_lane(res)


@pytest.mark.parametrize(("floor", "free_gb", "admitted"),
                         [(0, 1.0, True), (100, 60.0, False), (10, 12.0, True)])
def test_v38_the_machine_config_moves_the_floor_and_zero_is_off(lanes, floor, free_gb, admitted):
    lanes.test_config.write_text(json.dumps({"min_free_gb": floor}), encoding="ascii")
    res = _acquire(lanes, free_gb)
    assert res["ok"] is admitted, res
    if admitted:
        lanes.release_lane(res)
    else:
        assert res["refused"] == "disk_floor"


def test_v38_the_real_disk_reading_takes_the_lowest_readable_drive(lanes, monkeypatch, tmp_path):
    assert lanes.free_disk_gb([None, tmp_path / "not" / "there"]) > 0
    assert lanes.free_disk_gb([None]) is None
    # Off pytest the tree drive is read: the skip is the env marker, nothing else.
    assert lanes._disk_reading(None, tmp_path) is None
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    monkeypatch.setattr(lanes, "free_disk_gb", lambda paths: 7.0 if paths[0] == tmp_path else None)
    assert lanes._disk_reading(None, tmp_path) == 7.0


def test_v38_status_prints_the_floor_and_the_reading(lanes):
    reading = {"free_ram_mb": 1e6, "cpu_pct": 0.0, "free_disk_gb": 31.5}
    doc = lanes.status(trees={"RC": lanes.test_tree}, admit=lambda: reading)
    assert "disk floor: 25 GB, free 31.5 GB" in lanes.status_lines(doc)


# -------------------------------------------------------------- claims deny log


@pytest.mark.parametrize(("command", "shape"), [
    ("python -m pytest", "no file named"),
    ("python -m pytest tests", "directory"),
    ("python -m pytest @files.txt", "@argsfile"),
    ("python -m pytest $FILES", "variable expansion"),
    ("python -m pytest $(cat files.txt)", "$(...)"),
    ("python -m pytest tests/test_a.py tests/test_b.py -q", None),
])
def test_v38_a_suite_gate_deny_names_its_shape(command, shape):
    claims = _load("fleet_claims")
    assert claims.suite_shape(command) == shape
    assert claims.bare_whole_suite(command) is (shape is not None)


def test_v38_a_denied_command_is_logged_scrubbed_with_its_shape(tmp_path):
    claims = _load("fleet_claims")
    secret = "sk-" + "ant-" + "a1b2c3d4e5f6"
    payload = {"tool_name": "Bash", "session_id": "s", "agent_id": "a", "cwd": str(tmp_path),
               "tool_input": {"command": f"API_KEY={secret} python -m pytest tests"}}
    out = claims.run_hook(json.dumps(payload),
                          env={"CLAUDE_PROJECT_DIR": str(tmp_path), claims.ENV_MODE: "deny"})
    reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
    assert reason.startswith("SUITE-GATE: ") and reason.endswith("(shape: directory)")
    (row,) = _rows(tmp_path / claims.LOG_REL)
    assert row["shape"] == "directory"
    assert "pytest tests" in row["command"] and secret not in row["command"]
    assert len(claims.scrub_command("x" * 2000)) == claims.COMMAND_LOG_MAX == 400


# ------------------------------------------------------------ hand-off archive


def test_v38_archive_auto_moves_old_dated_records_and_never_a_carried_one(tmp_path):
    done = _load("fleet_done")
    filler = "  " + "x" * 9000
    text = "\n".join([
        "SESSION: 12", "", "Carried forward (not acted on yet):",
        "NOTE (session 8, 2026-12-01): carried record stays.", "",
        "NOTE (session 9, 2026-12-02): oldest movable.", filler, "",
        "Status (session 10 /done): still WAITING on MAIN.", filler, "",
        "Read back (session 11): second movable.", filler, "",
        "Status (session 12 /done): newest stays.", filler, ""])
    handoff = tmp_path / "RC-NEXT-SESSION.txt"
    handoff.write_text(text, encoding="ascii", newline="\n")
    plain = done.archive(tmp_path, apply=False)
    assert plain["moved"] == [], "a plain archive does not trim"
    doc = done.archive(tmp_path, apply=True, target=done.HANDOFF_SOON_BYTES)
    assert doc["applied"] and doc["moved"] == ["NOTE (session 9, 2026-12-02)"]
    left = handoff.read_text(encoding="ascii")
    assert doc["bytes_after"] == len(left) < done.HANDOFF_SOON_BYTES
    for kept in ("carried record stays", "still WAITING", "second movable", "newest stays"):
        assert kept in left, kept
    assert "oldest movable" in (tmp_path / doc["archive"]).read_text(encoding="ascii")


# ------------------------------------------------------------------------- ruff


# Not a rule ratchet (no --select): whole-config runs, the default set and RC's own.
_NO_CONFIG = "--isolated"


def _need_ruff():
    """Skip where ruff is absent (the docs-guards job), so an unread kit never passes.

    The ci `check` job sets RC_REQUIRE_RUFF=1 on its own step, which turns the skip into
    a failure there.
    """
    if importlib.util.find_spec("ruff") is None:
        why = "ruff is not installed here, so the kit was not linted"
        if os.environ.get("RC_REQUIRE_RUFF") == "1":
            pytest.fail(why)
        pytest.skip(why)


def _run_ruff(*args):
    out = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--no-cache", *args, str(KIT)],
        capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=str(ROOT),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    assert out.returncode in (0, 1), out.stderr[-400:]
    return out.stdout


def _findings(*args):
    rows = json.loads(_run_ruff("--output-format", "json", *args))
    return [(Path(f["filename"]).name, f["code"]) for f in rows]


def test_v38_the_whole_kit_is_ruff_clean_under_the_defaults_and_rc_config():
    _need_ruff()
    for config in ([_NO_CONFIG], ["--config", str(ROOT / "ruff.toml")]):
        linted = {Path(ln).name for ln in _run_ruff("--show-files", *config).splitlines()}
        assert set(V38_CHANGED) <= linted, "ruff does not scan the kit, so a clean run is empty"
        assert _findings(*config) == []


def _kit_exemptions(cfg):
    """List the ruff.toml entries that exempt the kit by name or exclude its directory."""
    lint = cfg.get("lint", {})
    hits = []
    for table in ("per-file-ignores", "extend-per-file-ignores"):
        hits += [k for k in {**cfg.get(table, {}), **lint.get(table, {})} if "fleet_kit" in k]
    for key in ("exclude", "extend-exclude"):
        for pattern in [*cfg.get(key, []), *lint.get(key, [])]:
            bare = pattern.removesuffix("/**").removesuffix("/*").rstrip("/")
            if "fleet_kit" in pattern or any(
                    fnmatch.fnmatch(p, bare) for p in ("ops", "ops/fleet_kit", "fleet_kit")):
                hits.append(pattern)
    return hits


def test_v38_ruff_toml_carries_no_kit_exemption():
    cfg = tomllib.loads((ROOT / "ruff.toml").read_text(encoding="utf-8"))
    assert cfg["lint"]["per-file-ignores"] and cfg["lint"]["exclude"], "read the wrong tables"
    assert _kit_exemptions(cfg) == []


@pytest.mark.parametrize("text", [
    '[lint.per-file-ignores]\n"ops/fleet_kit/*.py" = ["BLE001"]',
    '[lint.extend-per-file-ignores]\n"ops/fleet_kit/**" = ["B"]',
    '[lint]\nexclude = ["ops/fleet_kit"]',
    'extend-exclude = ["ops/**"]',
])
def test_v38_an_exemption_put_back_in_ruff_toml_is_seen(text):
    assert len(_kit_exemptions(tomllib.loads(text))) == 1
