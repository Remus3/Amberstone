# FEATURE_POLICY.md
# Amberstone -- Feature Policy Matrix
# Phase 1 Step 7 / Phase 2 Step 2 / Phase 3 Step 1 update

---

## Purpose

`config/feature_flags.json` is the runtime feature policy file.
It is read by `core/feature_policy.py` and cached with automatic hot-reload.
It controls which features are active per game mode.

---

## Hot-Reload Behavior (Phase 2 Step 2 -- actual implementation)

`feature_policy.py` uses a `_PolicyCache` object that performs a lazy pull
hot-reload on each gate call:

- **mtime and size check**: every call to `is_allowed()` or `get_policy_state()`
  performs a cheap `os.stat()` call to compare the file's mtime and size to the
  cached pair. If unchanged, the file is not read.

- **Valid reload**: if the file has changed and parses successfully with valid
  decision values, the new policy replaces the active effective policy. The
  previous policy becomes the new last-known-good.

- **Invalid / malformed reload**: if the file changed but contains invalid JSON,
  a non-dict top-level value, a known mode block that is not an object, or an
  unrecognised decision value (not `"allow"` or `"disabled"`), the reload is
  rejected. The last-known-good policy remains active.
  A warning is recorded on the policy state. (It is not displayed: see the
  OPS Visibility section - the renderer this doc used to name is gone.)

- **File that cannot be opened**: while another process holds the file, at
  startup or later, the current policy stays active (the safe defaults if nothing
  was loaded yet), the status is `"invalid_reload_retained"` with an "unreadable"
  warning, and every call tries again until the file can be read.

- **File disappears after valid load**: if `feature_flags.json` is deleted after
  a valid load, the last-known-good policy remains active. The policy source
  status changes to `"last_known_good"`. A file that comes back is read again.

- **Encoding**: UTF-8, with or without a BOM.

- **Startup with no file**: every decision takes its safe default: `"allow"`,
  except `vod_record`, which defaults to `"disabled"` (see Default Behavior).
  Policy source status is `"missing"`.
- **Startup with an invalid file**: bad JSON or an invalid decision at the
  first load gives the same safe defaults, status `"invalid_reload_retained"`
  and an "Initial load failed" warning (there is no last-known-good yet).

**Propagation time**: changes take effect within one gate call:
  - During gameplay: within ~1.5s (worker poll interval).
  - In idle/client mode: within ~5s (MetricsCache refresh interval calls
    `get_policy_state()` which also triggers the file check).

---

## Policy Source Status Values

| status | meaning |
|---|---|
| `default` | The cache constructor's initial value only; the initial load overwrites it before anything can read it, so a running process never reports it |
| `loaded` | File parsed and validated successfully |
| `missing` | File was absent at startup; safe defaults apply |
| `last_known_good` | File disappeared after a valid load; prior policy retained |
| `invalid_reload_retained` | File invalid at startup (safe defaults) or changed to something invalid (prior policy retained), or the file exists but cannot be opened yet |
| `error` | `get_policy_state()` failed internally; no decisions are reported |

These values are computed into `MetricsSummary.policy_source_status` by
`core/metrics_cache.py`. They are NOT rendered anywhere: measured 2026-08-31
(lane 8 cycle 40), `dashboard/` and `web/` contain zero references to
`policy_source_status` or an OPS-tab FEATURE POLICY section, and nothing in
production calls `MetricsCache.get_summary()` at all. This line previously
asserted that OPS tab as a live consumer; it does not exist. Tracked as
RM-298a.

---

## Warning Behavior

Warnings are **last-one-wins** (a single string field, not a history list).
Cleared to None after a valid reload.
Readable via `get_policy_state()["policy_last_warning"]`. Not displayed anywhere.

---

## OPS Visibility

**There is currently NO visibility.** Corrected 2026-08-31 (lane 8 cycle 40);
the chain below used to be written as if its last hop existed.

  feature_flags.json
    -> core/feature_policy._PolicyCache (hot-reload, owns matrix)
      -> feature_policy.get_policy_state() (read-only snapshot)
        -> MetricsCache._read_policy_state() (every 5s refresh)
          -> MetricsSummary.policy_* fields
            -> (NO CONSUMER - chain ends here)

The old last hop read `ui/client_panel.py FEATURE POLICY section`. That file
does not exist and neither does the `ui/` package - RC is tkinter-free. Nothing
calls `MetricsCache.get_summary()` in production either, so the policy fields
are computed every 5s and read by nobody. Tracked as RM-298a.

---

## Matrix Shape

```json
{
  "sr":    { "live_coaching": "allow" | "disabled" },
  "aram":  { "live_coaching": "allow" | "disabled" },
  "arena": { "live_coaching": "allow" | "disabled" },
  "brawl": { "live_coaching": "allow" | "disabled" },
  "tft":   {
    "live_coaching":       "allow" | "disabled",
    "tft_vision_analysis": "allow" | "disabled"
  }
}
```

Every mode also accepts an optional `"vod_record": "allow" | "disabled"` entry
(RM-637, ADR-016; omitted from the shipped file, so it stays off), and the file
accepts an optional top-level `"_vod_record_queues": [<queueId>, ...]`
allowlist.

Keys are lowercase mode names. Decision values are strings, not booleans.

---

## Supported Modes

| mode key | game modes covered |
|---|---|
| `sr` | CLASSIC, RANKED (Summoner's Rift) |
| `aram` | ARAM, ARAM_UNRANKED_5X5 |
| `arena` | CHERRY (Arena) |
| `brawl` | NEXUSBLITZ, URF, ARURF, and other brawl variants |
| `tft` | TFT (Teamfight Tactics) |

---

## Supported Features

### live_coaching (all modes)

Controls whether Claude AI coaching calls are submitted during gameplay.

| decision | runtime effect |
|---|---|
| allow | coaching submissions proceed normally |
| disabled | coaching submissions are suppressed; a neutral placeholder is written to coaching artifact files so overlays show no stale advice |

When disabled (each gate calls `is_allowed(mode, "live_coaching")` and then
`write_disabled_placeholder(mode)` writes the placeholder):
- SR: SrAramWorker._submit_coaching() is skipped
- ARAM: coaches.aram_coach._run_coach() is not started (startup gate);
          coaches.aram_coach._run_coach() skips inference (per-poll gate, Phase 4 Step 2);
          coaches.aram_coach._run_vision() returns before any screenshot call (Phase 4 Step 2.1)
- Arena: arena_coach._run_coach() skips inference (per-poll gate);
          arena_coach._run_vision() returns before any screenshot call (Phase 3 Step 1)
- Brawl: brawl_coach._run_coach() skips inference (per-poll gate);
          brawl_coach._run_vision() returns before any screenshot call (Phase 3 Step 1)
- TFT: TftWorker skips engine.submit() (per-poll gate)

State capture and GameEnvelope authority are unaffected by this policy.
Workers continue to run for state tracking even when coaching is disabled.

### tft_vision_analysis (TFT only)

Controls whether TftLiveAnalysis vision scans run during TFT gameplay.

| decision | runtime effect |
|---|---|
| allow | TftLiveAnalysis runs normally; vision scans update tft_live_data.json |
| disabled | TftLiveAnalysis is not started; tft_live_data.json cleared to neutral |

TFT runtime state authority (TftSnapshot, GameEnvelope) is unaffected.
TftStateReader continues to poll the Riot API for non-vision TFT state.

### vod_record (all modes; default OFF)

Controls whether the OBS match recorder (`core/obs_recorder.py`, RM-637,
ADR-016) may record a match of that mode. It is the one feature whose safe
default is `"disabled"`: a missing file, a missing entry, a malformed value or
an unknown mode all leave it off, and the shipped `config/feature_flags.json`
does not set it. It is read through `vod_record_allowed(mode, queue_id)`, which
is true only when the mode explicitly allows it and, if the top-level
`_vod_record_queues` list is present, `queue_id` is in that list (a non-list
value or a missing queue id fails closed).

| decision | runtime effect |
|---|---|
| allow | the recorder may start for that mode (and queue, when the allowlist is present) |
| disabled | no recording; also the result when the entry is absent |

---

## Default Behavior

The shipped `feature_flags.json` sets every decision it lists to "allow" and
does not list `vod_record`. This preserves current coaching behavior
identically: every coaching feature is allowed by default.

The one exception is `vod_record` (default-off, RM-637, ADR-016): it is
disabled unless a mode explicitly allows it. Every other feature defaults to
allow.

---

## Fallback and Warning Behavior

Policy gating never crashes startup.

**Before any valid policy file has ever been loaded (startup conditions):**

| condition | fallback | status |
|---|---|---|
| File missing at startup | safe defaults (all allow except `vod_record`) | `missing` |
| JSON parse error at startup | safe defaults (all allow except `vod_record`) | `invalid_reload_retained` |
| Unknown mode key, file missing at startup | safe default `"allow"` | `missing` |
| Unknown feature key, file missing at startup | safe default `"allow"` | `missing` |

`vod_record` is the exception to every "safe default `allow`" cell in both
tables: its safe default is `"disabled"`.

**After a valid policy file has been loaded at least once (runtime conditions):**

| condition | fallback | status |
|---|---|---|
| Invalid reload (bad JSON, wrong type) | retain last-known-good | `invalid_reload_retained` |
| Malformed decision value | retain last-known-good | `invalid_reload_retained` |
| Unknown mode/feature key | safe default `"allow"` (additive) | `loaded` |
| File disappears after valid load | retain last-known-good | `last_known_good` |

Warnings are **last-one-wins**. Cleared to None after a valid reload.
Readable via `get_policy_state()["policy_last_warning"]`. Not displayed anywhere
(see OPS Visibility).
