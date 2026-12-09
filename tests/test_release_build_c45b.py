"""s185 C45b (REL-5 part B, ADR-021 D1 / D2 / D4): build-time correctness.

V  VERSION FIELDS (D2). The exe FileVersion is four numeric parts and the
   full semver belongs in ProductVersion. electron-builder 26.18 writes
   FileVersion = `buildVersion` and a numeric ProductVersion, so the carrier
   is a top-level `buildVersion` in rc-shell/electron-builder.yml derived
   deterministically from core/version.py (tools/stamp_version.py
   windows_file_version), stamped by `--write` and checked by `--check`;
   tools/build_shell.py then writes the semver ProductVersion string.
P  BACKEND PIN (D3). build_portable records the backend version and the
   sha256 of the backend-manifest.json it wrote into the SHELL STAGING
   package.json `amberstoneBackendPin` (never the tracked one: it ships in
   the bundle, so pinning it would change the manifest it pins); a pin that
   disagrees with the manifest fails stamp_version and the shell build.
K  KEY-FREE BUNDLE (D4). A bundle never carries a key or secret file (every
   loader's file name is on the deny list) or key-shaped content; either
   fails the build with a message that names the file, never the value.
E  ELECTRON DIST. The release build uses electron-builder's own Electron
   download (never a local electronDist, which keeps default_app.asar),
   with every cache pinned under <sidecar>/RC/Tools, never %LOCALAPPDATA%.
"""
from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import pytest

from core import version as version_mod
from ops.launcher import updater as up
from tests import test_build_portable_bundle_pkg as pkg4
from tools import build_portable as bp
from tools import build_shell as bs
from tools import stamp_version as sv

ROOT = Path(__file__).resolve().parent.parent

# Key-shaped values are ASSEMBLED at run time so no literal key shape sits in
# the source (the write-time and pre-push credential scans read source text).
_HEX = "0123456789abcdef"


def _riot_key() -> str:
    body = "-".join(_HEX[:n] if n <= 16 else (_HEX * 2)[:n] for n in (8, 4, 4, 4, 12))
    return "RG" + "API-" + body


def _anthropic_key() -> str:
    return "sk-" + "ant-" + "api03-" + ("Ab3_" * 24)


def _pem_key() -> str:
    dashes = "-" * 5
    return (dashes + "BEGIN " + "PRIVATE KEY" + dashes + "\n" + "A" * 64 + "\n"
            + dashes + "END " + "PRIVATE KEY" + dashes + "\n")


# --------------------------------------------------------------------- V


@pytest.mark.parametrize(("semver", "want"), [
    ("1.0.0-beta.1", "1.0.0.2001"),
    ("1.0.0", "1.0.0.9000"),
    ("1.2.3-alpha.7", "1.2.3.1007"),
    ("1.2.3-rc.12", "1.2.3.3012"),
    ("2.0.0-beta", "2.0.0.2000"),
    ("0.4.0", "0.4.0.9000"),
])
def test_v_file_version_mapping(semver, want):
    assert sv.windows_file_version(semver) == want


@pytest.mark.parametrize("bad", ["1.0.0-dev.1", "1.0.0-beta.1.2", "1.0.0-beta.1000",
                                 "70000.0.0", "1.0", "1.0.0-beta.x", ""])
def test_v_file_version_refuses_an_unmapped_version(bad):
    with pytest.raises(ValueError, match="FileVersion"):
        sv.windows_file_version(bad)


def test_v_mapping_preserves_semver_order():
    ordered = ["0.4.0", "1.0.0-alpha.1", "1.0.0-alpha.2", "1.0.0-beta",
               "1.0.0-beta.1", "1.0.0-beta.9", "1.0.0-beta.10", "1.0.0-rc.1", "1.0.0",
               "1.0.1-beta.1", "1.0.1", "1.1.0-rc.3", "2.0.0"]
    assert sorted(ordered, key=up.version_key) == ordered
    nums = [tuple(int(p) for p in sv.windows_file_version(v).split(".")) for v in ordered]
    assert nums == sorted(nums)
    assert len(set(nums)) == len(nums)


def test_v_exe_versions_put_semver_in_product_and_numeric_in_file():
    got = sv.exe_versions("1.0.0-beta.1")
    assert got == {"FileVersion": "1.0.0.2001", "ProductVersion": "1.0.0-beta.1"}


def test_v_tree_builder_yml_carries_the_mapped_build_version():
    assert sv.builder_build_version(ROOT) == sv.windows_file_version(version_mod.RC_VERSION)
    assert sv.builder_overrides(ROOT) == []
    assert sv.drift(ROOT) == []


def _fake_root(tmp_path: Path, rc: str, yml: str) -> Path:
    root = tmp_path / "root"
    (root / "core").mkdir(parents=True)
    (root / "core" / "version.py").write_text(
        f'RC_VERSION = "{rc}"\nRC_BUILD_TAG = ""\n\n\n'
        "def version_string():\n    return RC_VERSION\n",
        encoding="ascii", newline="\n")
    for rel in sv.PACKAGE_FILES:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('{\n  "name": "x",\n  "version": "' + rc + '"\n}\n',
                     encoding="ascii", newline="\n")
    (root / sv.BUILDER_YML).write_text(yml, encoding="ascii", newline="\n")
    return root


YML_MARKED = ("appId: com.example.x\nproductName: X\n"
              f"{sv.BUILD_VERSION_MARKER}\n"
              'copyright: "c"\n')


def test_v_missing_build_version_drifts_and_write_inserts_it_after_the_marker(tmp_path):
    root = _fake_root(tmp_path, "1.0.0-beta.1", YML_MARKED)
    assert any(name == sv.BUILDER_YML and "buildVersion" in msg for name, msg in sv.drift(root))
    assert sv.main(["--check", "--root", str(root)]) == 1
    assert sv.main(["--write", "--root", str(root)]) == 0
    text = (root / sv.BUILDER_YML).read_text(encoding="ascii")
    assert text == YML_MARKED.replace(
        sv.BUILD_VERSION_MARKER + "\n",
        sv.BUILD_VERSION_MARKER + '\nbuildVersion: "1.0.0.2001"\n')
    assert sv.drift(root) == []
    first = (root / sv.BUILDER_YML).read_bytes()
    assert sv.main(["--write", "--root", str(root)]) == 0
    assert (root / sv.BUILDER_YML).read_bytes() == first, "--write not idempotent"
    assert b"\r" not in first and first.isascii()


def test_v_a_wrong_build_version_drifts_and_write_fixes_it(tmp_path):
    root = _fake_root(tmp_path, "1.2.3-rc.4",
                      YML_MARKED.replace(sv.BUILD_VERSION_MARKER + "\n",
                                         sv.BUILD_VERSION_MARKER + "\nbuildVersion: 7.7.7\n"))
    assert sv.builder_build_version(root) == "7.7.7"
    assert sv.main(["--check", "--root", str(root)]) == 1
    assert sv.main(["--write", "--root", str(root)]) == 0
    assert sv.builder_build_version(root) == "1.2.3.3004"
    assert sv.main(["--check", "--root", str(root)]) == 0


def test_v_without_a_marker_write_refuses_rather_than_guess(tmp_path):
    root = _fake_root(tmp_path, "1.0.0", "appId: x\n")
    assert sv.main(["--write", "--root", str(root)]) == 1
    assert (root / sv.BUILDER_YML).read_text(encoding="ascii") == "appId: x\n"


def test_v_extra_metadata_still_overrides_and_drifts(tmp_path):
    root = _fake_root(tmp_path, "1.0.0", YML_MARKED + "extraMetadata:\n  version: 9.9.9\n")
    sv.main(["--write", "--root", str(root)])
    assert sv.builder_overrides(root) == ["extraMetadata"]
    assert sv.main(["--check", "--root", str(root)]) == 1


def test_v_an_unmapped_source_version_drifts_on_the_builder(tmp_path):
    root = _fake_root(tmp_path, "1.0.0-dev.1", YML_MARKED)
    assert any(name == sv.BUILDER_YML for name, _ in sv.drift(root))
    assert sv.main(["--write", "--root", str(root)]) == 1


# --------------------------------------------------------------------- P


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    for rel, text in pkg4.TRACKED.items():
        pkg4._write(root, rel, text)
    pkg4._write(root, "core/version.py", 'RC_VERSION = "1.0.0-beta.1"\n')
    pkg4._git(root, "init", "-q")
    pkg4._git(root, "add", "-A")
    pkg4._commit(root)
    for rel, text in pkg4.UNTRACKED.items():
        pkg4._write(root, rel, text)
    pkg4._replace_lfs_with_real(root)
    return root


def _shell_pkg(tmp_path: Path) -> Path:
    p = tmp_path / "stage" / "rc-shell" / "package.json"
    p.parent.mkdir(parents=True)
    p.write_text('{\n  "name": "rc-shell",\n  "version": "1.0.0-beta.1",\n'
                 '  "main": "src/main.js"\n}\n', encoding="ascii", newline="\n")
    return p


def test_p_build_writes_the_pin_of_the_manifest_it_wrote(repo, tmp_path):
    pkg = _shell_pkg(tmp_path)
    out = tmp_path / "out"
    assert bp.build(repo, out, embed="none", shell_package=pkg) == 0
    raw = (out / bp.INSTALLED_MANIFEST).read_bytes()
    doc = json.loads(pkg.read_text(encoding="ascii"))
    assert doc["amberstoneBackendPin"] == {
        "version": "1.0.0-beta.1", "manifestSha256": hashlib.sha256(raw).hexdigest()}
    assert doc["version"] == "1.0.0-beta.1" and doc["main"] == "src/main.js"
    assert bp.shell_pin_problems(pkg, out) == []
    data = pkg.read_bytes()
    assert data.isascii() and b"\r" not in data and data.endswith(b"}\n")


def test_p_the_pin_is_deterministic_for_the_same_tree(repo, tmp_path):
    pins = []
    for i in range(2):
        pkg = _shell_pkg(tmp_path / str(i))
        assert bp.build(repo, tmp_path / f"out{i}", embed="none", shell_package=pkg) == 0
        pins.append(json.loads(pkg.read_text(encoding="ascii"))["amberstoneBackendPin"])
    assert pins[0] == pins[1]


def test_p_a_pin_that_disagrees_with_the_manifest_is_caught(repo, tmp_path):
    pkg = _shell_pkg(tmp_path)
    out = tmp_path / "out"
    assert bp.build(repo, out, embed="none", shell_package=pkg) == 0
    # The manifest changes after the pin was written (a rebuilt backend).
    # s185 C47: the pin is updater.manifest_pin_digest (canonical form), so the
    # change must be one of content, not of whitespace.
    man = out / bp.INSTALLED_MANIFEST
    changed = json.loads(man.read_bytes())
    changed["files"][0]["size"] += 1
    man.write_bytes((json.dumps(changed, indent=1, sort_keys=True) + "\n").encode("ascii"))
    probs = bp.shell_pin_problems(pkg, out)
    assert probs and "manifestSha256" in probs[0]
    assert sv.main(["--check", "--bundle", str(out), "--package", str(pkg)]) == 1
    # A version disagreement is named too.
    bp.write_shell_pin(pkg, out)
    doc = json.loads(pkg.read_text(encoding="ascii"))
    doc["amberstoneBackendPin"]["version"] = "9.9.9"
    pkg.write_text(json.dumps(doc, indent=2) + "\n", encoding="ascii", newline="\n")
    assert any("version" in p for p in bp.shell_pin_problems(pkg, out))
    # And a missing pin.
    pkg.write_text('{\n  "name": "rc-shell"\n}\n', encoding="ascii", newline="\n")
    assert any("no amberstoneBackendPin" in p for p in bp.shell_pin_problems(pkg, out))


def test_p_stamp_check_accepts_a_matching_pin(repo, tmp_path):
    pkg = _shell_pkg(tmp_path)
    out = tmp_path / "out"
    assert bp.build(repo, out, embed="none", shell_package=pkg) == 0
    assert sv.pin_drift(out, pkg) == []


def test_p_the_tracked_shell_package_is_refused_as_a_pin_target(repo, tmp_path):
    tracked = repo / "rc-shell" / "package.json"
    tracked.parent.mkdir(parents=True, exist_ok=True)
    tracked.write_text('{\n  "name": "rc-shell"\n}\n', encoding="ascii", newline="\n")
    before = tracked.read_bytes()
    assert bp.build(repo, tmp_path / "out", embed="none", shell_package=tracked) == 1
    assert tracked.read_bytes() == before
    assert not (tmp_path / "out").exists(), "refused before anything was staged"


def test_p_the_tracked_shell_package_carries_no_pin():
    doc = json.loads((ROOT / "rc-shell" / "package.json").read_text(encoding="utf-8"))
    assert "amberstoneBackendPin" not in doc


def test_p_shell_reads_the_written_pin_shape(repo, tmp_path):
    """The written shape is what rc-shell/src/backend_update.js pinFrom accepts:
    a semver version and 64 lower-case hex digits."""
    pkg = _shell_pkg(tmp_path)
    assert bp.build(repo, tmp_path / "out", embed="none", shell_package=pkg) == 0
    pin = json.loads(pkg.read_text(encoding="ascii"))["amberstoneBackendPin"]
    assert set(pin) == {"version", "manifestSha256"}
    assert version_mod.SEMVER_RE.match(pin["version"])
    assert len(pin["manifestSha256"]) == 64
    assert set(pin["manifestSha256"]) <= set(_HEX)


# --------------------------------------------------------------------- K


def test_k_every_loader_key_file_name_is_on_the_deny_list():
    from core import anthropic_key, riot_api, vision_token
    from mc import auth as mc_auth
    from ops.launcher import first_run
    loaders = {
        anthropic_key.KEY_FILENAME,
        riot_api._API_KEY_FILE.name,
        riot_api._TFT_API_KEY_FILE.name,
        first_run.DASH_TOKEN_REL[-1],
        vision_token._CONFIG_PATH.name,
        mc_auth.TOKEN_FILE.name,
        "mcp_token.txt",               # dashboard MCP resolver (tools/mcp_token.txt)
        ".rc-token",                   # rc-gep/src/forward.js tokenFile
        "cloudflare_api_token.txt",    # the site deploy token kept beside the tools venvs
    }
    for name in loaders:
        assert name.lower() in bp.KEY_FILE_NAMES, name
    for name in sorted(bp.KEY_FILE_NAMES):
        for rel in (name, "sub/dir/" + name, name.upper()):
            assert bp.exclusion_reason(rel) == bp.R_SECRET, rel


@pytest.mark.parametrize("rel", [
    ".env", ".env.local", "rc.pem", "site/tls.key", "x.pfx", "credentials.json",
    ".dev.vars", "site/.wrangler/state/config.toml", "ops/wrangler_oauth_token.txt",
])
def test_k_secret_names_and_dirs_are_excluded(rel):
    assert bp.exclusion_reason(rel) == bp.R_SECRET


def test_k_named_config_that_is_not_a_secret_still_ships():
    for rel in ("site/wrangler.toml", ".env.example", "core/vision_token.py",
                "rc-shell/src/shell_secret.js"):
        assert bp.exclusion_reason(rel) != bp.R_SECRET, rel


@pytest.mark.parametrize(("cls", "value"), [
    ("riot_api_key", _riot_key()),
    ("anthropic_api_key", _anthropic_key()),
    ("private_key_pem", _pem_key()),
    ("github_token", "gh" + "p_" + "A1b2C3d4" * 5),
    ("cloudflare_api_token", "CLOUDFLARE_API_TOKEN=" + "aB3-" * 10),
    ("wrangler_oauth_token", 'oauth_token = "' + "x1.Y2-z3" * 4 + '"'),
])
def test_k_content_scan_detects_each_key_shape(tmp_path, cls, value):
    (tmp_path / "f.txt").write_text("before\n" + value + "\nafter\n", encoding="ascii")
    assert bp.key_content_hits(tmp_path, ["f.txt"]) == [("f.txt", cls)]


def test_k_content_scan_ignores_placeholders_and_redactor_prose(tmp_path):
    rg = "RG" + "API-"
    text = ("echo sk-" + "ant-YOUR-KEY-HERE\n"
            + rg + "NOTAREALKEY\n"
            + "PRIVATE KEY header names a format\n"
            + "HEADER = '" + "-" * 5 + "BEGIN " + "PRIVATE KEY" + "-" * 5 + "'\n"
            + "_KEY_PREFIX = '" + rg + "'\n"
            + "cloudflare_api_token = os.environ.get('X')\n")
    (tmp_path / "f.py").write_text(text, encoding="ascii")
    assert bp.key_content_hits(tmp_path, ["f.py"]) == []


def test_k_a_planted_key_file_fails_the_build(repo, tmp_path):
    """Positive control: a tracked file whose NAME passes the deny list but
    whose CONTENT is a key fails the build, names the file, never the value."""
    key = _riot_key()
    pkg4._write(repo, "config/backup.cfg", "riot = " + key + "\n")
    pkg4._commit(repo, "config/backup.cfg")
    out = tmp_path / "out"
    import io
    from contextlib import redirect_stderr
    err = io.StringIO()
    with redirect_stderr(err):
        rc = bp.build(repo, out, embed="none")
    assert rc == 1
    assert "config/backup.cfg" in err.getvalue()
    assert "riot_api_key" in err.getvalue()
    assert key not in err.getvalue()
    assert not out.exists(), "refused before anything was staged"


@pytest.mark.parametrize("name", sorted(bp.KEY_FILE_NAMES))
def test_k_verify_bundle_flags_a_planted_key_file_anywhere(repo, tmp_path, name):
    out = tmp_path / "out"
    assert bp.build(repo, out, embed="none") == 0
    for where in (out / name, out / bp.EMBED_DIR_NAME / "Lib" / name):
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text("x", encoding="ascii")
        probs = bp.verify_bundle(out)
        assert any(name in p for p in probs), (where, probs)
        where.unlink()
    assert bp.verify_bundle(out) == []


def test_k_verify_bundle_flags_planted_key_content(repo, tmp_path):
    out = tmp_path / "out"
    assert bp.build(repo, out, embed="none") == 0
    (out / "data" / "static.json").write_text('{"k": "' + _anthropic_key() + '"}\n',
                                              encoding="ascii")
    probs = bp.verify_bundle(out)
    assert any("data/static.json" in p and "anthropic_api_key" in p for p in probs), probs
    assert not any(_anthropic_key() in p for p in probs)


def test_k_real_repo_shipped_set_has_no_key_content():
    index = bp.git_index_files(ROOT)
    plan = bp.plan_bundle(ROOT, index, distribution=True)
    assert bp.key_content_hits(ROOT, plan.include) == []


# --------------------------------------------------------------------- E


def test_e_builder_env_pins_every_cache_under_tools(tmp_path):
    tools = tmp_path / "Tools"
    base = {"LOCALAPPDATA": str(tmp_path / "AppData" / "Local"), "PATH": "p",
            "ELECTRON_CACHE": "elsewhere"}
    env = bs.builder_env(base, tools)
    assert env["ELECTRON_CACHE"] == str(tools / "electron-cache")
    assert env["electron_config_cache"] == str(tools / "electron-cache")
    assert env["ELECTRON_BUILDER_CACHE"] == str(tools / "electron-builder-cache")
    assert env["ELECTRON_SKIP_BINARY_DOWNLOAD"] == "1"
    assert env["PATH"] == "p"
    assert base["ELECTRON_CACHE"] == "elsewhere", "the caller's env is not mutated"


def test_e_builder_env_refuses_a_tools_dir_under_localappdata(tmp_path):
    local = tmp_path / "AppData" / "Local"
    with pytest.raises(bs.ShellBuildError, match="LOCALAPPDATA"):
        bs.builder_env({"LOCALAPPDATA": str(local)}, local / "electron")


def test_e_builder_args_download_electron_into_the_pinned_cache(tmp_path):
    tools = tmp_path / "Tools"
    args = bs.builder_args(["--dir"], tools, tmp_path / "out")
    assert args[:2] == ["--win", "--dir"]
    assert f"-c.electronDownload.cache={tools / 'electron-cache'}" in args
    assert f"-c.directories.output={tmp_path / 'out'}" in args
    assert not any("electronDist" in a for a in args)


def test_e_the_builder_config_never_names_a_local_electron_dist():
    text = (ROOT / "rc-shell" / "electron-builder.yml").read_text(encoding="utf-8")
    assert bs.electron_dist_problems(text) == []
    assert bs.electron_dist_problems(text + "electronDist: node_modules/electron/dist\n")
    pkg = json.loads((ROOT / "rc-shell" / "package.json").read_text(encoding="utf-8"))
    for name, script in pkg["scripts"].items():
        assert "electronDist" not in script, name


def _asar(files: dict) -> bytes:
    offset, tree, blobs = 0, {}, []
    for name, data in files.items():
        tree[name] = {"size": len(data), "offset": str(offset)}
        blobs.append(data)
        offset += len(data)
    header = json.dumps({"files": tree}).encode("utf-8")
    pad = (4 - len(header) % 4) % 4
    pickle = struct.pack("<II", len(header) + 4 + pad, len(header)) + header + b"\0" * pad
    return struct.pack("<II", 4, len(pickle)) + pickle + b"".join(blobs)


def test_e_asar_reader_reads_the_packaged_package_json(tmp_path):
    pkg = b'{"name":"rc-shell","amberstoneBackendPin":{"version":"1.0.0"}}'
    path = tmp_path / "app.asar"
    path.write_bytes(_asar({"other.txt": b"abc", "package.json": pkg}))
    assert bs.asar_read(path, "package.json") == pkg
    assert bs.asar_read(path, "other.txt") == b"abc"
    with pytest.raises(bs.ShellBuildError):
        bs.asar_read(path, "missing.json")


def test_e_packaged_problems_flag_default_app_and_a_missing_asar(tmp_path):
    unpacked = tmp_path / "win-unpacked"
    res = unpacked / "resources"
    res.mkdir(parents=True)
    assert any("app.asar" in p for p in bs.packaged_problems(unpacked))
    (res / "app.asar").write_bytes(_asar({"package.json": b"{}"}))
    assert bs.packaged_problems(unpacked) == []
    (res / "default_app.asar").write_bytes(b"x")
    assert any("default_app.asar" in p for p in bs.packaged_problems(unpacked))


def test_e_build_shell_is_a_dev_only_build_tool():
    assert bp.exclusion_reason("tools/build_shell.py") == bp.R_BUILD


def test_e_backend_step_forwards_skip_lfs_pointers(tmp_path, monkeypatch):
    seen = {}

    def fake_build(root, out, **kw):
        seen.update(kw)
        return 1

    monkeypatch.setattr(bs.bp, "build", fake_build)
    job = bs.ShellBuild(root=tmp_path, out=tmp_path / "o", tools_dir=tmp_path,
                        skip_lfs_pointers=True)
    with pytest.raises(bs.ShellBuildError):
        bs._backend(job, tmp_path / "stage", tmp_path / "package.json")
    assert seen["skip_lfs_pointers"] is True
    assert seen["distribution"] is True
