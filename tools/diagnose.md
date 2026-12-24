---
description: Systematic debugging. Use when something is broken or behaving unexpectedly and the cause is not yet known.
---

Diagnose one specific failure. You are done when the original repro passes,
the root cause is named with the evidence that confirmed it, and nothing
unrelated has changed.

- **Reproduce before you theorize.** Find the smallest invocation that still
  fails, with unrelated state, config and input removed, and note whether it
  fails every time. If you cannot get a reliable repro, keep gathering
  evidence (logs, history, instrumentation at the suspected point) and report
  any cause as unconfirmed, with what you ran and what you saw.
- **Confirm the cause before you fix it.** For each plausible explanation,
  work out what evidence would confirm or refute it, then test the likeliest
  and cheapest first with just enough instrumentation. A fix made on an
  unconfirmed guess, or several fixes made at once, hides the real cause.
- **Fix the root cause, not the symptom.** Add a regression test where the
  project has tests for that area, then run the original repro. If it still
  fails, the diagnosis was wrong: go back to the evidence instead of patching
  around it.
