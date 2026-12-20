"""Lane 8 (true-audit) s144 cycle 405 - tools/regen_arena_laning_table.py.

The runner rebuilds the ARENA laning table for a pinned patch. The generator
(core/laning_scenario_precompute.generate_table) fail-softs PER PAIR, so an
engine that cannot model any pair returns every champion with zero leaves; the
pre-hardening runner wrote that over the shipped table and exited 0. These
tests pin the refusals (S144-T-1383..1389) and characterize the valid path.

The generator is replaced by a small fake so no DS engine sweep runs; the fake
keeps the generator's REAL ``_count_leaves`` and ``atomic_write``.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import laning_scenario_precompute as real_gen

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "regen_arena_laning_table.py"
# Lets the red-on-old proof point the same tests at the HEAD copy of the tool.
TOOL_PATH = Path(os.environ.get("S144T1383_TOOL", str(TOOL)))

PATCH = "16.13.1"
ROSTER = ("Ahri", "Garen", "Lux")
LFS_STUB = (b"version https://git-lfs.github.com/spec/v1\n"
            b"oid sha256:" + b"0" * 64 + b"\nsize 66961898\n")


def _load_tool():
    spec = importlib.util.spec_from_file_location("_regen_arena_under_test", TOOL_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_payload(roster, mode, *, skip=(), schema="laning_scenarios/v4"):
    """A miniature table: my -> enemy -> band -> mana -> cd -> item_state -> cell."""
    scenarios = {}
    for my in roster:
        per_enemy = {}
        for enemy in roster:
            if (my, enemy) in skip or "*" in skip:
                continue
            per_enemy[enemy] = {"L2": {"full": {"up": {"none": {
                "mode": mode, "pair": f"{my}-{enemy}"}}}}}
        scenarios[my] = per_enemy
    return {
        "version": "16.99.1",
        "generated_at": "2026-11-13T00:00:00Z",
        "mode": mode.lower(),
        "schema": schema,
        "dimensions": {"economy": {"income_per_min": 600.0}},
        "scenarios": scenarios,
    }


class FakeGen:
    """Stands in for core.laning_scenario_precompute inside the tool."""

    _OUT_SUBDIR = "laning_scenarios"
    GEN_BANDS = ("L2",)
    _count_leaves = staticmethod(real_gen._count_leaves)

    def __init__(self, root, *, champions=ROSTER, skip=(), sr_same=False,
                 load_error=None):
        self._DS_DIR = Path(root)
        self._champions = {name: {} for name in champions}
        self._skip = skip
        self._sr_same = sr_same
        self._load_error = load_error
        self.generated = []
        self.written = []
        self._lead = SimpleNamespace(
            gold_income_is_registered=lambda mode: True,
            level_curve_is_registered=lambda mode: True,
            gold_income_per_min=lambda mode: 600.0,
        )
        fake = self

        class _Snap:
            @staticmethod
            def load(patch=None):
                if fake._load_error is not None:
                    raise fake._load_error
                return SimpleNamespace(champions=dict(fake._champions))

        self.DataSnapshot = _Snap

    def out_dir_for(self, patch, override=None):
        return Path(override) if override else self._DS_DIR / self._OUT_SUBDIR / patch

    def generate_table(self, snapshot, champions, enemies, mode="SR", bands=None,
                       item_ids=()):
        self.generated.append((mode, list(champions)))
        mode_tag = "ARENA" if self._sr_same else mode
        return make_payload(champions, mode_tag, skip=self._skip)

    def atomic_write(self, payload, out_path):
        self.written.append(Path(out_path))
        real_gen.atomic_write(payload, out_path)


def _shipped(root, mode="arena", payload=None, raw=None):
    path = Path(root) / "laning_scenarios" / PATCH / f"laning_scenarios_{mode}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if raw is not None:
        path.write_bytes(raw)
    else:
        if payload is None:
            payload = make_payload(ROSTER, mode.upper(), schema="laning_scenarios/v3")
        path.write_bytes(json.dumps(payload).encode("ascii"))
    return path


@pytest.fixture
def tool():
    return _load_tool()


def _run(tool, monkeypatch, fake, *argv):
    monkeypatch.setattr(tool, "gen", fake)
    return tool.main(list(argv))


# --------------------------------------------------------------------------- #
# Characterization - valid input keeps working
# --------------------------------------------------------------------------- #
def test_valid_out_writes_the_generated_table_restamped(tool, monkeypatch, tmp_path):
    fake = FakeGen(tmp_path / "ds")
    out = tmp_path / "out"
    assert _run(tool, monkeypatch, fake, "--patch", PATCH, "--out", str(out)) == 0
    target = out / "laning_scenarios_arena.json"
    data = json.loads(target.read_bytes())
    assert data["version"] == PATCH
    assert data["mode"] == "arena"
    assert real_gen._count_leaves(data) == len(ROSTER) ** 2
    expected = make_payload(ROSTER, "ARENA")
    expected["version"] = PATCH
    assert data["scenarios"] == expected["scenarios"]
    assert fake.generated == [("ARENA", sorted(ROSTER))]


def test_in_place_uses_the_shipped_roster(tool, monkeypatch, tmp_path):
    root = tmp_path / "ds"
    shipped = _shipped(root, payload=make_payload(("Lux", "Ahri"), "SR",
                                                  schema="laning_scenarios/v3"))
    fake = FakeGen(root)
    assert _run(tool, monkeypatch, fake, "--patch", PATCH, "--in-place") == 0
    assert fake.generated == [("ARENA", ["Ahri", "Lux"])]
    assert json.loads(shipped.read_bytes())["version"] == PATCH


def test_no_target_refuses_with_2(tool, monkeypatch, tmp_path):
    fake = FakeGen(tmp_path / "ds")
    assert _run(tool, monkeypatch, fake, "--patch", PATCH) == 2
    assert fake.generated == []


def test_sr_control_copy_is_refused_with_1(tool, monkeypatch, tmp_path):
    fake = FakeGen(tmp_path / "ds", sr_same=True)
    out = tmp_path / "out"
    rc = _run(tool, monkeypatch, fake, "--patch", PATCH, "--out", str(out),
              "--sr-control")
    assert rc == 1
    assert not (out / "laning_scenarios_arena.json").exists()


def test_dry_run_writes_nothing(tool, monkeypatch, tmp_path):
    root = tmp_path / "ds"
    shipped = _shipped(root)
    before = shipped.read_bytes()
    fake = FakeGen(root)
    assert _run(tool, monkeypatch, fake, "--patch", PATCH, "--dry-run") == 0
    assert shipped.read_bytes() == before
    assert fake.written == []


# --------------------------------------------------------------------------- #
# S144-T-1383 - a zero-leaf table never overwrites anything
# --------------------------------------------------------------------------- #
def test_zero_leaf_table_is_refused_and_shipped_table_survives(tool, monkeypatch, tmp_path):
    root = tmp_path / "ds"
    shipped = _shipped(root)
    before = shipped.read_bytes()
    fake = FakeGen(root, skip=("*",))
    rc = _run(tool, monkeypatch, fake, "--patch", PATCH, "--in-place",
              "--allow-shrink")
    assert rc == 5
    assert shipped.read_bytes() == before
    assert fake.written == []


def test_zero_leaf_table_is_not_reported_as_an_sr_copy(tool, monkeypatch, tmp_path, capsys):
    fake = FakeGen(tmp_path / "ds", skip=("*",))
    rc = _run(tool, monkeypatch, fake, "--patch", PATCH, "--out",
              str(tmp_path / "out"), "--sr-control")
    assert rc == 5
    assert "SR copy" not in capsys.readouterr().out


def test_zero_leaf_table_fails_a_dry_run_too(tool, monkeypatch, tmp_path):
    fake = FakeGen(tmp_path / "ds", skip=("*",))
    assert _run(tool, monkeypatch, fake, "--patch", PATCH, "--dry-run") == 5


# --------------------------------------------------------------------------- #
# S144-T-1384 - fewer covered pairs than the destination is refused
# --------------------------------------------------------------------------- #
def test_limit_with_in_place_does_not_shrink_the_shipped_table(tool, monkeypatch, tmp_path):
    root = tmp_path / "ds"
    shipped = _shipped(root)
    before = shipped.read_bytes()
    fake = FakeGen(root)
    rc = _run(tool, monkeypatch, fake, "--patch", PATCH, "--in-place", "--limit", "2")
    assert rc == 6
    assert shipped.read_bytes() == before


def test_a_skipped_pair_shrink_is_refused(tool, monkeypatch, tmp_path):
    root = tmp_path / "ds"
    shipped = _shipped(root)
    before = shipped.read_bytes()
    fake = FakeGen(root, skip=(("Ahri", "Lux"),))
    assert _run(tool, monkeypatch, fake, "--patch", PATCH, "--in-place") == 6
    assert shipped.read_bytes() == before


def test_shrink_into_out_dir_with_a_predecessor_is_refused(tool, monkeypatch, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    prev = out / "laning_scenarios_arena.json"
    prev.write_bytes(json.dumps(make_payload(ROSTER, "ARENA")).encode("ascii"))
    fake = FakeGen(tmp_path / "ds")
    rc = _run(tool, monkeypatch, fake, "--patch", PATCH, "--out", str(out),
              "--limit", "1")
    assert rc == 6


def test_dry_run_reports_the_shrink_before_a_real_run(tool, monkeypatch, tmp_path):
    root = tmp_path / "ds"
    _shipped(root)
    fake = FakeGen(root, skip=(("Garen", "Lux"),))
    assert _run(tool, monkeypatch, fake, "--patch", PATCH, "--dry-run") == 6


def test_allow_shrink_writes_the_smaller_table(tool, monkeypatch, tmp_path):
    root = tmp_path / "ds"
    shipped = _shipped(root)
    fake = FakeGen(root)
    rc = _run(tool, monkeypatch, fake, "--patch", PATCH, "--in-place", "--limit",
              "2", "--allow-shrink")
    assert rc == 0
    assert tool.covered_pairs(json.loads(shipped.read_bytes())) == 4


# S144-P-1329: only an ABSENT destination has no baseline. One that is there but
# cannot be counted used to be replaced by whatever the sweep made, --limit 1
# included; an LFS pointer stub stands for the full shipped table.
_UNCOUNTABLE = {
    "lfs-stub": LFS_STUB,
    "empty": b"",
    "truncated": b'{"scenarios": {"Ahri": ',
    "utf-16": json.dumps(make_payload(ROSTER, "ARENA")).encode("utf-16"),
    "too-deep": b"[" * 200_000,
    "list": b"[1, 2]",
    "scenarios-list": b'{"scenarios": []}',
}


@pytest.mark.parametrize("raw", _UNCOUNTABLE.values(), ids=_UNCOUNTABLE.keys())
@pytest.mark.parametrize("flag", ["--in-place", "--dry-run"])
def test_uncountable_destination_is_refused_before_the_sweep(
        tool, monkeypatch, tmp_path, capsys, flag, raw):
    root = tmp_path / "ds"
    shipped = _shipped(root, raw=raw)
    fake = FakeGen(root)
    assert _run(tool, monkeypatch, fake, "--patch", PATCH, flag) == 6
    assert shipped.read_bytes() == raw
    assert fake.generated == []
    assert fake.written == []
    out = capsys.readouterr().out
    assert "REFUSING: laning_scenarios_arena.json is there but cannot be counted" in out
    assert "git lfs pull" in out
    assert "--allow-shrink" in out


def test_uncountable_table_in_an_out_dir_is_refused(tool, monkeypatch, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    prev = out / "laning_scenarios_arena.json"
    prev.write_bytes(LFS_STUB)
    fake = FakeGen(tmp_path / "ds")
    assert _run(tool, monkeypatch, fake, "--patch", PATCH, "--out", str(out)) == 6
    assert prev.read_bytes() == LFS_STUB


def test_allow_shrink_replaces_an_uncountable_table(tool, monkeypatch, tmp_path, capsys):
    root = tmp_path / "ds"
    shipped = _shipped(root, raw=LFS_STUB)
    fake = FakeGen(root)
    rc = _run(tool, monkeypatch, fake, "--patch", PATCH, "--in-place", "--limit",
              "1", "--allow-shrink")
    assert rc == 0
    assert tool.covered_pairs(json.loads(shipped.read_bytes())) == 1
    assert "no shrink baseline" in capsys.readouterr().out


def test_bom_destination_is_counted(tool, monkeypatch, tmp_path):
    root = tmp_path / "ds"
    raw = b"\xef\xbb\xbf" + json.dumps(make_payload(("Lux", "Ahri"), "ARENA")).encode("ascii")
    shipped = _shipped(root, raw=raw)
    fake = FakeGen(root)
    assert _run(tool, monkeypatch, fake, "--patch", PATCH, "--in-place", "--limit", "1") == 6
    assert shipped.read_bytes() == raw
    # The roster is the BOM table's own, not the snapshot's.
    assert fake.generated == [("ARENA", ["Ahri"])]
    assert _run(tool, monkeypatch, fake, "--patch", PATCH, "--in-place") == 0
    assert fake.generated[-1] == ("ARENA", ["Ahri", "Lux"])


def test_covered_pairs_counts_only_non_empty_band_blocks(tool):
    payload = {"scenarios": {"A": {"B": {"L2": {}}, "C": {}, "D": None},
                             "E": None, "F": {"G": {"L2": {}}}}}
    assert tool.covered_pairs(payload) == 2
    assert tool.covered_pairs(None) == 0
    assert tool.covered_pairs({"scenarios": []}) == 0


# --------------------------------------------------------------------------- #
# S144-T-1385 - --patch is a patch label, never a path
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("bad", ["16.13.1/../16.15.1", "..", "16.13", "",
                                 "16.13.1\\..\\x", "../../etc", "a.b.c"])
def test_bad_patch_is_refused_before_anything_runs(tool, monkeypatch, tmp_path, bad):
    fake = FakeGen(tmp_path / "ds")
    monkeypatch.setattr(tool, "gen", fake)
    with pytest.raises(SystemExit) as info:
        tool.main(["--patch", bad, "--out", str(tmp_path / "out")])
    assert info.value.code == 2
    assert fake.generated == []
    assert not (tmp_path / "out").exists()


# --------------------------------------------------------------------------- #
# S144-T-1386 - a missing or corrupt snapshot exits with a message
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("error", [
    FileNotFoundError("Snapshot directory missing"),
    ValueError("Expecting value: line 1 column 1"),
])
def test_unavailable_snapshot_exits_3(tool, monkeypatch, tmp_path, capsys, error):
    fake = FakeGen(tmp_path / "ds", load_error=error)
    rc = _run(tool, monkeypatch, fake, "--patch", PATCH, "--out", str(tmp_path / "out"))
    assert rc == 3
    assert "unavailable" in capsys.readouterr().out
    assert fake.generated == []


# --------------------------------------------------------------------------- #
# S144-T-1387 - roster and argument validation
# --------------------------------------------------------------------------- #
def test_unknown_champion_override_exits_4(tool, monkeypatch, tmp_path, capsys):
    fake = FakeGen(tmp_path / "ds")
    rc = _run(tool, monkeypatch, fake, "--patch", PATCH, "--out",
              str(tmp_path / "out"), "--champions", "Ahri,NotAChamp")
    assert rc == 4
    assert "NotAChamp" in capsys.readouterr().out
    assert fake.generated == []


def test_shipped_roster_name_missing_from_snapshot_exits_4(tool, monkeypatch, tmp_path):
    root = tmp_path / "ds"
    _shipped(root)
    fake = FakeGen(root, champions=("Ahri", "Garen"))
    assert _run(tool, monkeypatch, fake, "--patch", PATCH, "--in-place") == 4


@pytest.mark.parametrize("argv", [
    ["--limit", "-1"],
    ["--limit", "x"],
    ["--in-place", "--out", "{tmp}"],
])
def test_bad_arguments_exit_2(tool, monkeypatch, tmp_path, argv):
    fake = FakeGen(tmp_path / "ds")
    monkeypatch.setattr(tool, "gen", fake)
    target = tmp_path / "somewhere"
    argv = [str(target) if a == "{tmp}" else a for a in argv]
    with pytest.raises(SystemExit) as info:
        tool.main(["--patch", PATCH, *argv])
    assert info.value.code == 2
    assert fake.generated == []
    assert not target.exists()


# --------------------------------------------------------------------------- #
# S144-T-1388 - unreadable shipped tables are reported, not tracebacks
# --------------------------------------------------------------------------- #
def test_lfs_stub_sr_table_is_not_decisive_not_a_traceback(tool, monkeypatch, tmp_path, capsys):
    root = tmp_path / "ds"
    _shipped(root, mode="sr", raw=LFS_STUB)
    fake = FakeGen(root)
    rc = _run(tool, monkeypatch, fake, "--patch", PATCH, "--out", str(tmp_path / "out"))
    assert rc == 0
    assert "NOT DECISIVE" in capsys.readouterr().out


def test_lfs_stub_arena_table_names_the_roster_fallback(tool, monkeypatch, tmp_path, capsys):
    root = tmp_path / "ds"
    _shipped(root, raw=LFS_STUB)
    fake = FakeGen(root)
    rc = _run(tool, monkeypatch, fake, "--patch", PATCH, "--out", str(tmp_path / "out"))
    assert rc == 0
    assert "falls back to the snapshot roster" in capsys.readouterr().out
    assert fake.generated == [("ARENA", sorted(ROSTER))]


# --------------------------------------------------------------------------- #
# S144-T-1389 - a failed write is reported and leaves the destination intact
# --------------------------------------------------------------------------- #
def test_write_failure_exits_7_and_keeps_the_shipped_table(tool, monkeypatch, tmp_path, capsys):
    root = tmp_path / "ds"
    shipped = _shipped(root)
    before = shipped.read_bytes()
    fake = FakeGen(root)

    def _boom(payload, out_path):
        raise PermissionError(13, "Access is denied")

    fake.atomic_write = _boom
    rc = _run(tool, monkeypatch, fake, "--patch", PATCH, "--in-place")
    assert rc == 7
    assert "write FAILED" in capsys.readouterr().out
    assert shipped.read_bytes() == before


def test_tool_has_no_dead_generator_attribute_probe():
    # The shipped-table roster read once probed hasattr(gen, "table_path"); the
    # generator never had one, so the branch was dead and hid where the path
    # came from.
    source = TOOL.read_text(encoding="utf-8")
    assert 'hasattr(gen, "table_path")' not in source
    assert not hasattr(real_gen, "table_path")


def test_default_roster_is_the_shipped_tables_sorted(tool, monkeypatch, tmp_path):
    # main's default roster is the shipped table's champions, sorted. main reads
    # the table itself since 6dd9b27d58; the one-line helper that read it before
    # left the tool in S144-P-1216.
    root = tmp_path / "ds"
    _shipped(root, payload=make_payload(("Zed", "Ahri"), "ARENA"))
    fake = FakeGen(root, champions=("Ahri", "Garen", "Zed"))
    assert _run(tool, monkeypatch, fake, "--patch", PATCH, "--dry-run") == 0
    assert fake.generated[0] == ("ARENA", ["Ahri", "Zed"])


def test_absent_shipped_table_falls_back_to_the_snapshot_roster_quietly(
        tool, monkeypatch, tmp_path, capsys):
    fake = FakeGen(tmp_path / "nowhere", champions=("Zed", "Ahri", "Garen"))
    assert _run(tool, monkeypatch, fake, "--patch", PATCH, "--dry-run") == 0
    assert fake.generated[0] == ("ARENA", ["Ahri", "Garen", "Zed"])
    assert "falls back to the snapshot roster" not in capsys.readouterr().out


@pytest.mark.parametrize("raw", [b"[1, 2]", b'{"scenarios": []}', b'"text"'])
def test_wrong_shape_json_table_is_unreadable_not_a_crash(tool, monkeypatch, tmp_path, capsys, raw):
    root = tmp_path / "ds"
    _shipped(root, raw=raw)
    _shipped(root, mode="sr", raw=raw)
    fake = FakeGen(root)
    rc = _run(tool, monkeypatch, fake, "--patch", PATCH, "--in-place", "--limit", "1",
              "--allow-shrink")
    assert rc == 0
    out = capsys.readouterr().out
    assert "falls back to the snapshot roster" in out
    assert "NOT DECISIVE" in out
    assert "no shrink baseline" in out
