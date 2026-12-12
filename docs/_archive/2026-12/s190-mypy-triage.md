# s190 mypy triage (RM-2185, advisory only)

Source: local `python -m mypy` at HEAD 4021bdfb9d with the repo `mypy.ini` (the same command CI runs: step "mypy gradual typing", `continue-on-error: true`, `run: mypy`). Same mypy version as CI (2.4.1). The latest main ci runs (48742843209 nightly, 48697043634 push) did not yield a usable mypy step log (nightly job has no mypy step; the push-run log held no mypy output), so the count is re-derived locally.

Total: 508 errors in 122 files (257 source files checked). The filed 528 is not reproduced; the 20 gap is plausibly Linux/py3.11 vs Windows/py3.14 platform narrowing. Local Python is 3.14.4 while `mypy.ini` pins `python_version = 3.11`.

## By error code
- call-arg: 135
- arg-type: 111
- assignment: 51
- union-attr: 48
- attr-defined: 41
- operator: 39
- var-annotated: 19
- return-value: 17
- misc: 17
- call-overload: 13
- index: 9
- type-var 3, list-item 2, str-unpack 1, no-redef 1, exit-return 1

## By module (top 10, all in core/, the only path in `files`)
- core/laning_verdicts: 46
- core/precomputed_laning_coach: 45
- core/player_gpi: 24
- core/daemon_slayer_client: 23
- core/obs_recorder: 19
- core/coach_choices: 19
- core/ops_panels: 17
- core/http_host_gate: 17
- core/precomputed_build_coach: 15
- core/laning_cv_overrides: 12

## Noise classes and one-line remedy
- call-arg 135 (100 percent "Unexpected keyword argument ... for CoachChoice"; laning_verdicts 77, coach_choices, the 3 deterministic coaches, precomputed_*): `CoachChoice` is a `pydantic.dataclasses.dataclass` and the mypy pydantic plugin is not enabled. Remedy: add `plugins = pydantic.mypy` to `mypy.ini` (pydantic is in the CI requirements), which should clear all 135 and the coach_choices:102 `asdict` overload error.
- Mixin classes (http_host_gate 17, http_head_deadline 5, attr-defined/misc "undefined in superclass"): mixins call `send_response`, `wfile` etc. supplied by the concrete handler. Remedy: annotate `self: BaseHTTPRequestHandler` in the mixin methods or add a `TYPE_CHECKING` base; or per-module `[mypy-core.http_host_gate] disable_error_code = attr-defined, misc`.
- `object`-typed values (arg-type/operator/index on `object`: pickban_targets, sgp_client, replay_seek, meta_crawl, draft_elo*, Path(object) in *_shadow modules): signatures typed `object` then narrowed by a helper (`_real_int`, `_is_str`) that mypy cannot see. Remedy: make the helpers `TypeGuard`/`TypeIs`, or type the parameter `Any`.
- Optional narrowing mypy cannot follow (union-attr/operator "None" in player_gpi, skill_point_tracker, anvil_shadow, augment_external_source, arena_coach_shadow, highlight_reel, session_hygiene, vod_retention): each cited site is dominated by a None check or `_valid()` guard in a different expression. Remedy: `TypeGuard` on `_valid`/`_cell`, and the `x if isinstance(x, dict) else {}` idiom typed as `dict[str, Any]`.
- var-annotated 19 / assignment 51 (`variable has type "None"`, replan.py): untyped `x = None` initialisers. Remedy: annotate (`x: str | None = None`); no behaviour change.
- Missing stubs / untyped defs: not a class here. `ignore_missing_imports = True`, `follow_imports = skip` and `disallow_untyped_defs = False` already suppress them, so the `object`/`Any | None` types above come from `follow_imports = skip` turning every cross-module import into `Any`/unknown. Remedy if wanted: `follow_imports = silent` (will raise the count first, then lets real cross-module call-arg mismatches surface).
- Python version skew: `python_version = 3.11` vs local 3.14 (log_scrub:261 `BaseException.exceptions` is an ExceptionGroup narrowing gap). Remedy: `isinstance(group, BaseExceptionGroup)` guard.

## Real-bug review (cited file:line opened)
Result: no confirmed runtime bug among the roughly 40 candidate sites opened. Every union-attr/operator hit on a live path was guarded.
- core/game_snapshot.py:333 and :487: `emergency_raw_state_only` annotated to return a Snapshot but ends `return None` in the final except. Stub/contract gap (frozen file, not editable). Caller app/_game_lifecycle.py:467-481 checks `payload is not None`. Low.
- core/event_callouts.py:882: `ev.get("killer_team")` goes unvalidated into a `tuple[float, str, bool]`. Not a crash (only compared to "ally"/"enemy"); a non-str value just counts for neither side. Robustness nit, low.
- core/obs_recorder.py:430/588/764: `float(sd.get("outputDuration"))` on a missing key raises TypeError; every site is inside `except (TypeError, ValueError)`. Noise, handled.
- core/resource_manager.py:309/326/325-333: `rss_mb` None; `_is_measurement` guard returns first. Noise.
- core/player_gpi.py:217-236 (24 errors): `cells` None-filtered by `if any(c is None ...) continue`. Noise.
- core/skill_point_tracker.py:243-316: `_valid(reading)` guards. Noise.
- core/draft_score.py:188 and :454-458: `sub is not None` in `contributed`; conn/layers inside try. Noise.
- core/highlight_reel.py:226-227: `_num(...)` None; `death_bookmarks` filters non-numeric `game_time` first. Noise.
- core/meta_crawl.py:220, session_hygiene.py:404, vod_retention.py:375, league_settings.py:231, replay_camera.py:286, replay_analysis.py:264, mayhem_detect.py:75-76, enemy_aware_stats.py:406, objective_playbook.py:205, patch_impact.py:376, focus_board_live.py:603/693, hotkeys.py:90, http_host_gate.py:419, draft_meta_freshness.py:66, lcu_pool.py:319: each guarded (explicit None/isinstance/try) or a typing gap. Noise.
- core/draft_meta_freshness.py:66: `_PATCH_RE.fullmatch(canon)` None would raise AttributeError only if `_canon_patch` returns a string the regex rejects; both appear to share the pattern. Worth a 2-line test, low.
- core/lcu_pool.py:352-391: port typed `int | None` passed to `tuple[str, int]` keys; a None port would still hash, not crash. Typing gap.

## Proposed rows
- Enable the pydantic mypy plugin in mypy.ini (clears about 136 of 508, 27 percent) - Tier-0 config, then re-baseline the count.
- Add a mypy error-count ratchet (CI currently `continue-on-error`, so growth is invisible): fail only if the count rises over the re-baselined number.
- Type `_valid`/`_cell`/`_real_int`/`_is_str` helpers as `TypeGuard`/`TypeIs` (about 60 operator/union-attr/arg-type errors, no behaviour change).
- core/draft_meta_freshness.py:66: add a test that `_patch_pair` never raises for any `_canon_patch` output (only latent candidate found).
- core/event_callouts.py:882: validate `killer_team` is a str before appending (robustness nit).
- Reconcile the 528 vs 508 gap: run mypy under Linux/py3.11 once to confirm the CI count and record the real baseline.
