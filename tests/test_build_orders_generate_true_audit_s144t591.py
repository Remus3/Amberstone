r"""True-audit s144t591: tools/daemon_slayer_build_orders_generate.py.

The generator writes the FLAT, TRACKED build-order tables
``data/daemon_slayer/<patch>/build_orders_<mode>.json`` that the
deterministic build coach reads. Every finding below is a way a run either
overwrote a good table with a bad one, wrote outside the DS data root, or died
with a traceback where a stated exit code was promised.

* S144-T-2387 ``--champion X`` without ``--out`` replaced the live full-roster
  table with a one-champion table and exited 0.
* S144-T-2388 ``current.txt`` was trusted verbatim: ``../..`` or an absolute
  path built the output directory outside the DS root, and a UTF-8 BOM built a
  ``\ufeff16.x`` directory beside the real one.
* S144-T-2389 a missing, unreadable, non-UTF-8 or non-JSON champion registry
  raised a traceback instead of returning EXIT_NO_ROSTER.
* S144-T-2390 ``--dry-run`` reported a zero-cell run as success (exit 0), so a
  dry run could not preview the real run's refusal.
* S144-T-2391 under ``python -OO`` the module docstring is None and building the
  argument parser raised AttributeError, so even ``--help`` failed.
* S144-T-2392 an engine that died mid-run was swallowed per cell, so a table
  with a dead tail (empty cells for every champion after the death) replaced the
  good one with exit 0; only an engine dead before the run, or a run with ZERO
  cells, was refused.

No live engine and no write under ``data/``: every path is a tmp dir.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core import build_order_precompute as bop  # noqa: E402
from tools import daemon_slayer_build_orders_generate as gen  # noqa: E402

_PATCH = "16.23.1"
_IDS = ("1001", "3006", "3031")


class _Step:
    def __init__(self, item_id: str) -> None:
        self.item_id = item_id


class _Plan:
    def __init__(self, ids) -> None:
        self.order = [_Step(i) for i in ids]


def _plan_ok(*_a, **_k):
    return _Plan(_IDS)


class _Sandbox:
    """A tmp DS root, champion registry and current.txt, patched into ``gen``."""

    def __init__(self, td: str, *, current: bytes | None = _PATCH.encode(),
                 champions=("Aatrox", "Ahri", "Lux")) -> None:
        self.root = Path(td)
        self.ds = self.root / "data" / "daemon_slayer"
        (self.ds / _PATCH).mkdir(parents=True)
        self.current = self.ds / "current.txt"
        if current is not None:
            self.current.write_bytes(current)
        self.champs = self.root / "data" / "meta" / "ddragon_champions.json"
        self.champs.parent.mkdir(parents=True)
        data = {c: {"id": c, "name": c, "key": str(i)} for i, c in enumerate(champions)}
        self.champs.write_bytes(json.dumps({"data": data}).encode("utf-8"))
        self._patches = [
            mock.patch.object(gen, "_DS_DIR", self.ds),
            mock.patch.object(gen, "_CURRENT_TXT", self.current),
            mock.patch.object(gen, "_CHAMPS_PATH", self.champs),
            mock.patch.object(gen, "archetype_for", return_value="carry"),
        ]

    def __enter__(self):
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *_exc):
        for p in reversed(self._patches):
            p.stop()

    def live_table(self, mode: str = "sr") -> Path:
        return self.ds / _PATCH / f"build_orders_{mode}.json"

    def every_file(self) -> set[Path]:
        return {p for p in self.root.rglob("*") if p.is_file()}


def _run(argv, *, plan=_plan_ok, engine_up=True):
    up = engine_up if callable(engine_up) else mock.Mock(return_value=engine_up)
    with mock.patch.object(gen, "plan_build_order", plan), \
         mock.patch.object(gen.dsc, "is_engine_up", up), \
         mock.patch.object(gen.sys, "argv", ["prog", *argv]), \
         mock.patch.object(gen.sys, "stdout", new_callable=_Sink), \
         mock.patch.object(gen.sys, "stderr", new_callable=_Sink) as err:
        rc = gen.main()
    return rc, err.getvalue()


class _Sink:
    def __init__(self) -> None:
        self._parts: list[str] = []

    def write(self, s: str) -> int:
        self._parts.append(s)
        return len(s)

    def flush(self) -> None:
        return None

    def getvalue(self) -> str:
        return "".join(self._parts)


class CharacterizationTests(unittest.TestCase):
    """Behaviour that was right at HEAD and must stay right."""

    def test_full_run_writes_every_mode_into_the_current_patch_dir(self):
        with TemporaryDirectory() as td, _Sandbox(td) as sb:
            rc, _ = _run([])
            self.assertEqual(rc, 0)
            for mode in gen.MODES:
                payload = json.loads(sb.live_table(mode).read_bytes())
                self.assertEqual(payload["version"], _PATCH)
                self.assertEqual(sorted(payload["build_orders"]), ["Aatrox", "Ahri", "Lux"])

    def test_a_dead_engine_before_the_run_refuses_with_2(self):
        with TemporaryDirectory() as td, _Sandbox(td) as sb:
            before = sb.every_file()
            rc, _ = _run(["--mode", "sr"], engine_up=False)
            self.assertEqual(rc, 2)
            self.assertEqual(sb.every_file(), before)

    def test_a_zero_cell_real_run_refuses_and_writes_nothing(self):
        with TemporaryDirectory() as td, _Sandbox(td) as sb:
            before = sb.every_file()
            rc, _ = _run(["--mode", "sr"], plan=lambda *a, **k: None)
            self.assertEqual(rc, bop.EXIT_EMPTY_TABLE)
            self.assertEqual(sb.every_file(), before)

    def test_plain_current_txt_with_a_trailing_newline_is_used(self):
        with TemporaryDirectory() as td, _Sandbox(td, current=b"16.23.1\n"):
            self.assertEqual(gen.resolve_patch(), _PATCH)


class ChampionFilterTests(unittest.TestCase):
    """S144-T-2387."""

    def test_champion_without_out_refuses_and_keeps_the_live_table(self):
        with TemporaryDirectory() as td, _Sandbox(td) as sb:
            sb.live_table().write_bytes(b'{"sentinel": true}\n')
            rc, err = _run(["--mode", "sr", "--champion", "Ahri"])
            self.assertEqual(rc, 2)
            self.assertEqual(sb.live_table().read_bytes(), b'{"sentinel": true}\n')
            self.assertIn("--out", err)

    def test_champion_with_out_writes_only_there(self):
        with TemporaryDirectory() as td, _Sandbox(td) as sb:
            out = Path(td) / "devout"
            rc, _ = _run(["--mode", "sr", "--champion", "Ahri", "--out", str(out)])
            self.assertEqual(rc, 0)
            payload = json.loads((out / "build_orders_sr.json").read_bytes())
            self.assertEqual(list(payload["build_orders"]), ["Ahri"])
            self.assertFalse(sb.live_table().exists())

    def test_champion_with_dry_run_is_allowed_and_writes_nothing(self):
        with TemporaryDirectory() as td, _Sandbox(td) as sb:
            before = sb.every_file()
            rc, _ = _run(["--mode", "sr", "--champion", "Ahri", "--dry-run"])
            self.assertEqual(rc, 0)
            self.assertEqual(sb.every_file(), before)


class CurrentTxtTests(unittest.TestCase):
    """S144-T-2388."""

    # A NEWER patch directory than the one current.txt names, so a fallback
    # (newest directory) and an honoured current.txt give different answers.
    _NEWER = "16.24.1"

    def _resolved(self, raw: bytes) -> str:
        with TemporaryDirectory() as td, _Sandbox(td, current=raw) as sb, \
             mock.patch.object(gen.sys, "stderr", new_callable=_Sink):
            (sb.ds / self._NEWER).mkdir()
            return gen.resolve_patch()

    def test_a_bom_is_dropped_and_the_named_patch_is_honoured(self):
        self.assertEqual(self._resolved(b"\xef\xbb\xbf16.23.1\r\n"), _PATCH)

    def test_a_plain_name_is_honoured_over_a_newer_directory(self):
        self.assertEqual(self._resolved(b"16.23.1"), _PATCH)

    def test_a_parent_path_falls_back(self):
        self.assertEqual(self._resolved(b"../.."), self._NEWER)

    def test_an_absolute_path_falls_back(self):
        self.assertEqual(self._resolved(str(Path(os.sep).resolve()).encode()), self._NEWER)

    def test_two_lines_fall_back(self):
        self.assertEqual(self._resolved(b"16.23.1\n16.22.1\n"), self._NEWER)

    def test_non_utf8_falls_back(self):
        self.assertEqual(self._resolved(b"\xff\xfe16"), self._NEWER)

    def test_a_traversal_patch_never_writes_outside_the_ds_root(self):
        with TemporaryDirectory() as td, _Sandbox(td, current=b"../../escape") as sb:
            rc, _ = _run(["--mode", "sr"])
            self.assertEqual(rc, 0)
            written = {p for p in sb.every_file() if p.name == "build_orders_sr.json"}
            self.assertEqual(written, {sb.live_table()})


class RosterTests(unittest.TestCase):
    """S144-T-2389."""

    def _main_rc(self, raw: bytes | None):
        with TemporaryDirectory() as td, _Sandbox(td) as sb:
            if raw is None:
                sb.champs.unlink()
            else:
                sb.champs.write_bytes(raw)
            before = sb.every_file()
            rc, err = _run(["--mode", "sr"])
            self.assertEqual(sb.every_file(), before)
            self.assertNotIn("Traceback", err)
            return rc

    def test_missing_registry_is_exit_no_roster(self):
        self.assertEqual(self._main_rc(None), bop.EXIT_NO_ROSTER)

    def test_non_json_registry_is_exit_no_roster(self):
        self.assertEqual(self._main_rc(b"{not json"), bop.EXIT_NO_ROSTER)

    def test_non_utf8_registry_is_exit_no_roster(self):
        self.assertEqual(self._main_rc(b'{"data": {"\xff": {}}}'), bop.EXIT_NO_ROSTER)

    def test_load_champions_raises_the_roster_error_on_a_missing_file(self):
        with TemporaryDirectory() as td, _Sandbox(td) as sb:
            sb.champs.unlink()
            with pytest.raises(bop.RosterUnavailableError):
                gen.load_champions()


class DryRunTests(unittest.TestCase):
    """S144-T-2390."""

    def test_a_zero_cell_dry_run_reports_the_refusal_code(self):
        with TemporaryDirectory() as td, _Sandbox(td) as sb:
            before = sb.every_file()
            rc, _ = _run(["--mode", "sr", "--dry-run"], plan=lambda *a, **k: None)
            self.assertEqual(rc, bop.EXIT_EMPTY_TABLE)
            self.assertEqual(sb.every_file(), before)

    def test_a_good_dry_run_is_zero(self):
        with TemporaryDirectory() as td, _Sandbox(td):
            rc, _ = _run(["--mode", "sr", "--dry-run"])
            self.assertEqual(rc, 0)


class OptimizedModeTests(unittest.TestCase):
    """S144-T-2391."""

    def test_help_runs_under_python_oo(self):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            [sys.executable, "-OO", str(_ROOT / "tools" / "daemon_slayer_build_orders_generate.py"),
             "--help"],
            capture_output=True, text=True, timeout=120, cwd=str(_ROOT),
            creationflags=flags, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-400:])
        self.assertIn("--champion", proc.stdout)


class MidRunEngineDeathTests(unittest.TestCase):
    """S144-T-2392."""

    def test_engine_dies_mid_run_writes_nothing(self):
        calls = {"n": 0}

        def plan(champion, *_a, **_k):
            calls["n"] += 1
            return _Plan(_IDS) if champion == "Aatrox" else None

        with TemporaryDirectory() as td, _Sandbox(td) as sb:
            sb.live_table().write_bytes(b'{"sentinel": true}\n')
            up = mock.Mock(side_effect=[True, False])
            rc, err = _run(["--mode", "sr"], plan=plan, engine_up=up)
            self.assertEqual(rc, bop.EXIT_EMPTY_TABLE)
            self.assertEqual(sb.live_table().read_bytes(), b'{"sentinel": true}\n')
            self.assertGreaterEqual(up.call_count, 2)
            self.assertIn("engine", err)

    def test_empty_cells_with_a_live_engine_are_written(self):
        def plan(champion, *_a, **_k):
            return _Plan(_IDS) if champion != "Lux" else None

        with TemporaryDirectory() as td, _Sandbox(td) as sb:
            rc, _ = _run(["--mode", "sr"], plan=plan, engine_up=True)
            self.assertEqual(rc, 0)
            payload = json.loads(sb.live_table().read_bytes())
            self.assertEqual(payload["build_orders"]["Lux"]["balanced"], [])
            self.assertEqual(payload["build_orders"]["Ahri"]["balanced"], list(_IDS))

    def test_a_full_table_probes_the_engine_only_once(self):
        with TemporaryDirectory() as td, _Sandbox(td) as sb:
            up = mock.Mock(return_value=True)
            rc, _ = _run(["--mode", "sr"], engine_up=up)
            self.assertEqual(rc, 0)
            self.assertTrue(sb.live_table().exists())
            self.assertEqual(up.call_count, 1)

    def test_a_dry_run_never_reprobes_or_refuses_on_partial_cells(self):
        def plan(champion, *_a, **_k):
            return _Plan(_IDS) if champion != "Lux" else None

        with TemporaryDirectory() as td, _Sandbox(td):
            up = mock.Mock(return_value=False)
            rc, _ = _run(["--mode", "sr", "--dry-run"], plan=plan, engine_up=up)
            self.assertEqual(rc, 0)
            up.assert_not_called()


if __name__ == "__main__":
    unittest.main()
