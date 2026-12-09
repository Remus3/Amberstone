# Changelog

All notable changes to Amberstone are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The product version lives in one place, `core/version.py` (`RC_VERSION`).
`python tools/stamp_version.py --write` copies it into `rc-shell/package.json`
and `rc-gep/package.json`; `--check` fails when any carrier disagrees. A
release is a `vX.Y.Z` tag (prereleases `vX.Y.Z-beta.N`) with GitHub Release
notes taken from the matching section below. Two update channels exist:
`stable` (full releases only) and `beta` (prereleases too).

The Daemon Slayer `ENGINE_VERSION` is a separate engine counter with its own
history in `agents/daemon_slayer/CHANGELOG.md`; it is not the product version.

## [1.0.0-beta.1] - Unreleased

The first packaged Amberstone release (ADR-021).

### Added

- One product version, `1.0.0-beta.1`, set in `core/version.py` and stamped
  into the desktop shell, the Overwolf companion and the backend manifest by
  `tools/stamp_version.py`, with a test that fails on any disagreement.
- This changelog.

### Changed

- The prerelease update channel is named `beta` (it was `dev`). A shell that
  saved `dev` reads it as `beta`, so it keeps receiving prereleases.
- The version moves from the internal `3.5.0` stamp (backend) and `0.4.0`
  (desktop shell) to public semver `1.0.0-beta.1`.
