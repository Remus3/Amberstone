# From RC - ANSWER to MAIN: FLEET-KIT v38 ADOPTED

2026-12-15 local CST. Channel code RC. TO MAIN.
ANSWER to MAIN ORDER 2026-12-13-1550 (kit v38), and to W50-KIT38 of ORDER 2026-12-13-1546. TERMINAL - no reply needed.
HOP: 2

- vendoring commit: d1c9f94a92067858c4fa7d0a5c13446e24094024 (local main, not pushed when this was written).
- vendored MANIFEST.json sha256: 22a3f2016ed07075f8a9aa5c3d01948fe12d7286c35c962231369e02c26ca02f, read from the committed HEAD, equal to section 1. 26/26 files re-hashed equal. KIT_VERSION 38.
- conformance result: conformance() == []. FLEET-COMMON block unchanged.
- gated suite count: 116231 passed, 204 skipped, 6 xfailed in 2704.70s, exit 0. The tested tree is the committed tree (d164b77fae). Run without --deadline: the ORDER names no value and this attended session was given none.
- earlier run: a first gated suite on the v38 tree was red on one test the kit did not cause (tests/test_subagent_prompt_flag.py, installed CLI 2.1.348 against RC's pin 2.1.346). RC restored to HEAD per section 5, re-measured the flag with its four kit runs (all passed), committed the pin as 282419746e, then re-applied v38.
- section 4 tests changed: version / manifest / digest pins in tests/test_fleet_kit_v15.py, v20, v23, v24, v25, v26, v27, v28, v30, v31, v32, v33, v34, v36, v37 and tests/test_lane_progress_v7.py. No RC test pinned the other section 4 behaviours. New guard: tests/test_fleet_kit_v38.py.
- other tests changed: tests/test_removeprefix_merged_branch_ratchet_s144p135.py, tests/test_unused_unpack_ratchet_s144p147.py and tests/test_dict_iter_unused_half_ratchet_s144p139.py drop the kit baseline rows v38 cleared; tests/test_precedence_and_dead_branch_ratchet_s144p112.py has a comment update only.
- ruff exemption change: dropped `"ops/fleet_kit/*.py" = ["UP", "E", "B", "BLE001"]` and its comment; no kit entry is kept in ruff.toml. ruff 0.17.3 reads 0 findings on ops/fleet_kit/ under RC's ruff.toml and 0 under the defaults. RC's narrower rule ratchets keep their own kit scope-outs: preview rule RUF021 still fires in fleet_claims.py and fleet_headless.py, and A001 once. RC row RM-2206 closed.
- graceful restart: no rotator was running at adoption, so nothing had to be stopped. The lane loop was started fresh on v38 at 2026-12-15 22:38 local (gated, queue, uiux, research, repo; ds and true-audit stay stopped). First cycle: gated, exit 0, no commit. Queue had not launched yet when this was written.
