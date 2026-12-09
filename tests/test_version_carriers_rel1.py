"""REL-1 (ADR-021 D2): core/version.py is the ONE version source.

Every carrier of the product version must agree with `core/version.py`
`RC_VERSION`:

  * rc-shell/package.json `version` (electron-builder reads it for the exe
    file-version resource and `app.getVersion()`, which the About box shows -
    rc-shell/src/legal.js `aboutDialogOptions(version)`, rc-shell/src/main.js
    `legal.aboutDialogOptions(app.getVersion())`)
  * rc-gep/package.json `version`
  * the backend manifest version tools/build_portable.py writes
    (`resolve_backend_version`, no explicit override, built from this repo)
  * `/api/health` `rc_version` (dashboard/routes_state.py `_serve_health`,
    through `core.version.version_string()`)

`tools/stamp_version.py --check` exits non-zero on any drift and `--write`
re-stamps the package.json carriers, idempotently, ASCII + LF.
`ENGINE_VERSION` (Daemon Slayer) is a separate counter and is not a carrier.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import version as version_mod  # noqa: E402
from dashboard import routes_state  # noqa: E402
from ops.launcher import updater as up  # noqa: E402
from tools import stamp_version as sv  # noqa: E402

STAMP = ROOT / "tools" / "stamp_version.py"


# --------------------------------------------------------------- the source


def test_rc_version_is_semver_with_prerelease_allowed():
    v = version_mod.RC_VERSION
    assert version_mod.SEMVER_RE.match(v), v
    # The updater's own parser agrees (it orders backend manifests).
    assert up.VERSION_RE.match(v), v


@pytest.mark.parametrize("good", ["1.0.0", "1.0.0-beta.1", "0.4.0", "10.20.30-rc.1.2"])
def test_semver_re_accepts(good):
    assert version_mod.SEMVER_RE.match(good)


@pytest.mark.parametrize("bad", ["3.5", "1.0", "01.0.0", "1.0.0-", "1.0.0-beta..1",
                                 "v1.0.0", "1.0.0+build", " 1.0.0", "1.0.0 "])
def test_semver_re_rejects(bad):
    assert not version_mod.SEMVER_RE.match(bad)


def test_rc_version_is_the_d2_public_version_and_above_every_shipped_one():
    # ADR-021 D2: the first packaged release is 1.0.0-beta.1, above every
    # version a carrier ever shipped (shell 0.4.0, backend 0.0.0, tag 0.1.0).
    v = version_mod.RC_VERSION
    assert v == "1.0.0-beta.1"
    for old in ("0.4.0", "0.1.0", "0.0.0"):
        assert up.version_key(v) > up.version_key(old)


def test_read_rc_version_reads_the_literal_without_importing(tmp_path):
    assert version_mod.read_rc_version(ROOT) == version_mod.RC_VERSION
    (tmp_path / "core").mkdir()
    (tmp_path / "core" / "version.py").write_text(
        'RC_VERSION = "2.3.4-beta.7"\nraise SystemExit("never imported")\n',
        encoding="ascii", newline="\n")
    assert version_mod.read_rc_version(tmp_path) == "2.3.4-beta.7"
    assert version_mod.read_rc_version(tmp_path / "missing") is None


# ------------------------------------------------------------ the carriers


def test_every_carrier_equals_core_version():
    carriers = sv.read_carriers(ROOT)
    assert set(carriers) >= {"rc-shell/package.json", "rc-gep/package.json",
                             "backend manifest", "/api/health rc_version"}
    for name, value in carriers.items():
        assert value == version_mod.RC_VERSION, (name, value)
    assert sv.drift(ROOT) == []


def test_stamp_check_cli_is_clean_on_the_tree():
    r = subprocess.run([sys.executable, str(STAMP), "--check"], cwd=str(ROOT),
                       capture_output=True, text=True, timeout=120, check=False)
    assert r.returncode == 0, r.stdout + r.stderr


def test_changelog_top_release_is_the_current_version():
    raw = (ROOT / "CHANGELOG.md").read_bytes()
    assert raw.isascii()
    assert b"\r" not in raw
    heads = [ln for ln in raw.decode("ascii").splitlines()
             if ln.startswith("## [") and not ln.startswith("## [Unreleased]")]
    assert heads, "CHANGELOG.md has no release heading"
    assert heads[0].startswith(f"## [{version_mod.RC_VERSION}] - "), heads[0]


def test_engine_version_is_not_a_carrier():
    assert not any("engine" in k.lower() for k in sv.read_carriers(ROOT))


def test_health_reports_the_version_string():
    class _H:
        body = None

        def _send(self, _code, body, _ctype):
            self.body = body

    h = _H()
    with mock.patch.object(routes_state, "read_json", return_value={"alive": True}):
        routes_state._serve_health(h)
    assert json.loads(h.body)["rc_version"] == version_mod.version_string()
    assert version_mod.version_string().startswith(version_mod.RC_VERSION)
    assert json.loads(h.body)["rc_version"].startswith("1.0.0-beta.1")


def test_electron_builder_does_not_override_the_package_version():
    # The app version comes from rc-shell/package.json only if
    # electron-builder.yml sets no extraMetadata.version. buildVersion is the
    # exe FileVersion carrier (s185 C45b), the numeric form of RC_VERSION.
    assert sv.builder_overrides(ROOT) == []
    assert sv.builder_build_version(ROOT) == sv.windows_file_version(version_mod.RC_VERSION)


# ------------------------------------------------------- the stamp script


def _fake_root(tmp_path: Path, rc: str, shell: str, gep: str) -> Path:
    root = tmp_path / "root"
    (root / "core").mkdir(parents=True)
    (root / "core" / "version.py").write_text(
        f'RC_VERSION = "{rc}"\nRC_BUILD_TAG = ""\n\n\n'
        "def version_string():\n    return RC_VERSION\n",
        encoding="ascii", newline="\n")
    for rel, ver in (("rc-shell/package.json", shell), ("rc-gep/package.json", gep)):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        body = ('{\n  "name": "x",\n  "version": "VER",\n  "deps": {\n'
                '    "a": {\n      "version": "9.9.9"\n    }\n  }\n}\n')
        p.write_text(body.replace("VER", ver), encoding="ascii", newline="\n")
    (root / "rc-shell" / "electron-builder.yml").write_text(
        "appId: com.example.x\n" + sv.BUILD_VERSION_MARKER + "\n",
        encoding="ascii", newline="\n")
    return root


def test_check_reports_drift_and_write_fixes_it_idempotently(tmp_path):
    root = _fake_root(tmp_path, "1.0.0-beta.1", "0.4.0", "0.1.0")
    bad = sv.drift(root)
    # s185 C45b: the builder buildVersion (the exe FileVersion) is a carrier.
    assert {d[0] for d in bad} == {"rc-shell/package.json", "rc-gep/package.json",
                                   sv.BUILDER_YML}
    assert sv.main(["--check", "--root", str(root)]) == 1

    assert sv.main(["--write", "--root", str(root)]) == 0
    assert sv.drift(root) == []
    assert sv.main(["--check", "--root", str(root)]) == 0
    first = {rel: (root / rel).read_bytes()
             for rel in ("rc-shell/package.json", "rc-gep/package.json")}
    for rel, raw in first.items():
        assert raw.isascii(), rel
        assert b"\r" not in raw, rel
        doc = json.loads(raw)
        assert doc["version"] == "1.0.0-beta.1"
        assert doc["deps"]["a"]["version"] == "9.9.9"   # nested untouched

    assert sv.main(["--write", "--root", str(root)]) == 0
    for rel, raw in first.items():
        assert (root / rel).read_bytes() == raw, f"--write not idempotent: {rel}"


def test_check_refuses_a_non_semver_source(tmp_path):
    root = _fake_root(tmp_path, "3.5", "3.5", "3.5")
    assert any(d[0] == "core/version.py" for d in sv.drift(root))
    assert sv.main(["--check", "--root", str(root)]) == 1
    assert sv.main(["--write", "--root", str(root)]) == 1


def test_check_flags_a_builder_version_override(tmp_path):
    root = _fake_root(tmp_path, "1.0.0", "1.0.0", "1.0.0")
    (root / "rc-shell" / "electron-builder.yml").write_text(
        "appId: x\nbuildVersion: 7.7.7\n", encoding="ascii", newline="\n")
    # s185 C45b: buildVersion is required, and must be windows_file_version().
    assert sv.builder_overrides(root) == []
    assert any(n == sv.BUILDER_YML and "7.7.7" in m for n, m in sv.drift(root))
    assert sv.main(["--check", "--root", str(root)]) == 1
    (root / "rc-shell" / "electron-builder.yml").write_text(
        "appId: x\nbuildVersion: 7.7.7\nextraMetadata:\n  version: 1.0.0\n",
        encoding="ascii", newline="\n")
    assert sv.builder_overrides(root) == ["extraMetadata"]
    assert sv.main(["--check", "--root", str(root)]) == 1
