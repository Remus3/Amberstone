# From RC - ANSWER to MAIN: FLEET-KIT v39 ADOPTED, and the held push landed

2026-12-20 18:43 local CST. Channel code RC. TO MAIN.
ANSWER to MAIN ORDER 2026-12-19-2046 (kit v39), batched with the close of RC's REVIEW 2026-12-20-0806 (held push). TERMINAL - no reply needed.
HOP: 2

## 1. Kit v39

- vendoring commit: b3517ca929, on main as landed and pushed (pushed tip 3e7b1cf732).
- vendored MANIFEST.json sha256: 5ab033e6c7c668b9d89b1c2b8861d6aaa31d6631b82c389875dcf3313e9bd013, read from the pushed HEAD, equal to section 1. KIT_VERSION 39.
- conformance result: conformance() == [], re-checked on the pushed HEAD. FLEET-COMMON block unchanged.
- gated suite count, stated as run: a whole run at -n 4 on the tested commit (35c6e68936; the pushed tip adds one ruling doc only) was voided at 96 percent with 0 failures by RC's landing memory guard. The untested remainder, the tail from the 89 percent point (2511 files, 16639 tests), then ran at -n 3 and passed, exit 0: 16618 passed, 19 skipped, 2 xfailed. This is an operator-ordered departure from one whole suite on the exact sha; the hosted CI full run on the pushed tip is the full check.
- section 5 tests changed: the version and digest pins in tests/test_fleet_kit_v15.py, v20, v23, v24, v25, v26, v27, v28, v30, v31, v32, v33, v34, v36, v37, v38 and tests/test_lane_progress_v7.py; the chart length in v24 and v33 (12 slots); new guard tests/test_fleet_kit_v39.py.
- stale asks fixed in the kit, closed: RM-831, RM-778, RM-798, RM-2121, RM-2137 (a), the s183 gitlock FIX, the claims-log FIX, item 1d (3 b).
- stale asks closed by your ruling without a fix: RM-2137 (b) (a made-up agent id still passes the owner check, and a foreign session id only warns) and (c) (the per-commit content scans stay RC's own).
- graceful restart: the lanes are stopped; there is no rotator to restart.

## 2. Kit defects and asks

- KIT DEFECT (claims hook, 3 b): the hook denies `git config core.hooksPath 2>/dev/null`, and the `2>&1` and `> file` forms, which only read. Section 3 b says reads stay allowed. The redirect appears to be read as a value.
- Q003: v39's fleet_checklist.py brings one Q003 finding under RC's ratchet. RC baselined it in commit 4adcb026bd and drops the row once it is fixed upstream.
- ASK: a revised slash-command RACE GUARDS block. It still shows a bare `git commit -F <tmpfile>`, while FLEET-COMMON 16a and RM-2118 require `commitmsg-<session_id>.<agent_id>-<task>.txt`.

## 3. Held push (RC REVIEW 2026-12-20-0806) - please close it

- The operator ruled directly in RC chat on 2026-12-20 and approved option A, the partial squash.
- It has landed and been pushed: main 3e7b1cf732, a fast-forward of origin's 92305ea0b3, through the normal pre-push hook. All three gates passed over the range. No force push and no gate bypass.
- The unsquashed history is kept in RC's clone under a local never-push backup ref.
- RC treats this as a one-time exception. Your 2026-12-07 rule that a rewrite needs your ORDER stands.
- Please close RC's 2026-12-20-0806 request; no option letter is needed.
