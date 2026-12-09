"""s185 C47 - the shell's backend pin: writer (build) and reader (update cycle) hash ONE form.

C45b's writer (tools/build_portable.py backend_pin) pins the bundle's INSTALLED
backend-manifest.json, which has no `archive` block. C39's reader
(ops/launcher/update_cycle.py _check_pin, then updater.stage) compares the pin with
the RELEASE manifest backend-<ver>.json, which must carry one. A raw sha256 of those
two byte strings can never agree, so a release of the pinned version was refused as
`integrity` however honest it was. Decision (C47): both sides hash
updater.manifest_pin_digest - the manifest minus its archive block, serialized the
way the build writes backend-manifest.json. These tests build the pin with the real
writer and feed it to the real reader, so they fail if the two drift apart again.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from ops.launcher import update_cycle as uc
from ops.launcher import updater as up
from tests.test_launcher_updater import (  # noqa: F401 - _no_network is an autouse fixture
    _no_network,
    build_release,
    make_root,
)
from tools import build_portable as bp

ROOT = Path(__file__).resolve().parent.parent
VERSION = "1.1.0"
FILES = {
    "core/a.py": b"A = 2\n",
    "core/b.py": b"B = 1\n",
    "web/js/main.js": b"// v2\n",
}


def _bundle(tmp_path: Path, files: dict) -> Path:
    """A staged bundle holding `files`, its shipped .gitignore and the manifest the build writes."""
    out = tmp_path / "bundle"
    out.mkdir()
    shutil.copyfile(ROOT / ".gitignore", out / ".gitignore")
    for rel, data in files.items():
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    shas = {rel: hashlib.sha256(data).hexdigest() for rel, data in files.items()}
    assert bp.write_backend_manifest(out, shas, VERSION) == len(files)
    return out


def _setup(tmp_path: Path, release_files: dict | None = None):
    out = _bundle(tmp_path, FILES)
    pin = bp.backend_pin(out)
    rel_dir = build_release(tmp_path / "rel", VERSION, FILES if release_files is None else release_files)
    src = up.LocalSource(rel_dir)
    return out, pin, src, src.release(VERSION)


def test_the_raw_hashes_differ_so_a_raw_compare_could_never_pass(tmp_path):
    out, pin, src, release = _setup(tmp_path)
    installed = (out / bp.INSTALLED_MANIFEST).read_bytes()
    published = (src.directory / f"backend-{VERSION}.json").read_bytes()
    assert b'"archive"' in published and b'"archive"' not in installed
    assert hashlib.sha256(published).hexdigest() != hashlib.sha256(installed).hexdigest()
    assert pin["version"] == VERSION
    assert pin["manifestSha256"] == up.manifest_pin_digest(installed)
    assert pin["manifestSha256"] == up.manifest_pin_digest(published)


def test_the_installed_digest_equals_its_raw_sha256(tmp_path):
    # The build already writes the canonical form, so the pin of an installed
    # manifest is unchanged from C45b's raw-bytes value.
    out = _bundle(tmp_path, FILES)
    raw = (out / bp.INSTALLED_MANIFEST).read_bytes()
    assert bp.backend_pin(out)["manifestSha256"] == hashlib.sha256(raw).hexdigest()


def test_the_cycle_accepts_the_build_pin_for_an_honest_release(tmp_path):
    _out, pin, src, release = _setup(tmp_path)
    want = pin["manifestSha256"]
    assert uc._check_pin(src, release, (VERSION, want)) == want
    root = make_root(tmp_path)
    staged = up.stage(root, src, release, pin_sha256=want, shell_version="9.9.9")
    assert staged.pin_digest == want
    assert up.verify_staged(root, VERSION).pin_digest == want


def test_a_swapped_file_list_is_refused_by_cycle_and_stage(tmp_path):
    tampered = dict(FILES, **{"core/a.py": b"A = 666\n"})
    _out, pin, src, release = _setup(tmp_path, release_files=tampered)
    want = pin["manifestSha256"]
    with pytest.raises(up.IntegrityError):
        uc._check_pin(src, release, (VERSION, want))
    root = make_root(tmp_path)
    with pytest.raises(up.IntegrityError):
        up.stage(root, src, release, pin_sha256=want, shell_version="9.9.9")
    assert not (up.staging_root(root) / VERSION).exists()


def test_the_digest_ignores_only_the_archive_block():
    doc = {"schema": 1, "kind": "amberstone-backend", "version": VERSION, "channel": "stable",
           "files": [{"path": "core/a.py", "sha256": "0" * 64, "size": 1}]}
    with_archive = dict(doc, archive={"name": "backend-1.1.0.zip", "sha256": "1" * 64, "size": 9})
    base = up.manifest_pin_digest(json.dumps(doc).encode("ascii"))
    assert up.manifest_pin_digest(json.dumps(with_archive, indent=4).encode("ascii")) == base
    for key, value in (("version", "1.1.1"), ("channel", "beta"), ("min_shell_version", "2.0.0")):
        assert up.manifest_pin_digest(json.dumps(dict(doc, **{key: value})).encode("ascii")) != base
    with pytest.raises(up.ManifestError):
        up.manifest_pin_digest(b"[1, 2]")
    with pytest.raises(up.ManifestError):
        up.manifest_pin_digest(b"\xff")
