"""s185 C47 (C45a extra B) - no test-time runtime-state resolve lands under the real %APPDATA%.

core/runtime_paths.py sends the packaged profile of an installed bundle to
%APPDATA%/Amberstone/backend when RC_STATE_ROOT is unset. C45a's early test runs
staged a bundle (it carries the backend-manifest.json marker) and wrote into the
operator's real profile. tests/conftest.py now pins RC_STATE_ROOT at import to a
suite-private dir; these tests fail if that pin is lost, or if a resolve made the
way a test or a child process makes it (environ from os.environ) lands under the
real per-user folder.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from core import runtime_paths as rp
from core import vision_token

ROOT = Path(__file__).resolve().parent.parent


def _real_appdata_product() -> Path | None:
    raw = (os.environ.get("APPDATA") or "").strip()
    return Path(raw, rp.PRODUCT_DIR).resolve() if raw else None


def _under(child: Path, parent: Path | None) -> bool:
    if parent is None:
        return False
    try:
        Path(child).resolve().relative_to(parent)
    except ValueError:
        return False
    return True


def _bundle(tmp_path: Path) -> Path:
    b = tmp_path / "bundle"
    b.mkdir()
    (b / rp.INSTALLED_MARKER).write_text("{}\n", encoding="ascii")
    return b


def test_the_suite_pins_an_absolute_private_state_root():
    raw = os.environ.get(rp.STATE_ROOT_ENV, "")
    assert raw, "tests/conftest.py must pin RC_STATE_ROOT"
    pinned = Path(raw)
    assert pinned.is_absolute()
    assert _under(pinned, Path(tempfile.gettempdir()).resolve()), "the pin is a suite tmp dir"
    assert not _under(pinned, _real_appdata_product())
    assert not _under(pinned, ROOT), "never the checkout's own ops/runtime"


def test_in_process_resolves_stay_out_of_the_real_profile(tmp_path):
    product = _real_appdata_product()
    bundle = _bundle(tmp_path)
    assert rp.is_installed_bundle(bundle), "the probe must take the installed-bundle branch"
    for got in (rp.state_root(), rp.runtime_dir(), rp.logs_dir(), rp.data_dir(),
                rp.resolve_for_profile("packaged", bundle),
                rp.resolve_for_profile("packaged", bundle, dict(os.environ))):
        assert not _under(got, product), f"a test-time resolve landed under %APPDATA%: {got}"
    assert not _under(Path(vision_token._CONFIG_PATH), product)


def test_the_probe_would_catch_a_lost_pin(tmp_path):
    # Without the pin the same call DOES pick the real per-user folder; this is
    # what the pin guards against (and shows the check above is not vacuous).
    env = {k: v for k, v in os.environ.items() if k.upper() != rp.STATE_ROOT_ENV}
    product = _real_appdata_product()
    if product is None:
        return
    resolved = rp.resolve_for_profile("packaged", _bundle(tmp_path), env)
    assert _under(resolved, product)


def test_a_child_process_inherits_the_pin(tmp_path):
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from core import runtime_paths as rp; "
            "print(rp.resolve_for_profile('packaged', sys.argv[2]))")
    out = subprocess.run([sys.executable, "-c", code, str(ROOT), str(_bundle(tmp_path))],
                         capture_output=True, text=True, timeout=60, check=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    got = Path(out.stdout.strip())
    assert got == Path(os.environ[rp.STATE_ROOT_ENV])
    assert not _under(got, _real_appdata_product())
