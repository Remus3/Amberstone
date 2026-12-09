"""REL-4 (ADR-021 D3, docs/PACKAGING_PLAN.md REL-4): the backend half of the
two-layer live update.

  R1 the channel rename: `stable` / `beta`, a stored `dev` reads as `beta`,
     anything else unknown as `stable` - pinned by the ONE shared table
     tests/fixtures/update_channels.json that the shell tests read too
  R2 a release whose min_shell_version is above the running shell is refused
     with its own code (`shell_too_old`), so the shell can say "update the
     app first"
  R3 the shell's pinned manifest sha256 reaches the cycle: a release of the
     pinned version whose manifest differs is refused and nothing is staged
  R4 the operator rollback runs through the cycle: held while a game is
     live, otherwise the last update is undone through the real deploy
     worker and that version is never offered again

Every root is tmp_path; no network (the _no_network autouse fixture).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from ops.launcher import update_cycle as uc
from ops.launcher import updater as up
from tests.test_launcher_update_cycle_pkg6b import (
    FakeClock,
    Supervisor,
    _cycle,
    _health,
    _setup,
)
from tests.test_launcher_updater import (  # noqa: F401 - _no_network is an autouse fixture
    BASE_FILES,
    NEW_FILES,
    _no_network,
    build_release,
    make_root,
)

ROOT = Path(__file__).resolve().parent.parent
TABLE = json.loads((ROOT / "tests" / "fixtures" / "update_channels.json").read_text(
    encoding="ascii"))


# ------------------------------------------------------------ R1 channels


def test_r1_channels_match_the_shared_table():
    assert list(up.CHANNELS) == TABLE["channels"]
    assert TABLE["default"] == up.DEFAULT_CHANNEL
    assert dict(up.LEGACY_CHANNELS) == TABLE["legacy"]
    assert list(up.PRERELEASE_CHANNELS) == TABLE["prerelease_channels"]


@pytest.mark.parametrize(("raw", "want"), [tuple(c) for c in TABLE["resolve"]])
def test_r1_resolve_channel_follows_the_shared_table(raw, want):
    assert up._resolve_channel(raw) == want


def test_r1_a_stored_dev_still_rides_prereleases(tmp_path):
    rel_dir = tmp_path / "rel"
    build_release(rel_dir, "1.1.0", NEW_FILES)
    build_release(rel_dir, "1.2.0-beta.1", NEW_FILES, channel="beta")
    src = up.LocalSource(rel_dir)
    assert up.check(src, channel="beta", current_version="1.0.0").version == "1.2.0-beta.1"
    assert up.check(src, channel="dev", current_version="1.0.0").version == "1.2.0-beta.1"
    assert up.check(src, channel="stable", current_version="1.0.0").version == "1.1.0"
    with pytest.raises(up.UpdateError):
        up.check(src, channel="nightly", current_version="1.0.0")


def test_r1_a_legacy_dev_manifest_parses_as_beta_and_stays_off_stable(tmp_path):
    root = make_root(tmp_path)
    rel_dir = build_release(tmp_path / "rel", "1.1.0", NEW_FILES, channel="dev")
    src = up.LocalSource(rel_dir)
    raw = (rel_dir / "backend-1.1.0.json").read_bytes()
    assert up.parse_manifest_bytes(raw).channel == "beta"
    with pytest.raises(up.ManifestError):
        up.stage(root, src, src.release("1.1.0"), channel="stable", shell_version="9.9.9")
    assert up.stage(root, src, src.release("1.1.0"), channel="dev",
                    shell_version="9.9.9").version == "1.1.0"


def test_r1_cli_channel_accepts_the_legacy_name_and_refuses_garbage(tmp_path, capsys):
    rel_dir = tmp_path / "rel"
    build_release(rel_dir, "1.2.0-beta.1", NEW_FILES, channel="beta")
    root = make_root(tmp_path)
    for ch in ("beta", "dev"):
        assert up.main(["--root", str(root), "check", "--source", f"local:{rel_dir}",
                        "--channel", ch]) == 0
        doc = json.loads(capsys.readouterr().out.strip())
        assert doc["available"]["version"] == "1.2.0-beta.1"
    with pytest.raises(SystemExit):
        up.main(["--root", str(root), "check", "--source", f"local:{rel_dir}",
                 "--channel", "nightly"])
    capsys.readouterr()
    with pytest.raises(SystemExit):
        uc.main(["--root", str(root), "run", "--source", f"local:{rel_dir}",
                 "--channel", "nightly"])


def test_r1_build_portable_names_a_prerelease_manifest_beta(tmp_path):
    from tools import build_portable as bp
    out = tmp_path / "out"
    out.mkdir()
    (out / ".gitignore").write_text("", encoding="ascii")
    (out / "core").mkdir()
    (out / "core" / "a.py").write_bytes(b"A = 1\n")
    files = {"core/a.py": hashlib.sha256(b"A = 1\n").hexdigest()}
    assert bp.backend_manifest(out, files, "1.0.0-beta.1")["channel"] == "beta"
    assert bp.backend_manifest(out, files, "1.0.0")["channel"] == "stable"


# -------------------------------------------------------- R2 shell too old


def test_r2_a_release_needing_a_newer_shell_is_refused_with_its_own_code(tmp_path):
    root, src = _setup(tmp_path, min_shell="2.0.0")
    clock = FakeClock()
    res = _cycle(root, src, clock, Supervisor(root, clock), shell_version="1.0.0-beta.1")
    assert res.status == "refused" and res.code == "shell_too_old", res.to_dict()
    assert issubclass(up.ShellTooOldError, up.ManifestError)
    assert not list((root / "ops" / "runtime").glob("deploy_requests/*.json"))
    res = _cycle(root, src, clock, Supervisor(root, clock), shell_version="2.0.0")
    assert res.status == "applied", res.to_dict()


# ------------------------------------------------------------- R3 the pin


def _manifest_sha(src, version):
    # s185 C47: the pin is the archive-free canonical digest the build writes
    # (tests/test_backend_pin_semantics_s185c47.py), not the raw file sha256.
    return up.manifest_pin_digest((src.directory / f"backend-{version}.json").read_bytes())


def test_r3_a_pinned_version_with_another_manifest_is_refused(tmp_path):
    root, src = _setup(tmp_path)
    clock = FakeClock()
    res = _cycle(root, src, clock, Supervisor(root, clock),
                 pin_version="1.1.0", pin_sha256="0" * 64)
    assert res.status == "refused" and res.code == "integrity", res.to_dict()
    assert not (root / "ops" / "runtime" / "staging" / "1.1.0").exists()
    good = _manifest_sha(src, "1.1.0")
    res = _cycle(root, src, clock, Supervisor(root, clock),
                 pin_version="1.1.0", pin_sha256=good.upper())
    assert res.status == "applied", res.to_dict()


def test_r3_a_pin_for_another_version_does_not_block_the_release(tmp_path):
    # Unsigned posture (ADR-021 D5): the pin binds only the version it names;
    # a different release rides HTTPS trust until the certificate exists.
    root, src = _setup(tmp_path)
    clock = FakeClock()
    res = _cycle(root, src, clock, Supervisor(root, clock),
                 pin_version="1.0.9", pin_sha256="0" * 64)
    assert res.status == "applied", res.to_dict()


def test_r3_cli_passes_the_pin_through(tmp_path, capsys, monkeypatch):
    root, _src = _setup(tmp_path)
    monkeypatch.setattr(uc.up, "game_live", lambda *_a, **_k: None)
    code = uc.main(["--root", str(root), "run", "--source", f"local:{tmp_path / 'rel'}",
                    "--shell-version", "9.9.9", "--pin-version", "1.1.0",
                    "--pin", "0" * 64])
    doc = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 1 and doc["status"] == "refused" and doc["code"] == "integrity", doc
    with pytest.raises(SystemExit):
        uc.main(["--root", str(root), "run", "--source", f"local:{tmp_path / 'rel'}",
                 "--pin", "not-hex"])


# --------------------------------------------------------- R4 rollback


def _rollback(root, clock, sleep, **kw):
    kw.setdefault("game_check", lambda: None)
    kw.setdefault("serving", lambda: True)
    kw.setdefault("supervisor_alive", lambda: True)
    return uc.rollback_cycle(root, clock=clock, sleep=sleep, **kw)


def test_r4_rollback_with_nothing_applied_is_refused(tmp_path):
    root = make_root(tmp_path)
    _health(root)
    clock = FakeClock()
    res = _rollback(root, clock, Supervisor(root, clock))
    assert res.status == "refused" and res.code == "state", res.to_dict()


def test_r4_rollback_is_held_while_a_game_is_live(tmp_path):
    root, src = _setup(tmp_path)
    clock = FakeClock()
    sup = Supervisor(root, clock)
    assert _cycle(root, src, clock, sup).status == "applied"
    res = _rollback(root, clock, sup, game_check=lambda: "process league of legends.exe")
    assert res.status == "deferred" and res.code == "game_live", res.to_dict()
    assert res.exit_code == 3
    assert not list((root / "ops" / "runtime").glob("deploy_requests/*.json"))
    assert (root / "core" / "a.py").read_bytes() == NEW_FILES["core/a.py"]


def test_r4_rollback_restores_the_previous_files_and_never_reoffers(tmp_path):
    root, src = _setup(tmp_path)
    clock = FakeClock()
    sup = Supervisor(root, clock)
    assert _cycle(root, src, clock, sup).status == "applied"
    res = _rollback(root, clock, sup)
    assert res.status == "rolled-back", res.to_dict()
    assert res.exit_code == 0 and res.version == "1.1.0"
    for rel, data in BASE_FILES.items():
        assert (root / rel).read_bytes() == data, rel
    assert not (root / "core" / "b.py").exists(), "a created file is quarantined"
    assert up.installed_version(root) == "1.0.0"
    assert "1.1.0" in uc.read_cycle(root)["bad_versions"]
    again = _cycle(root, src, clock, sup)
    assert again.status == "skipped", again.to_dict()


def test_r4_cli_rollback_prints_one_json_line(tmp_path, capsys):
    root = make_root(tmp_path)
    code = uc.main(["--root", str(root), "rollback"])
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1
    doc = json.loads(out[0])
    assert code == 1 and doc["status"] == "refused" and doc["code"] == "state", doc
