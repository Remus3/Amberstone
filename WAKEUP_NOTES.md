

---

# 2026-12-13 - session 192: s191 push CI green, P4 silent skip, P3 HTTPError leak, P6 CLAUDE.md trim (LEDGER 2136)

- s191 push CI all green (ci 48984142738, docs-guards 48984142846). Nightly 48950952910 failed on the pre-fix head: confirm the next nightly.
- Shipped: P4 (`9689b4cbbc`, shared tests/_git_bash.py), P3 (`035771ff8e`..`ed58855fd5`, tests/_httperror_close.py), P6 (`e0f16496e3`, `3643bb8705`, CLAUDE.md 85 percent), merge fix `e431afa616`, F1 `6edd3223b6`. Whole suite -n 2: 2 failed (blank line in conftest.py), fixed; not re-run.
- A whole suite died silently once (cause UNATTRIBUTED); supervisors must poll liveness every 5 min and pass a gate --deadline.
- What's next: read the s192 /done push CI (mode=full, conftest.py) and fix forward; bot_merge_check.
- Do NOT redo: P3 / P4 / P6, the ratchet-compliance fixes.

---

# 2026-12-12 - session 191: s190 push CI read and fixed forward, upstream drift acked (LEDGER 2135)

- s190 push CI on `4cbe57d9be`: ci 48927212217 failed 4 of 115,602, docs-guards 48927212108 failed 3 (subset); codeql and fleet-identity-guard green; nightly 48950952910 same 4. All 4 were s190 doc/test prose issues (bare py in OPERATIONS.md, gated-suite line flags, non-raw backslash docstring, bare lib/items_index.js cite). I001 pins (447 / 2534) HELD; RM-2193 flakes did not recur.
- Fix forward `311515445f` (3 files), verifier confirmed (33 passed). Pushed at /done.
- cdragon_content_version 16.24.8451217 -> 16.24.8469498 triaged informational (same-patch rebuild), `upstream_drift_check.py --ack` applied.
- docs-guards post-pytest steps run locally clean; the 350-module md-guard pytest step first runs on the push.
- What's next: read the s191 /done push CI (ci + docs-guards on `311515445f`'s tree); then DS :8860 /health, soak read-backs, operator asks.
- Do NOT redo: the s190 CI fix, the drift triage.

---

# 2026-12-11 - session 190: s189 push CI read and fixed forward, CLI repin, py312 venv, mypy triage, web/js ASCII (LEDGER 2134)

- s189 push CI ci 48697043634: 3 of 115,597 failed (I001 census pin + 2 playwright flakes); fixed forward by sorting the 2 I001 sites in tft/tft_live_analysis.py (`01a4ba5b2e`), pins lowered to 447 / 2534, not loosened.
- RM-2188 repin 2.1.346 (`962ac79959`); RM-2186 py312-ci venv (`93c5c86f96`); RM-2185 mypy triage (`edd32d064f`); RM-2191 web/js ASCII (`ca9d6f6372`). Filed RM-2193..RM-2198.
- Trap: precommit archmap gate reads the WORKING TREE; a marked-file line shift needs docs/ARCHITECTURE.md regenerated in the same commit.
- What's next: read the s190 /done push CI; DS :8860 /health (RM-2183); soak read-backs; ack the upstream drift (cdragon 16.24.8451217 -> 16.24.8469498).
- Do NOT redo: the pin lowering (loosening a ratchet is wrong), the venv, the web/js escapes.
