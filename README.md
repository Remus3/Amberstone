# Amberstone

**A free Windows companion app for Teamfight Tactics and League of Legends:
plan before the game, learn after it.**

[![CI](https://github.com/Remus3/Amberstone/actions/workflows/ci.yml/badge.svg)](https://github.com/Remus3/Amberstone/actions/workflows/ci.yml) [![Docs guards](https://github.com/Remus3/Amberstone/actions/workflows/docs-guards.yml/badge.svg)](https://github.com/Remus3/Amberstone/actions/workflows/docs-guards.yml) [![Release](https://img.shields.io/github/v/release/Remus3/Amberstone?include_prereleases)](https://github.com/Remus3/Amberstone/releases) [![License: Apache-2.0](https://img.shields.io/github/license/Remus3/Amberstone)](./LICENSE) [![Platform: Windows](https://img.shields.io/badge/platform-Windows-lightgrey)](#install) [![Website](https://img.shields.io/badge/website-amberstone.lol-orange)](https://amberstone.lol)

<!-- HERO SCREENSHOT placeholder: site/assets/screenshots/comp-book.png
     (the Comp Book window, realistic sample data). Replace this comment with
     a Markdown image of that path once the file is tracked; the relative-link
     guard refuses a missing target, so it cannot be linked before then. -->

Amberstone gives you a Teamfight Tactics plan you pick before you queue, keeps
that plan one glance away while you play, and reviews your own match when it
ends. It is built to stay inside Riot Games' and Overwolf's rules for
third-party apps: no live coaching, no opponent scouting, no augment statistics
and no win rates.

Amberstone is in development and has not had its first packaged release yet.
The website is [amberstone.lol](https://amberstone.lol).

## Contents

| | |
|---|---|
| [Features](#features) | what the app does, before, during and after a game |
| [Install](#install) | the Windows installer, updates, tray and startup options |
| [Privacy and security](#privacy-and-security) | what it reads, where it runs, and how to report a vulnerability |
| [Fair play and Riot policy](#fair-play-and-riot-policy) | what the app deliberately never does |
| [Overwolf](#overwolf) | how Amberstone relates to the Overwolf platform |
| [Status](#status) | where the project is today |
| [Legal and license](#legal-and-license) | the Riot Games notice, the Apache-2.0 licence and third-party data |
| [Contributing](#contributing) | issues, pull requests and conduct |
| [For developers](#for-developers) | what is in this repository and how it fits together |
| [Quickstart](#quickstart) | running the code from a source checkout |
| [How this repo is built](#how-this-repo-is-built) | the agent-facing files at the root, explained |
| [Data sources and credits](#data-sources-and-credits) | the public projects the game data comes from |
| [Documentation map](#documentation-map) | every other document, and who each is written for |

---

## Features

<!-- SCREENSHOTS: site/assets/screenshots/pinned-plan.png and
     site/assets/screenshots/post-game-review.png belong beside the two
     features below once tracked. -->

**Comp Book (Teamfight Tactics, before the game).** Browse pre-picked team
compositions with their core units, main traits, item guidance for the carries,
a difficulty label and short notes for the early, mid and late game. Pick one
before you queue and go in with a plan instead of a guess. Every entry is built
from information that exists before the game begins.

**Pinned plan (Teamfight Tactics).** The comp you picked can stay in a small,
movable panel over the game. It shows the same static entry you chose before
the match. It never reads your board, shop or bench, and it never changes with
what happens in the game.

**Post-game review of your own matches.** When a match ends, Amberstone
summarizes how your own game went and tracks your results over time, so you can
pick one thing to work on next. It covers your matches only and shows them
only to you.

**Reference.** Traits, champions and comps built from Riot's published set
data, so the reference follows each new set and patch.

**League of Legends.** Static reference data to read before a game, and a
review of your own match after it.

**Free.** Amberstone is supported by Overwolf Ads shown in its desktop window
only, never inside the game. There is no other monetization.

---

## Install

There is nothing to download yet. On launch day the installer appears on the
[download page](https://amberstone.lol/download.html) and on this repository's
[Releases](https://github.com/Remus3/Amberstone/releases) page. The only
release so far, `v0.1.0`, is an old source snapshot with no installer.

The behaviours below are specified and are coming in the first packaged
release:

- **One installer.** A single Windows `.exe`, installed per user: no
  administrator rights, and no Python or other prerequisite to install first.
  Your settings live in your user profile, so updates and reinstalls keep them.
- **Self-updating.** Updates download in the background and ask before
  restarting the app. An update never installs while a game is running.
- **Tray app.** Minimize as normal. Closing the window keeps Amberstone in the
  system tray. Quit from the tray stops the app and every background service it
  started; nothing keeps running once you quit.
- **Launch at Windows startup.** Optional, off by default.
- **Launch when the Riot Client opens.** Optional, off by default. It notices
  the Riot Client by its process name only and never reads from, writes to or
  injects into any Riot or Vanguard process.
- **Signed downloads, later.** Until a code-signing certificate is in place,
  Windows SmartScreen may warn about the installer. Each release lists the
  SHA-256 of every file so you can check your download.

The Overwolf part of Amberstone, which reads Teamfight Tactics game events, is
distributed separately through the Overwolf App Store (see [Overwolf](#overwolf)).

---

## Privacy and security

- **Local only.** The app's own services listen on `127.0.0.1` (loopback)
  only. Nothing it runs is reachable from another machine, and the desktop app
  has no cloud backend of its own.
- **No Amberstone account.** There is nothing to sign up for. Signing in with
  Riot (Riot Sign-On) is planned as an optional step for post-game review only,
  once Riot approves the app. Amberstone never asks for your Riot password.
- **No keys shipped.** The build refuses to package an API key file into a
  distribution bundle. Developer keys stay in gitignored files on the
  developer's own machine.
- **Your data stays yours.** Settings and saved comps stay on your device and
  are removed when you uninstall. Your match review is shown back to you and is
  not published, shared or sold.
- **Ads and consent.** Ads and any analytics run through Overwolf's platform,
  with a consent screen where the law requires one.

Read the [Privacy Policy](https://amberstone.lol/privacy.html) and the
[Terms of Service](https://amberstone.lol/terms.html). Both are published as
drafts ahead of launch and are finalized before the first release.

**Found a vulnerability?** Please report it privately through GitHub's
private vulnerability reporting (Security, then Report a vulnerability), as
described in [`SECURITY.md`](./.github/SECURITY.md). Please do not open a
public issue for it.

---

## Fair play and Riot policy

Amberstone covers the two moments where a third-party app can help without
changing the game: preparing before a match and learning after it. These limits
are deliberate, and tests in this repository fail if a banned surface comes
back:

- No live coaching in League of Legends or Teamfight Tactics, no live-board
  advice and no real-time directions.
- No opponent scouting, and no opponent boards, units or plays.
- No augment statistics, augment win rates or average augment placements, and
  no win rates of any kind.
- No cooldown or ultimate timers, and no enemy ability tracking.
- No power-spike alerts and nothing that dictates a decision from game state.
- No ads inside the game.

Amberstone has been submitted to Riot Games for production review and follows
Riot's developer policies and Overwolf's Riot game compliance rules. The full
compliance envelope, with the policy line each rule answers to, is in
[`docs/AMBERSTONE_PUBLIC_APP.md`](./docs/AMBERSTONE_PUBLIC_APP.md).

---

## Overwolf

The part of Amberstone that reads live Teamfight Tactics game events is built
on Overwolf's ow-electron platform. It receives events through the Overwolf
Game Events Provider, Overwolf's own signed integration; Amberstone ships no
injector or DLL of its own. That part is distributed through the Overwolf App
Store, and the free app is supported by Overwolf Ads in its desktop window
only. Overwolf approved the app idea; the store listing goes live after Riot's
review.

Amberstone is an independent project. It is not made by Overwolf, and Overwolf
is not responsible for it. Overwolf's handling of data is governed by
Overwolf's own privacy policy, linked from the
[Privacy Policy](https://amberstone.lol/privacy.html).

---

## Status

As of 2026-12-08. Amberstone is in development ahead of its first packaged
release. The Overwolf app idea is approved, and Riot's production review of
the League of Legends and Teamfight Tactics apps is pending. The desktop
window, the Comp Book and the post-game review are being built and checked
against the policies above; the installer, self-update and tray behaviours
described under [Install](#install) are specified and being packaged.
[`ROADMAP.md`](./ROADMAP.md) is the live list of open work.

---

## Legal and license

Amberstone isn't endorsed by Riot Games and doesn't reflect the views or opinions
of Riot Games or anyone officially involved in producing or managing Riot Games
properties. Riot Games, and all associated properties are trademarks or
registered trademarks of Riot Games, Inc.

**License.** The source code and authored documentation are licensed under the
Apache License 2.0 ([`LICENSE`](./LICENSE)), including `rc-shell/`, `rc-gep/`
and the tooling under `ops/`. The licence does not cover third-party data: the
files under `data/`, the captures in `tests/fixtures/game_data_replay/` and the
scraped lolmath snapshots in `ops/audit/lolmath_ds_sweep/` stay under their
sources' own terms, as [`NOTICE`](./NOTICE) records source by source, and no
right to redistribute them is granted. The fonts embedded in `atlas.html` are
under the SIL Open Font License 1.1
([`LICENSES/OFL-1.1.txt`](./LICENSES/OFL-1.1.txt)). `ops/fleet_kit/` and
`oss/win32_atomic_io/` each carry their own Apache-2.0 licence file.

---

## Contributing

Issues are welcome: a defect report, a correction or a question about how
something works. Pull requests may not be merged, even good ones, because every
change here is expected to carry tests and measurements; open an issue first so
the design question is settled before you spend the time. Forks need no
permission under the licence.

- [`.github/CONTRIBUTING.md`](./.github/CONTRIBUTING.md) - what a useful issue
  looks like, and the rules a pull request must follow
- [`.github/SECURITY.md`](./.github/SECURITY.md) - how to report a
  vulnerability privately
- [`.github/CODE_OF_CONDUCT.md`](./.github/CODE_OF_CONDUCT.md) - the short
  version: be civil, be specific

---

## For developers

Everything below is for people reading or running the code. This repository
holds the whole project:

- **`rc-shell/`** - the Electron desktop shell that becomes the Windows
  installer.
- **The Python backend** - the local services the shell starts and stops: a
  web dashboard, a vision server, the build engine and their supervisor. All of
  them bind to loopback.
- **`tft/`** - the Teamfight Tactics engine behind the Comp Book.
- **`rc-gep/`** - the Overwolf ow-electron companion that receives Teamfight
  Tactics game events.
- **[`agents/daemon_slayer/`](./agents/daemon_slayer/)** - Daemon Slayer, a
  self-contained League of Legends build calculator. It scores champion, item
  and target combinations from real game numbers (damage per second, effective
  HP, burst, healing) with no network calls; its depth reference is
  [`docs/DAEMON_SLAYER.md`](./docs/DAEMON_SLAYER.md).
- **`site/`** - the static website at amberstone.lol.

The repository is also the maintainer's own research build. Some of its League
of Legends modules are personal tools that the public app does not ship;
distribution builds exclude or disable them, and guard tests check that.

Local ports, all on `127.0.0.1`:

| Port | Service |
|---|---|
| :8888 | Web dashboard (HTTPS once a local certificate exists) |
| :8889 | Vision server |
| :8890 | Agents supervisor (proxied by the dashboard) |
| :8891 | Agents WS relay |
| :8895 | Mission Control (separate process, JSON API only, no web page) |
| :8860 | Daemon Slayer build engine |
| :8861 | Daemon Slayer match-history MCP server |
| :2999 | Riot Live Client API (the game client's own local feed, read only) |

---

## Quickstart

This runs the backend from a source checkout on a Windows PC. It is a developer
path, not the way to install the app (see [Install](#install)).

1. Install Python 3.12 or newer (CI tests on 3.12) and
   [Git LFS](https://git-lfs.com/), then clone:

   ```text
   git clone https://github.com/Remus3/Amberstone.git
   cd Amberstone
   git lfs install --local
   git lfs pull
   ```

   Without LFS some precomputed data tables arrive as pointer files.
2. Run `install.bat`. It installs `requirements.txt`, creates the runtime
   directories, and asks for an Anthropic API key in `API-Key-Claude.txt`
   (gitignored). A Riot developer key is optional and goes in
   `API-Key-Riot.txt` (also gitignored); it is only needed for Match-V5 history.
3. Run `start.bat`, then open the dashboard at `https://127.0.0.1:8888/`. It
   serves plain HTTP until a local certificate exists
   (`tools/regen_rc_cert.ps1` makes one), then HTTPS.

Contributors: run `python scripts/install_hooks.py` first. The git hooks are
the authoritative commit and push gates, and a fresh clone has none.
Day-to-day procedures - restart, health checks - are in
[`docs/OPERATIONS.md`](./docs/OPERATIONS.md).

---

## How this repo is built

Amberstone is written and maintained by one person directing Claude Code
agents. A session plans and merges; the building is done by sub-agents in
isolated git worktrees, and a separate read-only verifier has to pass a change
before it counts as done. Several files at the top of the tree exist for those
agents rather than for the program itself:

**`CLAUDE.md` is the agent rules file.** Claude Code reads it at the start of
every session. It holds rules only: how a session is run, the hard rules every
change obeys (ASCII-only text, atomic writes, a list of frozen files), and the
decisions that are settled, each with the observation that would reopen it.
Its first block is a shared rule set, the "fleet kit", vendored word for word
from the maintainer's common tooling, so a test fails if it is edited here.
The reasoning behind the rules is kept in
[`docs/claude-md-history.md`](./docs/claude-md-history.md).

**`.claude/` is Claude Code's local configuration, and none of it is
tracked**, because local settings can carry tokens. The slash-command and
maintenance prompts it uses are tracked instead as Markdown files in
[`tools/`](./tools/).

**`ops/` is operations.** Tracked: the headless maintenance loop
(`ops/loop/`), the vendored fleet kit (`ops/fleet_kit/`, pinned file by file in
its `MANIFEST.json`), audit harnesses (`ops/audit/`), the desktop launcher and
`*.example.json` templates for per-machine settings. Gitignored: live runtime
state (`ops/runtime/`), the loop's control files (`ops/loop/control/`) and the
real per-machine settings made from those templates.

**`.githooks/` holds the authoritative commit and push gates.** They block
non-ASCII glyphs and new lint findings, strip AI and bot attribution trailers,
check commit identity, sweep outgoing diffs for private names and scan for
credentials. A fresh clone has none until `python scripts/install_hooks.py`
points `core.hooksPath` at this directory.

**`RC-NEXT-SESSION.txt` is the hand-off** between agent sessions: the plan of
record, rewritten whole at the end of each session. "RC" is the project's
internal code name. It is a working file for the maintaining agents, published
so the process is visible, not documentation for users.

---

## Data sources and credits

Game data comes from these public sources:

- **Riot Data Dragon** - champion, item and rune data
- **CommunityDragon** - supplementary and pre-release game data, including
  Teamfight Tactics set data
- **Meraki Analytics** - structured item and champion stat extracts
- **The League of Legends Wiki** - mechanic reference for kits the structured
  data does not describe
- **Riot APIs** - Match-V5 for match history, and the Live Client API the game
  client serves locally during a match
- **lolmath** - the data chunk the ARAM balance modifiers are extracted from
- **101.qq.com** - duo-synergy rows used by a personal research module
- **An external augment-statistics endpoint** - read by a personal research
  module, fetched on demand and not cached in the repository; the public app
  shows no augment statistics

Each source keeps its own terms; [`NOTICE`](./NOTICE) records them one by one.

---

## Documentation map

For readers:

- [`docs/AMBERSTONE_PUBLIC_APP.md`](./docs/AMBERSTONE_PUBLIC_APP.md) - the public app's spec and compliance envelope
- [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md) - component map and data flow
- [`docs/DAEMON_SLAYER.md`](./docs/DAEMON_SLAYER.md) - build engine deep reference
- [`docs/API.md`](./docs/API.md) - dashboard HTTP API
- [`docs/adr/`](./docs/adr/) - architectural decision records
- [`ROADMAP.md`](./ROADMAP.md) - open work
- [`atlas.html`](./atlas.html) - the repository drawn as an interactive map, served at [remus3.github.io/Amberstone/atlas.html](https://remus3.github.io/Amberstone/atlas.html). One self-contained page; too large for GitHub's file view to render, so use the served link or open the file locally

For anyone reporting or contributing:

- [`.github/CONTRIBUTING.md`](./.github/CONTRIBUTING.md) - issues and pull requests
- [`.github/SECURITY.md`](./.github/SECURITY.md) - private vulnerability reports
- [`.github/CODE_OF_CONDUCT.md`](./.github/CODE_OF_CONDUCT.md) - conduct

For maintenance and coding agents:

- [`CLAUDE.md`](./CLAUDE.md) - agent operating context
- [`docs/MISSION_CONTROL_PLAN.md`](./docs/MISSION_CONTROL_PLAN.md) - the headless maintenance loop and its control plane
- [`docs/OPERATIONS.md`](./docs/OPERATIONS.md) - run, restart, and maintenance procedures
- [`scripts/`](./scripts/) - secondary launchers and one-shot data tools; `install.bat` and `start.bat` are the only launchers at the root
- [`BACKLOG.md`](./BACKLOG.md) - filed work items, each with acceptance criteria
- [`docs/LEDGER.md`](./docs/LEDGER.md) - per-item completion record, newest first
- [`WAKEUP_NOTES.md`](./WAKEUP_NOTES.md) and [`RC-NEXT-SESSION.txt`](./RC-NEXT-SESSION.txt) - session continuity for the maintaining agents
