"""S144-P-897 - .github/dependabot.yml covers every tracked dependency manifest and holds no stale entry.

No test named ``dependabot.yml`` before this one, yet the file carries the supply-chain schedule (weekly, one grouped PR
per ecosystem) and the declined-bump ``ignore`` ranges the BOT-PR MERGE RULE depends on. Three silent failure modes:

- a new manifest directory (a second ``requirements*.in``, a new ``package.json`` with dependencies) that no ``updates``
  entry lists is never bumped and never alerted on by version updates;
- an ``updates`` entry whose directory was moved or deleted keeps reading green while Dependabot reports a config error;
- an ``ignore`` entry for a package that left the manifests, or a range wholly at or below the current pin (the exact
  PR #29 mistake the file's own comment records), hides nothing and rots.

Measured 2026-11-14 over ``git ls-files``: three ecosystems (github-actions at "/", pip over "/", "/.github/ci",
"/oss/win32_atomic_io", npm over "/rc-shell" and "/ops/audit/lolmath_ds_sweep"); tracked pip manifests live in exactly
those three directories; tracked ``package.json`` files declaring dependencies live in exactly the two npm directories
(``lane-widget/package.json`` declares an empty ``dependencies`` and ``devDependencies`` object and is deliberately
unlisted, as the file's comment says); three ignore entries (pip ``anthropic`` and ``json5``, npm ``electron``), each
naming a pinned dependency of a listed directory with the range above the pin.

Pinned: the ecosystem set, one entry each; every listed directory exists and holds a manifest of its ecosystem; every
tracked manifest directory is listed; one policy (weekly Monday, ``chore(deps)`` prefix, one group of ``*``) and no key
outside the known set (``open-pull-requests-limit: 0`` would silence an ecosystem); every ignore names a real dependency
and a live range. ``test_scanners_are_live`` runs each scanner on bad probes and the scan floors, since an empty scan
passes for any reason. Blind spot: ``versions`` ranges are parsed only in the ``>X``, ``>=X``, ``<Y``, ``<=Y`` comma
form this file uses; any other shape fails loud rather than passing.
"""
from __future__ import annotations

import json
import re
import subprocess

import yaml

from tests._repo_walk import REPO_ROOT

_ECOSYSTEMS = {"github-actions", "pip", "npm"}
_ALLOWED_KEYS = {"package-ecosystem", "directory", "directories", "schedule", "commit-message", "groups", "ignore"}
_PIP_MANIFEST = re.compile(r"(?:requirements[^/]*\.(?:in|txt)|pyproject\.toml)$")
_PIN = re.compile(r"^\s*([A-Za-z0-9_.\-]+)==([0-9][0-9A-Za-z.]*)", re.MULTILINE)
# A bare name line in a requirements*.in (an unpinned tool, e.g. ruff in .github/ci/requirements-ci.in): its pin is
# the ``name==X.Y.Z`` line of the hashed .txt generated from that .in, so ignore ranges are still checked against it.
_BARE = re.compile(r"^([A-Za-z][A-Za-z0-9_.\-]*)\s*$", re.MULTILINE)
_DEP_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")


def _tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout
    return out.splitlines()


def _config() -> dict:
    return yaml.safe_load((REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))


def entry_dirs(entry: dict) -> list[str]:
    """Return an updates entry's directories as repo-relative posix dirs ('' = the repo root)."""
    raw = entry.get("directories") or [entry["directory"]]
    return [d.strip("/") for d in raw]


def _dir_of(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""


def pip_manifest_dirs(paths: list[str]) -> set[str]:
    """Return the directories holding a tracked pip manifest (requirements*.in / .txt, pyproject.toml)."""
    return {_dir_of(p) for p in paths if _PIP_MANIFEST.fullmatch(p.rsplit("/", 1)[-1])}


def package_json_declares_deps(doc: dict) -> bool:
    """True when a package.json lists at least one dependency in any dependency section."""
    return any(doc.get(sec) for sec in _DEP_SECTIONS)


def npm_manifest_dirs(paths: list[str]) -> set[str]:
    """Return the directories holding a tracked package.json that declares at least one dependency."""
    found = set()
    for p in paths:
        if p.rsplit("/", 1)[-1] == "package.json" and package_json_declares_deps(
            json.loads((REPO_ROOT / p).read_text(encoding="utf-8"))
        ):
            found.add(_dir_of(p))
    return found


def _version_tuple(text: str) -> tuple:
    return tuple(int(part) for part in text.split("."))


def range_is_live(spec: str, pin: tuple) -> bool:
    """True when the ignore range ``spec`` (comma form of >, >=, <, <=) reaches above ``pin``; raise on any other shape."""
    upper = None
    for clause in spec.split(","):
        m = re.fullmatch(r"\s*(>=|<=|>|<)\s*([0-9]+(?:\.[0-9]+)*)\s*", clause)
        if not m:
            raise AssertionError(f"unparsed ignore range clause {clause!r} in {spec!r}")
        if m.group(1) in ("<", "<="):
            upper = (_version_tuple(m.group(2)),)
    if upper is None:
        return True
    return upper[0] > pin


def bare_names_with_pins(in_text: str, lock_text: str) -> dict:
    """Return {name: pin tuple} for each bare name line of a requirements*.in that its hashed lock pins; others drop out."""
    pins = {n.lower().replace("_", "-"): _version_tuple(re.match(r"[0-9]+(?:\.[0-9]+)*", v).group(0))
            for n, v in _PIN.findall(lock_text)}
    bare = (n.lower().replace("_", "-") for n in _BARE.findall(in_text))
    return {n: pins[n] for n in bare if n in pins}


def declared_names(entry: dict, paths: list[str]) -> dict:
    """Return {dependency name: pin tuple or None} declared by the manifests in the directories of ``entry``."""
    names: dict = {}
    dirs = set(entry_dirs(entry))
    for p in paths:
        base = p.rsplit("/", 1)[-1]
        if _dir_of(p) not in dirs:
            continue
        text = (REPO_ROOT / p).read_text(encoding="utf-8")
        if entry["package-ecosystem"] == "pip" and re.fullmatch(r"requirements[^/]*\.in", base):
            for name, version in _PIN.findall(text):
                names[name.lower().replace("_", "-")] = _version_tuple(re.match(r"[0-9]+(?:\.[0-9]+)*", version).group(0))
            lock = REPO_ROOT / (p.rsplit(".", 1)[0] + ".txt")
            if lock.is_file():
                for name, pin in bare_names_with_pins(text, lock.read_text(encoding="utf-8")).items():
                    names.setdefault(name, pin)
        elif entry["package-ecosystem"] == "npm" and base == "package.json":
            doc = json.loads(text)
            for sec in _DEP_SECTIONS:
                for name in doc.get(sec) or {}:
                    names[name] = None
    return names


def _by_ecosystem() -> dict:
    out: dict = {}
    for entry in _config()["updates"]:
        out.setdefault(entry["package-ecosystem"], []).append(entry)
    return out


def test_ecosystems_are_the_three_present_one_entry_each():
    cfg = _config()
    assert cfg["version"] == 2
    eco = _by_ecosystem()
    assert set(eco) == _ECOSYSTEMS, f"ecosystems configured: {sorted(eco)}"
    assert {k: len(v) for k, v in eco.items()} == dict.fromkeys(_ECOSYSTEMS, 1), "one updates entry per ecosystem"


def test_every_listed_directory_exists_and_holds_a_manifest_of_its_ecosystem():
    paths = _tracked()
    problems = []
    eco = _by_ecosystem()
    pip_dirs = pip_manifest_dirs(paths)
    npm_dirs = {_dir_of(p) for p in paths if p.rsplit("/", 1)[-1] == "package.json"}
    for entry in eco["pip"]:
        problems += [f"pip: {d or '/'} holds no tracked pip manifest" for d in entry_dirs(entry) if d not in pip_dirs]
    for entry in eco["npm"]:
        problems += [f"npm: {d or '/'} holds no tracked package.json" for d in entry_dirs(entry) if d not in npm_dirs]
    for entry in eco["github-actions"]:
        assert entry_dirs(entry) == [""], "github-actions scans .github/workflows from '/'"
    assert any(p.startswith(".github/workflows/") and p.endswith(".yml") for p in paths)
    assert not problems, "\n".join(problems)


def test_every_tracked_manifest_directory_is_listed():
    paths = _tracked()
    eco = _by_ecosystem()
    pip_listed = {d for e in eco["pip"] for d in entry_dirs(e)}
    npm_listed = {d for e in eco["npm"] for d in entry_dirs(e)}
    assert pip_manifest_dirs(paths) <= pip_listed, f"pip manifest dir(s) not listed: {sorted(pip_manifest_dirs(paths) - pip_listed)}"
    assert npm_manifest_dirs(paths) <= npm_listed, f"package.json dir(s) with dependencies not listed: {sorted(npm_manifest_dirs(paths) - npm_listed)}"


def test_one_policy_for_every_entry_and_no_unknown_key():
    for entry in _config()["updates"]:
        eco = entry["package-ecosystem"]
        assert set(entry) <= _ALLOWED_KEYS, f"{eco}: unknown key(s) {sorted(set(entry) - _ALLOWED_KEYS)}"
        assert entry["schedule"] == {"interval": "weekly", "day": "monday"}, eco
        assert entry["commit-message"] == {"prefix": "chore(deps)"}, eco
        groups = entry["groups"]
        assert len(groups) == 1 and next(iter(groups.values())) == {"patterns": ["*"]}, f"{eco}: one group of '*'"


def test_every_ignore_names_a_real_dependency_with_a_live_range():
    paths = _tracked()
    seen = 0
    for entry in _config()["updates"]:
        declared = declared_names(entry, paths)
        for ig in entry.get("ignore", []):
            seen += 1
            name = ig["dependency-name"].lower().replace("_", "-")
            assert name in declared, f"{entry['package-ecosystem']}: ignore {name!r} names no dependency of {entry_dirs(entry)}"
            assert ("versions" in ig) != ("update-types" in ig), f"{name}: exactly one of versions / update-types"
            if "versions" in ig and declared[name] is not None:
                for spec in ig["versions"]:
                    assert range_is_live(spec, declared[name]), f"{name}: range {spec!r} sits at or below the pin {declared[name]}"
    assert seen >= 3


def test_scanners_are_live():
    paths = _tracked()
    assert len(paths) > 500
    assert pip_manifest_dirs(paths) >= {"", ".github/ci", "oss/win32_atomic_io"}
    assert npm_manifest_dirs(paths) >= {"rc-shell", "ops/audit/lolmath_ds_sweep"}
    # directory normalisation
    assert entry_dirs({"directory": "/"}) == [""]
    assert entry_dirs({"directories": ["/a", "/b/c"]}) == ["a", "b/c"]
    # manifest classification
    probe = ["requirements.in", "x/requirements-ci.txt", "y/pyproject.toml", "z/notes.txt", "w/requirements_old.md"]
    assert pip_manifest_dirs(probe) == {"", "x", "y"}
    assert package_json_declares_deps({"dependencies": {"a": "1"}})
    assert package_json_declares_deps({"devDependencies": {"a": "1"}})
    assert not package_json_declares_deps({"dependencies": {}, "devDependencies": {}, "name": "x"})
    # ranges: live above the pin, dead at or below it, loud on an unparsed shape
    assert range_is_live(">1.11.0,<3.0.0", (1, 11, 0))
    assert not range_is_live(">1.0.0,<=1.5.0", (2, 14, 2))
    assert not range_is_live("<2.0.0", (2, 0, 0))
    assert range_is_live(">0.15.0,<=0.17.3", (0, 15, 0))
    assert not range_is_live(">0.15.0,<=0.17.3", (0, 17, 3))
    try:
        range_is_live("~1.2", (1, 0))
    except AssertionError:
        pass
    else:
        raise AssertionError("an unparsed range shape must fail loud")


def _ci_entry() -> dict:
    return next(e for e in _config()["updates"] if e["package-ecosystem"] == "pip")


def test_bare_name_takes_its_pin_from_the_hashed_lock():
    """ruff is a bare name in requirements-ci.in; its pin is the hashed requirements-ci.txt line, never None."""
    declared = declared_names(_ci_entry(), _tracked())
    lock = (REPO_ROOT / ".github" / "ci" / "requirements-ci.txt").read_text(encoding="utf-8")
    want = _version_tuple(re.search(r"^ruff==([0-9][0-9.]*)", lock, re.MULTILINE).group(1))
    assert declared["ruff"] == want


def test_a_dead_range_on_a_bare_name_is_rejected():
    """PR #29 mistake: a range sitting below the pin never matches anything; the guard must see it for ruff too."""
    pin = declared_names(_ci_entry(), _tracked())["ruff"]
    assert not range_is_live(">0.0.1,<=0.1.0", pin)
    assert range_is_live(f">{'.'.join(map(str, pin))},<=99.0.0", pin)


def test_bare_name_counts_only_when_the_lock_pins_it():
    """A bare name the hashed lock does not pin (a misspelling, a dropped tool) is not declared."""
    lock = "ruff==0.17.6 \\\n    --hash=sha256:00\nplaywright==1.66.0 \\\n    --hash=sha256:11\n"
    got = bare_names_with_pins("pytest\nruff\nrufff\n# comment\n-r other.in\n", lock)
    assert got == {"ruff": (0, 17, 6)}
    assert "rufff" not in got and "pytest" not in got

