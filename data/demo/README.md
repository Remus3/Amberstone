# data/demo - SYNTHETIC demo data for outward screenshots

Everything in this folder is invented. It exists so the public screenshots of
Amberstone (the amberstone.lol site and the ATLAS page) show a populated app
instead of blank panels, without using anyone's real games.

## Files

- `amberstone_app_demo.json` - a Comp Book with six lines (one pinned, two
  from "your games", three untested) and one post-game review, for TFT Set 19
  on patch 16.23.1. Same shape as `MOCK` in `rc-gep/renderer/data/mock_data.js`.
  `lol_post_game` adds one League of Legends game (Ahri mid, Ranked Solo/Duo)
  in the shape Overwolf GEP delivers it, for the League post-game review page
  (`rc-gep/renderer/lol_model.js`). It keeps only the local player's own rows;
  its event names are the fictional names below without their tags, and its
  champion, item, rune and spell names come from
  `data/meta_build/ddragon/16.23.1/`.

## Rules for this data

- Unit, trait and item NAMES come from the tracked set data
  (`tests/fixtures/tft_setdata/ddragon_set19_c4c.json`, `data/icons/items/`)
  so the boards read as plausible. Trait memberships, placements, levels,
  gold and timestamps are illustrative, not measured.
- The only player names allowed are from this fictional set, and each is
  obviously made up:
  - `Lantern#AMB1`
  - `Demo#AMB1`
  - `Hearth#0001`
  - `Pebble#DEMO`
- No real Riot ID, PUUID, match id, summoner name or anything copied from
  `logs/`, `data/` runtime files or local config. `tests/test_demo_fixture_fictional_s185.py`
  enforces this.
- It follows the public-app compliance envelope
  (`docs/AMBERSTONE_PUBLIC_APP.md` section 2): no augment data, no win-rates,
  no live-board readout, no other player's board, no "Your lobbies" lines,
  no live League coaching, no queue-accept or champ-select controls.

## Capturing

`python tools/capture_amberstone_demo_shots.py` serves `rc-gep/renderer/`
on loopback, swaps this file in for the preview module, and writes the
screenshots to `site/assets/screenshots/`. `--embed-atlas` also refreshes
the snapshot gallery inside `atlas.html`, and `--social` rebuilds
`docs/assets/social-preview.png`. Nothing touches a game, the League client,
Riot or the network beyond 127.0.0.1.
