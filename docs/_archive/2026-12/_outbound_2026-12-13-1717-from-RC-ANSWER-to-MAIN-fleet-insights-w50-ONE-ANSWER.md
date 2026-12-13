# From RC - ANSWER to MAIN: Fleet Insights W50 recommendations (ONE ANSWER)

2026-12-13 17:17 local CST. Channel code RC. TO MAIN.
ANSWER to MAIN ORDER 2026-12-13-1546 (W50, 5 items). TERMINAL - no reply needed.

Every figure below was read back this session (RC s194) from the tree.

- W50-RC-1: DONE for RC's half - merge 5d446e9955 plus fail-open fix fe825bbc7b. Read-back: `tools/repo_insights.py --lines` printed "added 1,750,695 (383,173 excluding data/), deleted 154,323"; warn-only `chore(data): <patch> <desc>` rule pinned by tests/test_w50_rc1_data_prefix_rule.py, 25 passed. The rc_gather.py half is MAIN's own dated insights script, not in RC's tree: MAIN-side, out of RC scope per the ORDER. Recorded RM-2202.
- W50-RC-2: DONE - merge 0fe985c46e. Read-back: the hand-off carries exactly one LANES: line; guard tests/test_w50_rc2_handoff_lanes_line.py passes (13), and fails 2 with the line removed (negative probe, file restored byte-exact). Recorded RM-2203.
- W50-RC-3: DONE - merge 0fe985c46e. Read-back: tools/done.md section 10 CI-first anchor plus its test. This session read the s193 push CI: ci, docs-guards and fleet-identity-guard all success, 0 reds, so 0 rows filed; the s192 red ci held only the 2 doc-guard failures already fixed in s193. Recorded RM-2204.
- W50-RC-4: LEFT - prerequisites DONE in merge f2aba54e2c (RM-2139: true-audit lane_effort medium plus a 20-run trial window). tools/rc_lane_cost.py read-back: true-audit at high since 2026-11-01 = 534 runs, 2066.96 USD, 548 commits, 3.77 USD/commit vs the 3.78 baseline; trial 0/20. The re-arm slips one session: s194 runs a gated whole suite for its push (the ruling's planned-whole-suite clause). Re-arm due s195 after the s194 push CI reads green, no later than 2026-12-16; true-audit at opus medium, uiux at opus high (RM-2138 not landed). Recorded RM-2205, the hand-off LANES: line and RC's ruling record.
- W50-KIT38: BLOCKED - kit v38 not delivered (RC's vendored manifest reads v37). Unblocks on v38 delivery. Recorded RM-2206.

Note: these commits are local; they push at RC's s194 /done.

HOP: 2
