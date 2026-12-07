# rc-gep - Overwolf GEP companion for RC (dev-mode, TFT)

rc-gep is a small [ow-electron](https://github.com/overwolf/ow-electron) dev-mode
companion that reads Teamfight Tactics events from the Overwolf Game Events
Provider (GEP) and forwards them, scrubbed, to RC over loopback. It is a
READ-ONLY coaching feed. It never writes to the game and never reads augment
data.

The operator approved the ow-electron / Overwolf GEP route for RC, INCLUDING
Overwolf's own signed `gep-loader.dll` injection into the TFT process (that DLL
is Overwolf's, signed by Overwolf; a self-authored injector remains forbidden).

## What it does

- On app ready: `app.overwolf.disableAnonymousAnalytics()` on EVERY launch.
- Enables GEP for TFT game ids ONLY (`21570`, `28164`, `28162`); any other
  detected game is ignored.
- Requests a fixed list of TFT features (`src/features.js` `FEATURES`) with
  retry/backoff. The list EXCLUDES `augments` on purpose.
- Subscribes to `new-info-update` and `new-game-event`, runs every event
  through the single scrub choke point (`src/scrub.js`), and POSTs the result
  to RC at `http://127.0.0.1:8888/api/tft/gep` with an `X-RC-Token` header.
- When RC is down (connection refused) or replies non-2xx, the scrubbed event
  is appended to a local, size-capped jsonl spool (`spool/events.jsonl`).
  `npm run replay` drains the spool to RC later.

## Privacy and the augment ban (hard rules)

- Augments are NEVER requested and NEVER forwarded. Two layers enforce this:
  the `FEATURES` list omits `augments`, and `scrub()` drops any field whose key
  mentions `augment` or starts with `god_`, at any depth, even if Overwolf ever
  folds augment data into another feature's payload.
- Session secrets are redacted before anything leaves the process: tokens, jwt,
  puuid, encryption keys, passwords, and the LCU auth token / port are replaced
  with `[REDACTED]`. The `X-RC-Token` value is never logged.
- Forwarding is loopback only (`127.0.0.1`); a non-loopback endpoint is refused
  at construction.

## Operator-only setup (credentials are operator-pending)

rc-gep needs an Overwolf developer account and dev-mode credentials that only
the operator can provision. None of this is required to run the unit tests.

1. Create / approve an Overwolf developer account and accept the Overwolf
   terms. This currently carries a one-time ~$20 developer fee.
2. Obtain the ow-electron dev API key from the Overwolf developer console.
3. Put the credentials in a gitignored file (never committed), exported as
   environment variables before `npm start`:
   - `OW_CLI_EMAIL`
   - `OW_CLI_API_KEY`
4. Provide the RC forwarding token. rc-gep resolves it in this order:
   - `RC_GEP_TOKEN` env var, else
   - RC's existing vision/command token source if reachable (point
     `RC_TOKEN_FILE` at it), else
   - a gitignored `rc-gep/.rc-token` file (bare token or JSON with a `token` /
     `vision_token` field).
5. `npm install` (another step does this; it is skipped here - offline).
6. `npm start` (runs `ow-electron .`).

Dev mode is Windows-only and runs UNPACKAGED. There is no packaged build.

## Never packaged, never distributed

rc-gep is a local dev-mode tool only. It is NEVER packaged or distributed:
Overwolf's monetization terms and their rejection of pure "bridge" apps mean a
packaged rc-gep would not be allowed, and RC does not need one. Do not add a
builder, a release workflow, or a store listing.

## Licence note

- The `@overwolf/ow-electron` npm wrapper and `@overwolf/ow-electron-packages-types`
  are MIT.
- The Overwolf GEP runtime and its DLLs (including the signed `gep-loader.dll`)
  are PROPRIETARY to Overwolf. They are NEVER vendored or committed to this
  repo. They are fetched by `npm install` into the gitignored `node_modules/`
  and loaded at runtime only.
- rc-gep's own code is Apache-2.0, consistent with the rest of RC.

## Layout

- `src/features.js` - `FEATURES`, TFT game-id allow-list, and the
  info-key -> normalised-shape mapping notes RC's normaliser matches.
- `src/scrub.js` - the single scrub choke point (augment drop + secret redact).
- `src/forward.js` - loopback POST client, token resolution, spool + replay.
- `src/main.js` - ow-electron main process; wiring is pure/injectable so it is
  unit-testable without Electron.
- `test/*.test.mjs` - `node --test`; no credentials, no network off-box, no
  game required.

## Tests

```
npm test        # node --test
```

All tests run offline with no Overwolf, no live game and no npm install of the
runtime. They inject a fake GEP emitter and a real in-process loopback HTTP
server.
