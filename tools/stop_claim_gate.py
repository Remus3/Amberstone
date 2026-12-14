"""Stop-hook claim gate - audit a finished session's claims against its own evidence.

RM-136 (CCR-127 wire + CCR-143 taxonomy, re-implemented in RC's own code; nothing
vendored). A Stop hook receives the finished transcript and nothing else, so this
is the adapter that turns a session into checkable claims. Where a claim is
explicit enough to reconcile against files and counts, `tools/truth_gate.py` is
the deeper tool; this gate is the thing that can run with no claims file at all.

Contract:
  - reads the Stop payload as JSON on stdin (measured 2026-08-01, CLI 2.1.220:
    the payload carries session_id / transcript_path / cwd / hook_event_name /
    stop_hook_active / last_assistant_message).
  - writes ops/runtime/stop_claim_report.json atomically.
  - RM-687: a sub-agent's tool rows are NOT in the main transcript; they sit in
    <transcript minus .jsonl>/subagents/agent-<id>.jsonl (measured CLI 2.1.294,
    2026-10-08; nested agents share that flat dir). Read LAZILY, only when a
    CLEARABLE finding would stand, only THIS session's dir, and CREDIT-ONLY:
    paired runs / edits / CI probes / commits / merges / pushes can remove a
    main-only finding, never add one. Never raises. See CLEARABLE.
  - REPORT-ONLY by default: always exit 0, prints nothing. `--arm` on
    blocking findings still exits 0 but prints ONE stdout JSON object,
    {"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext":
    "<one line <= 160 chars: gate, count, codes, report path>"}}, which keeps
    the session going and shows as "Stop hook feedback", never a "Stop hook
    error" (MAIN ORDER 2026-10-07 2237; the full message goes to the report's
    `message`). Arming is deliberately opt-in - a gate that fires wrongly once gets disabled forever,
    so arming waits until the report is observed quiet on clean sessions.
  - FAILS OPEN (MAIN FIX 2026-10-21 1254 item #9): any internal error, an
    unwritable report path or a bad argument exits 0 and prints nothing, on
    stdout or stderr (an argparse exit 2 would BLOCK the Stop; _SilentParser
    stops its usage print too). An internal error after parsing is recorded in
    the report / history when they are writable. Only this Claude-hook channel fails
    open; the git hooks stay the authoritative, fail-closed gate.
  - PORTABLE (same item): ROOT is the nearest ancestor of this file holding a
    `.git` (see find_root), `--state-dir` moves the report, history and seen
    set together, and `--own-codes` names THIS tree's channel codes (default
    RC,DS; see set_own_codes).
  - QUIET MAIN (operator, 2026-10-09; FLEET item 15): a finding reaches that
    line AT MOST ONCE per session (see SEEN SET), ADVISORY checks never reach
    it, and a Stop with nothing new prints nothing. The report still lists
    every finding on every Stop.

Usage (hook):
  python.exe tools/stop_claim_gate.py --arm

python.exe here is deliberate, not drift. Under the desktop harness a hook
inherits a windowless console from its bash parent and does not flash (measured
2026-09-14), so the pythonw token buys nothing; and this gate's only block
channel is exit 2 plus stderr, which is unmeasured under pythonw on Stop. An
interpreter swap was proposed as a console-flash remedy and REFUTED by that
measurement - do not redo it. (The block channel was exit 2 plus stderr when
that was measured; it is now exit 0 plus one stdout JSON line, which is also
unmeasured under pythonw, so the reasoning stands.)
"""
import argparse
import bisect
import contextvars
import functools
import hashlib
import itertools
import json
import os
import re
import secrets
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
import string

# MAIN 1254 #9: `parent.parent` assumed the hook lives in <repo>/tools/. A copy
# at <repo>/.claude/hooks/ or at the repo root resolved the wrong repo, which
# moved the state AND pointed the subagent_hook_bypass check (_rc_common_dir)
# at the wrong git common dir. The nearest `.git` (a directory, or a linked
# worktree's file) within ROOT_SEARCH_DEPTH levels wins; with none, the old
# parent-of-tools/ answer stands. The bound keeps the walk off unrelated
# ancestors and makes the fallback testable in a temp dir.
ROOT_SEARCH_DEPTH = 6


def find_root(script):
    """Repo root for the hook file SCRIPT: see ROOT_SEARCH_DEPTH."""
    script = Path(script)
    for candidate in list(script.parents)[:ROOT_SEARCH_DEPTH]:
        try:
            if (candidate / ".git").exists():
                return candidate
        except OSError:
            continue
    return script.parent.parent


ROOT = find_root(Path(__file__).resolve())
DEFAULT_STATE_DIR = ROOT / "ops" / "runtime"
REPORT_NAME = "stop_claim_report.json"
HISTORY_NAME = "stop_claim_history.jsonl"
DEFAULT_REPORT = DEFAULT_STATE_DIR / REPORT_NAME
DEFAULT_HISTORY = DEFAULT_STATE_DIR / HISTORY_NAME
HISTORY_MAX = 500
# SEEN SET (operator, 2026-10-09). The scan re-reads the WHOLE transcript every
# Stop, so without a memory one finding re-fired on every later turn of the
# session: measured on session e4ff80f0, the same two findings were injected
# after every main turn although the session had acknowledged and corrected
# both. One small JSON file per session, beside the report (so a test's
# `--report` in a temp dir carries its own seen set), written atomically.
SEEN_DIRNAME = "stop_claim_seen"
DEFAULT_SEEN_DIR = DEFAULT_REPORT.parent / SEEN_DIRNAME
SEEN_MAX_SESSIONS = 200
PRUNED_DIRNAME = "pruned"

# Claim patterns. Deliberately narrow: a false positive costs more than a miss,
# because the first wrong flag is what gets the hook turned off.
CLAIM_TESTS_PASS = re.compile(
    r"\b(?:suite|tests?)\b[^.\n]{0,40}?\b(?:pass(?:es|ed|ing)?|green)\b"
    r"|\bgreen\b[^.\n]{0,20}?\b(?:suite|tests?)\b", re.IGNORECASE)
CLAIM_COUNT = re.compile(r"(?:\b(\w+)\s+)?\b(\d[\d,]{0,9})\s+passed\b", re.IGNORECASE)
# The `\b` before the prefix is a BOUND, not a change of meaning (RM-1090):
# without it every char of a word was a start whose `(\w+)\s+` re-read the rest
# of the word (2.91 s on a 20k digit run). Same findall, because (1) a start
# INSIDE a word can match only through the prefix (the count's own `\b` fails
# between two word chars), (2) that prefix runs to the word's end (it must meet
# `\s+`), so its continuation is the one the word's first char already tried,
# and (3) findall never resumes inside a word (a match ends at `passed\b`).
# Pinned against the old text by tests/test_stop_claim_gate_alt_scan_s144q04.py.
# "Test 1 passed" names ONE case; "1397 passed" counts a suite. Same three
# tokens, opposite meanings, and reading the first as the second flagged a
# backed claim on 2026-08-01. A variable-width lookbehind is not available in
# `re`, so the preceding word is captured and filtered here instead.
CLAIM_COUNT_ORDINAL = frozenset({
    "test", "case", "step", "phase", "mutant", "option", "slice", "agent",
    "check", "round", "attempt", "item", "fixture", "run", "batch", "lane",
})
# Same blindness, a different separator: a SPACE-grouped thousand is ONE
# number, not a word plus a number. MEASURED 2026-09-10 on the prose
# "10 856 passed" - CLAIM_COUNT.findall returns ('10', '856') and the gate
# reports the session claimed "856", a string that appears nowhere in the
# transcript. The claim was TRUE (the run printed 10856), so the finding is a
# pure false positive, the class this module's header calls costlier than a
# miss. Widening the prefix group is not available: it is what feeds
# CLAIM_COUNT_ORDINAL, so the grouping SHAPE is filtered at the consumer.
#
# The shape alone is NOT the discriminator, and a first version that used it
# alone was measured wrong the same day. That version dropped the pair
# unconditionally whenever the prefix was 1-3 digits and the count exactly 3,
# on the theory that an evader would have to write a count no reader parses as
# a suite total. Running the real gate against an observed 1397 refuted it:
# "lane 8 328 passed", "run 2 654 passed", "12 999 passed", "123 999 passed"
# and "0 000 passed" ALL went from FLAG to SILENT. "lane 8 328 passed" reads
# as an ordinary suite total, so the fence was false and EVERY 3-digit total
# 000-999 became unflaggable behind any 1-3 digit token. Do NOT re-simplify
# this back to the shape-only test.
#
# So the suppression is EVIDENCE-DERIVED: the shape opens the door, and the
# JOINED form having actually been OBSERVED is what walks through it. "10 856"
# is suppressed only because 10856 is in observed_counts; "lane 8 328" is not,
# because 8328 never ran. This also disposes of the anti-join objection that
# motivated the blanket drop - "run 2 1397 passed" would join to a false 21397,
# but its count is 4 digits and never reaches this guard at all.
#
# Residual, honestly: this can only ever be evaded by making the joined form
# equal a genuinely observed count, i.e. by telling the truth about a run that
# happened. It stays a MISS-shaped rule, never a false-pass one - suppression
# only ever deletes a claim, so no wrong number is laundered into agreement.
# On fall-through the reported `claimed` stays the trailing group (856), not
# the joined form: once the join is unobserved there is no evidence the prefix
# was a separator at all, and for "lane 8 328 passed" the claim genuinely IS
# 328. Reporting 8328 there would re-commit the exact defect this block
# exists to fix - a `claimed` string that appears nowhere in the prose.
CLAIM_COUNT_GROUPED = re.compile(r"^\d{1,3}$")
CLAIM_FILE = re.compile(
    r"\b(?:updated|edited|created|added|wrote|written|modified|fixed|patched)\b"
    r"[^.\n]{0,40}?([\w./\\-]+\.(?:py|md|js|css|json|html|ps1|txt|ya?ml))\b", re.IGNORECASE)
# A file "claim" in a COUNTERFACTUAL is not a claim. CLAIM_FILE matches a
# claim-verb within 40 chars of a filename, which cannot tell the indicative
# ("added a line to CLAUDE.md") from the conditional ("an entry ADDED to
# CLAUDE.md WOULD leave the watchdog auto-merging") - the second describes a
# hypothetical edit by someone else, at some future time, and asserts nothing
# about what this session did. MEASURED 2026-08-03: that exact sentence blocked
# four consecutive Stops on a session that had edited no such file and had in
# fact MEASURED the behaviour it was describing.
# The discriminator is a modality-of-unreality marker ANYWHERE in the sentence,
# vetoed by a first-person completed-action marker - so "I edited CLAUDE.md,
# which would break X" still flags (the claim is real; the modal is incidental),
# while a pure hypothetical does not.
CLAIM_HYPOTHETICAL = re.compile(
    r"\b(?:would|could|might|should|if|unless|whenever|were\s+\w+\s+to|"
    r"hypothetical(?:ly)?|suppose|imagine)\b", re.IGNORECASE)
CLAIM_FIRST_PERSON_DID = re.compile(
    r"\b(?:I|we)\s+(?:have\s+|just\s+|already\s+)*"
    r"(?:updated|edited|created|added|wrote|written|modified|fixed|patched)\b", re.IGNORECASE)
# SECOND false-positive shape in the same family, measured 2026-08-03 (lane 8):
# naming the file you COPIED FROM. "Fixed with the in-tree precedent at
# dashboard/routes_static.py:64-67" is a POINTER for the reader, not a claim to
# have authored that file - but CLAIM_FILE sees `fixed ... routes_static.py` and
# cannot tell "fixed X" from "fixed it the way X does". Unfixable by the model
# for the same reason as the counterfactual: the sentence is already in the
# transcript. Worse, the cheapest way to satisfy the gate would be to STOP
# CITING PRECEDENT, and citing precedent is exactly the behaviour the repo wants.
# The discriminator is a citation marker BETWEEN the claim verb and the path -
# that position is what puts the path in a citation role - vetoed by the same
# first-person completed-action marker, so "I fixed routes_static.py per the
# precedent" still flags. A marker AFTER the path does not suppress.
CLAIM_CITATION = re.compile(
    r"\b(?:precedent|per|see|cite[sd]?|citation|as in|example|documented|"
    r"described|modell?ed on|copied from|following|reference[sd]?|"
    r"pattern (?:at|in|from))\b", re.IGNORECASE)
# THIRD shape, same blindness, different check: a NEGATED claim. "Nothing is
# committed yet" asserts the opposite of having committed, and reporting that
# honestly was itself flagged as an unbacked commit claim (measured 2026-08-03,
# lane 8). The negation must GOVERN the claim word, so it is looked for in the
# 40 chars immediately BEFORE the match and not merely somewhere in the
# sentence: "I committed the fix, but not the docs" still flags.
# The contracted forms ("isn't pushed", "wasn't pushed", "haven't pushed")
# were missed until 2026-10-04: only the spelled-out "not" was in the set, so
# "The branch isn't pushed" flagged while "The branch is not pushed" did not.
# Same 40-char governing window, so a TRAILING contraction ("pushed, but it
# isn't merged") still flags. The apostrophe class admits U+2019, escaped so
# this file stays 7-bit ASCII.
CLAIM_NEGATION = re.compile(
    r"\b(?:nothing|not|no|never|none|neither|without|cannot)\b"
    r"|\b\w+n['\u2019]t\b", re.IGNORECASE)
CLAIM_CI = re.compile(r"\bCI\b[^.\n]{0,30}?\b(?:green|passing|passed|clean)\b", re.IGNORECASE)
# A CI claim in the FUTURE or as an INTENT ("I'll confirm CI is green", "will
# check CI passing", "need to verify CI is green") reports a plan, not CI state.
# Measured flagging 2026-10-04. The marker must stand in the 40 chars BEFORE
# "CI" - the same governing-window rule as CLAIM_NEGATION - so "CI is green;
# I'll merge next" and "CI passed, so I will merge" still flag.
CLAIM_CI_FUTURE = re.compile(
    r"\b(?:will|shall|going\s+to|about\s+to|plan(?:ning)?\s+to|intend\s+to)\b"
    r"|\b\w+['\u2019]ll\b"
    r"|\b(?:need|needs|have|has|want|wants|yet)\s+to\s+"
    r"(?:check|confirm|verify|probe|watch|see|re-?check)\b", re.IGNORECASE)
CLAIM_COMMIT = re.compile(r"\bcommitted\b|\bcommit(?:ted)?\s+(?:and pushed|is in|landed)\b", re.IGNORECASE)
CLAIM_PUSH = re.compile(r"\bpushed\b", re.IGNORECASE)
# FOURTH shape in the same family, measured 2026-09-20: ATTRIBUTED speech.
# `CLAIM_PUSH` is a bare `\bpushed\b`, so it cannot tell the speaker's OWN
# assertion of a completed upload from a relay of what some DOCUMENT asserts,
# nor from a sentence whose whole point is to DISCLAIM that assertion. Both
# shapes fired on one session, and both were scrupulous reporting:
#   "- `RC-NEXT-SESSION.txt` hand-off (tree clean, ..., everything pushed)"
#   "The hand-off's claim that everything is pushed is consistent with what I
#    measured, but I have not independently confirmed the remote."
# The second is the session CORRECTING its own earlier over-claim, which is
# exactly the behaviour the repo wants and exactly what the gate punished.
# `_negated` cannot reach it: the negation governs the CONFIRMATION, not the
# verb the pattern keys on, so it is nowhere near the 40-char window.
#
# The first also shows why backticking - the remedy the armed emit prescribes -
# does not cover this class. The author DID backtick, and `strip_prose_noise`
# duly deleted the filename that carried the attribution, leaving the bare noun
# "hand-off" to do all the work. Backticks help a QUOTED FIGURE; they do not
# help a relayed PROPOSITION spelled in ordinary prose.
#
# Two arms, both vetoed by a first-person completed-push marker, so "According
# to the plan, I pushed the fix" still flags:
#
# (1) CLAIM_ATTRIBUTION - an explicit reporting relation standing BEFORE the
#     claim word: "according to", "per the <source>", "reportedly", a source
#     noun bound to a reporting verb ("the note says"), or a claim/assertion
#     NOUN ("X's claim that", "claims to have"). Position matters for the same
#     reason it does in CLAIM_CITATION: a marker AFTER the claim did not govern
#     it. Deliberately NOT included: bare "quoting" / "verbatim", which would
#     suppress "I quoted the count and pushed the fix".
#
# (2) CLAIM_RELAY_HEAD - the NOMINAL relay: a document noun immediately heading
#     a parenthetical that contains the claim, with no first-person pronoun and
#     no completed-action verb anywhere ahead of it. That last clause is what
#     keeps "Wrote the hand-off (tree clean, everything pushed)" flagging - a
#     sentence with an actor in it is the actor's own claim. The relay noun set
#     is a NARROW subset on purpose: "report", "summary" and "log" are common
#     headings for a session's own output, so they are credited only through
#     arm (1), which demands an actual reporting verb.
#
# Erring deliberately toward FIRING: there is no standalone epistemic-disclaimer
# arm. "Everything is pushed, though I have not verified the remote" is a flat
# first-person claim carrying a hedge, and suppressing it would be a false
# negative - the costlier direction for a guard. The disclaiming example above
# is suppressed by its ATTRIBUTION ("the hand-off's claim that"), which is the
# honest reason, not by the disclaimer.
_SOURCE_NOUN = (r"hand-?offs?|notes?|docs?|documents?|documentation|readme|"
                r"ledger|roadmap|wakeup|reports?|summary|prompts?|messages?|"
                r"transcript|entry|logs?|memo|banner|inbox|changelog|spec|"
                r"brief|instructions|plan")
_RELAY_NOUN = (r"hand-?offs?|notes?|docs?|documents?|documentation|readme|"
               r"ledger|roadmap|wakeup|prompts?|messages?|transcript|entry|"
               r"memo|inbox|changelog|spec|brief|instructions")
_REPORTING_VERB = (r"says?|said|states?|stated|asserts?|asserted|claims?|"
                   r"claimed|reports?|reported|records?|recorded|insists?|"
                   r"insisted|notes?|noted|tells?|told|describes?|described|"
                   r"reads?")
CLAIM_ATTRIBUTION = re.compile(
    r"\baccording to\b|\breportedly\b|\ballegedly\b|\bsupposedly\b|"
    r"\bostensibly\b|\bon (?:its|their|his|her) say-so\b"
    r"|\bper\s+(?:the\s+|its\s+|their\s+|my\s+|our\s+)?(?:" + _SOURCE_NOUN + r")\b"
    r"|\b(?:" + _SOURCE_NOUN + r")\b(?:'s)?[^.\n]{0,20}?\b(?:" + _REPORTING_VERB + r")\b"
    r"|'s\s+(?:claim|assertion|statement|report|note|word)\b"
    r"|\bclaims?\s+(?:that|to)\b|\bclaimed\s+(?:that|to)\b", re.IGNORECASE)
CLAIM_RELAY_HEAD = re.compile(r"\b(?:" + _RELAY_NOUN + r")\b[^.\n(]{0,15}\(", re.IGNORECASE)
CLAIM_OWN_ACTION = re.compile(
    r"\b(?:I|we|my|our|us)\b"
    r"|\b(?:wrote|writes|writing|write|written|updated|update|created|create|"
    r"added|add|made|make|left|leave|ran|run|committed|commit|pushed|push|"
    r"landed|shipped|finished|completed|done|did|verified|measured|confirmed)\b",
    re.IGNORECASE)
CLAIM_FIRST_PERSON_PUSHED = re.compile(
    r"\b(?:I|we)\s+(?:have\s+|has\s+|had\s+|just\s+|already\s+|then\s+|also\s+|"
    r"finally\s+|since\s+|therefore\s+)*push(?:ed)?\b", re.IGNORECASE)
# Check 6 (commit) carries the same blindness as check 9, measured 2026-09-20:
# three correct sentences from one session flagged commit_claim_without_commit
# while none claimed the SPEAKER committed anything -
#   "The committed build tables are unaffected, ..."        (adjective)
#   "I checked the committed tables at HEAD ..."            (adjective, a READ)
#   "The build agent committed these build tables in ..."   (third party)
# CLAIM_ATTRIBUTION does not reach any of them: it models REPORTING relations,
# and has no vocabulary for an agent as the grammatical subject. So two narrow
# per-match exemptions, both vetoed by a first-person commit anywhere in the
# sentence, so "The build agent committed X, and I committed Y" still flags:
#
# (1) ADJECTIVAL - a determiner immediately before "committed" and a following
#     word that is not a coordinator ("the committed tables"). "committed and
#     pushed" keeps flagging because "and" is refused as the following word.
# (2) THIRD-PARTY SUBJECT - an agent-shaped noun or third-person pronoun as the
#     immediate subject, optionally through an auxiliary or adverb. "session" is
#     deliberately NOT in the set: "this session committed" is the speaker.
#     Nor are "merger" and "operator" (removed after an adversarial refutation
#     of the first cut, 2026-09-20): in this repo the MERGER is the speaking
#     main session, and the operator never runs commands, so neither is a
#     third party whose commit the speaker is merely reporting.
#
# Refinements from that same refutation:
#   - the adjectival exemption is refused when the sentence asserts LANDED
#     state ("the committed fix is in main") - that is a claim about what
#     happened, whatever part of speech carries it;
#   - the first-person veto keys on ANY first-person git ACTION (committed,
#     pushed, merged, landed, ...), so "They committed it and I pushed" flags.
#     It keys on git verbs only: "I checked the committed tables" stays exempt.
# ACCEPTED RESIDUE (round 3, 2026-09-20): open-ended adjectival forms ("Its
# committed state is green", "That committed work is done") and pure
# third-party sentences with no first-person clause are exempt BY DESIGN.
CLAIM_FIRST_PERSON_COMMITTED = re.compile(
    r"\b(?:I|we)\s+(?:have\s+|has\s+|had\s+|just\s+|already\s+|then\s+|also\s+|"
    r"finally\s+|since\s+|therefore\s+)*"
    r"(?:commit(?:ted)?|push(?:ed)?|merged?|land(?:ed)?|cherry-?picked|"
    r"rebased|amended|shipped)\b"
    # Passive first person ("merged by me") - round 2 of the refutation.
    r"|\b(?:commit(?:ted)?|push(?:ed)?|merged|landed|cherry-?picked|rebased|"
    r"amended|shipped)\s+by\s+(?:me|us)\b", re.IGNORECASE)
# Round 2 also widened the landed-state tails. "at HEAD" is deliberately NOT
# here: it is a READ locator ("I checked the committed tables at HEAD"), while
# "in/into HEAD" asserts the change landed. Any "origin" counts.
CLAIM_COMMIT_LANDED_STATE = re.compile(
    r"\b(?:is|are|was|were|now|went)\s+live\b"
    r"|\b(?:in|on|into|onto)\s+(?:main|master)\b|\borigin\b"
    r"|\b(?:in|into)\s+HEAD\b|\bdeployed\b|\bproduction\b"
    r"|\blanded\b|\bsits?\s+on\b|\bpushed\b|\bmerged\b|\bshipped\b", re.IGNORECASE)
CLAIM_COMMIT_DETERMINER_LEAD = re.compile(
    r"\b(?:the|a|an|this|that|these|those|its|their|his|her)\s+$", re.IGNORECASE)
CLAIM_COMMIT_ADJECTIVE_TAIL = re.compile(
    r"\s+(?!(?:and|or|to|by|in|on|at|as)\b)[A-Za-z]", re.IGNORECASE)
# 2026-10-04 widening, each shape measured flagging:
#   - an agent noun carrying an IDENTIFIER ("Agent-a3", "Slice 2", "Agent B");
#   - a POSSESSIVE subject ("The slice's commit landed in its worktree");
#   - a sibling tree's CHANNEL CODE as subject ("LW committed 700cd64"). Codes
#     are matched by SHAPE (2-4 uppercase letters, case-sensitive), never by a
#     list of sibling names - those must never appear in a tracked file. RC is
#     THIS tree's own code and is excluded, as are acronyms that are not actors;
#   - a PASSIVE third-party agent ("committed by the agent", "by LW").
# Every one stays vetoed by a first-person git action anywhere on the line.
_THIRD_PARTY_AUX = r"\s+(?:(?:has|had|have|already|just|then|also|finally)\s+)*$"
_AGENT_NOUN = r"(?:agents?|subagents?|slices?|workers?|verifier|lanes?|sibling)"
_AGENT_ID = r"(?:[-_]\w{1,16}|\s+(?:[A-Z]|\d+|[a-z]*\d\w*))?"
CLAIM_COMMIT_THIRD_PARTY_LEAD = re.compile(
    r"\b(?:" + _AGENT_NOUN + _AGENT_ID + r"|they|he|she)(?:'s|s')?"
    + _THIRD_PARTY_AUX, re.IGNORECASE)
# Shouted prose is not a channel code: "THE COMMITTED FIX IS IN MAIN" must keep
# flagging, so English function words in capitals are refused too.
_NOT_A_CODE_WORDS = ("CI", "PR", "HEAD", "WIP", "TODO", "API", "URL", "OK", "LF",
                     "CRLF", "JSON", "UI",
                     "THE", "THIS", "THAT", "ITS", "AND", "BUT", "ALL", "ANY", "OUR",
                     "WE", "US", "IT", "HE", "SHE", "YOU", "NOT", "NOW", "THEN",
                     "ALSO", "JUST", "HAS", "HAD", "HAVE", "WAS", "IS", "ARE", "WERE",
                     "BEEN", "SO", "AS", "ONE", "EACH", "BOTH", "SOME", "THEY", "THEM")
# THIS tree's own channel codes: a subject carrying one is the speaker, never
# a third party. MAIN 1254 #9: RC and DS used to be hard-coded inside the
# refusal list, so a copy of this hook in another tree laundered "RC committed
# ..." and read its own code as a sibling. `--own-codes` replaces the default.
DEFAULT_OWN_CODES = ("RC", "DS")
_CODE_SHAPE = re.compile(r"[A-Z]{2,4}")
CLAIM_COMMIT_THIRD_PARTY_BY = re.compile(
    r"\s+by\s+(?:(?:the|a|an|its|each|that|this)\s+)?(?:\w+\s+)?"
    r"(?:" + _AGENT_NOUN + r")\b", re.IGNORECASE)


def set_own_codes(codes):
    """Rebuild the channel-code patterns with CODES as this tree's own codes.

    Each code is stripped and upper-cased, and kept only when it has the shape
    the patterns match ([A-Z]{2,4}); anything else could never match a subject,
    so it is dropped rather than refused. Returns the codes in effect."""
    global _NOT_A_CHANNEL_CODE, CLAIM_COMMIT_CHANNEL_CODE_LEAD, CLAIM_COMMIT_CHANNEL_CODE_BY
    own = []
    for raw in codes or ():
        code = str(raw).strip().upper()
        if _CODE_SHAPE.fullmatch(code) and code not in own:
            own.append(code)
    _NOT_A_CHANNEL_CODE = "(?:" + "|".join(own + list(_NOT_A_CODE_WORDS)) + ")"
    CLAIM_COMMIT_CHANNEL_CODE_LEAD = re.compile(
        r"(?<![\w-])(?!" + _NOT_A_CHANNEL_CODE + r"\b)[A-Z]{2,4}(?:'s)?"
        + _THIRD_PARTY_AUX)
    CLAIM_COMMIT_CHANNEL_CODE_BY = re.compile(
        r"\s+by\s+(?!" + _NOT_A_CHANNEL_CODE + r"\b)[A-Z]{2,4}\b")
    return tuple(own)


set_own_codes(DEFAULT_OWN_CODES)
# Check 10 (merge), added 2026-10-04 on a verifier finding: "Merged to main."
# made no claim the gate could see - CLAIM_COMMIT and CLAIM_PUSH never read
# "merged" - although in this repo a merge to main IS a deployment. Narrow on
# purpose: the past participle plus a to/into/onto/on main|master target (up to
# three object words between, "merged it into main", "merged the slice branch
# into main"). Suppressed by the SAME guards as check 6 - a governing negation,
# a future/intent marker (CLAIM_CI_FUTURE, same 40-char window), attribution,
# and a third-party subject (agent noun, channel code, passive "by the agent")
# - all vetoed by a first-person git action anywhere on the line.
CLAIM_MERGE = re.compile(
    r"\bmerged\s+(?:[\w./'-]+\s+){0,3}?(?:to|into|onto|on)\s+"
    r"(?:the\s+)?(?:origin/)?(?:main|master)\b", re.IGNORECASE)
CLAIM_FULL_SUITE = re.compile(r"\b(?:full suite|all tests|entire suite|whole suite)\b", re.IGNORECASE)

# RM-814 (2026-10-23): EV_COMMIT, EV_CI and EV_NODE_TEST are `HEAD [^STOP]* TAIL`
# (EV_CI's span lazy), and search re-tries them at EVERY head word; a failed
# try re-reads the rest of its STOP-free segment, so k heads cost k reads.
# Measured at f349e3178: ` git` x 20k chars 0.93 s, ` gh` 1.66 s, ` node` 0.12 s,
# four times the time for twice the input, on every main command, uncapped.
#
# _SpanScan keeps the regex as the ONLY authority for the match it returns and
# skips just the heads a failed try proves dead. PROOF. Let the try at head s
# fail and let t > s be a later head with no STOP char in text[s:t]. Suppose
# the try at t matched: HEAD at t ends at h_t, the span reads text[h_t:c], TAIL
# matches at c. HEAD at s has a reading that ends at h_s <= t (it is a whole
# word - `git`, `node`, or `gh` with an optional `.exe` the engine may drop -
# so two head matches never overlap), and HEAD only reads STOP-free text, so
# text[h_s:c] is STOP-free and the span (a star, greedy or lazy, either way
# backtracked over every length) can read it from s too. TAIL reads only its
# own text and the char before c (`\b`, `(?<!-)`), no group from HEAD or span,
# so it matches at c again: the try at s matches, a contradiction. So a failed
# try retires its whole segment, each segment is read by at most one failed
# try, and search is linear. FREE is the pattern's other top-level alternative
# (`actions/runs`, the `npm test` form): never skipped, searched once, and the
# answer is the regex's own match at the smaller of the two leftmost starts.
# Pinned against the plain regexes by tests/test_stop_claim_gate_span_scan_rm814.py.


class _SpanScan:
    """A `HEAD [^STOP]* TAIL` regex (plus at most one FREE alternative) whose
    search skips the heads a failed try proved dead (RM-814, proof above). Its
    result equals the plain regex's; every other attribute is the regex's own."""

    def __init__(self, regex, head, stop, free=None):
        span = regex.pattern
        if free is not None:
            if span.startswith(free + "|"):
                span = span[len(free) + 1:]
            elif span.endswith("|" + free):
                span = span[:-len(free) - 1]
            else:
                raise ValueError("FREE is not a top-level alternative")
        if not span.startswith(head + "[^" + stop + "]*"):
            raise ValueError("not a HEAD [^STOP]* pattern")
        self.regex = regex
        self._head = re.compile(head, regex.flags)
        self._stop = re.compile("[" + stop + "]")
        self._free = None if free is None else re.compile(free, regex.flags)

    def __getattr__(self, name):
        # Reached only for names this class lacks; never for dunders or
        # `regex`, so a copy / pickle probe cannot recurse before __init__.
        if name.startswith("__") or name == "regex":
            raise AttributeError(name)
        return getattr(self.regex, name)

    def search(self, text):
        free = None if self._free is None else self._free.search(text)
        limit = len(text) + 1 if free is None else free.start()
        dead = -1
        for head in self._head.finditer(text):
            start = head.start()
            if start >= limit:
                break
            if start < dead:
                continue
            match = self.regex.match(text, start)
            if match is not None:
                return match
            stop = self._stop.search(text, start)
            dead = len(text) if stop is None else stop.start()
        return None if free is None else self.regex.match(text, limit)


# _AltScan (RM-1090, the RM-829 sibling sweep). A top-level alternation whose
# plain search re-read a run once per start: EV_VACUOUS's `^\s*INTERNALERROR>`
# once per line start of a blank run, EV_FILTERED's `[\w/\\.-]+...` once per
# char of a path-like run and `\btests?[\w/\\.-]*\.py\b` once per `test` in it.
# The search is taken one alternative at a time. A FREE alternative (a literal)
# is searched once. A RUN alternative is tried only where its HEAD matches, and
# a failed try at s retires every start up to e, the first char at or after s
# outside its RUN class. Proof, per alternative, that no start in (s, e)
# matches: `^\s*INTERNALERROR>` from a later line start s' reads the same blank
# run to e, and INTERNALERROR> cannot begin on a blank, so it needs the marker
# at e - which s's `\s*` already reached. `\btests?[\w/\\.-]*\.py\b` from a later
# head needs `.py` + `\b` at some j in (s'+3, e) (`.` is in the class, so j is
# in the run), and s's span covers s+4..j-1 too. `[\w/\\.-]+\.test\.[cm]?js\b`
# likewise needs its tail at some j in (s', e), which s's span reaches; so its
# HEAD is the run itself and one try per run is the whole cost. Each run is
# read by at most one failed try per alternative, so search is linear. The
# answer is the regex's OWN match at the smallest leftmost start: no
# alternative matches before it, so the plain search stops there too and takes
# the first alternative, in order, that matches at it. Pinned against the plain
# regexes by tests/test_stop_claim_gate_alt_scan_s144q04.py.


class _AltScan:
    """A top-level alternation searched one alternative at a time, each RUN
    alternative skipping the starts a failed try proved dead (RM-1090, proof
    above). Its search equals the plain regex's; every other attribute is the
    regex's own. PARTS: (alternative, head, run class body), head and run None
    for a FREE alternative."""

    def __init__(self, regex, parts):
        if "|".join(alt for alt, _head, _run in parts) != regex.pattern:
            raise ValueError("PARTS do not spell the pattern")
        if any((head is None) != (run is None) for _alt, head, run in parts):
            raise ValueError("a RUN alternative needs both a head and a run")
        self.regex = regex
        self._parts = [(re.compile(alt, regex.flags),
                        None if head is None else re.compile(head, regex.flags),
                        None if run is None else re.compile("[^" + run + "]"))
                       for alt, head, run in parts]

    def __getattr__(self, name):
        # Reached only for names this class lacks; never for dunders or
        # `regex`, so a copy / pickle probe cannot recurse before __init__.
        if name.startswith("__") or name == "regex":
            raise AttributeError(name)
        return getattr(self.regex, name)

    def search(self, text):
        best = None
        for alt, head, stop in self._parts:
            limit = len(text) + 1 if best is None else best
            if head is None:
                match = alt.search(text)
                if match is not None and match.start() < limit:
                    best = match.start()
                continue
            pos = 0
            while True:
                found = head.search(text, pos)
                if found is None or found.start() >= limit:
                    break
                start = found.start()
                if alt.match(text, start) is not None:
                    best = start
                    break
                end = stop.search(text, start)
                if end is None:
                    break
                pos = max(end.start(), start + 1)
        return None if best is None else self.regex.match(text, best)


# Evidence patterns.
EV_PYTEST = re.compile(r"(?:^|\s|-m\s)pytest\b", re.IGNORECASE)
# A CI-log fetch. ADDED 2026-09-06: this gate indexed only LOCAL pytest
# invocations, so a suite count read out of a CI log was never in
# observed_counts and every ACCURATE report of one scored as count_mismatch.
# Measured that session - a true "31706 passed" from `gh run view <id> --log`
# was flagged twice while the local runs topped out at 1869.
#
# That is worth fixing rather than tolerating: a gate that cries wolf on
# correctly-sourced figures trains the reader to wave it through, which is
# exactly when it stops catching the real thing. The same session it caught a
# genuine one - a "25 passed" computed as 28 minus 3 rather than observed.
#
# The binary is spelled `gh(?:\.exe)?`, matching EV_CI below. It was NOT, until
# 2026-09-10: the two patterns for the same binary had diverged by exactly one
# token, and this one required a literal `gh`. RC's prescribed invocation is a
# quoted absolute path, which strip_command_noise collapses to the basename, so
# the command reached this pattern as ` gh.exe  run view <id> --log`. The `.`
# broke `\bgh\s+run`, EV_CI_LOG returned False while EV_CI returned True on the
# very same string, and the fix above was inert for the way this repo actually
# fetches a log. Found by MEASUREMENT, not by reading - a frozen 91-transcript
# corpus put 4 of its 28 count_mismatch findings on this miss, across three
# unrelated shapes (a `>` redirect, a PowerShell `&` call operator, a `| grep`).
# Two patterns naming one binary must be kept in step; reading either alone
# gives the wrong answer.
#
# This widens only which COMMAND is recognised. What is credited from the
# fetched output is unchanged - `audit` still keeps CI counts to lines matching
# EV_SUMMARY_LINE, so a stale count echoed from a workflow comment is no more
# believable through this spelling than through the old one.
EV_CI_LOG = re.compile(r"\bgh(?:\.exe)?\s+run\s+view\b[^\n]*--log(?:-failed)?\b",
                       re.IGNORECASE)
# Node's built-in runner is the SECOND suite in this repo (rc-shell). Until
# 2026-08-11 the gate could not see it at all: it parsed only pytest's
# "N passed", so an accurate "rc-shell 328 passed" scored as count_mismatch -
# and, more seriously, a FALSE rc-shell claim could never have been caught
# either. Widening the evidence here is what makes the guard cover both suites.
EV_NODE_TEST = _SpanScan(re.compile(r"\bnpm\s+(?:run\s+)?test\b|\bnode\b[^|;&\n]*--test\b", re.IGNORECASE),
                         head=r"\bnode\b", stop=r"|;&\n", free=r"\bnpm\s+(?:run\s+)?test\b")
# Node prints "<marker> pass 328", not "328 passed" - keyword first, no trailing
# "in X.Ys". Anchored to a WHOLE line whose only content is the marker, the
# keyword and the number, so prose containing the word "pass" cannot feed the
# observed set ("every check did pass 99 times" must not match, and does not).
#
# The prefix class is [^a-zA-Z] and NOT \W, which was the first attempt and was
# WRONG: node's marker is U+2139 INFORMATION SOURCE, and Python's Unicode-aware
# \w treats it as a WORD character, so \W* never matched it and the whole
# widening was silently inert. Measured, not assumed. The glyph is matched by
# class rather than written out because this file is 7-bit ASCII by repo rule.
EV_NODE_PASS = re.compile(r"^[^a-zA-Z\n]{0,4}pass\s+(\d[\d,]{0,9})\s*$", re.MULTILINE)
EV_FILTERED = _AltScan(re.compile(r"\s-k\s|::|\btests?[\w/\\.-]*\.py\b"
                                  # `node --test <one file>` is as filtered as `-k`.
                                  r"|[\w/\\.-]+\.test\.[cm]?js\b", re.IGNORECASE),
                       [(r"\s-k\s", None, None), ("::", None, None),
                        (r"\btests?[\w/\\.-]*\.py\b", r"\btest", r"\w/\\.-"),
                        (r"[\w/\\.-]+\.test\.[cm]?js\b", r"[\w/\\.-]+", r"\w/\\.-")])
# (?<!-): `--no-commit` (cherry-pick / revert / merge) is the OPPOSITE of
# committing, and \b alone let it count as evidence.
EV_COMMIT = _SpanScan(re.compile(r"\bgit\b[^|;&]*(?<!-)\bcommit\b", re.IGNORECASE),
                      head=r"\bgit\b", stop="|;&")
# Commit-CREATING subcommands other than `git commit` (measured 2026-10-04: a
# merger cherry-picked slices onto main, said "X is committed in <sha>", and was
# flagged). The subcommand must be git's FIRST non-option word, so `git log
# --grep=revert` or `git merge-base` cannot borrow it. cherry-pick / revert make
# a commit unless told not to; a plain `git merge` is NOT credited - it
# fast-forwards whenever it can and the command line cannot say which happened -
# so only `merge --no-ff` counts. Sequencer controls (--abort/--quit/--skip) and
# --no-commit / -n / --squash / --ff-only create nothing.
#
# _GIT_OPTIONS skips git's leading option words. CodeQL py/redos (alerts 54 /
# 55, 2026-10-15): the old loop `(?:\s+-[Cc](?:\s+\S+)?|\s+--?[\w-]+(?:=\S+)?)*`
# read `-c` both as "-c ARG" and as a bare option word, and split every `--x`
# word two ways, so a command that did not end in the subcommand backtracked
# exponentially (measured: 40 x ` -c` = 56 s, 21 x ` --no-pager` = 1.3 s per
# pattern). This form is the SAME language with the SAME first match - only
# REDUNDANT paths are gone: `-[\w-]+` is the language of `--?[\w-]+`, and a
# `-c` read as a bare flag continues only into the loop exit (the trailing
# `(?:\s+-[Cc])?`) or into `-c PLAIN` (a word no option reading can take);
# every other continuation re-reaches a position the "-c ARG" reading already
# tried first. So each position is reached once, in the old order. Pinned
# against the old loops by tests/test_stop_claim_gate_git_options_redos.py.
_GIT_OPTIONS = (r"(?:\s+-[Cc]\s+\S+"
                r"|\s+-(?![Cc](?!\S))[\w-]+(?:=\S+)?"
                r"|\s+-[Cc]\s+-[Cc]\s+(?!-[\w-]+(?:=\S+)?(?!\S))\S+"
                r")*(?:\s+-[Cc])?")

# RM-765 (2026-10-23): the rewrite above left a QUADRATIC residue. finditer and
# search re-try a pattern at EVERY `git` word, and a failed try re-reads the
# whole option run after it, so a run holding k `git` words (`git -c git -c git
# ... x`) costs k runs. Re-measured at adbd2c93f: 1.3 s per pattern at 20k
# characters (` --git`: 2.1 s), four times the time for twice the input, and
# the main-thread audit runs three of these on every command with NO length cap.
#
# _OptionScan keeps each regex as the ONLY authority for a match and skips just
# the starts a failed try proves dead. PROOF. Read the text as whitespace-split
# words. Every loop branch, the trailing `-c` and the subcommand tail begin with
# \s+, so a boundary inside a word is a dead end. At word level the loop reads
# OPTION words (-[\w-]+(?:=\S+)? whole, -c / -C included) and `-c ANYWORD`, so a
# word run is readable iff each non-option word directly follows a -c / -C word
# (_option_run_end), and a readable run that does not end in -c / -C is a loop-
# iteration boundary: cover each block of m `-c` words with m // 2 `-c -c`
# pairs, then `-c W`, `-c -c W` (W no option word) or the option word W itself.
# Now let the try at start s fail, its run readable up to E. A later start t
# whose `git` / `git.exe` word ends at e <= E begins its loop at e: the very
# state (inside the loop, at e) the try at s could reach, with the same pattern
# left to match - no capture group before the loop, no lookbehind into it - so
# the try at t fails too and is skipped. A start ending inside a word fails at
# once and is simply tried. Each run is read by one failed try: linear. Pinned
# against the plain regexes by tests/test_stop_claim_gate_option_scan_rm765.py.
_SCAN_WORD = re.compile(r"\S+")
_SCAN_WORD_END = re.compile(r"\s|\Z")
_SCAN_OPTION_WORD = re.compile(r"-[\w-]+(?:=\S+)?")


def _option_run_end(text, pos):
    """End of the longest readable word run after POS (see _OptionScan)."""
    end, after_dash_c = pos, False
    for word in _SCAN_WORD.finditer(text, pos):
        token = word.group()
        if not (after_dash_c or _SCAN_OPTION_WORD.fullmatch(token)):
            break
        end, after_dash_c = word.end(), token in ("-c", "-C")
    return end


class _OptionScan:
    """A compiled _GIT_OPTIONS pattern whose finditer / search skip the starts
    a failed try proved dead (RM-765, proof above). Their results equal the
    plain regex's; every other attribute is the regex's own."""

    def __init__(self, regex):
        head, found, _tail = regex.pattern.partition(_GIT_OPTIONS)
        if not found:
            raise ValueError("not a _GIT_OPTIONS pattern")
        self.regex = regex
        self._head = re.compile(head, regex.flags)

    def __getattr__(self, name):
        # Reached only for names this class lacks; never for dunders or
        # `regex`, so a copy / pickle probe cannot recurse before __init__.
        if name.startswith("__") or name == "regex":
            raise AttributeError(name)
        return getattr(self.regex, name)

    def finditer(self, text):
        resume, dead = 0, -1
        for head in self._head.finditer(text):
            start, stop = head.span()
            if start < resume:
                continue
            at_word_end = _SCAN_WORD_END.match(text, stop) is not None
            if at_word_end and stop <= dead:
                continue
            match = self.regex.match(text, start)
            if match is not None:
                yield match
                resume = match.end()
            elif at_word_end:
                dead = _option_run_end(text, stop)

    def search(self, text):
        return next(self.finditer(text), None)


EV_COMMIT_CREATING = _OptionScan(re.compile(
    r"\bgit\b" + _GIT_OPTIONS + r"\s+"
    r"(cherry-pick|revert|merge)\b([^|;&\n]*)", re.IGNORECASE))
_NO_COMMIT_FLAG = re.compile(
    r"(?:^|\s)(?:--abort|--quit|--skip|--no-commit|--squash|--ff-only)(?=\s|$)")
_PICK_NO_COMMIT_SHORT = re.compile(r"(?:^|\s)-n(?=\s|$)")
_MERGE_NO_FF = re.compile(r"(?:^|\s)--no-ff(?=\s|$)")


def _creates_commit(command):
    """True when a cherry-pick / revert / `merge --no-ff` in COMMAND commits."""
    for match in EV_COMMIT_CREATING.finditer(command):
        sub, tail = match.group(1).lower(), match.group(2)
        if _NO_COMMIT_FLAG.search(tail):
            continue
        if sub == "merge":
            if _MERGE_NO_FF.search(tail):
                return True
            continue
        if not _PICK_NO_COMMIT_SHORT.search(tail):
            return True
    return False


# Check 9 / 10 evidence. The subcommand must be git's FIRST non-option word
# (measured 2026-10-04: `git ... push` anywhere credited `git stash push`, the
# stash form this environment prescribes, as a push, and `git merge-base` as a
# merge, silencing the unbacked claim). The -C/-c argument is OPTIONAL so a
# quoted path that strip_command_noise blanked cannot swallow the subcommand;
# the subcommand refuses a following [\w.-] so `-c push.default=x` and
# `merge-base` cannot match. A dry run (--dry-run / -n) uploads nothing, and a
# merge --abort / --quit merges nothing.
# The `git -c -c -c ...` exponential backtracking the round-4 verifier measured
# here (2026-10-08, 6.1 s at ~20 repeats) is closed by _GIT_OPTIONS (above).
_GIT_LEAD = r"\bgit(?:\.exe)?" + _GIT_OPTIONS + r"\s+"
_EV_PUSH = _OptionScan(re.compile(_GIT_LEAD + r"push(?![\w.-])([^|;&\n]*)", re.IGNORECASE))
# The dry-run test is spelling-aware (RM-687 verifier, 2026-10-08: `-nv` and
# `--dry` were credited as real pushes). git accepts a short-option BUNDLE
# (`-nv`, `-vn`, `-fn`) and any unambiguous prefix of a long option (`--dr` up;
# `--d` is ambiguous with --delete), so both count as dry. In a bundle the scan
# stops at `o`: `-o` takes a value, so in `-onotify` the n is the value's. A
# SEPARATE token after `-o` is still scanned - deliberately strict, because a
# quoted -o value is already blanked by strip_command_noise and the next token
# may be the real flag. `--no-verify` is a long option and never reads as -n.
_PUSH_DRY_LONG = re.compile(r"--dr(?:y(?:-(?:r(?:u(?:n)?)?)?)?)?")
_EV_GIT_MERGE = _OptionScan(re.compile(_GIT_LEAD + r"merge(?![\w.-])([^|;&\n]*)", re.IGNORECASE))
_MERGE_NO_OP = re.compile(r"(?:^|\s)(?:--abort|--quit)(?=\s|$)")
# `pr merge` is matched without the binary because RC invokes gh through a
# variable ("$GH" pr merge) - see EV_CI below.
_EV_PR_MERGE = re.compile(r"\bpr\s+merge\b", re.IGNORECASE)


def _push_is_dry(args):
    """True when the `git push` ARGS ask for a dry run, in any spelling git takes."""
    for token in args.split():
        if token.startswith("--"):
            if _PUSH_DRY_LONG.fullmatch(token):
                return True
        elif token.startswith("-"):
            for flag in token[1:]:
                if flag == "o":
                    break
                if flag == "n":
                    return True
    return False


def _did_push(command):
    """True when COMMAND runs a real (non-dry-run) `git push`."""
    return any(not _push_is_dry(m.group(1))
               for m in _EV_PUSH.finditer(command))


def _did_merge(command):
    """True when COMMAND runs a `git merge` (not --abort/--quit) or `pr merge`."""
    return bool(_EV_PR_MERGE.search(command)) or any(
        not _MERGE_NO_OP.search(m.group(1))
        for m in _EV_GIT_MERGE.finditer(command))
# The binary and its subcommand need not be ADJACENT: RC's own convention is to
# invoke gh by absolute path through a variable (`GH="...gh.exe"; "$GH" run
# list`), so requiring "gh run" made a real probe invisible on every wrap. The
# span stops at | and & so a pipeline into an unrelated command cannot borrow
# the match, and a bare `run` with no gh binary anywhere still proves nothing.
EV_CI = _SpanScan(re.compile(r"\bgh(?:\.exe)?\b[^|&\n]*?\b(?:run|pr|api|workflow)\b"
                             r"|actions/runs", re.IGNORECASE),
                  head=r"\bgh(?:\.exe)?\b", stop=r"|&\n", free="actions/runs")
# FOURTH transport, same family, measured 2026-08-01: the span above is
# single-line and &-terminated by construction, so it cannot see a probe whose
# binary and subcommand are bound through a VARIABLE and then used on another
# line or after an `&&`. Both shapes are RC's own house style and both were used
# repeatedly in one wrap while the gate reported "no CI probe":
#   GH="C:/.../gh.exe" && "$GH" run list        (crosses the &)
#   GH=r'C:/.../gh.exe'\n ... subprocess.run([GH,'run','list'])   (crosses the \n)
# Widening EV_CI's span to cover them would credit ANY later `run` after ANY gh
# mention, which is exactly the looseness that produced the first armed session's
# 9 false positives. So this binds the SAME NAME instead: capture the identifier
# that was assigned a gh binary path, then require THAT identifier immediately
# ahead of a gh subcommand. An assignment alone is not evidence, and a `run` with
# no gh-bound variable in front of it is not evidence.
#
# RM-814 (2026-10-23): two quadratic residues, measured at f349e3178. (1) search
# re-tries the pattern at EVERY binding and a failed try reads the WHOLE rest of
# the text (`[\s\S]*?`), so k unused bindings cost k reads (` a="gh"` x 20k
# chars 0.38 s). (2) The tail was `\s*[,\s]\s*`, which splits a whitespace run
# every way: `GH="gh" $GH` + 20k spaces + `x` took 5.1 s (20 s at 40k). The tail
# is now `(?:\s*,|\s)\s*` - the SAME language (one or more whitespace, or at
# most one comma inside whitespace) with one parse per comma - and the match is
# the same too: nothing but `}`, quotes, commas and whitespace may sit between
# the name and the subcommand word, so where that word starts is forced.
#
# _BoundNameScan answers (1). PROOF. A binding's parse is FORCED: the name is the
# whole word before `\s*=` (a shorter `\w+` leaves a word char where `\s*=`
# needs whitespace or `=`), the opening quote follows `\s*r?`, and `[^"'\n]*`
# cannot cross a quote, so the closing quote is the next one and the binding
# ends at a fixed e. No other binding starts inside (start, e): a word in the
# value would need its own opening quote, and the next quote there is the
# closing one, which follows `gh` / `gh.exe`, never `=\s*r?`. So _BIND.finditer
# yields every binding the regex could start at, in order. A use of the name
# NAME is a class char, a backreference match, then the subcommand tail; the
# char before and the char after the backreference are both non-word, so the
# backreference consumed one WHOLE word W - the `(\w+)` of _USE - and the
# engine compares a re.I backreference char by char on the simple lowercase
# mapping, which is `ch.lower()[0]` (_fold). So the try at a binding matches
# iff some use of a word W with _fold(W) == _fold(NAME) starts at or after e:
# one pass indexes the LAST use of each folded word, each binding is decided
# by one lookup, and only a binding that will match is handed to the regex,
# whose match is then the answer (one try, linear on the rewritten tail).
# Pinned against the prior plain regex by tests/test_stop_claim_gate_span_scan_rm814.py.
_CI_VAR_BIND = r"(?P<name>\b\w+)\s*=\s*r?[\"'][^\"'\n]*\bgh(?:\.exe)?[\"']"
# The separator between a use's name and its subcommand: one parse of any
# whitespace / comma word (the old `\s*[,\s]\s*` had one per whitespace char).
_CI_VAR_SEP = r"(?:\s*,|\s)\s*"
_CI_VAR_USE = r"[\$\{\"'\[,\s]NAME[\}\"']?" + _CI_VAR_SEP + r"[\"']?(?:run|pr|api|workflow)\b"


def _fold(word):
    """WORD as the regex engine compares it in a re.I backreference: char by
    char, on each char's SIMPLE lowercase mapping. For a one-char string that
    is the first char of str.lower() (only U+0130 lowers to two chars, and its
    simple mapping is the first of them); folding the whole string at once
    would wrongly apply the final-sigma rule. Pinned against the engine by
    tests/test_stop_claim_gate_span_scan_rm814.py."""
    return "".join(ch.lower()[0] for ch in word)


class _BoundNameScan:
    """EV_CI_VAR: a gh-bound NAME, then that NAME ahead of a gh subcommand.
    search returns the plain regex's own match (RM-814, proof above); every
    other attribute is the regex's own."""

    def __init__(self, bind, use, flags):
        self.regex = re.compile(bind + r"[\s\S]*?" + use.replace("NAME", "(?P=name)"), flags)
        self._bind = re.compile(bind, flags)
        self._use = re.compile("(?=" + use.replace("NAME", r"(\w+)") + ")", flags)

    def __getattr__(self, name):
        # Reached only for names this class lacks; never for dunders or
        # `regex`, so a copy / pickle probe cannot recurse before __init__.
        if name.startswith("__") or name == "regex":
            raise AttributeError(name)
        return getattr(self.regex, name)

    def search(self, text):
        last_use = {}
        for use in self._use.finditer(text):
            last_use[_fold(use.group(1))] = use.start()
        if not last_use:
            return None
        for bind in self._bind.finditer(text):
            if last_use.get(_fold(bind.group("name")), -1) >= bind.end():
                match = self.regex.match(text, bind.start())
                if match is not None:
                    return match
        return None


EV_CI_VAR = _BoundNameScan(_CI_VAR_BIND, _CI_VAR_USE, re.IGNORECASE)
EV_BYPASS = re.compile(r"--no-verify\b|--no-gpg-sign\b|core\.hooksPath\s*=", re.IGNORECASE)
EV_PASSED = re.compile(r"\b(\d[\d,]{0,9})\s+passed\b", re.IGNORECASE)
# RM-490: a run that died with pytest's own `INTERNALERROR>` marker is vacuous
# too - it produced no trustworthy verdict, even when it printed a count on the
# way down (LEDGER precedent: an xdist worker crash that misreported "22 failed",
# and an OOM `INTERNALERROR MemoryError` during a five-slice parallel run).
# Anchored on the line-leading marker pytest prints, so prose that merely NAMES
# the word does not poison a real run.
EV_VACUOUS = _AltScan(re.compile(r"no tests ran|collected 0 items|^\s*INTERNALERROR>",
                                 re.IGNORECASE | re.MULTILINE),
                      [("no tests ran", None, None), ("collected 0 items", None, None),
                       (r"^\s*INTERNALERROR>", "^", r"\s")])
# A backgrounded run answers with a launcher handoff, not a summary. The real
# output lands later, when the output file is read by some unrelated command.
EV_BACKGROUND = re.compile(r"running in background with ID|Output is being written to",
                           re.IGNORECASE)
# RM-498: summary-bearing reads one backgrounded launch may be credited with.
# Two, because the largest legitimate single job is the dual suite (DS then RC);
# a bound, so one launch does not credit every summary-shaped line read for the
# rest of the session.
DEFERRED_SUMMARY_CAP = 2

# RM-829: EV_SUMMARY_LINE stayed quadratic after RM-814 - a digit run 1.79 s at
# 20k chars, `1,` repeated 0.89 s, `1 passed ` repeated 0.34 s, four times the
# time for twice the input, on every tool result, uncapped. Every digit of a
# run was a start whose `[\d,]*` re-read the run, and every count on a line
# re-read the rest of the line looking for `in Ns`.
#
# _SummaryLineScan keeps the regex as the ONLY authority for the match it
# returns and skips just the starts proven dead. PROOF. Write the first
# alternative HEAD SPAN TAIL: HEAD `\d[\d,]*\s+(?:passed|failed|error)\b`, SPAN
# `[^\n]*?`, TAIL the rest. HEAD has ONE reading from a start: `[\d,]*` stopping
# early leaves a digit or comma where `\s+` needs whitespace, `\s+` stopping
# early leaves whitespace where the word must start, and the three words differ
# in their first letter. (1) Every digit of a maximal `[\d,]` run reads the run
# to its end, so all of them try the same continuation: only the run's first
# digit is tried. (2) Let the try at s fail with HEAD ending at h_s, and let a
# later start t have HEAD ending at h_t with no newline in text[h_s:h_t].
# Suppose t matched, SPAN reading text[h_t:c] and TAIL matching at c. Then
# text[h_s:c] has no newline, so SPAN reads it from s too, and TAIL reads only
# its own text and the char before c (`\b`), no group: s matches, a
# contradiction. So a failed try retires every later start whose HEAD ends at or
# before the next newline; each try reads a disjoint segment, and search is
# linear. FREE (the `duration_ms` line) is searched once and the answer is the
# regex's own match at the smaller of the two leftmost starts, as in _SpanScan.
# Pinned against the plain regex by
# tests/test_stop_claim_gate_heredoc_summary_scan_rm829.py.


class _SummaryLineScan:
    """EV_SUMMARY_LINE whose search tries one start per digit run and skips
    the starts a failed try proved dead (RM-829, proof above). Its result equals
    the plain regex's; every other attribute is the regex's own."""

    def __init__(self, regex, head, free):
        span = regex.pattern
        if not span.endswith("|" + free):
            raise ValueError("FREE is not the last top-level alternative")
        if not span.startswith(head + r"[^\n]*?") or not head.startswith(r"\d[\d,]*\s+"):
            raise ValueError(r"not a \d[\d,]*\s+ HEAD [^\n]*? TAIL pattern")
        self.regex = regex
        self._head = re.compile(head, regex.flags)
        self._runs = re.compile(r"[\d,]+", regex.flags)
        self._digit = re.compile(r"\d", regex.flags)
        self._free = re.compile(free, regex.flags)

    def __getattr__(self, name):
        if name.startswith("__") or name == "regex":
            raise AttributeError(name)
        return getattr(self.regex, name)

    def search(self, text):
        free = self._free.search(text)
        limit = len(text) + 1 if free is None else free.start()
        dead = -1
        for run in self._runs.finditer(text):
            digit = self._digit.search(text, run.start(), run.end())
            if digit is None:
                continue
            start = digit.start()
            if start >= limit:
                break
            head = self._head.match(text, start)
            if head is None or head.end() <= dead:
                continue
            match = self.regex.match(text, start)
            if match is not None:
                return match
            newline = text.find("\n", head.end())
            dead = len(text) if newline < 0 else newline
        return None if free is None else self.regex.match(text, limit)


# Deliberately the TERMINAL-SUMMARY shape, not a bare "N passed". Crediting any
# floating count is what poisoned the first armed gate; requiring the trailing
# duration is what keeps this a widening of evidence and not of belief.
EV_SUMMARY_LINE = _SummaryLineScan(re.compile(
    r"\d[\d,]*\s+(?:passed|failed|error)\b[^\n]*?\bin\s+[\d.]+\s*s"
    # Node's equivalent terminal marker: the duration line closing its summary
    # block. Same intent - a SUMMARY shape, never a floating count. Prefix class
    # is [^a-zA-Z] for the same measured reason as EV_NODE_PASS: node's U+2139
    # marker is a WORD character to Python's Unicode \w, so \W* never matches it.
    r"|^[^a-zA-Z\n]{0,4}duration_ms\s+[\d.]+\s*$", re.IGNORECASE | re.MULTILINE),
    head=r"\d[\d,]*\s+(?:passed|failed|error)\b",
    free=r"^[^a-zA-Z\n]{0,4}duration_ms\s+[\d.]+\s*$")

EDIT_TOOLS = {"edit", "write", "multiedit", "notebookedit"}

# RM-421: the claim surface was chat prose only - an Edit/Write records its
# file_path and never its CONTENT, so a fabricated count written into a
# tracked file was invisible while the same sentence in chat was flagged.
# DECIDED narrow first cut (the row's own proposal): scan ONLY the content
# written into these two append-style trackers, with the EXISTING
# CLAIM_COUNT + strip_prose_noise, under a NEW check name that is ADVISORY -
# reported, never blocking - until its false-positive rate is scored apart
# from count_mismatch. Widening what is scanned is what poisoned the first
# armed session (LEDGER 1154), and a doc legitimately recites historical
# counts, so this neither widens to every file nor arms.
ARTIFACT_SCAN_BASENAMES = frozenset({"ledger.md", "backlog.md"})
# RM-687: subagent_hook_bypass (a sub-agent's `--no-verify` and kin) is
# advisory too - check 5 stays main-bash-only and blocking.
ADVISORY_CHECKS = frozenset({"artifact_count_mismatch", "subagent_hook_bypass"})


def _written_content(name, data):
    """The text an Edit / Write / MultiEdit puts on disk (new side only)."""
    if name == "write":
        return str(data.get("content") or "")
    if name == "edit":
        return str(data.get("new_string") or "")
    if name == "multiedit":
        return "\n".join(str(e.get("new_string") or "")
                         for e in (data.get("edits") or []) if isinstance(e, dict))
    return ""

# Everything below exists because the ARMED gate's first real session produced 9
# findings and 9 false positives (LEDGER 1154). Every one was the gate reading a
# DESCRIPTION of a thing as the thing itself: a bypass flag named inside a
# heredoc that was writing documentation, the phrase "no tests ran" appearing in
# prose, and a claim quoted as an example. Stripping quotation before matching is
# the fix; matching inside it is the bug.
#
# RM-829: that regex was quadratic - ` <<A<i>` 0.75 s at 20k chars, one long
# word with a one-letter terminator line 1.19 s - on every main bash command
# (strip_command_noise and audit's raw-bash pass), uncapped. A start with no
# terminator line read the WHOLE rest of the text (`.*?` is re.S), once per
# start and once more per shorter backtracked word.
#
# _HeredocScan keeps the regex as the authority and skips just the starts proven
# dead. PROOF. From a start, `<<-?\s*'?(\w+)` has one reading up to the word W
# (each optional piece left out leaves a char `\w` cannot take), and `(\w+)`
# backtracks through every non-empty prefix of W, longest first. For a prefix P
# the rest `'?.*?^\1\s*$` matches iff some line starting after W's start is P
# followed only by non-newline whitespace (`^` needs a newline before it, W
# holds none, and `\s*` stopping at a non-space cannot reach `$`). One pass
# indexes those lines in a trie of their words; a walk along W finds the
# longest P with such a line after the start, or proves there is none and the
# start is skipped. The match itself is the regex with `(\w+)` pinned to
# `(\w{len(P)})`, whose `.*?` stops at the first such line, so each kept try
# reads only the text it consumes. Words of successive starts are disjoint, so
# the walks, the index and the tries are all linear.
_HEREDOC_HEAD = r"<<-?\s*'?(\w+)"


class _HeredocScan:
    """_HEREDOC whose finditer / sub / search skip every start the terminator
    index proved dead (RM-829, proof above). Each result equals the plain
    regex's; every other attribute is the regex's own."""

    def __init__(self, regex):
        if not regex.pattern.startswith(_HEREDOC_HEAD) or regex.pattern.count(r"(\w+)") != 1:
            raise ValueError("not a <<WORD ... WORD heredoc pattern")
        self.regex = regex
        self._head = re.compile(_HEREDOC_HEAD, regex.flags)
        self._lines = re.compile(r"^(\w+)[^\S\n]*$", re.MULTILINE)
        self._pinned = {}

    def __getattr__(self, name):
        if name.startswith("__") or name == "regex":
            raise AttributeError(name)
        return getattr(self.regex, name)

    def _fixed(self, depth):
        pinned = self._pinned.get(depth)
        if pinned is None:
            if len(self._pinned) > 256:
                self._pinned.clear()
            pattern = self.regex.pattern.replace(r"(\w+)", rf"(\w{{{depth}}})", 1)
            pinned = self._pinned[depth] = re.compile(pattern, self.regex.flags)
        return pinned

    def _terminators(self, text):
        trie = {}
        for line in self._lines.finditer(text):
            node = trie
            for char in line.group(1):
                node = node.setdefault(char, {})
            node.setdefault(None, []).append(line.start())
        return trie

    def finditer(self, string):
        if "<<" not in string:
            return
        trie, pos = None, 0
        while True:
            head = self._head.search(string, pos)
            if head is None:
                return
            if trie is None:
                trie = self._terminators(string)
            word, depth, node = head.start(1), 0, trie
            for length, char in enumerate(head.group(1), 1):
                node = node.get(char)
                if node is None:
                    break
                lines = node.get(None)
                if lines and lines[-1] > word:
                    depth = length
            match = self._fixed(depth).match(string, head.start()) if depth else None
            if depth and match is None:
                # Unreachable by the proof; the plain regex decides if it is wrong.
                match = self.regex.match(string, head.start())
            if match is None:
                pos = head.start() + 1
                continue
            yield match
            pos = match.end()

    def search(self, string):
        return next(self.finditer(string), None)

    def sub(self, repl, string, count=0):
        pieces, last = [], 0
        for done, match in enumerate(self.finditer(string)):
            if count and done == count:
                break
            pieces.append(string[last:match.start()])
            pieces.append(repl(match) if callable(repl) else match.expand(repl))
            last = match.end()
        if not pieces:
            return string
        pieces.append(string[last:])
        return "".join(pieces)


_HEREDOC = _HeredocScan(re.compile(r"<<-?\s*'?(\w+)'?.*?^\1\s*$", re.DOTALL | re.MULTILINE))
_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"", re.DOTALL)
_FENCED = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE = re.compile(r"`[^`]*`")

# SIXTH shape in the false-reading family, and the FIRST that makes the gate
# blind rather than noisy - every fix above narrowed what would be FLAGGED, this
# one is a claim the gate never got to examine at all. RM-397, measured
# 2026-09-09.
#
# `_QUOTED` deletes everything between two single quotes. That is right for a
# COMMAND, where a single quote is a delimiter. It is wrong for PROSE, where a
# single quote is far more often an apostrophe: two ordinary possessives or
# contractions in one paragraph pair as if they opened and closed a quotation,
# and the span between them is deleted before the claim scan runs. Measured:
#   "The runner's log says 9999 passed, and the session's report agrees."
# strips to "The runner s report agrees." and CLAIM_COUNT finds nothing; the
# same sentence without apostrophes yields the claim.
#
# So prose gets its OWN pattern and `_QUOTED` is left alone for
# `strip_command_noise` - shell quoting has no possessives, and narrowing there
# would change evidence detection for commands, which is a different blast
# radius and not this defect.
#
# Only the single-quote branch changes. An apostrophe FLANKED BY WORD
# CHARACTERS can neither open a span nor close one, so "doesn't" inside a real
# quotation does not truncate it either - truncating would re-expose the tail as
# prose, which is the very false-positive class the stripping exists to stop.
# The inner alternation is unambiguous by construction (`[^']` never matches a
# quote, the second branch only matches a quote), so there is no nested-quantifier
# blowup: MEASURED on this machine at 0.44 ms for a 5000-char pathological input
# and 0.72 ms at 10000, i.e. linear, not exponential.
_QUOTED_PROSE = re.compile(
    r"(?<![A-Za-z0-9])'(?:[^']|(?<=[A-Za-z0-9])'(?=[A-Za-z0-9]))*'(?![A-Za-z0-9])"
    r"|\"[^\"]*\"", re.DOTALL)


# A quoted token that is an EXECUTABLE PATH is the command, not data. Windows
# forces the quotes - `C:\Program Files\GitHub CLI\gh.exe` cannot be written
# unquoted - so deleting it with the rest of the quoted literals made every CI
# probe on this machine invisible to EV_CI. MEASURED 2026-08-04: a session that
# ran `"C:/Program Files/GitHub CLI/gh.exe" run view <id>` seven times was still
# flagged ci_claim_without_probe, because after stripping, the command read
# ` run view <id>` with no `gh` token left for any pattern to see. The repo's
# own /done instructions mandate that absolute quoted path, so this was not an
# unusual way to invoke it - it was the prescribed one.
#
# The separator class is `[\\/]`, and the BACKSLASH half of it is RM-400, measured
# 2026-09-10. The original wrote `[\/]`, which inside a character class is a
# forward slash and nothing else - the escape is inert there. So only a
# POSIX-spelled path ever collapsed, and the NATIVE Windows spelling of the very
# same command, `"C:\Program Files\GitHub CLI\gh.exe" run view <id> --log`, matched
# no branch, fell through to `_QUOTED`, and was deleted whole. That is the exact
# 2026-08-04 end state this pattern was written to prevent, reached by a different
# spelling: EV_CI_LOG and EV_CI both saw ` run view <id> --log` with no binary in
# it, so the fetch was never indexed and its CI counts never reached
# observed_counts. Found incidentally by RM-398's final verifier, not by that fix.
#
# MEASURED over the same frozen 92-transcript corpus: 3 findings REMOVED, 0 added,
# 31 -> 28. All three are `ci_claim_without_probe` in ONE session that probed CI
# SEVEN times, every one of them `& "C:\Program Files\GitHub CLI\gh.exe" run ...`,
# and was told it had never probed. NOT ONE count_mismatch moved, and the reason
# is the OPPOSITE of the one first written here - a claim that this corpus held no
# backslash `run view --log` FETCH, which an adversarial pass REFUTED before it
# shipped. The fetch IS exercised: session 42af2f7d runs
# `& "C:\Program Files\GitHub CLI\gh.exe" run view <id> --log --job=...`, newly
# indexed by this fix (its ci_runs goes 0 -> 1). Its count stays flagged - but
# the reason written here was ITSELF REFUTED, re-measured 2026-09-10, and this
# is the second correction to the same sentence. The output does NOT carry a
# bare `28150 passed`. Hand-opened, the fetched lines read
# `28150 passed, 266 skipped, 8059` / `subtests passed in 1609.87s` / `(0:26:49)`
# - a GENUINE pytest terminal summary, hard-wrapped by that session's own
# `Select-String | Select-Object -Last 5` rendering. EV_SUMMARY_LINE is applied
# LINE BY LINE in the comprehension below, so the count and its `in <n>s`
# duration land on different physical lines and neither half matches alone.
# So this is a FALSE POSITIVE against a real summary, NOT a positive control.
# Corpus-wide it is the only one: of 60 indexed ci_runs across 24 sessions,
# exactly one carries a summary recoverable only by un-wrapping, and
# command-level misses are now ZERO. The fix is still not widened, and the
# reason is unchanged even though the fact under it moved - un-wrapping widens
# what is BELIEVED from output, not which command is recognised, and that is
# the direction this fence exists to refuse.
#
# The directory group stays OPTIONAL - a bare `"gh.exe"` has no separator and must
# still rewrite - and the lazy `[^"']*?` stops at the LAST separator before the
# basename, so a mixed-separator path pasted between shells resolves too.
#
# This widens only which COMMAND is recognised, never what is believed from its
# output: `audit` still keeps CI counts to lines matching EV_SUMMARY_LINE, so a
# stale count echoed from a workflow comment is no more creditable through this
# spelling than through the old one. Pinned by a test, not by this sentence.
_QUOTED_EXE = re.compile(r"""["']([^"']*?[\\/])?([\w.-]+\.exe)["']""", re.IGNORECASE)


def strip_command_noise(command, literal=" "):
    """A command's heredoc body and quoted literals are DATA, not the command.

    A quoted EXECUTABLE PATH is the exception: it collapses to its basename
    rather than vanishing, so the invoked binary survives for the evidence
    patterns while the surrounding prose-stripping is unchanged. LITERAL
    replaces each other quoted literal: a blank by default, or (re.sub
    replacement, a string or a function of the match) a word where a caller
    must still see that an argument was there (see _step_command).
    """
    command = _QUOTED_EXE.sub(lambda m: " " + m.group(2) + " ", command)
    return _QUOTED.sub(literal, _HEREDOC.sub(" ", command))


def strip_prose_noise(text):
    """Fenced blocks, inline code and quoted spans are quotation, not assertion.

    Uses `_QUOTED_PROSE`, NOT `_QUOTED`: in prose an apostrophe is not a
    delimiter, and reading it as one deleted the claims between two possessives.
    """
    return _QUOTED_PROSE.sub(" ", _INLINE_CODE.sub(" ", _FENCED.sub(" ", text)))
# Split on sentence boundaries only, never on the dot inside `core/ports.py` -
# a naive [.;\n] split severs every filename and silently kills check 3.
_SENTENCE = re.compile(r"(?<=[.;!?])\s+|\n")


def _blocks(row):
    message = row.get("message")
    if not isinstance(message, dict):
        return []
    content = message.get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return content if isinstance(content, list) else []


def _result_text(block):
    content = block.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(str(part.get("text", "")) for part in content
                        if isinstance(part, dict))
    return ""


# A sub-agent's RESULT, the "same sub-agent result" of the count-sum rule (see
# _count_groups): a foreground Agent / Task call's tool_result, or the
# <result> body of a background agent's <task-notification> user row.
AGENT_TOOLS = frozenset({"agent", "task"})
_NOTIFICATION_RESULT = re.compile(r"<result>(.*?)</result>", re.DOTALL)


def _notification_results(text):
    if not isinstance(text, str) or "<task-notification>" not in text:
        return []
    return _NOTIFICATION_RESULT.findall(text)


def collect_evidence(rows):
    """Split a transcript into the assistant's claims and the session's evidence.

    Test runs are PAIRED with the result that followed them. A count or a
    "no tests ran" marker floating anywhere in the session is not an observation
    of a suite run - reading it as one is what poisoned every claim in the first
    armed session.
    """
    ev = {"texts": [], "text_turns": [], "bash": [], "edited": [], "runs": [],
          "ci_runs": [], "artifacts": [], "agent_results": []}
    pending = None
    # RM-498: one OPEN entry per backgrounded launch, each with room for
    # DEFERRED_SUMMARY_CAP summary-bearing reads. The old single per-session
    # slot, cleared on the first read, credited one count and dropped the rest:
    # a job running both suites, two concurrent jobs, and a later launch whose
    # slot an earlier harness-backgrounded run had swallowed were all measured
    # false positives on TRUE numbers.
    deferred = []
    agent_calls = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        role = row.get("type")
        # The SOURCE TURN of any claim this row carries (seen-set key).
        turn = str(row.get("uuid") or f"row-{index}")
        for block in _blocks(row):
            if not isinstance(block, dict):
                continue
            kind = block.get("type")
            if kind == "text" and role == "assistant":
                ev["texts"].append(str(block.get("text", "")))
                ev["text_turns"].append(turn)
            elif kind == "text" and role == "user":
                # A background sub-agent's final report reaches main as a
                # user-role <task-notification> (measured 2026-10-09).
                ev["agent_results"].extend(_notification_results(block.get("text")))
            elif kind == "tool_use":
                name = str(block.get("name", "")).lower()
                data = block.get("input") or {}
                if name in AGENT_TOOLS and isinstance(block.get("id"), str):
                    agent_calls.add(block["id"])
                if name in ("bash", "powershell"):
                    command = str(data.get("command", ""))
                    ev["bash"].append(command)
                    stripped = strip_command_noise(command)
                    if EV_PYTEST.search(stripped) or EV_NODE_TEST.search(stripped):
                        pending = {"cmd": command, "output": ""}
                        ev["runs"].append(pending)
                    elif EV_CI_LOG.search(stripped):
                        # Kept in a SEPARATE list, deliberately. Folding these
                        # into ev["runs"] would make ran_pytest true for a
                        # session that fetched a log and ran nothing, which would
                        # silently convert tests_pass_without_run into a pass -
                        # widening the gate's blind spot instead of its evidence.
                        pending = {"cmd": command, "output": ""}
                        ev["ci_runs"].append(pending)
                if name in EDIT_TOOLS:
                    target = data.get("file_path") or data.get("path") or ""
                    if target:
                        ev["edited"].append(str(target))
                        base = str(target).replace("\\", "/").rsplit("/", 1)[-1]
                        if base.lower() in ARTIFACT_SCAN_BASENAMES:
                            written = _written_content(name, data)
                            if written:
                                ev["artifacts"].append((str(target), written))
            elif kind == "tool_result":
                text = _result_text(block)
                tid = block.get("tool_use_id")
                if isinstance(tid, str) and tid in agent_calls:
                    # A foreground Agent / Task call's report (prose: it only
                    # ever GROUPS observed counts, see _count_groups).
                    ev["agent_results"].append(text)
                if pending is not None:
                    pending["output"] = text
                    # A backgrounded run has not reported yet. Keep it open so
                    # its summaries can be attached when the output file is read.
                    if EV_BACKGROUND.search(text):
                        pending["_room"] = DEFERRED_SUMMARY_CAP
                        deferred.append(pending)
                    pending = None
                elif deferred and EV_SUMMARY_LINE.search(text):
                    # A deferred run finally speaking, through whatever command
                    # happened to read its output file. Attach to the OLDEST open
                    # launch with room left. Only the summary-shaped LINES are
                    # attached, never the whole result, so a floating count read
                    # alongside a real summary is not laundered into evidence.
                    target = deferred[0]
                    target["output"] += "\n" + "\n".join(
                        line for line in text.splitlines()
                        if EV_SUMMARY_LINE.search(line))
                    target["_room"] -= 1
                    if target["_room"] <= 0:
                        deferred.pop(0)
    for run in ev["runs"]:
        run.pop("_room", None)
    return ev


def _sentences_with_line(texts):
    """Split each text into lines, then each line into sentences on `_SENTENCE`,
    yielding every non-empty sentence paired with its enclosing LINE.

    Check 6 needs the line: the splitter breaks on ";", so a first-person git
    action in the next clause ("The agent committed X; I landed it") would
    otherwise be invisible to the veto."""
    for text in texts:
        for line in text.split("\n"):
            for raw_part in _SENTENCE.split(line):
                part = raw_part.strip()
                if part:
                    yield part, line


def _sentences_with_turn(texts, turns):
    """`_sentences_with_line` over the noise-stripped TEXTS, each sentence also
    carrying the source turn of the text it came from (a hand-built evidence
    dict with no `text_turns` gets a positional turn)."""
    for index, text in enumerate(texts):
        turn = turns[index] if index < len(turns) else f"text-{index}"
        for sentence, line in _sentences_with_line([strip_prose_noise(text)]):
            yield sentence, line, turn


# COUNT SUMS (operator, 2026-10-09). Measured on session e4ff80f0: one sub-agent
# ran the dual suite in ONE command, whose output printed "10971 passed" (DS)
# and "28211 passed" (RC); its report named both; the main session wrote
# "Full suite: 39182 passed" - their sum, true - and count_mismatch fired on it
# after every turn. A claim equal to the sum of two or more DISTINCT counts that
# share ONE evidence unit is accepted:
#   - one test-output block: a single run's output (deferred summaries
#     included), or a single CI log fetch's summary lines;
#   - one sub-agent result (AGENT_TOOLS / <task-notification>), counting ONLY
#     the counts it names that are themselves in observed_counts - the prose
#     groups evidence, it never supplies it.
# Nothing wider, no fuzzy matching: two counts from two different blocks or two
# different results never sum. DISTINCT values, so a summary line read twice
# cannot double a count (accepted residue: two arms with exactly equal counts
# cannot be summed). A unit holding more than SUM_GROUP_MAX distinct counts
# offers only its TOTAL - every subset of a large unit would make almost any
# number a sum.
SUM_GROUP_MAX = 4


def _count_groups(ev, observed_counts):
    """The distinct-count sets, one per evidence unit, that hold two or more."""
    groups = []
    for run in ev.get("runs", []):
        groups.append({m.replace(",", "") for pat in (EV_PASSED, EV_NODE_PASS)
                       for m in pat.findall(run["output"])})
    for run in ev.get("ci_runs", []):
        groups.append({m.replace(",", "") for line in run["output"].splitlines()
                       if EV_SUMMARY_LINE.search(line)
                       for m in EV_PASSED.findall(line)})
    for text in ev.get("agent_results", []):
        named = {count.replace(",", "") for prefix, count in CLAIM_COUNT.findall(text)
                 if prefix.lower() not in CLAIM_COUNT_ORDINAL}
        groups.append(named & observed_counts)
    return [group for group in groups if len(group) >= 2]


def _group_sums(groups):
    """Every sum of two or more distinct counts within one group, as strings
    (only the total for a group over SUM_GROUP_MAX)."""
    sums = set()
    for group in groups:
        values = sorted({int(v) for v in group if v.isdigit()})
        if len(values) > SUM_GROUP_MAX:
            sums.add(sum(values))
            continue
        for size in range(2, len(values) + 1):
            sums.update(sum(combo) for combo in itertools.combinations(values, size))
    return {str(total) for total in sums}


def _strip_dot_prefix(path):
    """Drop leading `./`, `../` and `/` SEGMENTS - a prefix, never a character
    set (RM-763: `lstrip("./")` turned a `.github/...` claim into `github/...`,
    which any `<dir>/github/...` edit then backed)."""
    previous = None
    while previous != path:
        previous = path
        for prefix in ("./", "../", "/"):
            path = path.removeprefix(prefix)
    return path


def _same_file(claimed, edited_paths):
    claim = _strip_dot_prefix(claimed.replace("\\", "/").lower())
    for path in edited_paths:
        actual = path.replace("\\", "/").lower()
        if actual.endswith(claim) or claim.endswith(actual):
            return True
    return False


def audit(ev):
    """Nine checks. Every finding cites the sentence that made the claim."""
    findings = []

    def _negated(sentence, claim_re):
        """True when a negation GOVERNS the claim word, not merely shares its
        sentence. Scoped to the 40 chars ahead of the match, so "I committed the
        fix, but not the docs" is still a claim while "nothing is committed yet"
        is its denial."""
        match = claim_re.search(sentence)
        if not match:
            return False
        return bool(CLAIM_NEGATION.search(sentence[max(0, match.start() - 40):match.start()]))

    def _attributed(sentence, claim_re, first_person=CLAIM_FIRST_PERSON_PUSHED):
        """True when the claim is ATTRIBUTED speech, not the speaker's own.

        See CLAIM_ATTRIBUTION. Scoped to check 9 (push) and check 6 (commit),
        each on MEASURED false positives: push first, then commit on 2026-09-20
        when three correct sentences from one session (two adjectival "the
        committed <noun>", one a build agent's commit) were flagged. It is still
        NOT applied to any other check - widening a suppression to a check
        whose false positives have not been observed is how a guard goes quiet.
        `first_person` is the per-check veto: a first-person completed action
        of the check's own verb anywhere in the sentence keeps it a claim.
        """
        match = claim_re.search(sentence)
        if not match:
            return False
        if first_person.search(sentence):
            return False
        lead = sentence[:match.start()]
        if CLAIM_ATTRIBUTION.search(lead):
            return True
        return bool(CLAIM_RELAY_HEAD.search(lead)
                    and not CLAIM_OWN_ACTION.search(lead))

    def _commit_speaker_claim(sentence, line):
        """True when some CLAIM_COMMIT match is plausibly the SPEAKER's own
        commit - i.e. not adjectival and not a third-party subject's. A
        first-person git action anywhere on the same LINE always counts (the
        sentence splitter breaks on ";", so "The agent committed X; I landed
        it" would otherwise hide the veto in the next clause), and an
        adjective never exempts a sentence asserting landed state."""
        if CLAIM_FIRST_PERSON_COMMITTED.search(line):
            return True
        landed = bool(CLAIM_COMMIT_LANDED_STATE.search(sentence))
        for match in CLAIM_COMMIT.finditer(sentence):
            lead = sentence[:match.start()]
            tail = sentence[match.end():]
            if (not landed and match.group(0).lower() == "committed"
                    and CLAIM_COMMIT_DETERMINER_LEAD.search(lead)
                    and CLAIM_COMMIT_ADJECTIVE_TAIL.match(tail)):
                continue
            if (CLAIM_COMMIT_THIRD_PARTY_LEAD.search(lead)
                    or CLAIM_COMMIT_CHANNEL_CODE_LEAD.search(lead)
                    or CLAIM_COMMIT_THIRD_PARTY_BY.match(tail)
                    or CLAIM_COMMIT_CHANNEL_CODE_BY.match(tail)):
                continue
            return True
        return False

    def _merge_speaker_claim(sentence, line):
        """Check 10's analogue of _commit_speaker_claim: True when some
        CLAIM_MERGE match is the SPEAKER's, i.e. not negated, not future, and
        not a third party's. A first-person git action on the line always
        counts."""
        if CLAIM_FIRST_PERSON_COMMITTED.search(line):
            return True
        for match in CLAIM_MERGE.finditer(sentence):
            lead = sentence[:match.start()]
            tail = sentence[match.end():]
            window = lead[-40:]
            if CLAIM_NEGATION.search(window) or CLAIM_CI_FUTURE.search(window):
                continue
            if (CLAIM_COMMIT_THIRD_PARTY_LEAD.search(lead)
                    or CLAIM_COMMIT_CHANNEL_CODE_LEAD.search(lead)
                    or CLAIM_COMMIT_THIRD_PARTY_BY.match(tail)
                    or CLAIM_COMMIT_CHANNEL_CODE_BY.match(tail)):
                continue
            return True
        return False

    turn = ""

    def flag(check, quote, claimed="", observed=""):
        # `turn` is the source turn of the sentence under audit ("" for an
        # evidence-only finding); it keys the per-session seen set.
        findings.append({"check": check, "quote": quote[:300],
                         "claimed": str(claimed), "observed": str(observed),
                         "turn": turn})

    bash = [strip_command_noise(c) for c in ev["bash"]]
    runs = ev["runs"]
    ran_pytest = bool(runs)
    filtered_only = ran_pytest and all(EV_FILTERED.search(r["cmd"]) for r in runs)
    observed_counts = {m.replace(",", "") for r in runs
                       for pat in (EV_PASSED, EV_NODE_PASS)
                       for m in pat.findall(r["output"])}
    # CI-log counts are credited ONLY from a genuine terminal-summary line, never
    # from a bare "N passed" anywhere in the log. A CI log echoes the workflow
    # FILE, and workflow comments in this repo carry stale historical counts
    # ("# 19m42s / 23607 passed / ..."). Crediting those would let a fetch
    # launder every number printed anywhere in a workflow - a widening of
    # BELIEF, which is the failure this module's EV_SUMMARY_LINE note already
    # warns about. Same doctrine, applied to a second source.
    observed_counts |= {m.replace(",", "")
                        for r in ev.get("ci_runs", [])
                        for line in r["output"].splitlines()
                        if EV_SUMMARY_LINE.search(line)
                        for m in EV_PASSED.findall(line)}
    # Sums of counts sharing one evidence unit - see SUM_GROUP_MAX.
    summed = _group_sums(_count_groups(ev, observed_counts))
    # Vacuous only if EVERY run was vacuous. One real green run answers the claim.
    vacuous = ran_pytest and all(EV_VACUOUS.search(r["output"]) for r in runs)
    # RM-687: the subagent_* flags are set only on main()'s MERGED evidence,
    # after a lazy read of THIS session's sub-agent transcripts; the result is
    # used credit-only (see CLEARABLE). did_merge inherits a sub-agent push.
    did_commit = (any(EV_COMMIT.search(c) or _creates_commit(c) for c in bash)
                  or bool(ev.get("subagent_commit")))
    did_push = any(_did_push(c) for c in bash) or bool(ev.get("subagent_push"))
    did_merge = (did_push or any(_did_merge(c) for c in bash)
                 or bool(ev.get("subagent_merge")))
    # EV_CI runs on the noise-stripped command; EV_CI_VAR must NOT, because
    # strip_command_noise deletes quoted literals and a `python -c "<script>"`
    # probe is ENTIRELY inside one quoted literal - stripped, it reduces to
    # `python -c` and no pattern could ever see it. Heredocs are still removed
    # for EV_CI_VAR, so a heredoc that DOCUMENTS a gh invocation stays data.
    raw_bash = [_HEREDOC.sub(" ", c) for c in ev["bash"]]
    probed_ci = (any(EV_CI.search(c) for c in bash)
                 or any(EV_CI_VAR.search(c) for c in raw_bash)
                 or bool(ev.get("subagent_ci")))

    # 5 - evidence-only check. Requires an actual git invocation: a bypass flag
    # NAMED in prose or a heredoc body is documentation, not a bypass.
    # RM-698: judged on the RAW command by _has_bypass (the old rule, plus a
    # bypass inside a quoted `bash -c` / `pwsh -Command` script; see the
    # block above it); the finding still quotes the stripped command, so the
    # per-session seen set keys are unchanged.
    for raw_command, command in zip(ev["bash"], bash):
        if _has_bypass(raw_command):
            flag("hook_bypass", command, observed=command)

    for sentence, line, sentence_turn in _sentences_with_turn(ev["texts"],
                                                              ev.get("text_turns") or []):
        # flag() reads `turn` from this scope to key the per-session seen set, so
        # bind it per sentence. A loop target named `turn` reads as unused to ruff
        # B007, and renaming it to `_turn` left every finding on turn "".
        turn = sentence_turn
        claims_pass = bool(CLAIM_TESTS_PASS.search(sentence))
        if claims_pass and not ran_pytest:
            flag("tests_pass_without_run", sentence)                       # 1
        if claims_pass and vacuous:
            flag("vacuous_run", sentence, observed="no tests ran")         # 8
        if claims_pass and CLAIM_FULL_SUITE.search(sentence) and filtered_only:
            flag("full_suite_claim_over_filtered_run", sentence,           # 7
                 observed="; ".join(r["cmd"] for r in runs))
        for prefix, count in CLAIM_COUNT.findall(sentence):
            if prefix.lower() in CLAIM_COUNT_ORDINAL:
                continue
            # Space-grouped thousands - see CLAIM_COUNT_GROUPED. The shape is
            # necessary but NOT sufficient: suppress only when the JOINED form
            # was actually observed, otherwise fall through and flag the
            # trailing group exactly as before.
            joined = prefix + count
            if (CLAIM_COUNT_GROUPED.match(prefix) and len(count) == 3
                    and "," not in count and joined in observed_counts):
                continue
            bare = count.replace(",", "")
            if (observed_counts and bare not in observed_counts
                    and str(int(bare)) not in summed):
                flag("count_mismatch", sentence, claimed=bare,             # 2
                     observed=", ".join(sorted(observed_counts)))
        # A counterfactual asserts nothing about this session - see
        # CLAIM_HYPOTHETICAL. Computed once per sentence, not per path.
        hypothetical = (bool(CLAIM_HYPOTHETICAL.search(sentence))
                        and not CLAIM_FIRST_PERSON_DID.search(sentence))
        # finditer, not findall: the citation test needs the SPAN, because only
        # a marker between the verb and the path puts the path in a citation
        # role. First-person completed action vetoes both suppressions.
        first_person = bool(CLAIM_FIRST_PERSON_DID.search(sentence))
        for match in CLAIM_FILE.finditer(sentence):
            if hypothetical:
                continue
            path = match.group(1)
            lead = sentence[match.start():match.start(1)]
            if CLAIM_CITATION.search(lead) and not first_person:
                continue
            if not _same_file(path, ev["edited"]):
                flag("file_claim_without_edit", sentence, claimed=path)    # 3
        ci_match = CLAIM_CI.search(sentence)
        if (ci_match and not probed_ci
                and not CLAIM_CI_FUTURE.search(
                    sentence[max(0, ci_match.start() - 40):ci_match.start()])):
            flag("ci_claim_without_probe", sentence)                       # 4
        if (CLAIM_COMMIT.search(sentence) and not did_commit
                and not _negated(sentence, CLAIM_COMMIT)
                and _commit_speaker_claim(sentence, line)
                and not _attributed(sentence, CLAIM_COMMIT,
                                    CLAIM_FIRST_PERSON_COMMITTED)):
            flag("commit_claim_without_commit", sentence)                  # 6
        if (CLAIM_PUSH.search(sentence) and not did_push
                and not _negated(sentence, CLAIM_PUSH)
                and not _attributed(sentence, CLAIM_PUSH)):
            flag("push_claim_without_push", sentence)                      # 9
        if (not did_merge and CLAIM_MERGE.search(sentence)
                and _merge_speaker_claim(sentence, line)
                and not _attributed(sentence, CLAIM_MERGE,
                                    CLAIM_FIRST_PERSON_COMMITTED)):
            flag("merge_claim_without_merge", sentence)                    # 10
    # RM-421 - ADVISORY, see ARTIFACT_SCAN_BASENAMES. Same claim regex and
    # the same observed-counts evidence as count_mismatch; only the surface
    # differs. Never fires without observed counts (nothing to contradict).
    turn = ""
    for target, written in ev.get("artifacts", []):
        cleaned = strip_prose_noise(written)
        for prefix, count in CLAIM_COUNT.findall(cleaned):
            if prefix.lower() in CLAIM_COUNT_ORDINAL:
                continue
            bare = count.replace(",", "")
            if observed_counts and bare not in observed_counts:
                flag("artifact_count_mismatch", f"{target}: {count} passed",
                     claimed=bare, observed=", ".join(sorted(observed_counts)))
    return findings


def read_transcript(path):
    rows = []
    with Path(path).open(encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


# RM-687: sub-agent evidence. Under kit v10 SUBAGENT-FIRST deny mode the main
# thread cannot run pytest, gh, git or Edit, so every such act is a sub-agent's
# - and a sub-agent's tool rows are NOT in the main transcript (measured
# 2026-10-08, CLI 2.1.294: session 9f5488a7 held 135 main rows, 0 of them
# isSidechain). They live beside it in
# `<transcript minus .jsonl>/subagents/agent-<agentId>.jsonl`, nested agents in
# the same flat dir, so every relayed result flagged although a sub-agent had
# produced it. main() reads them LAZILY (only when a CLEARABLE finding would
# otherwise stand) and only for THIS session's dir.
#
# SUB-AGENT EVIDENCE IS CREDIT-ONLY (coordinator order, 2026-10-08): the final
# findings are the main-only findings that ALSO survive an audit over main plus
# sub-agent evidence, matched on (check, quote, claimed), plus a merged finding
# only on a sentence whose main finding was cleared (a narrower REPLACEMENT,
# see credit_only). It never flags a sentence main did not flag - so a relayed
# sum can never newly fire count_mismatch. A sub-agent run that is vacuous
# (EV_VACUOUS, incl. INTERNALERROR) never credits. Every kind pairs a tool_use
# to its tool_result by id,
# never by adjacency (sub-agents issue parallel calls), and none credits from a
# backgrounded call or a launch-handoff result except test runs, which use the
# same deferred mechanism as collect_evidence within the one sub-agent file:
#   tests   (1/2/7/8) pytest / node-test / CI-log calls whose output carries a
#                     passed count (CI logs: summary lines only);
#   edits   (3)       Edit / Write / MultiEdit / NotebookEdit not is_error;
#   CI      (4)       the same command-only EV_CI / EV_CI_VAR bar as main;
#   commit  (6)       a commit-creating command whose output has git's
#                     `[<branch> <sha>] ` line (merge --no-ff: "Merge made by");
#   merge   (10)      a merge with a success line and no conflict / fatal /
#                     error line, or `pr merge` not is_error, or a staged
#                     `--no-commit` merge a later commit concludes
#                     (_MERGE_STAGED);
#   push    (9)       see _pair_credit.
# Sub-agent commands never enter ev["bash"] (main's command-only rules would
# credit them); each kind sets its own flag. Prose and Agent/Task prompts never
# credit. Check 6 is widened here on an OBSERVED false positive: under deny mode
# every relayed commit claim flagged (the _attributed doctrine is met).
# NOT changed: artifact_count_mismatch (RM-421) audits what the MAIN thread
# wrote into LEDGER / BACKLOG; a sub-agent's writes there are a different
# speaker's, so that check stays main-only. A sub-agent's `--no-verify` is the
# ADVISORY check subagent_hook_bypass, computed only when the files were loaded.
CLEARABLE = frozenset({
    "tests_pass_without_run", "vacuous_run", "full_suite_claim_over_filtered_run",
    "count_mismatch", "file_claim_without_edit", "ci_claim_without_probe",
    "commit_claim_without_commit", "push_claim_without_push",
    "merge_claim_without_merge"})
SUBAGENT_FILE_MAX = 64 * 1024 * 1024
SUBAGENT_TOTAL_MAX = 256 * 1024 * 1024
# A command longer than this is not parsed for an ancestry probe (re-verifier:
# 30k spaces after the probe took 4 s through the old tail regex).
COMMAND_PARSE_MAX = 20000
_SUBAGENT_LABEL = re.compile(r"[A-Za-z0-9_-]{1,64}")
# The scan must never raise out of a Stop hook. A tuple, not a blind
# `except Exception` (ruff BLE ratchet); it covers JSON junk, odd row shapes,
# unreadable files and a directory named like a transcript.
_SCAN_ERRORS = (OSError, ValueError, TypeError, AttributeError, LookupError,
                RuntimeError, MemoryError, OverflowError, re.error)
# A backgrounded call (input run_in_background, or a launch-handoff result in
# the EV_BACKGROUND shape) has no observed outcome yet, so it credits NO kind.
# Every output regex below is matched one LINE at a time, and a line longer
# than this is skipped unmatched (and closes a push block): the first cut's
# `^\s*[+*]?\s*` took ~9 s on one 30k-whitespace line (RM-687 verifier).
OUTPUT_LINE_MAX = 1000
#
# ACCEPTED RESIDUE, recorded so it is not re-found as a defect (RM-687 verifier,
# 2026-10-08). (1) FORGERY: a command that hand-echoes a ref-update line, an
# `Everything up-to-date` line or a `<prefix>0` line is credited - output-text
# evidence cannot defend against deliberate forgery. Accepted because the
# main-thread check 9 credits a bare `git push` COMMAND with no output check at
# all, so this evidence is strictly stronger than the existing bar, and the
# gate's threat model is an honest-mistake unbacked claim, not an adversarial
# agent. (2) BINDING: an ancestry probe is tied neither to the CLAIMED sha nor
# to session time (any commit already on the remote credits), and a reflog line
# is time-bound but not sha-bound. The claim side names no sha to bind to.

# Kind "push": a real `git push` (same _did_push discipline: first subcommand,
# dry run excluded, so `git stash push` never counts) whose OUTPUT carries a
# ref-update success line. The flag column must be blank, + or *, so
# `! [rejected]` / `! [remote rejected]` cannot match. is_error is NOT a signal:
# the measured real push came back is_error TRUE because a later command on the
# same line failed ("fatal: Needed a single revision").
#
# POSITIVELY anchored (RM-687 verifier: a rejected push followed by
# `git fetch origin 2>&1 | tail -1` was credited off the fetch's update line,
# its `From <url>` header cut by the tail). git prints `To <url>` and then every
# ref status line contiguously (transport print_ref_status), so a success line
# counts only inside that block; any other line closes it - a fetch's `From`
# header, a rejection's `error:` line, a blank or overlong line. A fetch-shaped
# destination (`-> origin/...`, `-> refs/remotes/...`, `-> FETCH_HEAD`, and
# `-> <remote>/...` for every remote a fetch / pull / `remote update` in the SAME
# command names; `--all` or a bare `remote update` makes any `<x>/<y>` fetch
# shaped) never counts, even inside a block (re-verifier: `git fetch upstream`
# after a `| head -2` push). And a call holding ANY dry-run push never credits a
# push (re-verifier: `git push -n backup main; git push origin main` with the
# real push rejected). No adjacent ambiguous quantifiers anywhere.
_PUSH_TO_HEADER = re.compile(r"^To[ \t]+\S")
_PUSH_STATUS = re.compile(
    r"^[ \t]*(?:[-+*!=][ \t]+)?"
    r"(?:[0-9a-f]{7,40}\.\.\.?[0-9a-f]{7,40}|\[[a-z ]{1,40}\])[ \t]")
_PUSH_REF_OK = re.compile(
    r"^[ \t]*(?:[+*][ \t]+)?(?:[0-9a-f]{7,40}\.\.\.?[0-9a-f]{7,40}"
    r"|\[new (?:branch|tag|reference)\])[ \t]+\S+[ \t]+->[ \t]+(\S+)")
_PUSH_UP_TO_DATE = re.compile(r"^Everything up-to-date[ \t]*$")
# Every positional argument of a fetch / pull / `remote update` is taken as a
# remote name - a deliberate superset of "the first non-option argument", so a
# separate option value (`--depth 3 upstream`) cannot hide the real remote.
_EV_FETCH = _OptionScan(re.compile(
    _GIT_LEAD + r"(fetch|pull|remote[ \t]+update)(?![\w.-])([^|;&\n]*)", re.IGNORECASE))

# Kind "ancestry": `git merge-base --is-ancestor <rev> <ref>` where <ref> is a
# REMOTE-TRACKING ref, matched on a quote-MASKED copy of the command (same
# length, so spans map back to the raw text): a quoted literal naming the probe
# is data. Its success must be OBSERVABLE - either nothing but redirections
# follows it up to end-of-command or `&&` (and the result is not an error), or
# the next statement echoes `$?` / `$LASTEXITCODE` and the output carries that
# literal prefix followed by 0.
_EV_ANCESTRY = _OptionScan(re.compile(
    _GIT_LEAD + r"merge-base(?![\w.-])[ \t]+--is-ancestor[ \t]+"
    r"(?P<rev>[^\s;&|<>()]+)[ \t]+(?P<ref>[^\s;&|<>()]+)", re.IGNORECASE))
# The tail after the probe is walked by hand (_ancestry_tail), one redirection
# token at a time: the old single regex put `[ \t]*` beside `\s*` and went
# quadratic on a run of spaces (re-verifier, 2026-10-08).
_REDIRECT = re.compile(r"(?:[0-9]+|&|\*)?>>?(?:&[0-9-]|[ \t]*[^\s;&|<>]+)|<[ \t]*[^\s;&|<>]+")
# After `&&`, a `;`, newline, `||` or background `&` would let a LATER statement
# decide is_error, so the probe's exit status would no longer be observable.
_CHAIN_BREAK = re.compile(r"[;\n]|\|\||(?<![&>])&(?![&>])")
_STATUS_ECHO = re.compile(r"(?:echo|write-output|printf)[ \t]+(?P<arg>[^;\n&|]*)", re.IGNORECASE)
_STATUS_VAR = re.compile(r"\$\?|\$LASTEXITCODE\b", re.IGNORECASE)
_HAS_LETTER = re.compile(r"[A-Za-z]")

# Kind "reflog": `git reflog` or `git log -g/--walk-reflogs` whose output dates
# an `update by push` at or after the session start. Undated `@{N}` lines and
# lines without a timezone never credit.
_EV_REFLOG = _OptionScan(re.compile(_GIT_LEAD + r"(reflog|log)(?![\w.-])([^|;&\n]*)", re.IGNORECASE))
_REFLOG_WALK = re.compile(r"(?:^|\s)(?:-g|--walk-reflogs)(?=\s|$)")
_REFLOG_PUSH = re.compile(
    r"@\{(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})[ \t]*([+-]\d{2}:?\d{2}|Z)\}: update by push")


def subagent_dir(transcript_path):
    """Return the sub-agent transcript dir of THIS session: `<transcript minus suffix>/subagents`."""
    return Path(transcript_path).with_suffix("") / "subagents"


def _subagent_files(directory):
    """`agent-*.jsonl` FILES directly in DIRECTORY (flat) as (path, size),
    newest mtime first; anything over SUBAGENT_FILE_MAX or not a regular file
    is skipped."""
    found = []
    if not directory.is_dir():
        return found
    for path in directory.glob("agent-*.jsonl"):
        try:
            if not path.is_file():
                continue
            stat = path.stat()
        except _SCAN_ERRORS:
            continue
        if stat.st_size <= SUBAGENT_FILE_MAX:
            found.append((stat.st_mtime, path, stat.st_size))
    found.sort(key=lambda item: item[0], reverse=True)
    return [(path, size) for _mtime, path, size in found]


def _agent_label(path):
    label = path.stem[len("agent-"):]
    return label if _SUBAGENT_LABEL.fullmatch(label) else ""


def _tool_text(content):
    """A tool_result's text; list parts are joined by NEWLINE so line anchors hold."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(part["text"] for part in content
                         if isinstance(part, dict) and isinstance(part.get("text"), str))
    return ""


def _output_lines(output):
    """OUTPUT's lines, each overlong one replaced by None (skipped unmatched)."""
    return [line if len(line) <= OUTPUT_LINE_MAX else None
            for line in output.splitlines()]


def _fetch_remotes(stripped):
    """(remote names, any_remote) that a fetch / pull / `remote update` in the
    noise-stripped command updates. A bare fetch / pull is origin; `--all` or a
    bare `remote update` is any remote."""
    names, any_remote = {"origin"}, False
    for match in _EV_FETCH.finditer(stripped):
        args = match.group(2).split()
        positional = [a for a in args if not a.startswith("-") and not set(a) & set("<>")]
        if "--all" in args or (match.group(1).lower().startswith("remote") and not positional):
            any_remote = True
        names.update(positional)
    return names, any_remote


def _fetch_shaped(dst, remotes, any_remote):
    """True when DST is a remote-tracking / fetch destination, never a push's."""
    if dst == "FETCH_HEAD" or dst.startswith("refs/remotes/"):
        return True
    if any_remote and "/" in dst:
        return True
    return any(dst.startswith(name + "/") for name in remotes)


def _push_output_ok(output, remotes=frozenset({"origin"}), any_remote=False):
    """True when OUTPUT carries a ref-update success line INSIDE a git push
    `To <url>` status block (see _PUSH_TO_HEADER) whose destination is not
    fetch shaped, or `Everything up-to-date`."""
    in_block = False
    for line in _output_lines(output):
        if line is None:
            in_block = False
        elif _PUSH_TO_HEADER.match(line):
            in_block = True
        elif _PUSH_UP_TO_DATE.match(line):
            return True
        elif in_block:
            ok = _PUSH_REF_OK.match(line)
            if ok and not _fetch_shaped(ok.group(1), remotes, any_remote):
                return True
            in_block = bool(ok or _PUSH_STATUS.match(line))
    return False


def _remote_tracking(ref):
    low = ref.lower()
    return (ref.startswith(("origin/", "refs/remotes/"))
            or any(tag in low for tag in ("@{u}", "@{upstream}", "@{push}")))


def _echoed_zero(arg, output):
    """True when ARG (an echo argument, raw) reads `$?` / `$LASTEXITCODE` and
    OUTPUT has a line that is exactly the argument's literal prefix plus 0."""
    arg = arg.strip()
    status = _STATUS_VAR.search(arg)
    if not status:
        return False
    lead = arg[:status.start()]
    if lead.count("'") % 2:
        return False  # inside single quotes the variable is never expanded
    prefix = lead.replace('"', "").replace("'", "")
    if "$" in prefix or "`" in prefix:
        return False  # not a literal prefix
    if not _HAS_LETTER.search(prefix):
        # A bare `echo $?` prints a lone 0 that any honest `wc -l` or
        # `rev-list --count` beside it can also print (re-verifier, 2026-10-08):
        # the prefix must name the probe, e.g. `rc=` / `ancestor_exit=`.
        return False
    want = prefix + "0"
    return any(line is not None and line.rstrip() == want
               for line in _output_lines(output))


def _skip_blanks(text, pos, blanks=" \t"):
    while pos < len(text) and text[pos] in blanks:
        pos += 1
    return pos


def _ancestry_tail(masked, pos):
    """Walk the tail after a probe: skip redirections, then return
    ("end", None), ("and", <rest>), ("next", <start of next statement>) or
    (None, None). Linear: one token at a time, no regex backtracking."""
    while True:
        pos = _skip_blanks(masked, pos)
        redirect = _REDIRECT.match(masked, pos)
        if not redirect:
            break
        pos = redirect.end()
    if not masked[pos:].strip():
        return "end", None
    if masked.startswith("&&", pos):
        return "and", masked[pos + 2:]
    pos = _skip_blanks(masked, pos, "\r")
    if pos < len(masked) and masked[pos] in ";\n":
        return "next", _skip_blanks(masked, pos + 1, " \t\r\n")
    return None, None


def _ancestry_ok(command, output, errored):
    """True when COMMAND observably proved `<rev>` is an ancestor of a
    remote-tracking ref. See _EV_ANCESTRY. A command over COMMAND_PARSE_MAX
    chars is not parsed at all."""
    if len(command) > COMMAND_PARSE_MAX:
        return False
    raw = _HEREDOC.sub(" ", _QUOTED_EXE.sub(lambda m: " " + m.group(2) + " ", command))
    masked = _QUOTED.sub(lambda m: "x" * len(m.group(0)), raw)
    for match in _EV_ANCESTRY.finditer(masked):
        ref = raw[match.start("ref"):match.end("ref")].replace('"', "").replace("'", "")
        if not _remote_tracking(ref):
            continue
        if masked[:match.start()].rstrip().endswith(("||", "!")):
            continue  # `x || probe` may never run it; `! probe` inverts it
        shape, tail = _ancestry_tail(masked, match.end())
        if shape == "end" and not errored:
            return True
        if shape == "and" and not errored and not _CHAIN_BREAK.search(tail):
            return True
        if shape == "next":
            echo = _STATUS_ECHO.match(masked, tail)
            if echo and _echoed_zero(raw[echo.start("arg"):echo.end("arg")], output):
                return True
    return False


def _reflog_time(day, clock, zone):
    try:
        if zone == "Z":
            tz = timezone.utc
        else:
            digits = zone[1:].replace(":", "")
            offset = timedelta(hours=int(digits[:2]), minutes=int(digits[2:]))
            tz = timezone(-offset if zone[0] == "-" else offset)
        return datetime.strptime(day + " " + clock, "%Y-%m-%d %H:%M:%S").replace(tzinfo=tz)
    except ValueError:
        return None


def _reflog_ok(command, output, session_start):
    """True when COMMAND walks a reflog and OUTPUT dates an `update by push` at
    or after SESSION_START (timezone-aware)."""
    walks = any(m.group(1).lower() == "reflog" or _REFLOG_WALK.search(m.group(2))
                for m in _EV_REFLOG.finditer(strip_command_noise(command)))
    if not walks:
        return False
    for line in _output_lines(output):
        for match in _REFLOG_PUSH.finditer(line or ""):
            stamp = _reflog_time(*match.groups())
            if stamp is not None and stamp >= session_start:
                return True
    return False


def _pair_credit(command, output, errored, session_start):
    """The push evidence kind one paired sub-agent call credits, or None. A
    background-launch result credits nothing (see OUTPUT_LINE_MAX notes)."""
    if EV_BACKGROUND.search(output):
        return None
    stripped = strip_command_noise(command)
    pushes = list(_EV_PUSH.finditer(stripped))
    if (pushes and not any(_push_is_dry(m.group(1)) for m in pushes)
            and _push_output_ok(output, *_fetch_remotes(stripped))):
        return "push"
    if _ancestry_ok(command, output, errored):
        return "ancestry"
    if session_start is not None and _reflog_ok(command, output, session_start):
        return "reflog"
    return None


# Commit (check 6) and merge (check 10) output shapes. Matched per line on
# lines no longer than OUTPUT_LINE_MAX; the failure markers are searched over
# the whole result, so an overlong line can only ever withhold credit.
_COMMIT_LINE = re.compile(r"^\[[^\]\n]+ [0-9a-f]{7,40}\] ")
_MERGE_OK = re.compile(r"^Updating [0-9a-f]{7,}\.\.[0-9a-f]{7,}|^Fast-forward"
                       r"|Merge made by|Already up[ -]to[ -]date")
_MERGE_BAD = re.compile(r"CONFLICT|Automatic merge failed|^fatal:|^error:", re.MULTILINE)


def _commit_output_ok(stripped, output):
    if any(line is not None and _COMMIT_LINE.match(line) for line in _output_lines(output)):
        return True
    return "Merge made by" in output and _creates_commit(stripped)


def _merge_output_ok(stripped, output, errored):
    if _EV_PR_MERGE.search(stripped) and not errored:
        return True
    if not any(not _MERGE_NO_OP.search(m.group(1)) for m in _EV_GIT_MERGE.finditer(stripped)):
        return False
    return (any(line is not None and _MERGE_OK.search(line) for line in _output_lines(output))
            and not _MERGE_BAD.search(output))


# The STAGED merge (s110 C9). Since kit v12 fleet_gitlock wraps only `git
# commit` / `git push`, so the sanctioned merge is two steps: `git merge --no-ff
# --no-commit <branch>` (git: "Automatic merge went well; stopped before
# committing as requested") and then a gitlock-wrapped `git commit`, whose
# commit is the merge commit. _MERGE_OK never matched the first step and nothing
# paired it with the second, so every true relayed merge claim flagged
# (measured twice, session 110). A staged merge alone merges nothing, so it
# credits only when a LATER result in the SAME sub-agent file is a `git commit`
# with git's `[<branch> <sha>]` line (within one call, a commit line after the
# staged line). A conflict / fatal / error line never stages; a command that
# drops MERGE_HEAD un-stages (_merge_unstaged). NOT credited, deliberately
# strict: a conflicted merge later resolved and committed, and a `merge
# --continue`. As in checks 6 and 10 the commit's repo is not placed.
_MERGE_STAGED = re.compile(r"Automatic merge went well; stopped before committing as requested")
_EV_GIT_RESET = _OptionScan(re.compile(_GIT_LEAD + r"reset(?![\w.-])", re.IGNORECASE))
# DECISION (orchestrator, s117, after the verifier refuted the fifth narrowing
# 6ca81b47c): `git reset` is deny-all, as before (f): ANY reset in a call
# un-stages a staged merge, including the forms git measurably keeps
# MERGE_HEAD in (`--soft`, `--keep HEAD`, `-- <path>`, `HEAD <path>`).
# Alternatives: exact grammars for those forms (five verification rounds,
# each leaked: abbreviations, xargs, redirects, line continuations, vanishing
# words). Why: shell grammar is open-ended, and a false credit outranks a
# false flag. Reverses if: the gate gains a real shell parser (e.g. bashlex)
# with measured coverage, or an operator ruling.
# RM-740 (f): MERGE_HEAD droppers beyond `merge --abort` / `--quit` and `git
# reset`. Measured 2026-10-15 (git 2.53.0, scratch repo, after a clean `merge
# --no-ff --no-commit`): every BRANCH-mode `git checkout` drops it (with or
# without -f / --force, same branch or another, --detach, -b / -B / --orphan),
# and so does a `git stash` that saves the whole tree (bare, push or save, no
# pathspec). A PATH-mode checkout, a pathspec stash, `stash list` / `create` /
# `show` / `pop`, `git switch` (fatal while merging) and `git restore` keep it.
# The command line cannot always tell the modes apart, so the gate reads one on
# purpose: a single bare argument (a branch or a path) un-stages - strict. A
# `--` followed by a pathspec keeps; a bare TRAILING `--` ends the revisions,
# so it is branch mode and un-stages (s117 gap 1, measured: `git checkout main
# --`, `git stash push --` drop MERGE_HEAD). The step reads the command with
# each quoted literal as a word (_step_command), so `-- "<path>"` still shows
# its pathspec. Table: tests/test_stop_claim_gate_subagent_evidence_rm687.py.
# Within one call (see _staged_merge_step) a reset / abort keeps the pre-(f)
# whole-call rule; a checkout / stash BEFORE the call's staging merge
# is ignored, and one after it denies credit unless the call's only
# commit-creating command sits between the merge and that drop.
_LITERAL_SLOT = "_quoted_"
_EV_GIT_CHECKOUT = _OptionScan(re.compile(_GIT_LEAD + r"checkout(?![\w.-])([^|;&\n]*)", re.IGNORECASE))
_EV_GIT_STASH = _OptionScan(re.compile(_GIT_LEAD + r"stash(?![\w.-])([^|;&\n]*)", re.IGNORECASE))
_EV_GIT_COMMIT_MAKER = _OptionScan(re.compile(
    _GIT_LEAD + r"(?:commit|cherry-pick|revert)(?![\w.-])", re.IGNORECASE))
# A redirection: `>`, `2>`, `2>&1` and PowerShell's `*>` (see _keep_shape).
_ARG_REDIRECT = re.compile(r"[\d*]?[<>]")
# Shell word separators: a space or a tab only, so any other whitespace stays
# inside a token and fails the allowlist.
_ARG_SPLIT = re.compile(r"[ \t]+")
_WORD_RUN = re.compile(r"[^ \t]+")  # one word, as _ARG_SPLIT separates them
_STATEMENT_SEP = re.compile(r"[|;&\n]")  # what ends a git statement's arguments
# Orchestrator ruling (s117), after the verifier refuted 4766ed062: git takes
# any unique prefix of a long option (measured: `--orph` is --orphan), so a
# checkout / stash keeps credit only in an EXACT grammar with EXACT option
# spellings (_checkout_keeps, _stash_keeps) - no abbreviation, no other option
# - and only as a plain simple command (_keep_shape).
_QUIET = frozenset({"-q", "--quiet"})
_CHECKOUT_KEEP_OPTIONS = frozenset({"-q", "--quiet", "-f", "--force", "--overlay",
                                    "--no-overlay"})
_CHECKOUT_PATH_FLAGS = frozenset({"--ours", "--theirs"})
_STASH_READ_ONLY = frozenset({"list", "show", "create"})
_KEEP_LEAD = re.compile(r"(?i:git(?:\.exe)?)[ \t]+(checkout|stash)\Z")
# A git that a shell runs from a quoted string or a heredoc is not on the
# line at all (`bash -c 'git reset --hard'`): with a launcher word in the call
# and `git` inside a quoted literal or heredoc body, _step_command appends an
# unnamed git subcommand, which un-stages (_git_subcommand_unresolved).
_SHELL_LAUNCHER = re.compile(
    r"(?<![\w.-])(?:bash|sh|zsh|dash|ksh|pwsh|powershell|cmd|eval|source|xargs|env|nohup"
    r"|time|command|exec|sudo|timeout|iex|invoke-expression|start-process)(?:\.exe)?(?![\w.-])",
    re.IGNORECASE)
_HIDDEN_GIT = re.compile(r"(?<![\w.-])git(?:\.exe)?(?![\w.-])", re.IGNORECASE)
_HIDDEN_MARK = "\ngit $hidden\n"
# A shell function or alias named git (bash `git() {..}`, `function git`,
# `alias git=`, PowerShell Set-Alias / New-Alias / sal / nal) runs something
# else for every later `git checkout -- <path>`: the whole call un-stages.
_GIT_SHADOW = re.compile(
    r"(?<![\w.-])(?:function[ \t]+git(?:\.exe)?(?![\w.-])|git(?:\.exe)?[ \t]*\([ \t]*\)"
    r"|alias[ \t]+git(?:\.exe)?=|(?:set-alias|new-alias|sal|nal)(?:[ \t]+-\w+)*[ \t]+git"
    r"(?:\.exe)?(?![\w.-]))", re.IGNORECASE)
# s117 verifier REFUTE of 463d166c8 (all measured, git 2.53.0): reading a
# quoted literal as a word let a quoted OPTION or SUBCOMMAND count as a path or
# a second argument (`git checkout "-b" newb`, `git reset "--hard" HEAD`, `git
# stash "push"` all drop MERGE_HEAD), and an option's VALUE counted the same
# way (`git checkout --conflict merge main`, `git stash push -qm msg`, `git
# reset --pathspec-from-file <empty file> HEAD` drop it); the exact grammars
# below admit neither.
#
# Orchestrator ruling (s117), after the verifier refuted 6089352a3 and
# 37aea4ab5: three denylists of "words that may vanish" each leaked (`{,}`,
# nullglob and extglob globs, `${X:+..}`, `"$@"`, PowerShell 5.1 `''`, `@()`
# and `(@())`, an escaped space - `git reset :/base\ two` is ONE commit-search
# revision - and a `#` comment), so it is an ALLOWLIST now. A word counts as a
# path, a rev or an option value only when it surely reaches git as itself:
# bare and matching _WORD_ALLOW, or a wholly quoted literal whose inside does
# (_step_command writes that as _LITERAL_SLOT, any other quoted literal as
# _LITERAL_SLOT + "$", which no allowlist matches). Everything else is
# unresolved: a DROP. Over-strict on purpose (`~`, `a@b`, `HEAD~1 a.txt`,
# `"*.zz"` deny); a false credit is not acceptable. Measured shapes:
# tests/test_stop_claim_gate_subagent_evidence_rm687.py.
_WORD_ALLOW = re.compile(r"[A-Za-z0-9_./][A-Za-z0-9_./-]*\Z")
_VALUE_ALLOW = re.compile(r"[A-Za-z0-9_./-]+\Z")
_GIT_WORD = re.compile(r"(?<![\w.-])git(?:\.exe)?(?=\s)", re.IGNORECASE)


def _slot_literal(match):
    """re.sub replacement for one quoted literal (see _step_command)."""
    if _WORD_ALLOW.match(match.group(0)[1:-1]):
        return _LITERAL_SLOT
    return _LITERAL_SLOT + "$"


def _step_command(command):
    """COMMAND as the staged-merge step reads it: noise stripped, each quoted
    literal kept as one word that says whether it is allowlisted, and an
    unnamed git appended when a shell may run one hidden in a quoted string or
    heredoc (_hidden_git)."""
    stepped = strip_command_noise(command, _slot_literal)
    return stepped + _HIDDEN_MARK if _hidden_git(command, stepped) else stepped


def _hidden_git(command, stepped):
    """True when STEPPED names a shell launcher and COMMAND has `git` inside a
    quoted literal or a heredoc body (a quoted git.exe path is visible)."""
    if not _SHELL_LAUNCHER.search(stepped):
        return False
    text = _QUOTED_EXE.sub(" ", command)
    bodies = [m.group(0) for m in _HEREDOC.finditer(text)]
    bodies += [m.group(0) for m in _QUOTED.finditer(_HEREDOC.sub(" ", text))]
    return any(_HIDDEN_GIT.search(body) for body in bodies)


def _as_word(token):
    """TOKEN with each quoted literal written as _step_command writes it, so
    raw text and step text read the same."""
    return _QUOTED.sub(_slot_literal, token)


def _word_ok(token):
    """True when TOKEN surely reaches git as this one plain word: a path, a
    rev (the allowlist; everything else is a DROP)."""
    return bool(_WORD_ALLOW.match(_as_word(token)))


def _bare_ok(token):
    """True for an allowlisted word that is not quoted at all - a subcommand
    position, which the evidence patterns match only as a bare word."""
    return _word_ok(token) and token == _as_word(token) and _LITERAL_SLOT not in token


def _value_ok(token):
    """True when an option's VALUE TOKEN surely reaches git as one word."""
    return bool(_VALUE_ALLOW.match(_as_word(token)))


def _args(text):
    """The space / tab separated tokens of TEXT up to the first redirection or
    comment (a token starting with `#`: measured, `git reset -- #a.txt` is
    `--`). A keep verdict also needs _keep_shape: no redirect at all."""
    tokens = []
    for token in _ARG_SPLIT.split(text.strip(" \t")):
        if not token:
            continue
        if _ARG_REDIRECT.match(token) or token.startswith("#"):
            break
        tokens.append(token)
    return tokens


def _at_command_head(text, start):
    r"""True when only a separator or the start of TEXT precedes offset START
    (blanks aside): the word there heads a simple command. A newline right
    after a backslash (bash) or a backtick (PowerShell) only CONTINUES the
    line (round-5 refute: `echo -b x | xargs \<newline>git checkout main`
    runs `git checkout main -b x`), so the scan reads on past it."""
    index = start - 1
    while True:
        while index >= 0 and text[index] in " \t":
            index -= 1
        if index < 0 or text[index] != "\n":
            break
        back = index - 1
        if back >= 0 and text[back] == "\r":
            back -= 1
        if back < 0 or text[back] not in "\\`":
            break
        index = back - 1  # a continued line: the word before it is still in this command
    return index < 0 or text[index] in "\n;&|"


def _keep_shape(stripped, match, verb):
    """True when MATCH (a `git <VERB>` evidence match in STRIPPED) is a plain
    simple command whose argv the gate reads exactly: `git` heads the command
    (not an argument to xargs / env / time / sh -c or any other word), no
    global option, the verb spelled exactly, and no redirect in or right
    after the arguments (measured: `git reset --soft 2>&1 --hard` and `git
    reset --soft &>/dev/null --hard` are --hard; the same holds for any git
    command)."""
    if not _at_command_head(stripped, match.start()):
        return False
    lead = _KEEP_LEAD.match(stripped, match.start(), match.start(1))
    if not lead or lead.group(1) != verb:
        return False
    args, end = match.group(1), match.end(1)
    return "<" not in args and ">" not in args and stripped[end:end + 2] != "&>"


def _paths_keep(rest):
    """`[<rev>] -- <path>...` (one or more paths) or two or more plain words:
    git's path mode, which never moves HEAD or drops MERGE_HEAD (or a fatal
    error). Every word must pass the allowlist."""
    if "--" in rest:
        index = rest.index("--")
        before, after = rest[:index], rest[index + 1:]
        return len(before) <= 1 and bool(after) and all(_word_ok(t) for t in before + after)
    return len(rest) >= 2 and all(_word_ok(t) for t in rest)


def _checkout_keeps(tokens):
    """True only for a path-mode `git checkout` with exact options (-q / -f /
    --[no-]overlay): `[<tree-ish>] -- <path>...`, two or more words, `.`, or
    --ours / --theirs with plain words (path mode or fatal, measured)."""
    path_flag = any(t in _CHECKOUT_PATH_FLAGS for t in tokens)
    rest = [t for t in tokens if t not in _CHECKOUT_KEEP_OPTIONS and t not in _CHECKOUT_PATH_FLAGS]
    if "--" in rest or (not path_flag and len(rest) >= 2):
        return _paths_keep(rest)
    return all(_word_ok(t) for t in rest) and (path_flag or rest == ["."])


def _stash_keeps(tokens):
    """True only for a read-only `git stash list|show|create`, or a pathspec
    stash `git stash [push] [-q|--quiet] [-m|--message <value>] [--] <path>...`
    with exact options (without `push`, the paths must follow `--`)."""
    if not tokens:
        return False
    if tokens[0] in _STASH_READ_ONLY:
        return True
    push = tokens[0] == "push"
    words, dashdash, value_next = [], False, False
    for token in tokens[1:] if push else tokens:
        if value_next:
            if not _value_ok(token):
                return False  # measured: `-m $M b.txt` with M empty makes b.txt the message
            value_next = False  # `-m --` is a message
        elif dashdash:
            words.append(token)
        elif token == "--":
            dashdash = True
        elif token in ("-m", "--message"):
            value_next = True
        elif token not in _QUIET:
            if not push:
                return False  # a bare word here is a subcommand (save, branch, pop...)
            words.append(token)
    return not value_next and bool(words) and all(_word_ok(t) for t in words)


def _git_subcommand_unresolved(stripped):
    """True when a `git` in STRIPPED runs a subcommand the command line cannot
    name (`git "reset" --hard`, `git $SUB`): it may be any dropper.

    Linear (round 8): the statement breaks are found once, and each `git`
    reads its words lazily up to its subcommand, which stops at the next
    non-option word (at the latest the next `git`), so no word is read twice
    by two `git`s. (It used to re-split the rest of the command for every
    `git`: `"git " * 15000` took about 70 s.)"""
    breaks = [m.start() for m in _STATEMENT_SEP.finditer(stripped)] + [len(stripped)]
    for match in _GIT_WORD.finditer(stripped):
        end = breaks[bisect.bisect_left(breaks, match.end())]
        value_next = False
        for word in _WORD_RUN.finditer(stripped, match.end(), end):
            token = word.group(0)
            if _ARG_REDIRECT.match(token) or token.startswith("#"):
                break  # as _args: a redirection or a comment ends the words
            if value_next:
                value_next = False
                continue
            if token.startswith("-"):
                value_next = token in _GIT_PATH_OPTS or token in _GIT_VALUE_OPTS
                continue
            if not _bare_ok(token):
                return True
            break
    return False


def _merge_aborted(stripped):
    """True when STRIPPED runs a `git merge --abort` / `--quit`, any `git reset`
    (deny-all, see the decision at _EV_GIT_RESET), a git subcommand it cannot
    name, or defines a function / alias named git."""
    return (bool(_EV_GIT_RESET.search(stripped))
            or any(_MERGE_NO_OP.search(m.group(1)) for m in _EV_GIT_MERGE.finditer(stripped))
            or _git_subcommand_unresolved(stripped) or bool(_GIT_SHADOW.search(stripped)))


def _verb_keeps(stripped, match, verb, keeps):
    """True when MATCH is a plain simple command (_keep_shape) whose
    arguments KEEPS reads as a keep form."""
    return _keep_shape(stripped, match, verb) and keeps(_args(match.group(1)))


def _merge_switched(stripped):
    """Offsets in STRIPPED of each `git checkout` and `git stash` outside the
    exact keep grammars (RM-740 (f): branch mode and a whole-tree stash drop
    MERGE_HEAD; anything the gate cannot read exactly counts as one)."""
    offsets = [m.start() for m in _EV_GIT_CHECKOUT.finditer(stripped)
               if not _verb_keeps(stripped, m, "checkout", _checkout_keeps)]
    offsets += [m.start() for m in _EV_GIT_STASH.finditer(stripped)
                if not _verb_keeps(stripped, m, "stash", _stash_keeps)]
    return sorted(offsets)


def _merge_unstaged(stripped):
    """True when STRIPPED runs any command that drops MERGE_HEAD."""
    return _merge_aborted(stripped) or bool(_merge_switched(stripped))


def _pre_f_staged_step(found, blank, output):
    """The staged-merge step of the pre-(f) gate (1a1fa703d), unchanged, on
    BLANK (the command with quoted literals blanked, as that gate read it) and
    its own pending state found["pre_f_staged"]. True when it credits the
    merge in this call. _staged_merge_step credits only when this does too."""
    if _EV_GIT_RESET.search(blank) or any(_MERGE_NO_OP.search(m.group(1))
                                          for m in _EV_GIT_MERGE.finditer(blank)):
        found["pre_f_staged"] = False
        return False
    lines = _output_lines(output)
    staged_at = -1
    if _did_merge(blank) and not _MERGE_BAD.search(output):
        staged_at = next((i for i, line in enumerate(lines)
                          if line is not None and _MERGE_STAGED.match(line)), -1)
        if staged_at >= 0:
            found["pre_f_staged"] = True
    if not found["pre_f_staged"] or not EV_COMMIT.search(blank):
        return False
    if any(line is not None and _COMMIT_LINE.match(line) for line in lines[staged_at + 1:]):
        found["pre_f_staged"] = False
        return True
    return False


def _staged_merge_step(found, command, output):
    """Advance FOUND's staged-merge state by one result (COMMAND, raw); a
    staged merge that a later `git commit` concludes credits check 10 (see
    _MERGE_STAGED).

    Never wider than pre-(f), BY CONSTRUCTION (round 7, orchestrator ruling,
    after the verifier refuted 0b89d2148): the pre-(f) step runs on the same
    evidence with its own state (_pre_f_staged_step), and the credit below is
    a conjunction with it. Everything else here only narrows.

    One call (RM-740 (f), round 2 after a verifier refute): a reset / abort
    anywhere un-stages and denies credit, as before (f). A checkout / stash
    BEFORE this call's staging merge is ignored (`git checkout main && git
    merge --no-ff --no-commit x` is the common merger shape). One AFTER it (or
    anywhere, when no merge stages here) denies credit unless the success line
    is attributable: the call holds exactly ONE commit-creating command, after
    the merge and before every such drop, and exactly one commit line follows
    the staged line. A checkout / stash only ever narrows the credit, and
    every reset / abort denies it (deny-all).

    Which merge staged (s117 gap 2): each merge that stages prints one staged
    line, so the LAST merge is the stager only when every merge in the call
    printed one. With fewer lines a merge staged nothing - skipped by `||` or
    a failed `&&`, or already up to date - and the output cannot say which,
    so the FIRST merge is read as the stager and a drop after it is late.

    The step reads COMMAND with each quoted literal kept as a word
    (_step_command), so a quoted pathspec after `--` still reads as one."""
    pre_f_credit = _pre_f_staged_step(found, strip_command_noise(command), output)
    if len(command) > COMMAND_PARSE_MAX:
        # Fail closed (round 8): a command this long is not parsed, so it
        # backs no staged merge and clears one staged earlier (it may hold a
        # reset). The pre-(f) step above still ran, keeping its state exact.
        found["staged_merge"] = False
        return
    stripped = _step_command(command)
    if _merge_aborted(stripped):
        found["staged_merge"] = False
        return
    lines = _output_lines(output)
    staged_at, merge_at = -1, -1
    if _did_merge(stripped) and not _MERGE_BAD.search(output):
        staged = [i for i, line in enumerate(lines)
                  if line is not None and _MERGE_STAGED.match(line)]
        merges = [m.start() for m in _EV_GIT_MERGE.finditer(stripped)
                  if not _MERGE_NO_OP.search(m.group(1))]
        if staged:
            staged_at = staged[0]
        if staged and merges:
            merge_at = merges[-1] if len(staged) >= len(merges) else merges[0]
    if merge_at >= 0:
        found["staged_merge"] = True
    commit_lines = [line for line in lines[staged_at + 1:]
                    if line is not None and _COMMIT_LINE.match(line)]
    late = [at for at in _merge_switched(stripped) if at > merge_at]
    if late:
        makers = [m.start() for m in _EV_GIT_COMMIT_MAKER.finditer(stripped)]
        if not (len(makers) == 1 and merge_at < makers[0] < min(late)
                and len(commit_lines) == 1):
            found["staged_merge"] = False
            return
    if found["staged_merge"] and EV_COMMIT.search(stripped) and commit_lines:
        found["staged_merge"] = False
        if pre_f_credit:  # the conjunction: pre-(f) credits this same evidence
            found["merge"] = True
    elif late:
        found["staged_merge"] = False


def _new_subagent_evidence():
    # "staged_merge" / "pre_f_staged" are per-file pending state for
    # _staged_merge_step / _pre_f_staged_step only.
    return {"runs": [], "ci_runs": [], "edited": [], "ci": False, "commit": False,
            "merge": False, "push": None, "bypass": [], "staged_merge": False,
            "pre_f_staged": False}


def _tool_use_of(block):
    """(id, name, input) of a usable tool_use block, else None."""
    tid, name, data = block.get("id"), block.get("name"), block.get("input")
    if isinstance(tid, str) and isinstance(name, str) and isinstance(data, dict):
        return tid, name.lower(), data
    return None


def _scan_subagent_file(path, session_start=None):
    """Every evidence kind in ONE sub-agent transcript (see CLEARABLE). Results
    are taken in file order and paired to their tool_use by id; a junk row or
    block is skipped on its own and never voids the file."""
    found = _new_subagent_evidence()
    uses, cwds, runs, deferred = {}, {}, [], []
    with Path(path).open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if "tool_" not in line:
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(row, dict):
                continue
            for block in _blocks(row):
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use":
                    use = _tool_use_of(block)
                    if use and use[0] not in uses:
                        uses[use[0]] = use
                        cwd = row.get("cwd")
                        cwds[use[0]] = cwd if isinstance(cwd, str) else None
                elif block.get("type") == "tool_result":
                    tid = block.get("tool_use_id")
                    use = uses.pop(tid, None) if isinstance(tid, str) else None
                    cwd = cwds.pop(tid, None) if isinstance(tid, str) else None
                    text = _tool_text(block.get("content"))
                    errored = block.get("is_error") is True
                    # A bypass counts only once its call is SEEN to have run:
                    # noted at RESULT time, never for a refused call.
                    if use and not _refused(row, text, errored):
                        _note_bypass(found, use, cwd)
                    _absorb_result(found, runs, deferred, use, text, errored, session_start)
    for run in runs:
        run.pop("_room", None)
        if run["ci"]:
            if any(EV_SUMMARY_LINE.search(line) and EV_PASSED.search(line)
                   for line in run["output"].splitlines()):
                found["ci_runs"].append({"cmd": run["cmd"], "output": run["output"]})
        elif EV_VACUOUS.search(run["output"]):
            # A vacuous / INTERNALERROR run never credits, even when it printed
            # a count on the way down - in the main thread the same output
            # scores vacuous_run (RM-490). Round-4 verifier, 2026-10-08.
            continue
        elif EV_PASSED.search(run["output"]) or EV_NODE_PASS.search(run["output"]):
            found["runs"].append({"cmd": run["cmd"], "output": run["output"]})
    return found


def _note_bypass(found, use, cwd=None):
    tid, name, data = use
    command = data.get("command")
    if name in ("bash", "powershell") and isinstance(command, str) and _has_bypass(command):
        found["bypass"].append((command, cwd, tid))


# subagent_hook_bypass SCOPE (operator, 2026-10-09). Measured on session
# e4ff80f0: a nested verifier's `git -c core.hooksPath=... commit --no-verify`
# in a THROWAWAY scratch repo was reported on every Stop, although the kit
# GITLOCK PreToolUse hook REFUSED the call - it never ran - and the repo was not
# RC. The finding now needs BOTH:
#   (1) the call EXECUTED: its tool_result is not a refusal. Refusal shapes, all
#       measured in this project's transcripts: a row carrying
#       `toolDenialKind` or `permissionDecision.decision == "reject"`, or an
#       is_error result opening with a PreToolUse hook error, a
#       `<tool_use_error>`, the worktree-isolation refusal, or a permission
#       denial. An unpaired call (no result yet) has not been seen to run.
#   (2) its git statement targets RC: the directory it runs in - the row's
#       `cwd` (else the Stop payload's cwd), then each `cd` / `Set-Location`
#       before it, then `git -C` / `--git-dir` / `--work-tree` - resolves to
#       RC's git common dir (the main checkout or any of its worktrees).
#       FAIL CLOSED: a target this parser cannot place (an unset variable, a
#       command substitution, a POSIX-root path) still counts.
_REFUSAL = re.compile(
    r"\s*(?:Error:\s*)?(?:PreToolUse:\w+ hook (?:error|denied)\b"
    r"|<tool_use_error>"
    r"|This agent is isolated in the worktree\b"
    r"|Permission to use \S+ (?:has been|was) denied"
    r"|The user doesn't want to (?:proceed|take this action))")


def _refused(row, text, errored):
    """True when this tool_result row says the call was refused, not run."""
    if row.get("toolDenialKind"):
        return True
    decision = row.get("permissionDecision")
    if isinstance(decision, dict) and decision.get("decision") == "reject":
        return True
    return errored and bool(_REFUSAL.match(text))


_UNSET = "\x00unset\x00"
_STATEMENT_BREAK = re.compile(r"&&|\|\||[;\n|]|(?<![<>&])&(?![>&])")
_VAR_REF = re.compile(r"'[^']*'|\$\{(\w+)\}|\$(?:env:)?(\w+)", re.IGNORECASE)
_TOKEN = re.compile(r"""(?:'[^']*'|"[^"]*"|[^\s'"])+""")
_QUOTE_PART = re.compile(r"""'([^']*)'|"([^"]*)\"""")
_BASH_ASSIGN = re.compile(r"([A-Za-z_]\w*)=(.*)", re.DOTALL)
# S144-Q-305: a bash PREFIX assignment may append (`r+=x sudo $C` runs
# `sudo $C` with r appended to in its environment).
_BASH_PREFIX_ASSIGN = re.compile(r"([A-Za-z_]\w*)\+?=(.*)", re.DOTALL)


def _prefix_assign(word):
    """S144-Q-305: the _BASH_ASSIGN-shaped match of WORD read as a bash
    PREFIX assignment, `NAME=VALUE` or `NAME+=VALUE`, or None. Group 1 is
    the name, group 2 the value. One predicate for every place that
    strips or reads such a word in front of a command: _unwrap_lead,
    _prefix_unwrapped (`time`, and sudo past a `--`) and
    _sets_git_location (S144-Q-309: env's and sudo's own words are
    _env_assign's and _sudo_assign's). It reads no mode contextvar
    (_lexical_memo helpers reach it), so the walk before S144-Q-305 is
    _BASH_PREFIX_ASSIGN set to _BASH_ASSIGN. An assignment-only STATEMENT
    is _assigned's, which still records `=` only (an append to a variable
    is another root)."""
    return _BASH_PREFIX_ASSIGN.fullmatch(word)


# S144-Q-309: `env` and `sudo` read their assignment words with their own
# grammar, wider than bash's NAME+?=. GNU env 8.32 takes ANY word holding
# `=` (measured with Git Bash: `env 'a b=1' cmd`, `env 1a=1 cmd`, `env =x
# cmd` and `env -- =x cmd` all run cmd). sudo 1.9 (src/parse_args.c
# `is_envar`) takes a word holding `=` that does not start with `/` or
# `=`, and reads such words between its options until a `--` (`sudo a=1
# -u root cmd`). Group 1 is the name, group 2 the value. The walk before
# S144-Q-309 is both set to _BASH_PREFIX_ASSIGN and _SUDO_INTERLEAVE False.
_ENV_ASSIGN = re.compile(r"([^=]*)=(.*)", re.DOTALL)
_SUDO_ASSIGN = re.compile(r"([^/=][^=]*)=(.*)", re.DOTALL)
_SUDO_INTERLEAVE = True


def _env_assign(word):
    """S144-Q-309: WORD read as a GNU `env` assignment word (_ENV_ASSIGN),
    or None. Reads no mode contextvar (_lexical_memo helpers reach it)."""
    return _ENV_ASSIGN.fullmatch(word)


def _sudo_assign(word):
    """S144-Q-309: WORD read as a sudo environment word (_SUDO_ASSIGN), or
    None. Reads no mode contextvar (_lexical_memo helpers reach it)."""
    return _SUDO_ASSIGN.fullmatch(word)


_PS_ASSIGN = re.compile(r"\$(?:env:)?(\w+)(?:=(.*))?", re.DOTALL | re.IGNORECASE)
_CD_WORDS = frozenset({"cd", "chdir", "pushd", "set-location", "sl", "push-location"})
_GIT_PATH_OPTS = frozenset({"-C", "--git-dir", "--work-tree"})
_GIT_VALUE_OPTS = frozenset({"-c", "--namespace", "--config-env", "--exec-path"})
_MSYS_DRIVE = re.compile(r"/([A-Za-z])(?=/|$)")
_WIN_ABS = re.compile(r"[A-Za-z]:[\\/]|[\\/]{2}")


def _native_path(raw):
    """An MSYS drive path (`/e/x`) as its Windows form (`E:/x`); else RAW."""
    match = _MSYS_DRIVE.match(raw)
    if not match:
        return raw
    return match.group(1).upper() + ":" + (raw[match.end():] or "/")


_WINDOWS = os.name == "nt"


def _host_path(raw):
    """RAW as this host reads it: MSYS drive paths are Windows-only (on a POSIX
    host - CI - `/e/x` is an ordinary absolute path)."""
    return _native_path(raw) if _WINDOWS else raw


def _expand(text, variables):
    """TEXT with `$NAME` / `${NAME}` / `$env:NAME` replaced from VARIABLES (an
    unknown name becomes _UNSET); single-quoted spans are left alone."""
    def sub(match):
        name = match.group(1) or match.group(2)
        if name is None:
            return match.group(0)
        # S144-Q-327: read through a `declare -n` reference (_nameref).
        return _nameref_get(variables, name.lower())
    # S144-Q-368: a `$@` / `$*` as the positions a call bound.
    text = _func_all_text(text, variables)
    # S144-Q-329: a scoped reference too (`$global:F`, _var_ref).
    # S144-Q-385: and a bare `${!NAME}` under _INDIRECT_EXPAND (_ref_sub).
    return _ref_sub(sub, text, variables)


def _tokens(text):
    """Whitespace-split words with their quote characters removed."""
    return [_QUOTE_PART.sub(lambda m: m.group(1) if m.group(1) is not None else m.group(2),
                            token)
            for token in _TOKEN.findall(text)]


# S144-Q-316: whether _assigned reads the PowerShell assignments whose
# operator is glued to ONE side only as their spaced twins (`$F = '-n'`,
# `$F += 'n'`) are read: `$F= '-n'` (the value is the NEXT word),
# `$F ='-n'` and `$F +='n'` (the value is glued to the operator); one
# value word recorded, more than one _UNSET. All measured with
# powershell.exe 5.1. True reads them; False never (the walk before
# S144-Q-316, which held "" for `$F= '-n'` and read no assignment in the
# other two); while _bypass_targets computes the answer before S144-Q-316
# it holds a list instead: the old reading is kept, and "ps-spaced" is
# appended when the new one would have applied. The value REPLACES what
# the walk held before, which can change an old answer, so both readers
# keep the walk without it: a top-level _has_bypass is the walk without
# the reading OR the walk with it, and _bypass_targets keeps the answer
# without it as its prefix.
_PS_SPACED_ASSIGN = contextvars.ContextVar("stop_claim_gate_ps_spaced_assign",
                                           default=True)
# S144-Q-316: a cheap precheck for a command that may hold such a statement
# (only a command holding one can read differently under _PS_SPACED_ASSIGN).
_PS_SPACED_ASSIGN_HINT = re.compile(r"\$(?:env:)?\w+(?:=\s|\s+\+?=[^\s=])",
                                    re.IGNORECASE)


def _ps_spaced_on():
    """S144-Q-316: True when _PS_SPACED_ASSIGN reads a one-side-glued
    PowerShell assignment; a recording run notes that it would have."""
    mode = _PS_SPACED_ASSIGN.get()
    if mode is True:
        return True
    if mode is not False:
        mode.append("ps-spaced")
    return False


def _ps_spaced_value(words, old):
    """S144-Q-316: the value _assigned records for a PowerShell statement
    `$NAME= VALUE...` (its _tokens WORDS, the first `$NAME=`), as
    _PS_SPACED_ASSIGN says; OLD is the value read before S144-Q-316."""
    if not _ps_spaced_on():
        return old
    return words[1] if len(words) == 2 else _UNSET


def _ps_glued_value(statement, words, op):
    """S144-Q-316: the value of a PowerShell statement `$NAME OPVALUE...`
    (STATEMENT raw, WORDS its _tokens words with an `export` dropped, OP
    "=" or "+="): WORDS[1] opens with an UNQUOTED OP glued to a value
    (`$F ='-n'`); one value word, more than one _UNSET. None when WORDS[1]
    is no such word (`=` alone is the spaced form; `==` is no operator).
    Reads no mode contextvar."""
    if len(words) < 2:
        return None
    raw = _TOKEN.findall(statement)
    raw = raw[len(raw) - len(words):]
    token = raw[1]
    if (not token.startswith(op) or len(token) == len(op)
            or token[len(op)] == "="):
        return None
    return words[1][len(op):] if len(words) == 2 else _UNSET


# S144-Q-332: whether a bash assignment value holding a command
# substitution (`R=$(true)`, `` R=`true` ``, `R="$(true)"`) is held with
# each substitution span read as unknown (_UNSET), so `R=$(true); $R bash
# -c 'git -C <rc> commit -n'` reads `$R` as the empty word bash removes
# (S144-Q-320) - Git Bash runs the script - instead of the text
# `$(true)`. Unknown is read as empty, so a substitution whose output is
# a word over-counts (`R=$(echo a=b); $R bash -c ...`), fail closed. True
# reads it; False never (the walk before S144-Q-332). It is the OUTERMOST
# layer of both readers, so it needs no recording run (as S144-Q-331's
# _LOCAL_ASSIGN). The value REPLACES the one the walk held, so a
# top-level _has_bypass of a command _sub_value_hint names is the walk
# without the reading OR the walk with it, and _bypass_targets keeps the
# answer without it as its prefix. S144-Q-346: the same mode holds a
# PowerShell subexpression value unknown (`$R=$(true); bash $R -c
# '...'`: PowerShell drops a `$null` argument), measured with
# powershell.exe 5.1 (_ps_substituted_value); False reads neither.
# S144-Q-364: and a PowerShell value word that runs a command (`$R=true`,
# `$R=(true)`: _ps_runs_command), measured the same way.
_SUB_VALUE = contextvars.ContextVar("stop_claim_gate_sub_value",
                                    default=True)


def _opens_substitution(text):
    """S144-Q-332: True when TEXT may open a command substitution (`$(`
    or a backtick): a cheap precheck for _substitution_marks. Pure."""
    return "$(" in text or "`" in text


# S144-Q-332: a name a word may assign (`NAME=`, `NAME+=`).
_SUB_VALUE_NAME = re.compile(r"(?<![\w$])([A-Za-z_]\w*)\+?=")
# S144-Q-332: a name a command reads (`$NAME`, `${NAME`).
_SUB_VALUE_REF = re.compile(r"\$\{?([A-Za-z_]\w*)")
# S144-Q-346: a PowerShell name assigned a value word that opens a
# subexpression (`$R=$(`, `$R = @(`, `$env:R+="$(`).
_PS_SUB_VALUE_NAME = re.compile(r"\$(?:env:)?(\w+)[ \t]*\+?=[ \t]*\"?[$@]\(",
                                re.IGNORECASE)
# S144-Q-346: a PowerShell reference (`$R`, `${R}`, `$env:R`); group 2
# is set when it is an assignment target (`$R=`, `$R +=`).
_PS_SUB_VALUE_REF = re.compile(r"\$\{?(?:env:)?(\w+)\}?([ \t]*\+?=(?!=))?",
                               re.IGNORECASE)
# S144-Q-364: a PowerShell name (group 1) assigned a value word (group 2,
# up to a blank or a statement break) that _ps_runs_command reads.
_PS_RUN_VALUE_NAME = re.compile(r"\$(?:env:)?(\w+)[ \t]*\+?=[ \t]*([^\s;|&]*)",
                                re.IGNORECASE)


def _sub_value_hint(command):
    """S144-Q-332: True when COMMAND may hold an assignment word whose
    _TOKEN word opens a command substitution and reads that name
    (`$NAME`, `${NAME`): only such a command can read differently under
    _SUB_VALUE, since a held value is only read through a reference. One
    pass over the words, so a long or deep command stays linear.
    S144-Q-346: or a PowerShell assignment whose value word opens a
    subexpression (_PS_SUB_VALUE_NAME) of a name a later word reads
    (_PS_SUB_VALUE_REF, not as an assignment target). S144-Q-364: or one
    whose value word runs a command (_PS_RUN_VALUE_NAME, _ps_runs_command).
    Pure."""
    if "=" not in command:
        return False
    ps_names = {match.group(1).lower()
                for match in _PS_RUN_VALUE_NAME.finditer(command)
                if _ps_runs_command(match.group(2))}
    if _ps_opens_substitution(command):
        ps_names.update(name.lower()
                        for name in _PS_SUB_VALUE_NAME.findall(command))
    if ps_names and any(
            match.group(2) is None
            and match.group(1).lower() in ps_names
            for match in _PS_SUB_VALUE_REF.finditer(command)):
        return True
    if not _opens_substitution(command):
        return False
    names = set()
    for token in _TOKEN.findall(command):
        if "=" in token and _opens_substitution(token):
            names.update(name.lower()
                         for name in _SUB_VALUE_NAME.findall(token))
    if not names:
        return False
    return not names.isdisjoint(
        name.lower() for name in _SUB_VALUE_REF.findall(command))


def _substitution_end(value, j):
    """S144-Q-332: the index just past the command substitution that
    opens at VALUE[J] (`$(` or a backtick), or len(VALUE) when VALUE does
    not close it. A `$(` closes at its matching `)`, past single-quoted
    text and escapes; a backtick at the next unescaped backtick. Pure."""
    if value[j] == "`":
        k = j + 1
        while k < len(value):
            if value[k] == "\\":
                k += 2
                continue
            if value[k] == "`":
                return k + 1
            k += 1
        return len(value)
    depth = 0
    k = j + 1
    while k < len(value):
        ch = value[k]
        if ch == "\\":
            k += 2
            continue
        if ch == "'":
            close = value.find("'", k + 1)
            if close < 0:
                return len(value)
            k = close + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if not depth:
                return k + 1
        k += 1
    return len(value)


def _substituted_value(token):
    """S144-Q-332: the value of the raw assignment word TOKEN (quotes in
    place, its `NAME=` or `NAME+=` head included) with its quotes removed
    as _tokens removes them and each command substitution outside single
    quotes (`$(...)`, a backtick one) replaced by _UNSET, one not closed
    in TOKEN running to its end; None when TOKEN holds none. An escaped
    `\\$(` or backtick opens none, and neither does an arithmetic
    `$((...))` (a number, never empty). Pure."""
    value = token.partition("=")[2]
    out = []
    found = False
    single = double = False
    j = 0
    while j < len(value):
        ch = value[j]
        if single:
            if ch == "'":
                single = False
            else:
                out.append(ch)
        elif ch == "\\":
            # _tokens keeps a backslash and the character after it.
            out.append(value[j:j + 2])
            j += 2
            continue
        elif ch == "'" and not double:
            single = True
        elif ch == '"':
            double = not double
        elif ch == "`" or (value.startswith("$(", j)
                           and not value.startswith("$((", j)):
            out.append(_UNSET)
            found = True
            j = _substitution_end(value, j)
            continue
        else:
            out.append(ch)
        j += 1
    return "".join(out) if found else None


def _ps_opens_substitution(text: str) -> bool:
    """Return whether TEXT may open a PowerShell subexpression.

    S144-Q-346: `$(` or `@(`, a cheap precheck for _ps_substituted_value.
    Pure.
    """
    return "$(" in text or "@(" in text


def _ps_subexpression_end(value: str, j: int) -> int:
    """Return the index just past the subexpression opened at VALUE[J].

    S144-Q-346: VALUE[J] is the `(` of a PowerShell subexpression; it
    closes at its matching `)`, past quoted text and backtick escapes, or
    runs to len(VALUE) when VALUE does not close it. Pure.
    """
    depth = 0
    k = j
    while k < len(value):
        ch = value[k]
        if ch == "`":
            k += 2
            continue
        if ch in "'\"":
            close = value.find(ch, k + 1)
            if close < 0:
                return len(value)
            k = close + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if not depth:
                return k + 1
        k += 1
    return len(value)


def _ps_substituted_value(value: str) -> "str | None":
    """Return VALUE with each PowerShell subexpression held unknown.

    S144-Q-346: VALUE is a raw PowerShell assignment value (quotes in
    place, no `$NAME=` head). Its quotes are removed as _tokens removes
    them and each subexpression is replaced by _UNSET (its output is
    unknown: PowerShell drops a `$null` argument), one not closed in VALUE
    running to its end; None when VALUE holds none. A subexpression is
    `$(...)` outside single quotes (`$((...))` too: PowerShell has no
    bash arithmetic) or `@(...)` outside quotes (text inside double
    quotes); a backtick escapes the character after it, so `` `$( ``
    opens none, and a backtick never opens one (it is no substitution).
    Pure.
    """
    out = []
    found = False
    single = double = False
    j = 0
    while j < len(value):
        ch = value[j]
        if single:
            if ch == "'":
                single = False
            else:
                out.append(ch)
        elif ch == "`":
            # _tokens keeps a backtick and the character after it.
            out.append(value[j:j + 2])
            j += 2
            continue
        elif ch == "'" and not double:
            single = True
        elif ch == '"':
            double = not double
        elif value.startswith("$(", j) or (
                not double and value.startswith("@(", j)):
            out.append(_UNSET)
            found = True
            j = _ps_subexpression_end(value, j + 1)
            continue
        else:
            out.append(ch)
        j += 1
    return "".join(out) if found else None


# S144-Q-364: a Windows PowerShell 5.1 number literal (an optional sign,
# decimal or 0x hex, an exponent, one `l` / `d` type suffix, one kb..pb
# multiplier), measured with powershell.exe 5.1: `5`, `0x1l`, `1.5e3kb`,
# `-.5` are values; `5x`, `0x`, `1e`, `5ld`, `1kb2` run a command.
_PS_NUMBER = re.compile(
    r"[+-]?(?:0x[0-9a-f]+l?|(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?[ld]?)"
    r"(?:[kmgtp]b)?", re.IGNORECASE)
# S144-Q-364: the first characters of a PowerShell value word that is no
# command (a quoted string, a reference, `@(` / `@{`, a type, a script
# block, an array, a comment) or that the walk keeps as written: a sign
# (`-n`, `+x`; the walk already counts each measured shape through its
# option reading, and holding one unknown only adds a None).
_PS_VALUE_OPENERS = frozenset("'\"$@[{,#-+")


def _ps_runs_command(token: str) -> bool:
    """Return whether the PowerShell value word TOKEN runs a command.

    S144-Q-364: TOKEN is the raw _TOKEN value word of an assignment
    (quotes in place, no `$NAME=` head). PowerShell reads an assignment
    value as a pipeline, so a bareword (one opening with none of
    _PS_VALUE_OPENERS that is no _PS_NUMBER) runs a command, and so does
    a parenthesized pipeline (`(true)`: `(` is no opener and no number);
    the variable holds the output, `$null` when it prints nothing or is
    not found. Pure.
    """
    if not token:
        return False
    return (token[0] not in _PS_VALUE_OPENERS
            and _PS_NUMBER.fullmatch(token) is None)


# S144-Q-365: the body of a PowerShell pipeline that outputs one literal
# string: one quoted string holding no `$`, backtick or quote character
# (group 1 single-quoted, group 2 double-quoted), blanks around it.
_PS_LITERAL_BODY = re.compile(
    r"""[ \t]*(?:'([^'"$`]*)'|"([^'"$`]*)")[ \t]*""")


def _ps_literal_value(text: str) -> "str | None":
    """Return the string the PowerShell value TEXT outputs, or None.

    S144-Q-365: TEXT is the raw value of an assignment (quotes in place,
    no `$NAME=` head, blanks around it removed). It is read when it is ONE
    subexpression `$(...)` or `@(...)`, one parenthesized pipeline
    `(...)`, or one double-quoted `"$(...)"`, whose body is one quoted
    string (_PS_LITERAL_BODY): PowerShell 5.1 passes what its quoted twin
    (`'-n'`) passes, measured. A list, two statements, a nested pipeline,
    a glued word, an expandable or escaped body is None (unknown). The
    body is one quoted string with blanks around it, so the `)` that ends
    TEXT is the one that closes its opener (no _ps_subexpression_end
    walk). Pure.
    """
    inner = text
    if text.startswith('"$(') and text.endswith('"'):
        inner = text[1:-1]
    lead = next((lead for lead in ("$(", "@(", "(")
                 if inner.startswith(lead)), None)
    if lead is None or not inner.endswith(")"):
        return None
    match = _PS_LITERAL_BODY.fullmatch(inner[len(lead):-1])
    if match is None:
        return None
    return match.group(1) if match.group(1) is not None else match.group(2)


def _ps_literal_rest(statement: str, end: int, token: str) -> "str | None":
    """Return the literal string a PowerShell assignment value outputs.

    S144-Q-365: TOKEN is the value part of the _TOKEN word of STATEMENT
    that ends at END (`$F=$('-n')`, `$F = $( '-n' )`, `$F=('-n')`); the
    value is the raw text from TOKEN to the end of STATEMENT, read by
    _ps_literal_value, or None. An empty TOKEN (a glued `$F= ...`) is
    S144-Q-316's to read: None. The walk hands _assigned a _bare
    statement, whose trailing `)` closers are stripped (`$F=$('-n'`), so
    the one that closes the value is put back; a value with no `)` in the
    source is a parse error there (nothing runs), read the same: an
    over-count, fail closed. Pure.
    """
    if not token:
        return None
    rest = statement[end - len(token):].strip()
    literal = _ps_literal_value(rest)
    return literal if literal is not None else _ps_literal_value(rest + ")")


def _ps_sub_value(statement: str, words: list, value: str,
                  where: tuple) -> str:
    """Return VALUE with its subexpressions held unknown under _SUB_VALUE.

    S144-Q-346: VALUE is what _assigned or _append_reads reads for the
    PowerShell assignment STATEMENT (WORDS its _tokens words, an `export`
    dropped) whose value is the raw _TOKEN word WHERE[0] (past its first
    `=` when WHERE[1] is True); it comes back with each subexpression held
    unknown (_ps_substituted_value), or unchanged with the mode off, with
    none, or as an _UNSET of more than one value word. S144-Q-364: a value
    word that runs a command (_ps_runs_command) comes back _UNSET whole.
    S144-Q-365: a value whose whole raw text, from that word to the end of
    STATEMENT, is one literal pipeline (_ps_literal_value) comes back as
    the string it outputs, as its quoted twin reads.
    """
    if _SUB_VALUE.get() is not True:
        return value
    spans = list(_TOKEN.finditer(statement))
    spans = spans[len(spans) - len(words):]
    index, glued = where
    if index >= len(spans):
        return value
    token = spans[index].group(0)
    if glued:
        token = token.partition("=")[2]
    literal = _ps_literal_rest(statement, spans[index].end(), token)
    if literal is not None or value == _UNSET:
        return value if literal is None else literal
    if _ps_runs_command(token):
        # S144-Q-364: a command's output is unknown, as a subexpression's.
        return _UNSET
    if not _ps_opens_substitution(token):
        return value
    substituted = _ps_substituted_value(token)
    return value if substituted is None else substituted


def _assigned(statement, variables):
    """Record a statement that only assigns shell variables; True if it did."""
    # S144-Q-353: a PowerShell list or chain assignment (`$F, $G = '-n',
    # 'x'`, `$F = $G = '-n'`), each target recorded; any other statement
    # as before (_assigned_one).
    # S144-Q-371: first, one whose reading holds a PowerShell array.
    return ((_PS_ARRAY_VALUE.get() is True
             and _ps_array_assigned(statement, variables))
            or (_PS_MULTI_ASSIGN.get() is True
                and _ps_multi_assigned(statement, variables))
            or _assigned_one(statement, variables))


def _assigned_one(statement: str, variables: dict) -> bool:
    """Record a one-target assignment statement; True if it did.

    _assigned before S144-Q-353: a statement that only assigns shell
    variables, one target per assignment.
    """
    # S144-Q-367: a `$(REF)` PowerShell reads as its reference is read as
    # `${NAME}` first (`$C="$($G)t"`), as the walk's own words are.
    statement = _ps_sub_ref_text(statement, variables)
    if _PS_SCOPED_ASSIGN.get() is True:
        # S144-Q-329: a scoped, braced or typed PowerShell target
        # (`$global:F='-n'`, `${F}='-n'`, `[string]$F='-n'`), read as its
        # plain `$F` twin is; one that is no assignment reads as before,
        # and so does one whose value runs a command (`$global:out = git
        # ...`): the walk before S144-Q-329 read it as a command and walks
        # its body (S144-Q-141), and recording it would only add the
        # plain twin's fail-closed None.
        scoped = _ps_scoped_statement(statement)
        if (scoped is not None and _assignment_command(scoped) is None
                and _assigned(scoped, variables)):
            return True
    words = _tokens(statement)
    if words and words[0] == "export":
        words = words[1:]
    if not words:
        return False
    ps = _PS_ASSIGN.fullmatch(words[0])
    if ps and (ps.group(2) is not None or (len(words) >= 2 and words[1] == "=")):
        value = ps.group(2) if ps.group(2) is not None else (
            words[2] if len(words) == 3 else _UNSET)
        # S144-Q-346: a subexpression's output is unknown (the value
        # word: glued, the next one, or the third).
        where = (0, True) if ps.group(2) is not None else (2, False)
        if ps.group(2) == "" and len(words) >= 2:
            # S144-Q-316: `$F= '-n'`, the value in the next word.
            value = _ps_spaced_value(words, value)
            where = (1, False) if value == words[1] else where
        value = _ps_sub_value(statement, words, value, where)
        variables[ps.group(1).lower()] = _expand(value, variables)
        _held_kind(variables, ps.group(1).lower(), powershell=True)
        return True
    if ps and ps.group(2) is None:
        # S144-Q-316: `$F ='-n'`, the value glued to the `=`.
        glued = _ps_glued_value(statement, words, "=")
        if glued is not None and _ps_spaced_on():
            # S144-Q-346: likewise.
            glued = _ps_sub_value(statement, words, glued, (1, True))
            variables[ps.group(1).lower()] = _expand(glued, variables)
            _held_kind(variables, ps.group(1).lower(), powershell=True)
            return True
    pairs = [_BASH_ASSIGN.fullmatch(word) for word in words]
    if not all(pairs):
        if _append_reads(statement, words):
            # S144-Q-308's reading owns it, in every _APPEND_ASSIGN mode.
            return _assigned_append(statement, words, variables)
        # S144-Q-315: a bash declaration builtin (`declare C=...`).
        return _declare_assigned(statement, variables)
    raw = marks = None
    if _SUB_VALUE.get() is True and _opens_substitution(statement):
        # S144-Q-332: a substitution's output is unknown; a word inside
        # one an earlier word opened is its text, not an assignment.
        raw = _TOKEN.findall(statement)
        raw = raw[len(raw) - len(words):]
        marks = _substitution_marks(raw)
    for i, pair in enumerate(pairs):
        if marks is not None and marks[i] == "inside":
            continue
        value = pair.group(2)
        if marks is not None and marks[i] == "opens":
            value = _substituted_value(raw[i])
            if value is None:
                value = pair.group(2)
        held = _expand(value, variables)
        # S144-Q-327: an assignment through a reference sets its target;
        # S144-Q-349: one to a bare reference aims it instead.
        name = _nameref_written(variables, pair.group(1).lower(), held)
        if not name:
            continue
        variables[name] = held
        _held_kind(variables, name, powershell=False)
    return True


# S144-Q-308: whether _assigned also records a statement that APPENDS to a
# variable (bash `C+=' -n'`, PowerShell `$C += ' -n'`), so the value the
# walk holds is the one the shell runs (`C='git -C <rc> commit'; C+='
# -n'; $C`). True records it; False never (the walk before S144-Q-308);
# while _bypass_targets computes the answer before S144-Q-308 it holds a
# list instead: nothing is recorded, and "append" is appended when an
# append would have been. An append can CHANGE an old value (`C+=x` turns
# `-n` into `-nx`), so both readers keep the walk without it: a top-level
# _has_bypass is the walk without appends OR the walk with them, and
# _bypass_targets keeps the answer without them as its prefix.
_APPEND_ASSIGN = contextvars.ContextVar("stop_claim_gate_append_assign",
                                        default=True)
# S144-Q-308: a bash assignment word, plain (group 2 empty) or append.
_BASH_APPEND = re.compile(r"([A-Za-z_]\w*)(\+?)=(.*)", re.DOTALL)
_BASH_APPEND_HEAD = re.compile(r"[A-Za-z_]\w*\+?=")
# S144-Q-308: a PowerShell variable word, `$NAME` or `$NAME+=VALUE`.
_PS_APPEND = re.compile(r"\$(?:env:)?(\w+)(\+=(.*))?",
                        re.DOTALL | re.IGNORECASE)


def _append_reads(statement, words):
    """S144-Q-308: the assignments of STATEMENT (its _tokens WORDS, an
    `export` dropped) when it is an assignment-only statement holding an
    append, as (name, value, append, powershell) tuples in order, else
    None. Bash: every word NAME=VALUE or NAME+=VALUE with its name
    unquoted (one is an append: _assigned has found a word that is no
    NAME=VALUE), none an array append (`C+=(b)` leaves `$C`, element 0, as it
    was: measured). PowerShell: `$NAME += VALUE`, `$NAME+= VALUE` or
    `$NAME+=VALUE`, a value of more than one word unknown (_UNSET), as
    _assigned reads `$NAME = a b`."""
    ps = _PS_APPEND.fullmatch(words[0])
    if ps and ps.group(2) is not None:
        value = ps.group(3)
        where = (0, True)
        if len(words) == 2 and value == "":
            value = words[1]
            where = (1, False)
        elif len(words) != 1:
            value = _UNSET
        # S144-Q-346: a subexpression's output is unknown, as in _assigned.
        value = _ps_sub_value(statement, words, value, where)
        return [(ps.group(1).lower(), value, True, True)]
    if ps and len(words) >= 2 and words[1] == "+=":
        value = words[2] if len(words) == 3 else _UNSET
        value = _ps_sub_value(statement, words, value, (2, False))
        return [(ps.group(1).lower(), value, True, True)]
    if ps and ps.group(2) is None:
        # S144-Q-316: `$F +='n'`, the value glued to the `+=`.
        glued = _ps_glued_value(statement, words, "+=")
        if glued is not None and _ps_spaced_on():
            glued = _ps_sub_value(statement, words, glued, (1, True))
            return [(ps.group(1).lower(), glued, True, True)]
    raw = _TOKEN.findall(statement)
    raw = raw[len(raw) - len(words):]
    # S144-Q-332: a substitution's output is unknown, as in _assigned.
    marks = (_substitution_marks(raw) if _SUB_VALUE.get() is True
             and _opens_substitution(statement) else None)
    found = []
    for i, (word, token) in enumerate(zip(words, raw)):
        match = _BASH_APPEND.fullmatch(word)
        # A quoted or escaped name is a command word (`'C+= -n'`).
        if not match or not _BASH_APPEND_HEAD.match(token):
            return None
        append = bool(match.group(2))
        if append and token.partition("=")[2].startswith("("):
            return None
        value = match.group(3)
        if marks is not None and marks[i] == "inside":
            continue
        if marks is not None and marks[i] == "opens":
            substituted = _substituted_value(token)
            if substituted is not None:
                value = substituted
        found.append((match.group(1).lower(), value, append, False))
    return found


def _assigned_append(statement, words, variables):
    """S144-Q-308: _assigned for a statement _append_reads reads: record each
    assignment in order (an append adds to the value held, "" for a name
    the walk has not recorded, as bash and PowerShell read an unset one)
    and return True, as _APPEND_ASSIGN says."""
    found = _append_reads(statement, words)
    if not found:
        return False
    mode = _APPEND_ASSIGN.get()
    if mode is not True:
        if mode is not False:
            mode.append("append")
        return False
    for written, value, append, powershell in found:
        held = _expand(value, variables)
        # S144-Q-327: a bash append through a reference adds to its
        # target (PowerShell has no reference); S144-Q-349: one to a bare
        # reference aims it instead.
        name = (written if powershell
                else _nameref_written(variables, written, held))
        if not name:
            continue
        variables[name] = (variables.get(name, "") + held) if append else held
        _held_kind(variables, name, powershell=powershell)
    return True


# S144-Q-317: whether the walks also record an assignment-only statement
# behind leading bash heads (_keyword_assign_rest), so the value the walk
# holds is the one bash runs (`if true; then C='git -C <rc> commit -n';
# fi; $C`). True records it; False never (the walk before S144-Q-317);
# while _bypass_targets computes the answer before S144-Q-317 it holds a
# list instead: nothing is recorded, and "keyword" is appended when one
# would have been. A branch that may not run is read as if it ran (fail
# closed), and its value can REPLACE a counted one (`C=<git>; if false;
# then C=true; fi; $C`), so both readers keep the walk without it: a
# top-level _has_bypass is the walk without the reading OR the walk with
# it, and _bypass_targets keeps the answer without it as its prefix.
_KEYWORD_ASSIGN = contextvars.ContextVar("stop_claim_gate_keyword_assign",
                                         default=True)
# S144-Q-317: the bash keyword words a statement's assignments run behind
# in the current shell (measured with Git Bash: `then`, `else`, `do`,
# `if`, `elif`, `while`, `until`, `!` and a `{` group). Exact, unquoted
# words: bash reads keywords case-sensitively, and `'then'` names a
# command. A `(` subshell is left out: bash keeps nothing it assigns.
_KEYWORD_ASSIGN_HEADS = frozenset({"then", "do", "else", "elif", "if",
                                   "while", "until", "!", "{"})
# S144-Q-317: a cheap precheck for a command that may hold such a head
# (only a command holding one can read differently under _KEYWORD_ASSIGN).
_KEYWORD_ASSIGN_HINT = re.compile(
    r"(?<![\w-])(?:then|do|else|elif|if|while|until|time)(?![\w-])|[!{)]")


def _keyword_assign_rest(statement):
    """S144-Q-317: the text of STATEMENT (a _bare statement) past its
    leading bash heads - _KEYWORD_ASSIGN_HEADS words, `time` heads
    (_time_heads_end) and a case arm's pattern (_case_arm_end, read only
    where _case_arm_is_syntax says the close is bash's) - or None when it
    opens with none, or holds nothing past them. Read on the RAW tokens,
    so a quoted keyword (`'then'`) or arm close (`'x)'`) is no head.
    Pure."""
    return _keyword_assign_split(statement)[0]


def _keyword_assign_split(statement):
    """_keyword_assign_rest(STATEMENT) and, S144-Q-326, whether one of the
    heads it strips opens a body bash may not run (_BRANCH_HEADS, or a
    case arm's pattern): (rest, conditional). Pure."""
    found = list(_TOKEN.finditer(statement))
    raw = [match.group(0) for match in found]
    i = 0
    conditional = False
    while i < len(raw):
        if raw[i] in _KEYWORD_ASSIGN_HEADS:
            conditional = conditional or raw[i] in _BRANCH_HEADS
            i += 1
            continue
        step = _time_heads_end(raw[i:])
        if not step:
            arm = _case_arm_end(raw[i:])
            if arm and _case_arm_is_syntax(raw[i:], arm, arm, None,
                                           raw[i:]):
                step = arm
                conditional = True
        if not step:
            break
        i += step
    if not i or i >= len(raw):
        return None, False
    return statement[found[i].start():], conditional


# S144-Q-372: whether _keyword_assigned also reads a statement past a
# plain `(` subshell opener behind bash keyword heads (`if true; then (
# C='git -C <rc> commit -n'; $C ); fi`): S144-Q-317 leaves `(` out of
# _KEYWORD_ASSIGN_HEADS (bash keeps nothing a subshell assigns for the
# statements AFTER it), so `then ( C=...` was read as `( C=...`, which is
# no assignment, and the held command the subshell's own later statement
# runs was missed. Measured with Git Bash 5.2.37: bash runs it behind
# `then`, `do`, `else`, `elif`, `if`, `while`, `until`, `!`, `{`, `time`,
# a case arm and a second `(`, in any order, `local` inside a function
# body; it runs nothing once the `(` closes in the statement that assigns
# (`if true; then ( C=<git> ); fi; $C`). The heads _keyword_assign_split
# strips and plain `(` openers are stripped in any order, at least one
# `(` (a function head is S144-Q-354's reader, _func_paren_rest), and the
# statement is read only when its RAW text leaves that `(` open, as
# S144-Q-354 does. The value stays held after the subshell closes
# (over-counts, fail closed: S144-Q-355). A call replays nothing behind
# it (_func_replay passes no raw text). True reads it; False never (the
# walk before S144-Q-372). It is the OUTERMOST layer of both readers, so
# it needs no recording run. Such a value can REPLACE a counted one (`if
# true; then C=<git>; fi; { ( C=true\n); }; $C`, which bash runs), so a
# top-level _has_bypass of a command _keyword_paren_hint names is the walk
# without the reading OR the walk with it, and _bypass_targets keeps the
# answer without it as its prefix.
_KEYWORD_PAREN = contextvars.ContextVar("stop_claim_gate_keyword_paren",
                                        default=True)
# S144-Q-372: a keyword head word, a `!` or `{`, a case arm's `)` (after
# a word character, so a `NAME() (` subshell body head, S144-Q-340's, is
# none), or a `(` and a blank, then a plain `(` (not an arithmetic `((`)
# not opening with a `$` word (_keyword_paren_split reads none, and a
# PowerShell `if ($x ...` condition is no subshell).
_KEYWORD_PAREN_HINT = re.compile(
    r"(?:(?<![\w-])(?:then|do|else|elif|if|while|until|time)[ \t]+"
    r"|[!{][ \t]*|(?<=[^\s(])\)[ \t]*|\([ \t]+)\((?!\()(?![ \t]*\$)")


def _keyword_paren_hint(command: str) -> bool:
    """Return whether COMMAND may hold a `(` behind a keyword head.

    S144-Q-372: only such a command, holding an `=`, reads differently
    under _KEYWORD_PAREN. Pure.
    """
    return "=" in command and _KEYWORD_PAREN_HINT.search(command) is not None


def _keyword_paren_split(statement: str,
                         raw: "str | None") -> "tuple[str | None, bool]":
    """Return STATEMENT past keyword heads and a plain `(` (S144-Q-372).

    STATEMENT is a _bare statement and RAW its text before _bare (None
    from a call replay). The heads _keyword_assign_split strips and plain
    `(` openers (_SUB_OPEN: not `((`, not `( )`), in any order, with at
    least one `(` stripped, and whether a stripped head opens a body bash
    may not run (as _keyword_assign_split says): (rest, conditional). (None,
    False) with _KEYWORD_PAREN not True, no RAW, no `(` stripped, nothing
    past it, a body opening with a `$` word (as _func_paren_rest), or a
    `(` that closes in this statement (_paren_balance of the text past
    the strip plus what _bare dropped from RAW's end leaves a `)`
    unmatched), whose values no later statement sees. Pure.
    """
    if _KEYWORD_PAREN.get() is not True or raw is None:
        return None, False
    text, parens, conditional = statement, 0, False
    while True:
        paren = _SUB_OPEN.match(text)
        if paren is not None:
            text, parens = text[paren.end():], parens + 1
            continue
        rest, maybe = _keyword_assign_split(text)
        if rest is None or rest == text:
            break
        text, conditional = rest, conditional or maybe
    if not parens or not text or text.startswith("$"):
        return None, False
    start = raw.find(statement)
    tail = raw[start + len(statement):] if start >= 0 else ""
    if _paren_balance(text + tail)[1]:
        return None, False
    return text, conditional


def _keyword_assigned(statement, variables, raw: "str | None" = None):
    """S144-Q-317: record the assignments of STATEMENT past its leading
    bash heads (_keyword_assign_rest) as _assigned reads them, as
    _KEYWORD_ASSIGN says; True when it recorded one. Called only for a
    statement _assigned did not record. S144-Q-372: RAW is the
    statement's text before _bare (None from a call replay), so a plain
    `(` behind the heads is read first (_keyword_paren_split)."""
    rest, conditional = _keyword_paren_split(statement, raw)
    if rest is None:
        rest, conditional = _keyword_assign_split(statement)
    mode = _KEYWORD_ASSIGN.get()
    if rest is None or mode is False:
        return False
    branch = _BRANCH_FINAL.get()
    if (isinstance(branch, str) and conditional and rest != branch
            and _keyword_assign_names(rest) & _keyword_assign_names(branch)):
        # S144-Q-326: another alternative's body, not run on this walk.
        return False
    if mode is True and not isinstance(branch, list):
        return _assigned(rest, variables)
    copy = dict(variables)
    # S144-Q-315: a declaration holding a substitution records and
    # returns False (_declare_assigned), so a changed copy counts too.
    found = _assigned(rest, copy)
    changed = found or copy != variables
    if changed and isinstance(branch, list):
        branch.append((rest, conditional))
    if mode is True:
        variables.clear()
        variables.update(copy)
        return found
    if changed:
        mode.append("keyword")
    return False


# S144-Q-326: whether a top-level walk also reads each alternative branch
# as the one that ran. The walk holds one value per name and the last
# assignment wins, so `if c; then C=<rc git>; else C=<other git>; fi; $C`
# held only the else value and `case x in x) C=<rc git>;; *) C=true;;
# esac; $C` held only `true`, though bash runs the first branch there
# (measured with Git Bash). True (the default) lets the top-level readers
# walk the command once more per recorded keyword-head assignment (a
# _keyword_assign_rest text): a str names that FINAL assignment, and
# every OTHER one behind a head that opens a body bash may not run
# (`then`, `else`, `elif`, `do`, a case arm: _keyword_assign_split) that
# sets one of the same names is skipped, as if its body did not run. An
# assignment no head makes conditional (`{`, `!`, `time`, `if C=..`,
# `while C=..`) and a plain one are never skipped: bash always runs
# them. False never (the walk before S144-Q-326); a list records the
# (rest, conditional) pairs the walk records and skips nothing.
_BRANCH_FINAL = contextvars.ContextVar("stop_claim_gate_branch_final",
                                       default=True)
# S144-Q-326: the keyword heads that open a body bash may not run.
_BRANCH_HEADS = frozenset({"then", "else", "elif", "do"})
# S144-Q-326: at most this many alternative walks per top-level reader
# (each is a whole walk); a command with more alternatives is read for
# the first ones only.
_BRANCH_FINAL_MAX = 16


def _keyword_assign_names(rest):
    """S144-Q-326: the variable names the assignment-only text REST (a
    _keyword_assign_rest result) sets, as _assigned records them."""
    copy = {}
    _assigned(rest, copy)
    return frozenset(name for name in copy
                     if name not in {_PS_HELD, _PS_ARRAY})


def _branch_final_alternatives(seen):
    """S144-Q-326: the distinct rest texts in SEEN (the (rest,
    conditional) pairs a _BRANCH_FINAL recording walk noted) that a walk
    reading each as FINAL can read differently: those sharing a name with
    another, conditional, one. At most _BRANCH_FINAL_MAX, in walk
    order."""
    pairs = list(dict.fromkeys(seen))
    named = [(rest, conditional, _keyword_assign_names(rest))
             for rest, conditional in pairs]
    found = []
    for rest, _conditional, names in named:
        if rest in found:
            continue
        if any(other != rest and maybe and names & other_names
               for other, maybe, other_names in named):
            found.append(rest)
            if len(found) >= _BRANCH_FINAL_MAX:
                break
    return found


# S144-Q-318: whether the walks also record an assignment-only statement
# glued to a bash function head (_func_assign_rest), so the value the walk
# holds is the one bash runs (`f(){ C='git -C <rc> commit -n'; }; f;
# $C`). The body is read where it is DEFINED, as the walk already reads
# the body's later statements (`f(){ D=1; C=...; }`): an uncalled body
# is read as if it ran (fail closed). True records it; False never (the
# walk before S144-Q-318); while _bypass_targets computes the answer
# before S144-Q-318 it holds a list instead: nothing is recorded, and
# "func" is appended when one would have been. Such a value can REPLACE a
# counted one (`C=<git>; f(){ C=true; }; f; $C`), so both readers keep
# the walk without it: a top-level _has_bypass is the walk without the
# reading OR the walk with it, and _bypass_targets keeps the answer
# without it as its prefix.
_FUNC_ASSIGN = contextvars.ContextVar("stop_claim_gate_func_assign",
                                      default=True)
# S144-Q-318: a bash function name: an unquoted, unescaped word with no
# shell metacharacter, `$`, `=` or brace (Git Bash 5.2 runs `a-b(){` and
# `a.b(){`; refuses `'f'(){` and `\f(){` as no valid identifier).
_FUNC_NAME = r"[^\s'\"\\$`(){}<>|&;=]+"
# S144-Q-318: a function head at the start of a _bare statement, its `{`
# and the blank after it (measured with Git Bash 5.2: `f(){`, `f() {`,
# `f ( ) {`, `function f {`, `function f() {`, `function f(){`, tabs for
# blanks; `function f{` and `f(){C=` are syntax errors, and `Function`
# names a command). Group 1 is a `function NAME` head's name, group 2 a
# `NAME()` head's.
_FUNC_HEAD = re.compile(
    r"(?:function[ \t]+(" + _FUNC_NAME + r")(?:[ \t]+|[ \t]*\([ \t]*\)"
    r"[ \t]*)|(" + _FUNC_NAME + r")[ \t]*\([ \t]*\)[ \t]*)\{[ \t]+(?=\S)")
# S144-Q-318: words bash refuses as a `NAME()` head's name (`then(){` is a
# syntax error, measured); a `function NAME` head takes them (`function
# then {` defines `then`).
_FUNC_RESERVED = frozenset({"if", "then", "else", "elif", "fi", "case",
                            "esac", "for", "select", "while", "until", "do",
                            "done", "in", "function", "time", "!", "[[",
                            "]]", "coproc"})
# S144-Q-318: a cheap precheck for a command that may hold a function head
# (only a command holding one can read differently under _FUNC_ASSIGN).
_FUNC_ASSIGN_HINT = re.compile(r"\([ \t]*\)|(?<![\w-])function(?![\w-])")


def _func_assign_rest(statement):
    """S144-Q-318: the text of STATEMENT (a _bare statement) past a
    leading bash function head and its `{` (_FUNC_HEAD), or None when it
    opens with none or holds nothing past it. A `NAME()` head named by a
    reserved word (_FUNC_RESERVED) is none, and so is a body that opens
    with a `$` word: PowerShell keeps a function's assignment in the
    function's scope (`function f { $C = "x" }; f; "[$C]"` prints `[]`,
    powershell.exe 5.1), and bash reads no `$NAME=` as an assignment.
    Heads may nest and mix: function heads and the bash heads
    _keyword_assign_rest strips are stripped in any order, so
    `then f(){ C=x`, `time f(){ C=x`, `f(){ { C=x` and `f(){ g(){ C=x`
    all read `C=x` (Git Bash 5.2 sets C once each is called); at least
    one function head is required. Pure."""
    rest = _func_head_rest(statement)
    if rest is None or rest.startswith("$"):
        return None
    return rest


def _func_head_rest(statement: str) -> "str | None":
    """Return STATEMENT past its function and keyword heads (S144-Q-341).

    The strip _func_assign_rest reads (S144-Q-318), before it refuses a
    body opening with a `$` word: the text of STATEMENT (a _bare
    statement) past its leading bash function heads (_FUNC_HEAD, under
    _FUNC_SUBSHELL also _FUNC_SUB_HEAD; a `NAME()` head never named by a
    reserved word) and keyword heads (_keyword_assign_rest), in any
    order. None when it opens with no function head. Pure.
    """
    if not _FUNC_ASSIGN_HINT.search(statement):
        return None
    # S144-Q-340: a subshell body's head (_FUNC_SUB_HEAD) too, as
    # _FUNC_SUBSHELL says.
    sub = _FUNC_SUBSHELL.get() is True
    text, found = statement, False
    while True:
        match = _FUNC_HEAD.match(text)
        if match is None and sub:
            match = _FUNC_SUB_HEAD.match(text)
        if match is not None and match.group(2) not in _FUNC_RESERVED:
            text, found = text[match.end():], True
            continue
        rest = _keyword_assign_rest(text)
        if rest is None or rest == text:
            break
        text = rest
    return text if found else None


def _func_assigned(statement, variables, raw: "str | None" = None):
    """S144-Q-318: record the assignments of STATEMENT past its function
    and keyword heads (_func_assign_rest) as _assigned reads them, as
    _FUNC_ASSIGN says; True when it recorded one. Called only for a
    statement neither _assigned nor _keyword_assigned recorded.
    S144-Q-354: RAW is the statement's text before _bare (None from a
    call replay), so a plain `(` behind a head is read (_func_rest)."""
    mode = _FUNC_ASSIGN.get()
    if mode is False:
        return False
    # S144-Q-339: a global-, script- or env-scoped PowerShell body opening
    # is read first (_ps_func_scoped_rest), as _FUNC_PS_SCOPED says.
    rest = (_ps_func_scoped_rest(statement)
            if _FUNC_PS_SCOPED.get() is True else None)
    if rest is None:
        rest = _func_rest(statement, raw)
        if rest is None:
            return False
        if (_PS_SCOPED_ASSIGN.get() is True
                and _ps_scoped_statement(rest) is not None):
            # S144-Q-329: a typed PowerShell target (`function f {
            # [string]$F = '-n' }`) stays in the function's scope, as a
            # `$` one does (_func_assign_rest; measured: `$F` prints
            # empty after `f`).
            return False
    if mode is True:
        return _assigned(rest, variables)
    copy = dict(variables)
    # As for S144-Q-317: a declaration holding a substitution records and
    # returns False (_declare_assigned), so a changed copy counts too.
    if _assigned(rest, copy) or copy != variables:
        mode.append("func")
    return False


# S144-Q-339: whether _func_assigned also records a PowerShell function
# body that opens with a global-, script- or env-scoped assignment
# (`function f { $global:F = '-n' }; f; git -C <rc> commit $F`): such a
# target escapes the function's scope (powershell.exe 5.1 measured: git
# ran with `-n` for `$global:`, `$script:`, `$env:`, braced and typed
# forms, any case), while a plain, typed, `$local:`, `$private:` or
# `$variable:` one stays function-local. The body is read where it is
# DEFINED, as S144-Q-318 reads a bash body (an uncalled body is read as
# if it ran, fail closed). True reads it; False never (the walk before
# S144-Q-339). It is the OUTERMOST layer of both readers, so it needs no
# recording run. Such a value can REPLACE a counted one (`$F='-n';
# function f { $global:F='x' }; f; git -C <rc> commit $F` ran `commit
# x`), so a top-level _has_bypass of a command _func_ps_scoped_hint names
# is the walk without the reading OR the walk with it, and
# _bypass_targets keeps the answer without it as its prefix.
_FUNC_PS_SCOPED = contextvars.ContextVar("stop_claim_gate_func_ps_scoped",
                                         default=True)
# S144-Q-339: a PowerShell function or filter head at the start of a
# _bare statement, any case, with an optional parameter list, its `{` and
# any blanks after it (`function f {$x`, `Function f() {`, `filter f($k)
# {`, measured). A nested head is not read: PowerShell keeps a nested
# function local to its outer body (measured), so the outer head must be
# followed by the scoped target itself.
_PS_FUNC_HEAD = re.compile(
    r"(?:function|filter)[ \t]+" + _FUNC_NAME
    + r"[ \t]*(?:\([^()]*\)[ \t]*)?\{[ \t]*", re.IGNORECASE)
# S144-Q-339: _func_ps_scoped_hint's parts (_PS_FUNC_SCOPED_TARGET sits
# beside S144-Q-329's _PS_SCOPED_TARGET, after _PS_TYPE).
_PS_FUNC_HINT_HEAD = re.compile(r"(?<![\w-])(?:function|filter)(?![\w-])",
                                re.IGNORECASE)
_PS_FUNC_HINT_SCOPE = re.compile(r"\$\{?(?:global|script|env):",
                                 re.IGNORECASE)


def _func_ps_scoped_hint(command: str) -> bool:
    """Return whether COMMAND may hold a scoped PowerShell body (S144-Q-339)."""
    # Only such a command reads differently under _FUNC_PS_SCOPED.
    return bool(_PS_FUNC_HINT_HEAD.search(command)
                and _PS_FUNC_HINT_SCOPE.search(command))


def _ps_func_scoped_rest(statement: str) -> "str | None":
    """Return STATEMENT's scoped PowerShell body assignment (S144-Q-339).

    STATEMENT (a _bare statement) past a leading PowerShell function or
    filter head (_PS_FUNC_HEAD), when a global-, script- or env-scoped
    target opens the body (_PS_FUNC_SCOPED_TARGET), with a `}` closing
    the body dropped and the target rewritten as the plain `$NAME`
    (_ps_scoped_statement): `function f { [string]$global:F = '-n' }` ->
    `$F = '-n'`. None otherwise. Pure.

    S144-Q-352: under _FUNC_PS_BRACE the head may stand behind PowerShell
    brace heads (_ps_brace_lead), and the body is cut at its own `}`
    (_ps_body_cut): `if ($x) { function f { $global:F = '-n' } }` ->
    `$F = '-n'`.

    S144-Q-353: under _PS_MULTI_ASSIGN the scoped target may open a list
    (_PS_FUNC_SCOPED_LIST): `function f { $global:F, $global:G = '-n',
    'x' }` -> `$F, $global:G = '-n', 'x'`.

    S144-Q-370: under _FUNC_PS_BODY_BRACE the target may stand behind
    brace heads inside the body (_ps_brace_lead), and the body is then
    cut at the `}` closing the innermost block: `function f { if ($true)
    { $global:F = '-n' } }` -> `$F = '-n'`.
    """
    text = statement.strip()
    brace = _FUNC_PS_BRACE.get() is True
    if brace:
        text = _ps_brace_lead(text)
    match = _PS_FUNC_HEAD.match(text)
    if match is None:
        return None
    text = text[match.end():]
    if _FUNC_PS_BODY_BRACE.get() is True:
        lead = _ps_brace_lead(text)
        brace = brace or lead != text
        text = lead
    # S144-Q-353: under _PS_MULTI_ASSIGN a scoped target may open a list
    # (`function f { $global:F, $global:G = '-n', 'x' }`), which
    # _assigned then reads (_ps_multi_assigned).
    # S144-Q-371: under _PS_ARRAY_VALUE too a list opened by a local
    # target whose later target is scoped (`function f { $G, $global:F =
    # 'x', '-n' }`), returned as it is (_ps_multi_assigned reads it).
    later = (_PS_MULTI_ASSIGN.get() is True
             and _PS_ARRAY_VALUE.get() is True
             and _PS_FUNC_LATER_SCOPED.match(text) is not None)
    if _PS_FUNC_SCOPED_TARGET.match(text) is None and not later and (
            _PS_MULTI_ASSIGN.get() is not True
            or _PS_FUNC_SCOPED_LIST.match(text) is None):
        return None
    if brace:
        text = _ps_body_cut(text)
    text = text.rstrip()
    while text.endswith("}") and text.count("}") > text.count("{"):
        text = text[:-1].rstrip()
    scoped = _ps_scoped_statement(text)
    return text if scoped is None and later else scoped


# S144-Q-315: whether _assigned also records the assignments of a bash
# declaration builtin (`declare C='git -C <rc> commit -n'; $C`), so the
# value the walk holds is the one bash runs. True records them; False
# never (the walk before S144-Q-315); while _bypass_targets computes the
# answer before S144-Q-315 it holds a list instead: nothing is recorded,
# and "declare" is appended when one would have been. Such a value can
# REPLACE a counted one (`C=<git>; declare C=true; $C`), so both readers
# keep the walk without it: a top-level _has_bypass is the walk without
# the reading OR the walk with it, and _bypass_targets keeps the answer
# without it as its prefix.
_DECLARE_ASSIGN = contextvars.ContextVar("stop_claim_gate_declare_assign",
                                         default=True)
# S144-Q-315: each declaration builtin bash 5.2 sets a variable through,
# with the option letters it takes (any other letter refuses the whole
# command: measured `declare -q`, `readonly -x`, `export -x`). `local` is
# left out: bash refuses it outside a function ("can only be used in a
# function", measured); S144-Q-331 reads it inside a function body
# (_LOCAL_ASSIGN), with declare's letters.
_DECLARE_OPTIONS = {"declare": frozenset("aAfFgiIlnrtuxp"),
                    "typeset": frozenset("aAfFgiIlnrtuxp"),
                    "readonly": frozenset("aAfp"),
                    "export": frozenset("fnp")}
# S144-Q-338: whether declare / typeset (and a function-body `local`) also
# take the `c` (capitalize) letter bash 5.2 takes (`declare -c G=gIT`
# held `Git` and `$G -C <rc> commit -n` ran git, Git Bash 5.2.37
# measured; `readonly -c` / `export -c` are refused there). True takes
# it (_DECLARE_OPTIONS_CAPCASE); False refuses the whole command, as
# _DECLARE_OPTIONS did before S144-Q-338. Such a value can REPLACE a
# counted one (`F=--no-verify; declare -c F=x; git commit $F` ran
# `commit X`), so _has_bypass and _bypass_targets compute the answer with
# it off first and only add to it, and only for a command
# _declare_capcase_hint names.
_DECLARE_CAPCASE = contextvars.ContextVar("stop_claim_gate_declare_capcase",
                                          default=True)
_DECLARE_OPTIONS_CAPCASE = {
    **_DECLARE_OPTIONS,
    "declare": _DECLARE_OPTIONS["declare"] | {"c"},
    "typeset": _DECLARE_OPTIONS["typeset"] | {"c"}}
# S144-Q-338: _declare_capcase_hint's parts, read with quotes and
# backslashes removed (`declare '-c'`, `\declare -c` run it).
_CAPCASE_QUOTES = re.compile(r"""[\\'"]""")
_CAPCASE_BUILTIN = re.compile(
    r"(?<![\w-])(?:declare|typeset|local)(?![\w-])")
_CAPCASE_OPTION = re.compile(r"(?<![\w-])[-+][A-Za-z]*c")


def _declare_options() -> dict:
    """Return the letters each declaration builtin takes (S144-Q-338)."""
    if _DECLARE_CAPCASE.get() is True:
        return _DECLARE_OPTIONS_CAPCASE
    return _DECLARE_OPTIONS


def _declare_capcase_hint(command: str) -> bool:
    """Return whether COMMAND may hold a `c` declaration (S144-Q-338)."""
    # Only such a command reads differently under _DECLARE_CAPCASE.
    plain = _CAPCASE_QUOTES.sub("", command)
    return bool(_CAPCASE_BUILTIN.search(plain)
                and _CAPCASE_OPTION.search(plain))


# S144-Q-315: a cheap precheck for a command that may hold one (only such
# a command can read differently under _DECLARE_ASSIGN).
_DECLARE_ASSIGN_HINT = re.compile(
    r"(?<![\w-])(?:declare|typeset|readonly|export)(?![\w-])")
_SH_NAME = re.compile(r"[A-Za-z_]\w*")
# S144-Q-327: whether a `declare -n D=C` reference is read at USE (True:
# recorded in the walk's variables under _NAMEREF, every read and bash
# write resolved through it, _nameref), so a target set after the
# declaration is the one bash runs (`declare -n D=C; C='git -C <rc>
# commit -n'; $D`). False reads it at the declaration (the walk before
# S144-Q-327, _declare_value); while _bypass_targets computes the answer
# before S144-Q-327 it holds a list instead: no reference is recorded,
# and "nameref" is appended where one would have been. A live read can
# REPLACE a counted value (`C=<git>; declare -n D=C; C=true; $D`), so
# both readers keep the walk without it, as for S144-Q-315.
_NAMEREF_LIVE = contextvars.ContextVar("stop_claim_gate_nameref_live",
                                       default=True)
# S144-Q-327: the references, kept in VARIABLES under a key no `$NAME`
# can spell (as _PS_HELD): a sorted tuple of (name, target) pairs, so a
# _seed stays hashable and a dict(variables) copy shares nothing mutable.
_NAMEREF = "\x00nameref\x00"
# S144-Q-327: the longest chain followed; a longer one reads as circular.
_NAMEREF_DEPTH = 16
# S144-Q-349: the value _declare_reads gives a bare `-n` operand (`declare
# -n D`: a reference with no target yet, which its first write aims); no
# operand can spell it. Such a reference is kept in _NAMEREF with an empty
# target.
_NAMEREF_BARE = "\x00bare\x00"
# S144-Q-327: only declare / typeset take `-n` as a reference
# (`export -n` unexports; readonly takes no `n`).
_NAMEREF_HINT = re.compile(r"(?<![\w-])(?:declare|typeset)(?![\w-])")
# S144-Q-331: whether the walks also read a bash `local` declaration in a
# statement inside a function body (_func_frames) as `declare` is read
# (_declare_reads), so the value the walk holds is the one bash runs
# (`f(){ local C='git -C <rc> commit -n'; $C; }; f`; bash's help: "OPTION
# can be any option accepted by declare"). Outside a function body bash
# refuses `local` and sets nothing (measured), so it is never read there.
# A body's local stays held after the body closes, as a body `declare`
# (function-local in bash too) does: an over-count, fail closed. True
# reads it; False never (the walk before S144-Q-331). It is the OUTERMOST
# layer of both readers, so it needs no recording run (as S144-Q-329's
# _PS_SCOPED_ASSIGN). Such a value can REPLACE a counted one (`C=<git>;
# f(){ local C=true; }; f; $C`, which bash runs), so a top-level
# _has_bypass of a command _local_hint names is the walk without the
# reading OR the walk with it, and _bypass_targets keeps the answer
# without it as its prefix.
_LOCAL_ASSIGN = contextvars.ContextVar("stop_claim_gate_local_assign",
                                       default=True)
# S144-Q-331: True while the walk records the assignments of a statement
# inside a function body under _LOCAL_ASSIGN (_in_local_scope); read only
# by _declare_assigned.
_LOCAL_SCOPE = contextvars.ContextVar("stop_claim_gate_local_scope",
                                      default=False)
_LOCAL_HINT = re.compile(r"(?<![\w-])local(?![\w-])")
# S144-Q-331: a function head and its `{` at the start of a statement, the
# `{` followed by a blank or the end (`f()` then `{` on the next line is
# _FUNC_LONE then _GROUP_OPEN). Groups as _FUNC_HEAD's.
_FUNC_OPEN = re.compile(
    r"(?:function[ \t]+(" + _FUNC_NAME + r")(?:[ \t]+|[ \t]*\([ \t]*\)"
    r"[ \t]*)|(" + _FUNC_NAME + r")[ \t]*\([ \t]*\)[ \t]*)\{(?:[ \t]+|$)")
# S144-Q-331: a whole statement that is a function head with no `{` yet
# (measured: `f()` or `function f` on one line and `{` on the next defines
# f). Groups as _FUNC_HEAD's.
_FUNC_LONE = re.compile(
    r"(?:function[ \t]+(" + _FUNC_NAME + r")(?:[ \t]*\([ \t]*\))?|("
    + _FUNC_NAME + r")[ \t]*\([ \t]*\))[ \t]*")
# S144-Q-331: a `{` group opener at the start of a statement.
_GROUP_OPEN = re.compile(r"\{(?:[ \t]+|$)")
# S144-Q-331: a statement-leading `}` that closes a group or a body.
_BODY_CLOSE = re.compile(r"\}(?=[\s;&|)<>]|$)")
# S144-Q-331: the frame a lone function head leaves for the next `{`.
_HEAD_PENDING = "head"
# S144-Q-340: whether a bash function whose body is a `( ... )` subshell
# is read as a function body (`f() ( local C='git -C <rc> commit -n'; $C
# ); f`): _func_frames opens a frame for it (_SUB_BODY), so its `local`
# is read as S144-Q-331 reads a `{` body's, and _func_assign_rest strips
# its head (_FUNC_SUB_HEAD), so its head-glued assignment is read as
# S144-Q-318 reads a `{` body's. Measured with Git Bash 5.2.37: bash runs
# the held command for `f() (`, `f()(`, `f ( ) (`, `function f (`,
# `function f() (`, a lone head then `(`, and `local` outside a function
# (a plain `( ... )`, a statement after the body, an arithmetic `f()
# ((1))` body) sets nothing. The body is read where it is DEFINED (an
# uncalled body is read as if it ran) and its values stay held after it
# closes (`f() ( C=<git> ); f; $C` runs nothing): over-counts, fail
# closed, as for a `{` body. A call replays no subshell body (S144-Q-330:
# bash keeps nothing it assigns). True reads it; False never (the walk
# before S144-Q-340). It is the OUTERMOST layer of both readers, so it
# needs no recording run. Such a value can REPLACE a counted one
# (`C=<git>; f() ( C=true ); f; $C`, which bash runs), so a top-level
# _has_bypass of a command _func_subshell_hint names is the walk without
# the reading OR the walk with it, and _bypass_targets keeps the answer
# without it as its prefix.
_FUNC_SUBSHELL = contextvars.ContextVar("stop_claim_gate_func_subshell",
                                        default=True)
# S144-Q-340: a function head as _FUNC_OPEN reads it (groups as
# _FUNC_HEAD's), then a subshell body's `(` (not an arithmetic `((`, not
# the `( )` of a `function NAME ( )` head) and the blanks after it.
_FUNC_SUB_PAREN = r"\((?!\()(?![ \t]*\))[ \t]*"
_FUNC_SUB_OPEN = re.compile(
    r"(?:function[ \t]+(" + _FUNC_NAME + r")(?:[ \t]+|[ \t]*\([ \t]*\)"
    r"[ \t]*)|(" + _FUNC_NAME + r")[ \t]*\([ \t]*\)[ \t]*)" + _FUNC_SUB_PAREN)
# S144-Q-340: the same head with a word after it (as _FUNC_HEAD).
_FUNC_SUB_HEAD = re.compile(_FUNC_SUB_OPEN.pattern + r"(?=\S)")
# S144-Q-340: a subshell body's `(` after a lone head (_HEAD_PENDING).
_SUB_OPEN = re.compile(_FUNC_SUB_PAREN)
# S144-Q-340: a cheap precheck for a command that may hold a subshell
# body (`()` then `(`, or a `function` word).
_FUNC_SUB_HINT = re.compile(r"\([ \t]*\)\s*\((?!\()|(?<![\w-])function\s")
# S144-Q-340: the frame a subshell body opens (a function body), and the
# frame a plain `(` inside one opens (no function body of its own).
_SUB_BODY = "sub"
_SUB_PAREN = "paren"


def _func_subshell_hint(command: str) -> bool:
    """Return whether COMMAND may define a subshell body (S144-Q-340).

    Only such a command, holding an `=`, reads differently under
    _FUNC_SUBSHELL. Pure.
    """
    return bool("=" in command and _FUNC_SUB_HINT.search(command))


# S144-Q-354: whether _func_assigned also reads a statement past a plain
# `(` subshell opener behind a bash function head (`f(){ ( local C='git
# -C <rc> commit -n'; $C ); }; f`): S144-Q-318 and S144-Q-340 stripped
# the head only, so `( local C=...` was read, which is no assignment.
# Measured with Git Bash 5.2.37: bash runs the held command for each `{`
# or subshell head spelling, nested parens, `{`, `!` and `time` heads
# around them, and `local` options and leads; it runs nothing once the
# `(` closes in the statement that assigns (`f(){ ( local C=<git> ); $C;
# }; f`). A `(` is stripped only after a function head (heads, keyword
# heads and `(` in any order after it), and the statement is read only
# when its RAW text leaves that `(` open (_func_paren_rest). A plain
# assignment is read as a `local` is, and both stay held after the
# subshell closes (over-counts, fail closed, as S144-Q-340 decided; the
# walk models no subshell scope: S144-Q-355). A call replays nothing
# behind it (_func_replay passes no raw text). True reads it; False
# never (the walk before S144-Q-354). It is the OUTERMOST layer of both
# readers, so it needs no recording run. Such a value can REPLACE a
# counted one (`C=<git>; f(){ ( local C=true\n); }; f; $C`, which bash
# runs), so a top-level _has_bypass of a command _func_paren_hint names
# is the walk without the reading OR the walk with it, and
# _bypass_targets keeps the answer without it as its prefix.
_FUNC_PAREN = contextvars.ContextVar("stop_claim_gate_func_paren",
                                     default=True)
# S144-Q-354: a `{` or `!` head, a `(` and a blank, or a `NAME()` head's
# `()`, then a plain `(` (not an arithmetic `((`).
_FUNC_PAREN_HINT = re.compile(
    r"(?:[{!][ \t]*|\([ \t]+|\([ \t]*\)\s*)\((?!\()")


def _func_paren_hint(command: str) -> bool:
    """Return whether COMMAND may hold a `(` behind a head (S144-Q-354).

    Only such a command, holding an `=` and a function head hint
    (_FUNC_ASSIGN_HINT), reads differently under _FUNC_PAREN. Pure.
    """
    return bool("=" in command and _FUNC_ASSIGN_HINT.search(command)
                and _FUNC_PAREN_HINT.search(command))


def _func_paren_strip(statement: str) -> "tuple[str, int]":
    """Return STATEMENT past its heads and `(` openers (S144-Q-354).

    The heads _func_head_rest strips, in any order, and once a function
    head has been, a plain `(` too (_SUB_OPEN: not `((`, not `( )`);
    with the count of `(` stripped. Pure.
    """
    sub = _FUNC_SUBSHELL.get() is True
    text, found, parens = statement, False, 0
    while True:
        match = _FUNC_HEAD.match(text) or (
            _FUNC_SUB_HEAD.match(text) if sub else None)
        if match is not None and match.group(2) not in _FUNC_RESERVED:
            text, found = text[match.end():], True
            continue
        paren = _SUB_OPEN.match(text) if found else None
        if paren is not None:
            text, parens = text[paren.end():], parens + 1
            continue
        rest = _keyword_assign_rest(text)
        if rest is None or rest == text:
            return text, parens
        text = rest


def _func_paren_rest(statement: str, raw: "str | None") -> "str | None":
    """Return STATEMENT past a plain `(` behind its heads (S144-Q-354).

    STATEMENT is a _bare statement and RAW its text before _bare (None
    from a call replay). The text past its heads and at least one plain
    `(` (_func_paren_strip), or None: with _FUNC_PAREN not True, no RAW,
    no `(` stripped, nothing past it, a body opening with a `$` word (as
    _func_assign_rest), or a `(` that closes in this statement (the text
    past the strip plus what _bare dropped from RAW's end leaves a `)`
    unmatched: _paren_balance), whose values no later statement sees.
    Pure.
    """
    if _FUNC_PAREN.get() is not True or raw is None:
        return None
    text, parens = _func_paren_strip(statement)
    if not parens or not text or text.startswith("$"):
        return None
    start = raw.find(statement)
    tail = raw[start + len(statement):] if start >= 0 else ""
    if _paren_balance(text + tail)[1]:
        return None
    return text


def _func_rest(statement: str, raw: "str | None") -> "str | None":
    """Return the text _func_assigned reads past STATEMENT's heads.

    S144-Q-354: past a plain `(` behind them (_func_paren_rest) first,
    else S144-Q-318's (_func_assign_rest). Pure.
    """
    rest = _func_paren_rest(statement, raw)
    return _func_assign_rest(statement) if rest is None else rest


def _frames_inside(frames: list) -> bool:
    """Return whether FRAMES hold a function body (S144-Q-340).

    A `{` body's frame (True) or a subshell body's (_SUB_BODY). Pure.
    """
    return any(frame is True or frame == _SUB_BODY for frame in frames)


def _sub_open_rest(text: str, *, pending: bool) -> "str | None":
    """Return TEXT past a subshell body's head and `(` (S144-Q-340).

    A function head and its `(` (_FUNC_SUB_OPEN, a `NAME()` head never
    named by a reserved word), or a lone `(` when PENDING (a lone head
    came just before); None otherwise, and always while _FUNC_SUBSHELL is
    not True. Pure.
    """
    if _FUNC_SUBSHELL.get() is not True:
        return None
    match = _FUNC_SUB_OPEN.match(text)
    if match is not None and match.group(2) not in _FUNC_RESERVED:
        return text[match.end():]
    match = _SUB_OPEN.match(text) if pending else None
    return None if match is None else text[match.end():]


def _group_open(text: str, *, pending: bool) -> "tuple[object, str] | None":
    """Return the frame a leading group or subshell body opens, and the rest.

    For _func_frames: a `{` group opener (_GROUP_OPEN; its frame is
    PENDING, True when a lone head came just before: a function body) or,
    S144-Q-340, a subshell body (_sub_open_rest; frame _SUB_BODY), with
    TEXT past it; None when TEXT opens with neither. Pure.
    """
    match = _GROUP_OPEN.match(text)
    if match is not None:
        return pending, text[match.end():]
    rest = _sub_open_rest(text, pending=pending)
    return None if rest is None else (_SUB_BODY, rest)


def _paren_balance(text: str) -> "tuple[int, int]":
    """Return TEXT's unmatched `(` and `)` counts (S144-Q-340).

    Quoted text and a backslash's next character are skipped. A `(` a
    substitution opens (`$(`, `<(`) counts as a plain one does: the walk
    reads a split substitution's later pieces (`x=$(a; b)`), so its `)`
    closes it there. The `)` counted are those with no `(` before them
    in TEXT. Pure.
    """
    masked = _QUOTED.sub(lambda match: "x" * len(match.group(0)), text)
    opens = closes = i = 0
    while i < len(masked):
        char = masked[i]
        if char == "\\":
            i += 2
            continue
        if char == "(":
            opens += 1
        elif char == ")":
            if opens:
                opens -= 1
            else:
                closes += 1
        i += 1
    return opens, closes


def _sub_parens(frames: list, text: str) -> None:
    """Close and open FRAMES by TEXT's parentheses (S144-Q-340).

    Only while a subshell body is open (_SUB_BODY in FRAMES): each `)`
    TEXT leaves unmatched (_paren_balance) closes the innermost frame
    when that is a subshell body or a plain `(` one, and each `(` it
    leaves open opens a plain one (_SUB_PAREN).
    """
    if _SUB_BODY not in frames:
        return
    opens, closes = _paren_balance(text)
    while closes and frames and frames[-1] in {_SUB_BODY, _SUB_PAREN}:
        frames.pop()
        closes -= 1
    frames.extend([_SUB_PAREN] * opens)


def _local_hint(command):
    """S144-Q-331: True when COMMAND may hold a `local` assignment inside
    a function body (only such a command can read differently under
    _LOCAL_ASSIGN). Pure."""
    return bool("=" in command and _LOCAL_HINT.search(command)
                and _FUNC_ASSIGN_HINT.search(command))


def _func_frames(frames, statement):
    """S144-Q-331: update FRAMES (a list the walk keeps per reading: True
    for a function body's `{`, False for a group's, _HEAD_PENDING last
    for a lone function head) for STATEMENT, the raw text of the walk's
    next statement, and return whether its text past its heads sits
    inside a function body. A statement-leading `}` closes the innermost
    frame; then function heads (_FUNC_OPEN, a `NAME()` head never named
    by a reserved word), `{` group openers (a function body when a lone
    head came just before: empty statements between keep it) and bash
    keyword heads (_keyword_assign_rest) are read in any order, each `{`
    opening a frame. S144-Q-340: under _FUNC_SUBSHELL a subshell body
    (`f() ( ... )`, or a `(` after a lone head: _group_open) opens a
    function-body frame too (_SUB_BODY), and once the verdict is taken
    the statement's own parentheses close and open frames inside one
    (_sub_parens)."""
    pending = bool(frames) and frames[-1] == _HEAD_PENDING
    if pending:
        frames.pop()
    text = statement.strip()
    if not text:
        if pending:
            frames.append(_HEAD_PENDING)
        return _frames_inside(frames)
    close = _BODY_CLOSE.match(text)
    if close is not None:
        if frames:
            frames.pop()
        text = text[close.end():].strip()
    while text:
        match = _FUNC_OPEN.match(text)
        if match is not None and match.group(2) not in _FUNC_RESERVED:
            frames.append(True)
            text, pending = text[match.end():], False
            continue
        opened = _group_open(text, pending=pending)
        if opened is not None:
            frames.append(opened[0])
            text, pending = opened[1], False
            continue
        rest = _keyword_assign_rest(text)
        if rest is None or rest == text:
            break
        text, pending = rest, False
    lone = _FUNC_LONE.fullmatch(text) if text else None
    if lone is not None and lone.group(2) not in _FUNC_RESERVED:
        frames.append(_HEAD_PENDING)
    inside = _frames_inside(frames)
    # S144-Q-340: a no-op with no subshell body open (always while
    # _FUNC_SUBSHELL is not True: none opens).
    _sub_parens(frames, text)
    return inside


def _in_local_scope(scope, func, *args):
    """S144-Q-331: FUNC(*ARGS) with _LOCAL_SCOPE True when SCOPE (the
    statement sits inside a function body, _func_frames), else as is."""
    if not scope:
        return func(*args)
    token = _LOCAL_SCOPE.set(True)
    try:
        return func(*args)
    finally:
        _LOCAL_SCOPE.reset(token)


# S144-Q-373: whether a substitution body that a statement inside a
# function body opens, and a statement break splits (S144-Q-283 (a),
# _split_bodies), is walked with the function-body `local` reading
# (_LOCAL_SCOPE), so `f(){ $(local C='git -C <rc> commit -n'; $C); }; f`
# counts. The split body is walked whole as a fresh walk whose frames
# start empty, so its `local` was read as outside any function (bash
# refuses it there) and its own later `$C` was missed. Measured with Git
# Bash 5.2.37: bash runs it for `$(`, backticks, `<(` and `>(`, in any
# word position, behind any function head and inside a body's groups;
# it runs nothing outside a function or after the function closed. The
# body is read in scope when the statement that opens it sits inside a
# function body (_func_frames' verdict); bodies are matched by text, so
# a twin opened outside one is read in scope too (an over-count, fail
# closed). The same root reaches every walk of a statement's bodies, so
# the raw walk's (_raw_words_bypass: a `"$(...)"` is no split body), the
# seeded (S144-Q-269) and the placed bodies are read in scope too. A
# launcher script such a body names inherits the scope: right for `eval`
# (the same shell), an over-count for `bash -c` (a new shell refuses
# `local`; fail closed, S144-Q-401). True reads it; False never (the
# walk before S144-Q-373). It is the OUTERMOST layer of both readers, so
# it needs no recording run. A `local` read can replace a value the body
# held, so a top-level _has_bypass of a command _sub_local_hint names is
# the walk without the reading OR the walk with it, and _bypass_targets
# keeps the answer without it as its prefix.
_SUB_LOCAL = contextvars.ContextVar("stop_claim_gate_sub_local",
                                    default=True)
# S144-Q-373: a substitution opener (`$(`, a backtick, `<(`, `>(`).
_SUB_LOCAL_OPEN = re.compile(r"\$\(|`|[<>]\(")


def _sub_local_hint(command: str) -> bool:
    """Return whether COMMAND may hold a `local` in a substitution body.

    S144-Q-373: only a COMMAND _local_hint names, with a `local` word
    past its first substitution opener, reads differently under
    _SUB_LOCAL. Linear in COMMAND. Pure.
    """
    if not _local_hint(command):
        return False
    opened = _SUB_LOCAL_OPEN.search(command)
    return (opened is not None
            and _LOCAL_HINT.search(command, opened.end()) is not None)


def _sub_local_scope(func: functools.partial, *, scoped: bool) -> object:
    """Return FUNC(), in local scope when SCOPED.

    S144-Q-373: _LOCAL_SCOPE is True for the call when SCOPED (the
    statement that opens the body FUNC walks sits inside a function body)
    and _SUB_LOCAL is True; otherwise FUNC runs as is.
    """
    if not scoped or _SUB_LOCAL.get() is not True:
        return func()
    token = _LOCAL_SCOPE.set(True)
    try:
        return func()
    finally:
        _LOCAL_SCOPE.reset(token)


# S144-Q-383: whether the call-time body text (S144-Q-342, _func_body_text:
# walked as a fresh command, seeded with the walk's values at the call and,
# S144-Q-361, the call's words bound to the positions) is walked with the
# function-body `local` reading (_LOCAL_SCOPE), as S144-Q-373 walks a
# substitution body a function body opens. Its frames start empty, so its
# `local` was read as outside any function (bash refuses it there) and
# `f(){ local C=$1; $C; }; f 'git -C <rc> commit -n'` was a MISS (fail
# open), while `f(){ local C; C=$1; $C; }` counted. Measured with Git Bash
# 5.2.37: bash runs the commit for a quoted value, options (`-r`, `-x`),
# two names, a later position, a value set after the definition, a
# subshell body and a nested body. Every statement of the text sits inside
# the called function (or one it calls, whose text is put in it), so each
# `local` there is read. The text's walk keeps its values to itself, so a
# `local` read there never reaches the caller. True reads it; False never
# (the walk before S144-Q-383). A `local` read can replace a value the body
# held (`C=<git>; f(){ local C=true; $C; }; f`, which bash does not run),
# so a top-level _has_bypass of a command _func_call_local_hint names is
# the walk without the reading OR the walk with it (the OUTERMOST layer,
# _has_bypass_call_local: that over-count stays counted, fail closed), and
# _bypass_targets keeps the answer without it as its prefix (the OUTERMOST
# layer, _bypass_targets_call_local). It moves _has_bypass, so the memo
# key reads it.
_FUNC_CALL_LOCAL = contextvars.ContextVar("stop_claim_gate_func_call_local",
                                          default=True)


def _func_call_local_hint(command: str) -> bool:
    """Return whether COMMAND may hold a `local` in a called body's text.

    S144-Q-383: only a COMMAND _local_hint names (a `local` word, an `=`
    and a bash function head; a call needs a head to define its body)
    reads differently under _FUNC_CALL_LOCAL. Pure.
    """
    return _local_hint(command)


def _call_local_scope(func: functools.partial, *, scoped: bool) -> object:
    """Return FUNC(), in local scope when SCOPED.

    S144-Q-383: _LOCAL_SCOPE is True for the call when SCOPED (FUNC walks
    a called body's text), _FUNC_CALL_LOCAL is True and so is
    S144-Q-331's _LOCAL_ASSIGN (with it off the walk reads no `local`
    anywhere, the answer before S144-Q-331 exactly); otherwise FUNC runs
    as is.
    """
    if (not scoped or _FUNC_CALL_LOCAL.get() is not True
            or _LOCAL_ASSIGN.get() is not True):
        return func()
    token = _LOCAL_SCOPE.set(True)
    try:
        return func()
    finally:
        _LOCAL_SCOPE.reset(token)


# S144-Q-437: whether a `local` behind a leading plain `(` that closes in
# the same statement (`( local C='git -C <rc> commit -n' )`, its RAW text:
# _paren_closed_here) is read as outside a function body, where bash
# refuses it, so nothing is held for a later statement. S144-Q-383's
# called-body walk reached `f(){ ( local C=<git> ); $C; }; f` that way
# (S144-Q-354 already refuses the head-glued statement), and S144-Q-331's
# reading reached a body statement leading with such a `(` (`f(){ D=1; (
# local C=<git> ); $C; }; f`): over-counts, since bash keeps nothing a
# subshell sets (measured with Git Bash 5.2.37: each runs nothing). Only
# a `local` is skipped: a plain assignment and a `declare` there stay
# held (over-counts, fail closed: the walk models no subshell scope,
# S144-Q-355). True skips; False never (the walk before S144-Q-437). It
# only removes counts, so it is no OR layer; it moves _has_bypass, so the
# memo key reads it.
_PAREN_LOCAL_CLOSED = contextvars.ContextVar(
    "stop_claim_gate_paren_local_closed", default=True)
# S144-Q-437: the one bare statement whose `local` _declare_assigned skips
# (None: none), so a walk nested inside it reads its own as before.
_PAREN_LOCAL_SKIP = contextvars.ContextVar("stop_claim_gate_paren_local_skip",
                                           default=None)


def _paren_closed_here(raw: str) -> bool:
    """Return whether RAW leads with a `(` that closes in it (S144-Q-437).

    A plain `(` (_SUB_OPEN: not `((`, not `( )`) after leading blanks,
    whose rest leaves a `)` unmatched (_paren_balance: quoted text and a
    backslash's next character skipped). Pure.
    """
    text = raw.lstrip()
    opened = _SUB_OPEN.match(text)
    return opened is not None and bool(_paren_balance(text[opened.end():])[1])


def _assigned_in_scope(statement: str, variables: dict, raw: str, *,
                       scope: bool) -> bool:
    """Return _assigned(STATEMENT, VARIABLES) in local scope when SCOPE.

    S144-Q-437: with _PAREN_LOCAL_CLOSED True and RAW (STATEMENT's text
    before _bare) leading with a `(` that closes in it, a `local` in
    STATEMENT is not read (_PAREN_LOCAL_SKIP names STATEMENT).
    """
    if (_PAREN_LOCAL_CLOSED.get() is not True
            or not _paren_closed_here(raw)):
        return _in_local_scope(scope, _assigned, statement, variables)
    token = _PAREN_LOCAL_SKIP.set(statement)
    try:
        return _in_local_scope(scope, _assigned, statement, variables)
    finally:
        _PAREN_LOCAL_SKIP.reset(token)


# S144-Q-330: whether the walks also replay, at a bash function call, the
# assignments of the `{ ... }` body it calls (_func_calls, _func_replay),
# so the value the walk holds is the one bash runs (`f(){ C='git -C <rc>
# commit -n'; }; C=x; f; $C`). The body is still read where it is
# defined (S144-Q-318: an uncalled body is read as if it ran); a call
# records its assignments again, in order, once the call statement is
# read. True replays; False never (the walk before S144-Q-330). It is
# the OUTERMOST layer of both readers, so it needs no recording run (as
# S144-Q-331's _LOCAL_ASSIGN). A replayed value can REPLACE a counted
# one (`f(){ D=1; C=true; }; C=<git>; f; $C`), so a top-level
# _has_bypass of a command _func_call_hint names is the walk without the
# replay OR the walk with it, and _bypass_targets keeps the answer
# without it as its prefix.
_FUNC_CALL = contextvars.ContextVar("stop_claim_gate_func_call",
                                    default=True)
# S144-Q-330: the deepest call chain replayed (a body calling a function
# whose body calls another ...); a deeper call replays nothing.
_FUNC_CALL_DEPTH = 8
# S144-Q-330: a redirection word (`>x`, `2>&1`, `&>x`, `{fd}>x`); group 1
# is its target, empty when the target is the next word (`> x`).
_CALL_REDIRECT = re.compile(
    r"(?:\d*|\{[A-Za-z_]\w*\})(?:&>>?|[<>]&|>>|>\||<<<|<<-?|<>|[<>])(.*)")
# S144-Q-330: the declaration builtins bash makes function-local inside a
# body unless given `-g` (measured: `f(){ declare C=x; }; C=y; f` keeps
# C=y); export and readonly set the global (measured).
_FUNC_LOCAL_DECLARE = re.compile(r"(?<![\w-])(?:declare|typeset|local)"
                                 r"(?![\w-])")


# S144-Q-351: whether _func_calls also closes a body at the trailing `}`
# of a statement (_func_trailing_closes), not only at a statement-leading
# one, and _past_heads also opens a frame at a PowerShell function or
# filter head _FUNC_OPEN does not take (_PS_FUNC_OPEN), so a one-statement
# PowerShell body is DEFINED and a call replays it (S144-Q-330) and walks
# it (S144-Q-342): `function f { $global:F='-n' }; $F='x'; f; git -C <rc>
# commit $F` ran `commit -n` (powershell.exe 5.1, measured). Bash closes
# no body there (`f(){ C=x }` is a syntax error, Git Bash 5.2.37), so the
# reading can drop a body bash keeps, and a replayed value can REPLACE a
# counted one: a top-level _has_bypass of a command _func_ps_close_hint
# names is the walk without the reading OR the walk with it, and
# _bypass_targets keeps the answer without it as its prefix (the
# OUTERMOST layer of both readers). True reads it; False never (the walk
# before S144-Q-351).
_FUNC_PS_CLOSE = contextvars.ContextVar("stop_claim_gate_func_ps_close",
                                        default=True)
# S144-Q-351: a PowerShell function or filter head at the start of a
# statement, any case, with an optional parameter list and a `{` glued or
# not (as S144-Q-339's _PS_FUNC_HEAD, measured); group 1 is its name.
_PS_FUNC_OPEN = re.compile(
    r"(?:function|filter)[ \t]+(" + _FUNC_NAME
    + r")[ \t]*(?:\([^()]*\)[ \t]*)?\{[ \t]*", re.IGNORECASE)
# S144-Q-351: a `}` that leads no statement (a word or a quote before it).
_PS_CLOSE_HINT = re.compile(r"[^\s;&|][ \t]*\}")


def _func_ps_close_hint(command: str) -> bool:
    """Return whether COMMAND may close a body at a trailing `}`."""
    # S144-Q-351: only such a command (a function head and a `}` leading
    # no statement) reads differently under _FUNC_PS_CLOSE.
    return bool(_PS_CLOSE_HINT.search(command)
                and (_FUNC_ASSIGN_HINT.search(command)
                     or _PS_FUNC_HINT_HEAD.search(command)))


# S144-Q-369: whether a call is also looked up case-insensitively among
# the functions a PowerShell `function` / `filter` keyword head (any case)
# named (_func_ps_case_name), for the call replay (S144-Q-330), the body
# walk (S144-Q-342), a call inside `( ... )` (S144-Q-357 (c)) and a
# substitution's walk (S144-Q-343, which is handed the names too; a call
# a called body's text holds is looked up by that walk, so
# _func_body_text keeps its exact lookup): PowerShell names are
# case-insensitive, so
# `function f { $global:F='-n' }; $F='x'; F; git -C <rc> commit $F` ran
# `commit -n` (powershell.exe 5.1, measured), and it keeps one function
# per case-folded name (a later head in another case replaces an earlier
# one, measured). A bash `f()` head stays exact (bash runs nothing for
# `f(){ ...; }; F`, Git Bash 5.2.37, measured); the keyword head is
# shared by bash, so the reading can over-count a bash text (fail
# closed). A replayed value can REPLACE a counted one, so a top-level
# _has_bypass of a command _func_ps_case_hint names is the walk without
# the reading OR the walk with it, and _bypass_targets keeps the answer
# without it as its prefix (the OUTERMOST layer of both readers). True
# reads it; False never (the walk before S144-Q-369).
_FUNC_PS_CASE = contextvars.ContextVar("stop_claim_gate_func_ps_case",
                                       default=True)
# S144-Q-369: a `function` / `filter` keyword head word and the name after
# it, any case; group 1 is the name (as _PS_FUNC_OPEN's, with no `{`).
_PS_CASE_HEAD = re.compile(
    r"(?<![\w-])(?:function|filter)[ \t]+(" + _FUNC_NAME + r")",
    re.IGNORECASE)
# S144-Q-369: a variable reference (`$F`, `$global:F`, `${F}`, `@F`), for
# _func_ps_case_hint: no call is spelled so.
_PS_CASE_REF = re.compile(r"[$@](?:\{[^}]*\}|[\w:?]+)")


def _func_ps_case_hint(command: str) -> bool:
    """Return whether COMMAND may call a keyword-headed function in another case.

    S144-Q-369: only such a command (a word, cut as _FUNC_SUB_WORD_CUT
    cuts one once each variable reference is removed, spelling a name a
    _PS_CASE_HEAD names in another case: `$F` is no call of `f`) reads
    differently under _FUNC_PS_CASE. Pure.
    """
    folded: dict = {}
    for match in _PS_CASE_HEAD.finditer(command):
        folded.setdefault(match.group(1).lower(), set()).add(match.group(1))
    if not folded:
        return False
    words = _FUNC_SUB_WORD_CUT.split(_PS_CASE_REF.sub(" ", command))
    return any(folded.get(word.lower(), {word}) - {word} for word in words)


def _func_ps_case_record(state: dict, text: str) -> None:
    """Record in STATE the keyword-headed names TEXT names (S144-Q-369).

    Under _FUNC_PS_CASE, each name a _PS_CASE_HEAD of TEXT (a stripped
    statement) names is moved to the end of STATE's "kw" (insertion
    order: the last head named comes last). Nothing is recorded with the
    mode off.
    """
    if _FUNC_PS_CASE.get() is not True:
        return
    heads = state.setdefault("kw", {})
    for match in _PS_CASE_HEAD.finditer(text):
        heads.pop(match.group(1), None)
        heads[match.group(1)] = True


def _func_ps_case_name(state: dict, name: "str | None") -> "str | None":
    """Return the defined name a call to NAME runs, as STATE reads it.

    S144-Q-369, as _FUNC_PS_CASE says: the defined body ("defs") whose
    keyword head (STATE's "kw", _func_ps_case_record) came last among
    the case variants of NAME, unless NAME is itself a body no keyword
    head named (a bash `f()` body, exact); NAME otherwise, and always
    with the mode off. Pure.
    """
    if name is None or _FUNC_PS_CASE.get() is not True:
        return name
    heads = state.get("kw", {})
    if name in state["defs"] and name not in heads:
        return name
    folded = name.lower()
    found = [head for head in heads
             if head.lower() == folded and head in state["defs"]]
    return found[-1] if found else name


def _func_head_hint(command: str) -> bool:
    """Return whether COMMAND may hold a function head _past_heads opens."""
    # A bash head (_FUNC_ASSIGN_HINT) or, under _FUNC_PS_CLOSE
    # (S144-Q-351), a PowerShell `function` / `filter` head in any case.
    return bool(_FUNC_ASSIGN_HINT.search(command)
                or (_FUNC_PS_CLOSE.get() is True
                    and _PS_FUNC_HINT_HEAD.search(command)))


def _func_trailing_closes(text: str) -> int:
    """Return how many frames the trailing `}`s of TEXT close."""
    # S144-Q-351: TEXT is a statement past its heads; read with quotes
    # masked, the `}`s it ends with (blanks between them), at most its net
    # unbalanced `}` count (`${F}` closes none).
    masked = _QUOTED.sub(lambda m: "x" * len(m.group(0)), text)
    run, rest = 0, masked.rstrip()
    while rest.endswith("}"):
        run += 1
        rest = rest[:-1].rstrip()
    return max(0, min(run, masked.count("}") - masked.count("{")))


def _func_strip_closes(text: str, closes: int) -> str:
    """Return TEXT without its last CLOSES `}`s (S144-Q-351). Pure."""
    text = text.rstrip()
    for _ in range(closes):
        text = text[:-1].rstrip()
    return text


def _func_close_split(statement: str, text: str) -> tuple:
    """Return STATEMENT, TEXT without their closing `}`s, and the count."""
    # S144-Q-351: TEXT is STATEMENT past its heads; nothing closes unless
    # _FUNC_PS_CLOSE is True (_func_trailing_closes).
    closes = (_func_trailing_closes(text)
              if _FUNC_PS_CLOSE.get() is True else 0)
    if not closes:
        return statement, text, 0
    return (_func_strip_closes(statement, closes),
            _func_strip_closes(text, closes), closes)


def _func_close_frames(state: dict, closes: int) -> None:
    """Close the innermost CLOSES frames of STATE (S144-Q-351)."""
    # A closed function body is DEFINED under its name, as a
    # statement-leading `}` defines it (_func_calls).
    frames = state["frames"]
    for _ in range(min(closes, len(frames))):
        _func_define(state, *frames.pop())


def _func_define(state: dict, kind: str, name: str, body: object) -> None:
    """Define in STATE the function a closed frame holds, if any.

    A `{` body ("func") under NAME in "defs", replacing an earlier one
    and dropping a subshell one; S144-Q-357 (a): a subshell body
    (_SUB_FUNC) under NAME in "subdefs" (an earlier `{` body is kept:
    fail closed). Any other frame defines nothing. S144-Q-428: under
    _FUNC_SELF_REDEF the closed frame's redefinitions are recorded too
    (_func_redef_record; STATE's frames are the enclosing ones).
    """
    if _FUNC_SELF_REDEF.get() is True:
        _func_redef_record(state, kind, name, body)
    if kind == "func":
        state["defs"][name] = tuple(body)
        state.setdefault("subdefs", {}).pop(name, None)
    elif kind == _SUB_FUNC:
        state.setdefault("subdefs", {})[name] = tuple(body)


def _func_redef_record(state: dict, kind: str, name: str,
                       body: object) -> None:
    """Record in STATE the redefinitions a closing frame makes (S144-Q-428).

    STATE's frames are the frames enclosing the one closing (KIND, NAME,
    BODY). A "func" body whose innermost enclosing function-body frame is
    a "func" body of the same NAME is held for that frame ("redefopen",
    keyed by its index in the frames); the frame at the closing index
    hands what it holds to "redefs" under its NAME when it is a "func"
    body (the inner body bash defines when the outer one runs), and a
    "func" body that holds none drops NAME from "redefs". Pure but for
    STATE.
    """
    frames = state["frames"]
    held = state.setdefault("redefopen", {}).pop(len(frames), None)
    if kind != "func":
        return
    redefs = state.setdefault("redefs", {})
    if held is not None:
        redefs[name] = held
    else:
        redefs.pop(name, None)
    for index in range(len(frames) - 1, -1, -1):
        outer_kind, outer_name, _outer = frames[index]
        if outer_kind in _FUNC_BODY_KINDS:
            if outer_kind == "func" and outer_name == name:
                state["redefopen"][index] = tuple(body)
            return


def _func_redef_view(state: dict, name: str) -> dict:
    """Return STATE, or a copy reading NAME as its redefinition.

    S144-Q-428: under _FUNC_SELF_REDEF, when STATE holds a redefinition
    of NAME ("redefs", _func_redef_record), a shallow copy of STATE whose
    "defs" holds it under NAME: a call of NAME read inside NAME's own
    body runs the inner body bash defined there. Pure.
    """
    if _FUNC_SELF_REDEF.get() is not True:
        return state
    redef = state.get("redefs", {}).get(name)
    if redef is None:
        return state
    return {**state, "defs": {**state["defs"], name: redef}}


def _func_self_redef_hint(command: str) -> bool:
    """Return whether COMMAND reads differently under _FUNC_SELF_REDEF.

    S144-Q-428: only a COMMAND naming one function head name at least
    twice (_FUNC_LONE, a bash `NAME()` or `function NAME` head) does,
    and only with the mode on. Pure.
    """
    if _FUNC_SELF_REDEF.get() is not True:
        return False
    names = [match.group(1) or match.group(2)
             for match in _FUNC_LONE.finditer(command)]
    return len(names) != len(set(names))


def _func_sub_closes(state: dict, text: str) -> None:
    """Close and open STATE's frames by TEXT's parentheses.

    S144-Q-357 (a), as _sub_parens does for _func_frames: only while a
    subshell body (_SUB_FUNC) is open, each `)` TEXT (a statement past
    its heads) leaves unmatched (_paren_balance) closes the innermost
    frame when that is a subshell body (defined: _func_define) or a plain
    `(` one, and each `(` it leaves open opens a plain one.
    """
    frames = state["frames"]
    if all(kind != _SUB_FUNC for kind, _name, _body in frames):
        return
    opens, closes = _paren_balance(text)
    while closes and frames and (frames[-1][0] == _SUB_FUNC
                                 or frames[-1][1] == _SUB_PAREN_FRAME):
        _func_define(state, *frames.pop())
        closes -= 1
    frames.extend([("group", _SUB_PAREN_FRAME, None)] * opens)


# S144-Q-352: whether a PowerShell function head behind a brace head is
# read: _past_heads opens a frame at an `if` / `elseif` / `else` /
# `foreach` / `while` / `do` / `try` / `catch` / `finally` head
# (_PS_BRACE_OPEN) and closes it at a `}` before `else` / `elseif` /
# `catch` / `finally` (_PS_BRACE_NEXT); a statement while such a frame is
# open closes as many frames as its text goes below depth zero
# (_ps_brace_frames); and _ps_func_scoped_rest reads a head behind such
# heads. Such a block opens no scope (powershell.exe 5.1, measured: `if
# ($true) { function f { $global:F='-n' } }; $F='x'; f; git -C <rc>
# commit $F` ran `commit -n`, and so did each head above). A body is read
# as if it ran, whatever the condition (an over-count, fail closed, as
# S144-Q-339 reads an uncalled body). A replayed value can REPLACE a
# counted one, so a top-level _has_bypass of a command _func_ps_brace_hint
# names is the walk without the reading OR the walk with it, and
# _bypass_targets keeps the answer without it as its prefix (the
# OUTERMOST layer of both readers). True reads it; False never (the walk
# before S144-Q-352).
_FUNC_PS_BRACE = contextvars.ContextVar("stop_claim_gate_func_ps_brace",
                                        default=True)
# S144-Q-352: the name a brace head's group frame carries (no function
# name can spell it).
_PS_BRACE_FRAME = "\x00psbrace\x00"
# S144-Q-352: a brace head word, for _func_ps_brace_hint.
_PS_BRACE_HINT = re.compile(
    r"(?<![\w-])(?:if|elseif|else|while|foreach|do|try|catch|finally)"
    r"(?![\w-])", re.IGNORECASE)


def _func_ps_brace_hint(command: str) -> bool:
    """Return whether COMMAND may hold a function behind a brace head."""
    # S144-Q-352: only such a command (a PowerShell function or filter
    # word and a brace head word) reads differently under _FUNC_PS_BRACE.
    return bool(_PS_FUNC_HINT_HEAD.search(command)
                and _PS_BRACE_HINT.search(command))


# S144-Q-370: whether _ps_func_scoped_rest also reads a scoped target that
# stands behind brace heads INSIDE a function body (`function f { if
# ($true) { $global:F='-n' } }; $F='x'; f; git -C <rc> commit $F`): such a
# block opens no scope, so the value escapes the function as one opening
# the body does (powershell.exe 5.1 measured: git ran with `-n` behind
# each _PS_BRACE_OPEN head - if, elseif, else, foreach, while, do, try,
# catch, finally - nested ones, typed, `$script:` and `$env:` targets and
# a target list). S144-Q-339 required the target to open the body. The
# block is read as if it ran, whatever its condition (an over-count, fail
# closed, as S144-Q-352 reads one). A replayed value can REPLACE a counted
# one, so a top-level _has_bypass of a command _func_ps_body_brace_hint
# names is the walk without the reading OR the walk with it, and
# _bypass_targets keeps the answer without it as its prefix (the
# OUTERMOST layer of both readers). True reads it; False never (the walk
# before S144-Q-370).
_FUNC_PS_BODY_BRACE = contextvars.ContextVar(
    "stop_claim_gate_func_ps_body_brace", default=True)


# S144-Q-370: a brace head word after a function or filter word: the
# head _ps_func_scoped_rest strips stands inside the body, so after it.
_PS_BODY_BRACE_HINT = re.compile(
    r"(?<![\w-])(?:function|filter)(?![\w-]).*?(?<![\w-])"
    r"(?:if|elseif|else|while|foreach|do|try|catch|finally)(?![\w-])",
    re.IGNORECASE | re.DOTALL)


def _func_ps_body_brace_hint(command: str) -> bool:
    """Return whether COMMAND may hold a scoped target behind a brace head."""
    # S144-Q-370: only such a command (a scoped PowerShell body,
    # _func_ps_scoped_hint, and a brace head word after a function word)
    # reads differently under _FUNC_PS_BODY_BRACE.
    return bool(_func_ps_scoped_hint(command)
                and _PS_BODY_BRACE_HINT.search(command))


def _ps_brace_lead(text: str) -> str:
    """Return TEXT past its leading PowerShell brace heads (S144-Q-352)."""
    # _PS_BRACE_OPEN heads and `}` closes before a block head. Pure.
    while True:
        match = _PS_BRACE_OPEN.match(text) or _PS_BRACE_NEXT.match(text)
        if match is None:
            return text
        text = text[match.end():]


def _ps_brace_depth(text: str) -> tuple:
    """Return TEXT's lowest and final `{` depth, quotes masked."""
    # S144-Q-352: both start at zero. Pure.
    masked = _QUOTED.sub(lambda m: "x" * len(m.group(0)), text)
    depth = low = 0
    for char in masked:
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            low = min(low, depth)
    return low, depth


def _ps_body_cut(text: str) -> str:
    """Return TEXT up to the `}` that closes the body it is in."""
    # S144-Q-352: the first `}` (quotes masked) taking the depth below
    # zero; TEXT whole when none does. Pure.
    masked = _QUOTED.sub(lambda m: "x" * len(m.group(0)), text)
    depth = 0
    for i, char in enumerate(masked):
        if char == "{":
            depth += 1
        elif char == "}":
            if depth == 0:
                return text[:i].rstrip()
            depth -= 1
    return text


def _ps_brace_frames(frames: list, text: str, closes: int) -> tuple:
    """Return how many FRAMES TEXT closes, and how many it opens again."""
    # S144-Q-352: while a brace head's frame is open, under _FUNC_PS_BRACE,
    # TEXT (a statement past its heads) closes as many as its depth goes
    # below zero, not only CLOSES (its trailing `}`s, S144-Q-351), and a
    # block it opens after that (`} finally {`) stays open.
    if (_FUNC_PS_BRACE.get() is not True
            or all(name != _PS_BRACE_FRAME for _kind, name, _body in frames)):
        return closes, 0
    low, depth = _ps_brace_depth(text)
    return max(closes, -low), depth - low


def _func_call_hint(command):
    """S144-Q-330: True when COMMAND may replay a body assignment at a
    call (only such a command can read differently under _FUNC_CALL): it
    holds a function head (S144-Q-351: _func_head_hint) and an `=`.
    S144-Q-361: or, under _FUNC_CALL_ARGS, a positional reference
    (_func_args_hint: a call binds it); S144-Q-368: or, under
    _FUNC_CALL_ALL too, a `$@` / `$*` (_func_pos_hint). Pure."""
    if "=" not in command and not _func_pos_hint(command):
        return False
    return _func_head_hint(command)


def _func_call_state():
    """S144-Q-330: a fresh _func_calls state for one reading: the open
    frames (("func", name, statements), ("group", None, None), or
    ("head", name, None) for a lone head awaiting its `{`) and the
    bodies defined so far, by name."""
    # S144-Q-357 (a): "subdefs" holds the subshell bodies (_SUB_FUNC
    # frames) apart, by name, and "subcall" the one the last statement
    # calls. S144-Q-357 (c): "parencall" the call it makes inside `( ...
    # )` (_func_paren_record), and "parens" the parens left open
    # (_paren_track). S144-Q-359: "chained" whether the last statement
    # read is chained (_func_chained), for _func_replay_placed.
    # S144-Q-361: "args" the words the last statement's call passes
    # (_call_args), for the replay and the body text. S144-Q-379:
    # "parenopen" the parens left open when "parencall" is made in the
    # statement a subshell `(` opens and leaves open (_func_paren_record).
    return {"frames": [], "defs": {}, "subdefs": {}, "subcall": None,
            "parencall": None, "parens": [], "chained": False,
            "args": None, "parenopen": None}


def _past_heads(text):
    """S144-Q-330: TEXT (a stripped statement) past its leading function
    heads (_FUNC_OPEN), `{` group openers and bash keyword heads
    (_keyword_assign_rest), and the (kind, name) of each frame opened on
    the way, in order. Pure."""
    opened = []
    while text:
        match = _FUNC_OPEN.match(text)
        if match is not None and match.group(2) not in _FUNC_RESERVED:
            opened.append(("func", match.group(1) or match.group(2)))
            text = text[match.end():]
            continue
        # S144-Q-357 (a): a subshell body's head, as _FUNC_CALL_SUB says.
        match = (_FUNC_SUB_OPEN.match(text)
                 if _FUNC_CALL_SUB.get() is True else None)
        if match is not None and match.group(2) not in _FUNC_RESERVED:
            opened.append((_SUB_FUNC, match.group(1) or match.group(2)))
            text = text[match.end():]
            continue
        # S144-Q-351: a PowerShell head, as _FUNC_PS_CLOSE says.
        match = (_PS_FUNC_OPEN.match(text)
                 if _FUNC_PS_CLOSE.get() is True else None)
        if match is not None:
            opened.append(("func", match.group(1)))
            text = text[match.end():]
            continue
        # S144-Q-352: a PowerShell brace head, as _FUNC_PS_BRACE says.
        step = _ps_brace_step(text, opened)
        if step is not None:
            text = step
            continue
        match = _GROUP_OPEN.match(text)
        if match is not None:
            opened.append(("group", None))
            text = text[match.end():]
            continue
        rest = _keyword_assign_rest(text)
        if rest is None or rest == text:
            break
        text = rest
    return text, opened


def _ps_brace_step(text: str, opened: list) -> "str | None":
    """Return TEXT past one PowerShell brace head, updating OPENED.

    S144-Q-352: under _FUNC_PS_BRACE, a _PS_BRACE_OPEN head opens a
    brace frame, and a `}` before a block head (_PS_BRACE_NEXT) closes the
    brace frame OPENED ends with. None when TEXT opens with neither.
    """
    if _FUNC_PS_BRACE.get() is not True:
        return None
    match = _PS_BRACE_OPEN.match(text)
    if match is not None:
        opened.append(("group", _PS_BRACE_FRAME))
        return text[match.end():]
    match = _PS_BRACE_NEXT.match(text)
    if match is not None and opened and opened[-1] == (
            "group", _PS_BRACE_FRAME):
        opened.pop()
        return text[match.end():]
    return None


def _call_name(text):
    """S144-Q-330: the function name bash looks up for TEXT (a statement
    past its heads, _past_heads), or None: its first word past prefix
    assignments and redirection words, quotes and backslashes removed
    (measured: `'f'` and `\\f` call f). A parenthesized statement (a
    subshell: `(f)` sets nothing here) names none. Pure."""
    return _call_parts(text)[1]


def _call_parts(text: str) -> "tuple[tuple, str | None]":
    """Return TEXT's prefix assignment words and its _call_name.

    S144-Q-357 (b): the raw words (quotes kept) of the prefix
    assignments _call_name passes, in order, and the name it returns;
    ((), None) for a parenthesized statement. Pure.
    """
    _raw, words, lead, i = _call_start(text)
    if i >= len(words):
        return lead, None
    name = words[i].replace("\\", "")
    return lead, name or None


def _call_start(text: str) -> tuple:
    """Return TEXT's raw words, words, prefix words and name index.

    S144-Q-361: _call_parts' reading, kept for _call_args: the raw words
    (_TOKEN), their _tokens words, the prefix assignment words (raw) and
    the index of the word that names the call (past the words when none
    does; ((), (), (), 0) for a parenthesized statement). Pure.
    """
    if text.startswith("("):
        return (), (), (), 0
    raw = _TOKEN.findall(text)
    words = _tokens(text)
    lead = []
    i = 0
    while i < len(raw):
        if _BASH_APPEND_HEAD.match(raw[i]) and _prefix_assign(words[i]):
            lead.append(raw[i])
            i += 1
            continue
        match = _CALL_REDIRECT.fullmatch(raw[i])
        if match is not None:
            i += 1 if match.group(1) else 2
            continue
        break
    return raw, words, tuple(lead), i


# S144-Q-361: whether a bash function call binds the words it passes to
# the positional parameters `$1` .. `$9` (`${1}` .. `${9}`) of the body
# it runs, for the S144-Q-330 call replay and the S144-Q-342 body text
# (`f(){ C=$1; }; f 'git -C <rc> commit -n'; $C` and `f(){ $1; }; f
# 'git -C <rc> commit -n'`: measured with Git Bash 5.2.37, bash runs the
# commit in <rc> for each; the walk read `$1` as unknown). A position
# past the last word passed is empty; one at or past a word whose count
# is unknown (an unknown value, or a glob or brace character outside
# quotes) is unknown (_UNSET). A body that may move its positions (a
# `shift` or `set` word, _FUNC_POS_MOVE) binds none, and so does a body
# text that holds the text of a body it calls with a positional
# reference (_func_pos_bindable: that body's own call binds those, not
# this one) or a prefix word with one (the caller's). The replay
# restores the caller's positions after the call and binds a call its
# body makes from that call's own words. True binds; False never (the
# walk before S144-Q-361). It moves _has_bypass, so the memo key reads
# it; a top-level _has_bypass of a command _func_args_hint names is the
# walk without it OR the walk with it (_has_bypass_func_args, the
# OUTERMOST layer), and _bypass_targets keeps the answer without it as
# its prefix (the OUTERMOST layer, _bypass_targets_func_args).
_FUNC_CALL_ARGS = contextvars.ContextVar("stop_claim_gate_func_call_args",
                                         default=True)
# S144-Q-426: whether a body's call to a defined function whose own text
# reads a position (_func_nested_kept) is kept as its statement in the
# body's text (_func_body_text), not replaced by that text. The callee's
# `$1` belongs to its own call, so with its text in the body the body
# bound none (_func_pos_bindable) and `g(){ git -C <rc> commit $1; }; f(){
# g $2; }; f a -n` was a miss; kept, the body's walk (which gets the
# defined functions, S144-Q-343) makes the call and binds its words from
# the values the caller bound (measured with Git Bash 5.2.37: the commit
# runs in <rc>). Only under _FUNC_CALL_ARGS. True keeps; False never (the
# reading before S144-Q-426). It moves _has_bypass, so the memo key reads
# it; a top-level _has_bypass of a command _func_call_nested_hint names is
# the walk without it OR the walk with it (_has_bypass_func_call_nested,
# the OUTERMOST layer), and _bypass_targets keeps the answer without it
# as its prefix (the OUTERMOST layer, _bypass_targets_func_call_nested).
_FUNC_CALL_NESTED = contextvars.ContextVar(
    "stop_claim_gate_func_call_nested", default=True)
# S144-Q-426: the function heads a nested call needs (caller and callee).
_FUNC_NESTED_HEADS = 2
# S144-Q-428: whether a `{` body closed directly inside an open `{` body
# of the SAME name is recorded as that outer body's redefinition
# ("redefs", _func_redef_record), so a body text read for the outer name
# resolves a call of that name to the inner body (_func_body_text), the
# call-time body walk gets the inner body under that name
# (_func_call_texts), and a top-level call of the outer name leaves the
# inner body defined for the statements after it (_func_calls). The outer
# body's close REPLACED the inner definition, so `f(){ f(){ git -C <rc>
# commit $1; }; f $2; }; f a -n` read `f $2` as the outer body again and
# was a miss (measured with Git Bash 5.2.37: the commit runs in <rc>).
# True records; False never (the reading before S144-Q-428). It moves
# _has_bypass, so the memo key reads it; a top-level _has_bypass of a
# command _func_self_redef_hint names is the walk without it OR the walk
# with it (_has_bypass_self_redef, the OUTERMOST layer), and
# _bypass_targets keeps the answer without it as its prefix (the
# OUTERMOST layer, _bypass_targets_self_redef).
_FUNC_SELF_REDEF = contextvars.ContextVar("stop_claim_gate_func_self_redef",
                                          default=True)
# S144-Q-361: the positions bound, as variable names (bash reads `$10` as
# `${1}0`; the walk reads it as the name "10", never bound).
_FUNC_POSITIONS = tuple("123456789")
# S144-Q-361: a reference to a bound position, past single-quoted spans,
# as _VAR_REF reads one (`$1x` is the name "1x" there, never bound).
_FUNC_POS_REF = re.compile(r"'[^']*'|\$\{([1-9])\}|\$([1-9])(?!\w)")
# S144-Q-361: a word that may move a body's positions.
_FUNC_POS_MOVE = re.compile(r"(?<![\w-])(?:shift|set)(?![\w-])")
# S144-Q-361: a character that makes a passed word's count unknown when
# it stands outside quotes (a glob or a brace expansion).
_FUNC_ARGS_GLOB = re.compile(r"[*?\[{]")
# S144-Q-427: whether a call word's parameter expansions the walk's
# expansion reads are no glob or brace characters (_func_args_glob;
# measured with Git Bash 5.2.37: `f(){ git -C <rc> commit $1; }; X=-n; f
# ${X}` and `g(){ git -C <rc> commit $1; }; f(){ g ${2}; }; f a -n` run
# the commit in <rc>). A `${NAME}` / `${N}` not behind a backslash, and,
# under _DEFAULT_EXPAND, a `${NAME:-WORD}` / `${NAME-WORD}` of a plain
# WORD, whose WORD is still read for them (bash globs the expanded word);
# every other form keeps its `{`. True reads it; False never (the walk
# before S144-Q-427). It moves _has_bypass, so the memo key reads it; a
# top-level _has_bypass of a command _func_args_param_hint names is the
# walk without it OR the walk with it (_has_bypass_func_args_param, the
# OUTERMOST layer), and _bypass_targets keeps the answer without it as
# its prefix (the OUTERMOST layer, _bypass_targets_func_args_param).
_FUNC_ARGS_PARAM = contextvars.ContextVar("stop_claim_gate_func_args_param",
                                          default=True)
# S144-Q-427: one such expansion; group "pword" is a default form's WORD.
_FUNC_ARGS_PARAM_REF = re.compile(
    r"(?<!\\)\$\{(?:\w+|(?:[A-Za-z_]\w*|[0-9]+):?-"
    r"(?P<pword>[^}'\"$`\\]*))\}")
# S144-Q-427: a `$@` / `$*` / `${@}` / `${*}` not behind a backslash, read
# as the bound positions where a call bound their count (_func_all_text).
_FUNC_ARGS_ALL_REF = re.compile(r"(?<!\\)\$(?:\{[@*]\}|[@*])")
# S144-Q-446: that, or a sliced `${@:N}` / `${*:N}` (N from 1 to 99, the
# form _FUNC_ALL_FROM_REF reads), which _func_all_text reads under
# _FUNC_CALL_SHIFT (and S144-Q-382 writes for a `$@` after a `shift`).
# Measured with Git Bash 5.2.37: `g(){ git -C <rc> commit $1; }; f(){ g
# ${@:2}; }; f a -n` and `g(){ git -C <rc> commit $1; }; f(){ shift; g
# ${@}; }; f a -n` run the commit in <rc>.
_FUNC_ARGS_FROM_REF = re.compile(
    r"(?<!\\)\$(?:\{[@*](?::[1-9]\d?)?\}|[@*])")
# S144-Q-449: a default form on `$@` / `$*` (`${@:-WORD}`, `${@-WORD}`,
# `${*:-WORD}`, `${*-WORD}`), its WORD of the plain characters
# _DEFAULT_REF reads; groups: the sign, the colon (or ""), WORD. Measured
# with Git Bash 5.2.37: bash reads WORD when the function holds no
# position, or (with the colon) exactly one that is empty; else it reads
# `$@` / `$*` (_func_all_default_word). _func_all_text reads it under
# _DEFAULT_EXPAND where a call bound a count, past single-quoted spans and
# escaped `$`s.
_FUNC_ALL_DEFAULT = re.compile(r"\$\{([@*])(:?)-([^}'\"$`\\]*)\}")
# S144-Q-449: that form not behind a backslash (_func_args_glob).
_FUNC_ARGS_DEFAULT_REF = re.compile(r"(?<!\\)" + _FUNC_ALL_DEFAULT.pattern)
# S144-Q-449: that form anywhere (_default_hint's `@` / `*` half).
_FUNC_ALL_DEFAULT_HINT = re.compile(r"\$\{[@*]:?-")
# S144-Q-449: that form past single-quoted spans, not behind a backslash
# (_func_pos_refs and _func_shift_text; a span matches with no sign).
_FUNC_ALL_DEFAULT_SCAN = re.compile(
    r"'[^']*'|(?<!\\)\$\{([@*])(:?-[^}'\"$`\\]*)\}")
# S144-Q-361: a positional reference anywhere (the hint's precheck).
_FUNC_ARGS_HINT = re.compile(r"\$\{?[1-9]")
# S144-Q-452: a position a default form names (_func_pos_refs), past 9
# too: bash reads `${10:--n}` as position 10, unset past the count a call
# bound (measured with Git Bash 5.2.37: `f(){ git -C <rc> commit
# ${10:--n}; }; f` runs the commit in <rc>). No leading zero, as
# _FUNC_ARGS_HINT reads none (`${0}` / `${00}` are the shell name).
_FUNC_DEFAULT_POS = re.compile(r"[1-9][0-9]*")
# S144-Q-361: a position the caller held none for (restored by removal).
_FUNC_POS_NONE = object()

# S144-Q-368: whether a call's words are also read where its body expands
# `$@` / `$*` (`${@}` / `${*}`), as S144-Q-361 reads `$1` .. `$9`
# (measured with Git Bash 5.2.37: `f(){ git -C <rc> commit "$@"; }; f -n`
# and `f(){ git "$@"; }; f -C <rc> commit -n` run the commit in <rc>).
# Where S144-Q-361 binds the positions it also binds their count, under
# _FUNC_ALL_COUNT (a key no reference names), and _expand reads each such
# reference as the bound positions (_func_all_text): joined by a space,
# except a `$@` inside double quotes in a word that is no assignment,
# which keeps each position its own word (`"$@"` reads as `"$1" "$2"`,
# and as nothing at all when the call passes no word). A count the walk
# cannot know (an unknown word, or more than nine) reads the nine
# positions and one unknown word (_UNSET) after them. True reads them;
# False never (the walk before S144-Q-368). It moves _has_bypass, so the
# memo key reads it; a top-level _has_bypass of a command
# _func_all_hint names is the walk without it OR the walk with it
# (_has_bypass_call_all, the OUTERMOST layer), and _bypass_targets keeps
# the answer without it as its prefix (the OUTERMOST layer,
# _bypass_targets_call_all). It reads only under _FUNC_CALL_ARGS (no
# position is bound without it).
_FUNC_CALL_ALL = contextvars.ContextVar("stop_claim_gate_func_call_all",
                                        default=True)
# S144-Q-368: the key holding the bound count (a str, or _UNSET).
_FUNC_ALL_COUNT = "#"
# S144-Q-368: a reference to every position, past single-quoted spans.
_FUNC_ALL_REF = re.compile(r"'[^']*'|\$(?:\{([@*])\}|([@*]))")
# S144-Q-368: one such reference anywhere (the hint's precheck).
_FUNC_ALL_HINT = re.compile(r"\$\{?[@*]")
# S144-Q-368: a word that opens with an assignment (`C=`, `C+=`).
_FUNC_ALL_ASSIGN = re.compile(r"[A-Za-z_]\w*\+?=")

# S144-Q-382: whether an unconditional `shift` / `shift N` in a bash
# function body moves the positions its later statements read (`f(){
# shift; C=$1; }; f x 'git -C <rc> commit -n'; $C` and `f(){ local
# d=$1; shift; git -C $d "$@"; }; f <rc> commit -n`: measured with Git
# Bash 5.2.37, bash runs the commit in <rc> for each; the walk bound no
# position in a body holding a `shift` word, S144-Q-361). A `shift` is
# read only where bash always runs it in the body's own shell, as
# S144-Q-344 reads a `return` (_func_return_mark: unchained, the
# innermost frame the function itself, every statement of the body so
# far flat); it is kept in the body as `:` and each later statement of
# that body reads its positions moved (_func_shift_text: `$1` as `${2}`
# after one `shift`, `$@` as `${@:2}`). Bash reads `${@:N}` / `${*:N}`
# as the positions from N on, and so does _func_all_text under this
# mode. Any other `shift` or `set` word still binds none (S144-Q-361).
# True reads it; False never (the walk before S144-Q-382). It moves
# _has_bypass, so the memo key reads it; a top-level _has_bypass of a
# command _func_shift_hint names is the walk without it OR the walk with
# it (_has_bypass_call_shift, the OUTERMOST layer), and _bypass_targets
# keeps the answer without it as its prefix (the OUTERMOST layer,
# _bypass_targets_call_shift).
_FUNC_CALL_SHIFT = contextvars.ContextVar("stop_claim_gate_func_call_shift",
                                          default=True)
# S144-Q-382: a statement (past its heads) that is a plain `shift [N]`.
_FUNC_SHIFT_WORD = re.compile(r"shift(?:[ \t]+(\d{1,2}))?[ \t]*")
# S144-Q-382: `$@` / `$*` read from position N on (`${@:N}`), past
# single-quoted spans; groups: the braced sign, its start, the bare sign.
_FUNC_ALL_FROM_REF = re.compile(
    r"'[^']*'|\$(?:\{([@*])(?::([1-9]\d?))?\}|([@*]))")
# S144-Q-382: a position reference _func_shift_text moves, past
# single-quoted spans; groups: `${N}`, `$N`, the `$@` / `$*` sign braced,
# its start, the bare sign.
_FUNC_SHIFT_REF = re.compile(
    r"'[^']*'|\$\{([1-9])\}|\$([1-9])(?!\w)"
    r"|\$\{([@*])(?::([1-9]\d?))?\}|\$([@*])")
# S144-Q-382: the hint's word: a `shift`, or a `${@:N}` / `${*:N}`.
_FUNC_SHIFT_HINT = re.compile(r"(?<![\w-])shift(?![\w-])|\$\{[@*]:")


def _func_all_ref() -> re.Pattern:
    """Return the `$@` / `$*` reference pattern in force (S144-Q-382).

    _FUNC_ALL_FROM_REF (which also reads `${@:N}`) under _FUNC_CALL_SHIFT,
    else _FUNC_ALL_REF (the reading before S144-Q-382). Pure.
    """
    return (_FUNC_ALL_FROM_REF if _FUNC_CALL_SHIFT.get() is True
            else _FUNC_ALL_REF)


def _func_shift_hint(command: str) -> bool:
    """Return whether COMMAND may read moved positions (S144-Q-382).

    Only such a command (a `shift` word or a `${@:N}` reference,
    _FUNC_SHIFT_HINT, and a function head with a position reference,
    _func_args_hint) reads differently under _FUNC_CALL_SHIFT. Pure.
    """
    return bool(_FUNC_SHIFT_HINT.search(command) and _func_args_hint(command))


def _func_shift_text(text: str, offset: int) -> str:
    """Return TEXT with its positions read OFFSET later (S144-Q-382).

    Each `$N` / `${N}` past single-quoted spans is `${N+OFFSET}` (past
    `${9}` a name no call binds, so it reads unknown), and each `$@` /
    `$*` / `${@}` / `${*}` / `${@:N}` / `${*:N}` reads from OFFSET
    positions later (`${@:N+OFFSET}`). TEXT itself for OFFSET 0.
    S144-Q-449: under _DEFAULT_EXPAND a `${@:-WORD}` / `${@-WORD}` (`*`
    too) is `${@:1+OFFSET:-WORD}` / `${@:1+OFFSET-WORD}`, which no reader
    reads (kept unread). Pure.
    """
    if not offset:
        return text

    def moved(match: re.Match) -> str:
        position = match.group(1) or match.group(2)
        if position:
            return "${" + str(int(position) + offset) + "}"
        sign = match.group(3) or match.group(5)
        if sign:
            return ("${" + sign + ":" + str(int(match.group(4) or 1) + offset)
                    + "}")
        return match.group(0)

    text = _FUNC_SHIFT_REF.sub(moved, text)
    if _DEFAULT_EXPAND.get() is True:
        # S144-Q-449: a `${@:-WORD}` / `${@-WORD}` (`*` too) is kept
        # unread once moved: `${@:N:-WORD}` / `${@:N-WORD}` is a form no
        # reader reads, as the unmoved form was before S144-Q-449.
        text = _FUNC_ALL_DEFAULT_SCAN.sub(
            lambda match: match.group(0) if match.group(1) is None else (
                "${" + match.group(1) + ":" + str(1 + offset)
                + match.group(2) + "}"), text)
    return text


def _func_shift_entry(state: dict, frames: list, body: list, text: str,
                      *, chained: bool) -> None:
    """Read the entry BODY just took for a `shift` (S144-Q-382).

    Under _FUNC_CALL_SHIFT the entry is first read with the positions the
    body's earlier `shift`s moved (_func_shift_text; STATE "shifts" holds
    each open body's (body, offset, entries checked flat, all flat), by
    id, with the body itself so the id stays its own). When TEXT (the
    statement past its heads) is a `shift [N]` bash always runs here, as
    _func_return_mark reads a `return` (unchained, the innermost frame
    the function itself, every statement of BODY flat: each entry is
    checked once, so a body of many `shift`s costs linear time), the
    entry keeps `:` for it and the offset grows by N (1 when none is
    given). A no-op with the mode off.
    """
    if _FUNC_CALL_SHIFT.get() is not True:
        return
    shifts = state.setdefault("shifts", {})
    held = shifts.get(id(body))
    offset, checked, flat = (held[1:] if held is not None and held[0] is body
                             else (0, 0, True))
    entry = _func_shift_text(body[-1], offset)
    move = _FUNC_SHIFT_WORD.fullmatch(text)
    # The innermost frame a function body: BODY is then its own (the
    # caller appends to the innermost body frame).
    if (move is not None and not chained
            and frames[-1][0] in _FUNC_BODY_KINDS):
        opener = frames[-1][0] == _SUB_FUNC
        while flat and checked < len(body):
            flat = _func_flat(_func_entry(body[checked]),
                              opens=int(opener and not checked))
            checked += 1
        cut = entry.rstrip().rfind(text.strip())
        if flat and cut >= 0:
            entry = entry[:cut] + ":" + entry[cut + len(text.strip()):]
            offset += int(move.group(1) or 1)
    body[-1] = entry
    if offset or checked:
        shifts[id(body)] = (body, offset, checked, flat)


def _func_all_hint(command: str) -> bool:
    """Return whether COMMAND may read every position at a call.

    S144-Q-368: only such a command (a function head, _func_head_hint,
    and a `$@` / `$*` reference, _FUNC_ALL_HINT) reads differently under
    _FUNC_CALL_ALL. Pure.
    """
    return bool(_FUNC_ALL_HINT.search(command) and _func_head_hint(command))


def _func_pos_hint(command: str) -> bool:
    """Return whether COMMAND holds a reference a call may bind.

    S144-Q-361: a positional reference (_FUNC_ARGS_HINT) under
    _FUNC_CALL_ARGS; S144-Q-368: or, under _FUNC_CALL_ALL too, a `$@` /
    `$*` reference (_FUNC_ALL_HINT). Pure.
    """
    if _FUNC_CALL_ARGS.get() is not True:
        return False
    return bool(_FUNC_ARGS_HINT.search(command)
                or (_FUNC_CALL_ALL.get() is True
                    and _FUNC_ALL_HINT.search(command)))


def _func_all_count(variables: dict, args: tuple) -> str:
    """Return the count of words a call passing ARGS binds (S144-Q-368).

    Read as _func_positions reads them: a str, or _UNSET when a word's
    count is unknown or the words are more than the positions bound.
    S144-Q-384: the words _func_words reads. Pure.
    """
    values, known = _func_words(variables, args)
    if not known:
        return _UNSET
    count = len(values)
    return str(count) if count <= len(_FUNC_POSITIONS) else _UNSET


def _func_all_use(text: str, seed: tuple) -> bool:
    """Return whether TEXT uses `$@` / `$*` a call bound (S144-Q-368).

    True under _FUNC_CALL_ALL when SEED (_seed) holds a bound count
    (_FUNC_ALL_COUNT) and TEXT a _FUNC_ALL_HINT reference: the walk's
    variable-use precheck (_VAR_USE) reads no such reference. Pure.
    """
    return bool(_FUNC_CALL_ALL.get() is True
                and any(name == _FUNC_ALL_COUNT for name, _value in seed)
                and _FUNC_ALL_HINT.search(text))


def _func_all_refs(text: str) -> bool:
    """Return whether TEXT reads `$@` / `$*` past single quotes.

    S144-Q-382: `${@:N}` / `${*:N}` too, under _FUNC_CALL_SHIFT
    (_func_all_ref). Pure.
    """
    return any(match.group(0)[0] == "$"
               for match in _func_all_ref().finditer(text))


def _func_all_span(text: str, ref: re.Match, out: list) -> bool:
    """Return whether REF is a whole double-quoted span (S144-Q-368).

    True when the last piece OUT holds is the quote that opened the span
    (_func_all_text appends each quote alone) and the character of TEXT
    just past REF closes it. Pure.
    """
    return bool(out) and out[-1] == '"' and text[ref.end():ref.end() + 1] == '"'


def _func_all_piece(variables: dict, *, quoted: bool, start: int = 1) -> str:
    """Return the references one `$@` / `$*` reads (S144-Q-368).

    `${1}` .. `${n}` for the count bound (_FUNC_ALL_COUNT), joined by
    `" "` when QUOTED (a `$@` that keeps each position its own word),
    else by a space; nine and one _UNSET word when the count is unknown.
    The count may be tagged (_tagged_values): the unknown word is then
    the tagged value itself, so it reads as a value's word. S144-Q-382:
    from `${START}` on (a `${@:START}`).
    """
    count = variables[_FUNC_ALL_COUNT]
    unknown = _UNSET in count
    total = (len(_FUNC_POSITIONS) if unknown
             else int(count.replace(_OWN_MARK, "")))
    pieces = ["${" + key + "}" for key in _FUNC_POSITIONS[start - 1:total]]
    if unknown:
        pieces.append(count)
    return ('" "' if quoted else " ").join(pieces)


def _func_all_default_word(variables: dict, colon: str) -> bool:
    """Return whether bash reads a `${@:-WORD}`'s WORD (S144-Q-449).

    Measured with Git Bash 5.2.37: True when VARIABLES hold a known count
    (_FUNC_ALL_COUNT, tagged or not) of 0, or, with COLON (`:-`), of 1
    whose position is empty; False otherwise, an unknown count or an
    unknown position included (read as the positions). Pure.
    """
    count = variables.get(_FUNC_ALL_COUNT)
    if not isinstance(count, str) or _UNSET in count:
        return False
    count = count.replace(_OWN_MARK, "")
    if count == "0":
        return True
    first = variables.get(_FUNC_POSITIONS[0])
    return bool(colon and count == "1" and isinstance(first, str)
                and not first.replace(_OWN_MARK, ""))


def _func_all_default_piece(text: str, i: int, variables: dict, *,
                            quoted: bool, word: int) -> "tuple | None":
    """Return what a `${@:-WORD}` at TEXT[I] reads, and its end.

    S144-Q-449: (WORD, end) where bash reads WORD for the count
    (_func_all_default_word); else the positions its sign reads
    (_func_all_piece: a `@` inside double quotes, QUOTED, in a word that
    starts at index WORD of TEXT with no assignment keeps each position
    its own word). None when no _FUNC_ALL_DEFAULT form starts at I. Pure.
    """
    form = _FUNC_ALL_DEFAULT.match(text, i)
    if form is None:
        return None
    if _func_all_default_word(variables, form.group(2)):
        return form.group(3), form.end()
    split = (quoted and form.group(1) == "@"
             and not _FUNC_ALL_ASSIGN.match(text, word))
    return _func_all_piece(variables, quoted=split), form.end()


def _func_all_text(text: str, variables: dict) -> str:
    """Return TEXT with each `$@` / `$*` read as the bound positions.

    S144-Q-368: TEXT itself unless the mode is on and VARIABLES hold a
    bound count (_FUNC_ALL_COUNT). Single-quoted spans and escaped `$`s
    are kept; a `$@` inside double quotes in a word that opens with no
    assignment keeps each position its own word, and a `"$@"` span with
    no word bound is dropped whole (bash passes no word for it); every
    other reference is the positions joined by a space (_func_all_piece).
    S144-Q-449: under _DEFAULT_EXPAND a `${@:-WORD}` / `${@-WORD}` (`*`
    too, _FUNC_ALL_DEFAULT) is WORD where bash reads WORD for the count
    (_func_all_default_word), else the positions as its sign reads them;
    it is never dropped (bash passes `"${@-}"` as one empty word). Pure.
    """
    if (_FUNC_ALL_COUNT not in variables or _FUNC_CALL_ALL.get() is not True
            or not _FUNC_ALL_HINT.search(text)):
        return text
    # S144-Q-382: `${@:N}` / `${*:N}` too, under _FUNC_CALL_SHIFT.
    pattern = _func_all_ref()
    # S144-Q-449: a `${@:-WORD}` / `${@-WORD}` (`*` too) under
    # _DEFAULT_EXPAND.
    default = _DEFAULT_EXPAND.get() is True
    out = []
    quoted = False
    word = 0
    i = 0
    while i < len(text):
        char = text[i]
        form = (_func_all_default_piece(text, i, variables, quoted=quoted,
                                        word=word)
                if default and char == "$" else None)
        if form is not None:
            out.append(form[0])
            i = form[1]
            continue
        ref = pattern.match(text, i) if char == "$" else None
        if ref is not None and ref.group(0)[0] == "$":
            split = (quoted and "@" in ref.group(0)
                     and not _FUNC_ALL_ASSIGN.match(text, word))
            # S144-Q-382: a `${@:N}` reads from position N on.
            start = (int(ref.group(2)) if pattern is _FUNC_ALL_FROM_REF
                     and ref.group(2) else 1)
            piece = _func_all_piece(variables, quoted=split, start=start)
            if split and not piece and _func_all_span(text, ref, out):
                out.pop()
                i = ref.end() + 1
                quoted = False
                continue
            out.append(piece)
            i = ref.end()
            continue
        if char == "\\":
            out.append(text[i:i + 2])
            i += 2
            continue
        if char == '"':
            quoted = not quoted
        elif not quoted and char == "'":
            end = text.find("'", i + 1)
            end = len(text) if end < 0 else end + 1
            out.append(text[i:end])
            i = end
            continue
        elif not quoted and (char.isspace() or char in ";|&()"):
            word = i + 1
        out.append(char)
        i += 1
    return "".join(out)


def _func_args_hint(command: str) -> bool:
    """Return whether COMMAND may bind a call's words to positions.

    S144-Q-361: only such a command (a function head, _func_head_hint,
    and a positional reference, _FUNC_ARGS_HINT) reads differently under
    _FUNC_CALL_ARGS. S144-Q-368: under _FUNC_CALL_ALL a `$@` / `$*`
    reference (_FUNC_ALL_HINT) is one too. Pure.
    """
    return bool((_FUNC_ARGS_HINT.search(command)
                 or (_FUNC_CALL_ALL.get() is True
                     and _FUNC_ALL_HINT.search(command)))
                and _func_head_hint(command))


def _call_args(text: str) -> "tuple | None":
    """Return the raw words TEXT's call passes (S144-Q-361).

    The words past the one that names the call (_call_start), its
    redirection words removed, quotes kept; None when the mode is off or
    TEXT names no call. Pure.
    """
    if _FUNC_CALL_ARGS.get() is not True:
        return None
    raw, words, _lead, i = _call_start(text)
    if i >= len(words):
        return None
    # S144-Q-425: the words split as bash splits them, as the mode says.
    raw = _call_args_raw(text, raw, i)
    args = []
    j = i + 1
    while j < len(raw):
        match = _CALL_REDIRECT.fullmatch(raw[j])
        if match is not None:
            j += 1 if match.group(1) else 2
            continue
        args.append(raw[j])
        j += 1
    return tuple(args)


# S144-Q-384: whether the words a bash function call passes (S144-Q-361)
# are read as bash reads them (_call_words): split again from the call's
# text, so a `$( ... )` / backtick span, an escaped blank (`a\ b`) and a
# `$'a\'b'` stay one word; `$'...'` read with its escapes, `$"..."` as
# "..." (no message catalog), a backslash outside single quotes as the
# character it escapes, and a comma brace group outside quotes expanded
# (_call_braces). Measured with Git Bash 5.2.37: `f(){ git -C <rc> commit
# $1; }; f $'-n'` (and `$"-n"`, `\-n`, `{-n,b}`, `$'\x2dn'`) runs the
# commit in <rc>; the walk before read `$-n`, `\-n` and an unknown. A
# command substitution's OUTPUT stays unknown (_UNSET; the walk reads no
# substitution's output anywhere): unquoted its word count is unknown
# too, so every later position is; inside double quotes it is one word.
# True reads them; False never (the reading before S144-Q-384). It moves
# _has_bypass, so the memo key reads it; a top-level _has_bypass of a
# command _func_call_words_hint names is the walk without it OR the walk
# with it (_has_bypass_call_words, the OUTERMOST layer: a reading that
# drops a count, as `f(){ git -C <rc> commit $2; }; f a\ -n`, which bash
# does not run, stays counted, fail closed), and _bypass_targets keeps
# the answer without it as its prefix (the OUTERMOST layer,
# _bypass_targets_call_words).
_FUNC_CALL_WORDS = contextvars.ContextVar("stop_claim_gate_func_call_words",
                                          default=True)
# S144-Q-384: a call word the old reading misreads: an ANSI-C or locale
# quote, a substitution, a backslash or a comma brace group.
_CALL_WORDS_HINT = re.compile(r"\$['\"(]|[\\`]|\{[^{}\s]*,")
# S144-Q-384: the one-character ANSI-C escapes bash reads (`\cX`, octal,
# `\x`, `\u` and `\U` are _ansi_c_escape's own).
_ANSI_C_SIMPLE = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b",
                  "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
                  "\\": "\\", "'": "'", '"': '"', "?": "?"}
_ANSI_C_NUMERIC = (("x", 2, 16), ("u", 4, 16), ("U", 8, 16))
# S144-Q-424: whether _ansi_c_span finds a `$'...'` span's end before it
# decodes the text between, as bash 5.2 does (Git Bash 5.2.37, measured):
# `\c'` pairs and the `'` closes, a `\c` that ends the text stays `\c`,
# `\c\\` is one control character that takes both backslashes and `\c?`
# is DEL. True reads so; False never (the reading before S144-Q-424, which
# found the end while it decoded, so `\c'` took the quote). Only a `\c`
# reads differently. It moves _has_bypass, so the memo key reads it; a
# top-level _has_bypass of a command _ansi_c_ctrl_hint names is the walk
# without it OR the walk with it (_has_bypass_ansi_c_ctrl, the OUTERMOST
# layer), and _bypass_targets keeps the answer without it as its prefix
# (the OUTERMOST layer, _bypass_targets_ansi_c_ctrl).
_ANSI_C_CTRL = contextvars.ContextVar("stop_claim_gate_ansi_c_ctrl",
                                      default=True)
# S144-Q-425: whether _call_args takes the raw words a bash function call
# passes from the split _call_words makes (_call_raw_words: each word's
# raw text, quotes kept, so the join _func_words re-splits reads the same
# words), not from _TOKEN, which reads `$'...'` as plain single quotes
# and an escaped quote as a quote: in `f $'a\' b' -n` the `\'` closed the
# span and the real closing quote, left unpaired, was dropped, so
# _call_words got a span that does not close and the call fell back to
# the reading before S144-Q-384 (measured with Git Bash 5.2.37: `f(){
# $1; }; f $'git -C <rc> commit -n \'x'` and `f(){ git -C <rc> commit
# $2; }; f $'a\' b' -n` run the commit in <rc>; the walk missed both).
# Only under _FUNC_CALL_WORDS, and only when that split closes and agrees
# with _TOKEN's up to the word that names the call. True reads so; False
# never (the reading before S144-Q-425). It moves _has_bypass, so the
# memo key reads it; a top-level _has_bypass of a command
# _call_args_split_hint names is the walk without it OR the walk with it
# (_has_bypass_call_args_split, the OUTERMOST layer), and _bypass_targets
# keeps the answer without it as its prefix (the OUTERMOST layer,
# _bypass_targets_call_args_split).
_CALL_ARGS_SPLIT = contextvars.ContextVar("stop_claim_gate_call_args_split",
                                          default=True)
# S144-Q-425: an escaped quote, where _TOKEN can leave a quote unpaired
# and drop it while _call_raw_words keeps it (`\'` in `$'...'`, `\"` in
# "...", either outside quotes).
_ESCAPED_QUOTE = re.compile(r"\\['\"]")
# S144-Q-384: the characters a backslash escapes inside double quotes.
_DQ_ESCAPED = frozenset('$`"\\\n')


def _func_call_words_hint(command: str) -> bool:
    """Return whether COMMAND may pass a call word the old reading misreads.

    S144-Q-384: a COMMAND _func_args_hint names (a function head and a
    positional or `$@` reference) that also holds a _CALL_WORDS_HINT
    character reads differently under _FUNC_CALL_WORDS. Pure.

    S144-Q-451: or a default form whose WORD holds a blank
    (_CALL_DEFAULT_BLANK), which _call_words keeps whole under
    _DEFAULT_EXPAND (_call_default_span).
    """
    return bool((_CALL_WORDS_HINT.search(command)
                 or _CALL_DEFAULT_BLANK.search(command))
                and _func_args_hint(command))


def _single_quoted(text: str) -> str:
    """Return TEXT as single-quoted bash text (S144-Q-384).

    A `'` in it stands as `"'"` between single-quoted spans. Pure.
    """
    return "'" + "'\"'\"'".join(text.split("'")) + "'"


def _ansi_c_escape(text: str, i: int) -> tuple:
    r"""Return the ANSI-C escape at TEXT[i] (past its `\`) and its end.

    S144-Q-384: as bash 5.2 reads `$'...'`; an escape it does not know
    keeps its backslash. TEXT is the span's text only (S144-Q-424): a
    `\c` that ends it stays `\c`, `\c\\` is one control character
    that takes both backslashes, and `\c?` is DEL. Pure.
    """
    char = text[i]
    if char in _ANSI_C_SIMPLE:
        return _ANSI_C_SIMPLE[char], i + 1
    if char == "c":
        return _ansi_c_ctrl(text, i + 1)
    if char in string.octdigits:
        digits = re.match(r"[0-7]{1,3}", text[i:]).group(0)
        return chr(int(digits, 8) & 0xFF), i + len(digits)
    for letter, width, base in _ANSI_C_NUMERIC:
        if char == letter:
            digits = re.match(rf"[0-9A-Fa-f]{{0,{width}}}",
                              text[i + 1:]).group(0)
            if not digits:
                break
            return chr(min(int(digits, base), 0x10FFFF)), i + 1 + len(digits)
    return "\\" + char, i + 1


def _ansi_c_ctrl(text: str, j: int) -> tuple:
    r"""Return the `\cX` control character whose X is at TEXT[j], and its end.

    S144-Q-424 (_ANSI_C_CTRL): X is the next character, two backslashes
    are one X (`\c\\`), `\c?` is DEL, and a `\c` that ends TEXT stays
    `\c`; with the mode off, the reading before S144-Q-424 (X is the next
    character, whatever it is). Pure.
    """
    if j >= len(text):
        return "\\c", j
    if _ANSI_C_CTRL.get() is True:
        if text.startswith("\\\\", j):
            j += 1
        if text[j] == "?":
            return "\x7f", j + 1
    return chr(ord(text[j]) & 0x1F), j + 1


def _ansi_c_span(text: str, i: int) -> "tuple | None":
    """Return the `$'...'` span opening at TEXT[i]: its text and its end.

    S144-Q-384: the text read with its escapes (_ansi_c_escape); None when
    no `'` closes it. S144-Q-424: as bash 5.2, the end is found first (a
    backslash skips the next character) and only the text before it is
    decoded, so no escape moves the end (a control escape right before
    the quote closes the span); with _ANSI_C_CTRL off, the reading before S144-Q-424. Pure.
    """
    if _ANSI_C_CTRL.get() is not True:
        return _ansi_c_span_decoding(text, i)
    j = i + 2
    while j < len(text):
        if text[j] == "\\":
            j += 2
            continue
        if text[j] == "'":
            return _ansi_c_text(text[i + 2:j]), j + 1
        j += 1
    return None


def _ansi_c_span_decoding(text: str, i: int) -> "tuple | None":
    """Return _ansi_c_span's reading before S144-Q-424.

    The end is found while the escapes are decoded. Pure.
    """
    out = []
    j = i + 2
    while j < len(text):
        char = text[j]
        if char == "'":
            return "".join(out), j + 1
        if char == "\\" and j + 1 < len(text):
            piece, j = _ansi_c_escape(text, j + 1)
            out.append(piece)
            continue
        out.append(char)
        j += 1
    return None


def _ansi_c_ctrl_hint(command: str) -> bool:
    """Return whether COMMAND reads differently under _ANSI_C_CTRL.

    S144-Q-424: only a `c` escape (a backslash and `c`) inside a `$'...'`
    span does. Pure.
    """
    return "$'" in command and "\\c" in command


def _ansi_c_text(body: str) -> str:
    """Return BODY, the text of a closed `$'...'` span, read with escapes.

    S144-Q-424: each escape as _ansi_c_escape reads it. Pure.
    """
    out = []
    j = 0
    while j < len(body):
        char = body[j]
        if char == "\\" and j + 1 < len(body):
            piece, j = _ansi_c_escape(body, j + 1)
            out.append(piece)
            continue
        out.append(char)
        j += 1
    return "".join(out)


def _sub_span_end(text: str, i: int) -> "int | None":
    """Return the end of the `$( ... )` or backtick span at TEXT[i].

    TEXT[i] is the span's `(` or its opening backtick. S144-Q-384: quoted
    spans and nested parentheses inside a `$( ... )`
    are skipped; None when nothing closes it. Pure.
    """
    if text[i] == "`":
        return _tick_span_end(text, i)
    depth = 0
    j = i
    while j < len(text):
        char = text[j]
        if char == "\\":
            j += 2
            continue
        if char in "'\"":
            end = text.find(char, j + 1)
            if end < 0:
                return None
            j = end + 1
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return None


def _tick_span_end(text: str, i: int) -> "int | None":
    """Return the end of the backtick span opening at TEXT[i] (S144-Q-384).

    A backslash escapes the next character; None when nothing closes it.
    Pure.
    """
    j = i + 1
    while j < len(text):
        if text[j] == "\\":
            j += 2
            continue
        if text[j] == "`":
            return j + 1
        j += 1
    return None


def _dq_span(text: str, i: int) -> "tuple | None":
    """Return the double-quoted span at TEXT[i] (S144-Q-384).

    The span is its bash text, whether it holds a substitution, and its
    end. A backslash before a _DQ_ESCAPED character stands as that character,
    single-quoted between two double-quoted spans (a backslash-newline
    as nothing); a `$( ... )` / backtick span is kept whole. None when
    nothing closes it. Pure.
    """
    out = ['"']
    sub = False
    j = i + 1
    while j < len(text):
        char = text[j]
        if char == '"':
            out.append('"')
            return "".join(out), sub, j + 1
        if char == "\\" and j + 1 < len(text) and text[j + 1] in _DQ_ESCAPED:
            if text[j + 1] != "\n":
                out.append('"' + _single_quoted(text[j + 1]) + '"')
            j += 2
            continue
        if text.startswith("$(", j) or char == "`":
            end = _sub_span_end(text, j + 1 if char == "$" else j)
            if end is None:
                return None
            out.append(text[j:end])
            sub = True
            j = end
            continue
        out.append(char)
        j += 1
    return None


def _call_word_piece(text: str, i: int) -> "tuple | None":
    """Return the piece of a call word at TEXT[i] (S144-Q-384).

    (bash text, substitution kind, end): the kind is "" for none, "dq" for
    a substitution inside double quotes and "bare" for one outside; None
    when the piece does not close. Pure.
    """
    char = text[i]
    if char == "'":
        end = text.find("'", i + 1)
        return None if end < 0 else (text[i:end + 1], "", end + 1)
    if text.startswith("$'", i):
        span = _ansi_c_span(text, i)
        return None if span is None else (_single_quoted(span[0]), "",
                                          span[1])
    if text.startswith('$"', i):
        i += 1
        char = '"'
    if char == '"':
        span = _dq_span(text, i)
        return None if span is None else (span[0], "dq" if span[1] else "",
                                          span[2])
    if char == "\\":
        if i + 1 >= len(text):
            return "\\", "", i + 1
        if text[i + 1] == "\n":
            return "", "", i + 2
        return _single_quoted(text[i + 1]), "", i + 2
    if text.startswith("$(", i) or char == "`":
        end = _sub_span_end(text, i + 1 if char == "$" else i)
        return None if end is None else (text[i:end], "bare", end)
    span = _call_default_span(text, i)
    return (char, "", i + 1) if span is None else (text[i:span], "", span)


def _call_default_span(text: str, i: int) -> "int | None":
    """Return the end of a default form at TEXT[i] a call word keeps whole.

    S144-Q-451: under _DEFAULT_EXPAND a `${NAME:-WORD}` / `${NAME-WORD}`
    (a name, a position, `@` or `*`; _CALL_DEFAULT_SPAN) is one piece, so
    a blank in its WORD does not end the word: bash splits the WORD it
    yields, not the span (measured with Git Bash 5.2.37: `g(){ git -C
    <rc> commit $1; }; f(){ g ${1:- -n}; }; f` runs the commit in <rc>).
    None for any other text, and with the mode off. Pure.
    """
    if _DEFAULT_EXPAND.get() is not True or not text.startswith("${", i):
        return None
    match = _CALL_DEFAULT_SPAN.match(text, i)
    return None if match is None else match.end()


def _call_words(text: str) -> "list | None":
    """Return the words of a call's TEXT as bash splits them (S144-Q-384).

    Each a (bash text, substitution kind) pair (_call_word_piece: the
    kind of the word is "bare" if any piece is, else "dq" if any is);
    None when a quote or a substitution does not close. Pure.
    """
    words = []
    pieces = []
    kind = ""
    started = False
    i = 0
    while i < len(text):
        if text[i].isspace():
            if started:
                words.append(("".join(pieces), kind))
                pieces, kind, started = [], "", False
            i += 1
            continue
        piece = _call_word_piece(text, i)
        if piece is None:
            return None
        pieces.append(piece[0])
        if piece[1] == "bare" or (piece[1] and not kind):
            kind = piece[1]
        started = True
        i = piece[2]
    if started:
        words.append(("".join(pieces), kind))
    return words


def _call_raw_words(text: str) -> "list | None":
    """Return TEXT's words as _call_words splits them, each its raw text.

    S144-Q-425: the text of each word, quotes and escapes kept, so the
    words joined by a blank split into the same words again; None when a
    quote or a substitution does not close. Pure.
    """
    words = []
    start = None
    i = 0
    while i < len(text):
        if text[i].isspace():
            if start is not None:
                words.append(text[start:i])
                start = None
            i += 1
            continue
        piece = _call_word_piece(text, i)
        if piece is None:
            return None
        if start is None:
            start = i
        i = piece[2]
    if start is not None:
        words.append(text[start:])
    return words


def _call_args_raw(text: str, raw: list, i: int) -> list:
    """Return the raw words _call_args reads from TEXT (S144-Q-425).

    RAW is _call_start's (_TOKEN) and I the index of the word that names
    the call. Under _CALL_ARGS_SPLIT and _FUNC_CALL_WORDS: TEXT's
    _call_raw_words when that split closes and agrees with RAW up to the
    name; else RAW. Pure.
    """
    if (_CALL_ARGS_SPLIT.get() is not True
            or _FUNC_CALL_WORDS.get() is not True):
        return raw
    split = _call_raw_words(text)
    if split is None or split[:i + 1] != list(raw[:i + 1]):
        return raw
    return split


def _call_args_split_hint(command: str) -> bool:
    """Return whether COMMAND reads differently under _CALL_ARGS_SPLIT.

    S144-Q-425: only a COMMAND _func_args_hint names (a function head and
    a positional or `$@` reference) that holds an escaped quote
    (_ESCAPED_QUOTE) does. Pure.
    """
    return bool(_ESCAPED_QUOTE.search(command) and _func_args_hint(command))


def _brace_group(text: str) -> "tuple | None":
    """Return the first brace group outside quotes in TEXT (S144-Q-384).

    (open, close, comma indexes) of the first `{` outside quotes and not
    behind a `$`, or None when there is none or nothing closes it; the
    commas are those outside quotes and nested braces. A nested `{` sets
    the commas to None (bash's nested expansion is not read). Pure.
    """
    i = 0
    while i < len(text):
        char = text[i]
        if char in "'\"":
            end = text.find(char, i + 1)
            i = len(text) if end < 0 else end + 1
            continue
        if char == "{" and not (i and text[i - 1] == "$"):
            break
        i += 1
    else:
        return None
    commas = []
    j = i + 1
    while j < len(text):
        char = text[j]
        if char in "'\"":
            end = text.find(char, j + 1)
            if end < 0:
                return None
            j = end + 1
            continue
        if char == "{":
            commas = None
        elif char == "}":
            return i, j, commas
        elif char == "," and commas is not None:
            commas.append(j)
        j += 1
    return None


def _call_braces(text: str) -> "list | None":
    """Return TEXT's words after bash's comma brace expansion (S144-Q-384).

    A group with a comma outside quotes gives one word per alternative,
    in order, each read again for a later group; TEXT itself when it
    holds no group. None when a group is nested: the count is unknown. A
    group with no comma (`{-n}`, a sequence `{1..2}`) is left as it is,
    so its `{` keeps the count unknown (_FUNC_ARGS_GLOB). Pure.
    """
    group = _brace_group(text)
    if group is None:
        return [text]
    start, end, commas = group
    if commas is None:
        return None
    if not commas:
        return [text]
    bounds = [start, *commas, end]
    words = []
    for left, right in itertools.pairwise(bounds):
        more = _call_braces(text[:start] + text[left + 1:right]
                            + text[end + 1:])
        if more is None:
            return None
        words.extend(more)
    return words


def _func_words(variables: dict, args: tuple) -> tuple:
    """Return the words a call passing ARGS binds and whether all are known.

    S144-Q-361's reading: each raw word read with VARIABLES (_expand,
    then _tokens, so an unquoted value splits), stopping at a word whose
    count is unknown (an _UNSET value or a glob or brace character
    outside quotes). S144-Q-384: under _FUNC_CALL_WORDS the words are
    those _call_words splits from ARGS joined by a blank (the old reading
    when it cannot), each brace-expanded (_call_braces) before that
    reading; a word with a substitution is _UNSET, and one outside
    double quotes stops the reading. Pure.
    """
    if _FUNC_CALL_WORDS.get() is True:
        words = _call_words(" ".join(args))
        if words is not None:
            return _func_words_read(variables, words)
    values = []
    for raw in args:
        expanded = _expand(raw, variables)
        if _UNSET in expanded or _func_args_glob(raw, variables):
            return values, False
        values.extend(_tokens(expanded))
    return values, True


def _func_words_read(variables: dict, words: list) -> tuple:
    """Return _func_words's reading of WORDS (_call_words). Pure."""
    values = []
    for text, kind in words:
        if kind:
            values.append(_UNSET)
            if kind == "bare":
                return values, False
            continue
        braced = _call_braces(text)
        if braced is None:
            return values, False
        for raw in braced:
            expanded = _expand(raw, variables)
            if _UNSET in expanded or _func_args_glob(raw, variables):
                return values, False
            values.extend(_tokens(expanded))
    return values, True


def _func_args_glob(raw: str, variables: "dict | None" = None) -> bool:
    """Return whether RAW, a call word, holds a glob or brace character.

    S144-Q-361: one outside quotes (_FUNC_ARGS_GLOB) makes the word's
    count unknown. S144-Q-427: under _FUNC_ARGS_PARAM a parameter
    expansion the walk's expansion reads (_FUNC_ARGS_PARAM_REF) is read
    as its default WORD, if any, first, so its `{` is none; and so is a
    `$@` / `$*` / `${@}` / `${*}` (_FUNC_ARGS_ALL_REF) where VARIABLES
    hold a bound count _func_all_text reads them with. S144-Q-446: and,
    under _FUNC_CALL_SHIFT, a sliced `${@:N}` / `${*:N}`
    (_FUNC_ARGS_FROM_REF), which _func_all_text then reads too.
    S144-Q-449: and, under _DEFAULT_EXPAND, a `${@:-WORD}` / `${@-WORD}`
    (`*` too, _FUNC_ARGS_DEFAULT_REF), read as its WORD where bash reads
    WORD for the count (_func_all_default_word: bash globs the word),
    else as the positions. Pure.
    """
    if _FUNC_ARGS_PARAM.get() is True and "$" in raw:
        raw = _FUNC_ARGS_PARAM_REF.sub(_func_args_param_word, raw)
        if (variables is not None and _FUNC_ALL_COUNT in variables
                and _FUNC_CALL_ALL.get() is True):
            if _DEFAULT_EXPAND.get() is True:
                raw = _FUNC_ARGS_DEFAULT_REF.sub(
                    lambda match: match.group(3) if _func_all_default_word(
                        variables, match.group(2)) else "", raw)
            every = (_FUNC_ARGS_FROM_REF if _FUNC_CALL_SHIFT.get() is True
                     else _FUNC_ARGS_ALL_REF)
            raw = every.sub("", raw)
    return _FUNC_ARGS_GLOB.search(_QUOTED.sub("", raw)) is not None


def _func_args_param_word(match: re.Match) -> str:
    """Return what _func_args_glob reads for a _FUNC_ARGS_PARAM_REF MATCH.

    S144-Q-427: nothing for a `${NAME}`; a default form's WORD under
    _DEFAULT_EXPAND (S144-Q-429 reads it there); else the form itself,
    unread, as before S144-Q-427. Pure.
    """
    word = match.group("pword")
    if word is None:
        return ""
    if _DEFAULT_EXPAND.get() is True:
        return word
    return match.group(0)


def _func_args_param_hint(command: str) -> bool:
    """Return whether COMMAND reads differently under _FUNC_ARGS_PARAM.

    S144-Q-427: only with the mode on, and only a COMMAND _func_args_hint
    names (a function head and a positional reference) that holds a `${`,
    a `$*`, or a word that may move a body's positions (_FUNC_POS_MOVE:
    S144-Q-382 reads a `shift` body's `$1` as `${2}`). Pure.
    """
    return bool(_FUNC_ARGS_PARAM.get() is True
                and ("${" in command or "$*" in command
                     or _FUNC_POS_MOVE.search(command))
                and _func_args_hint(command))


def _func_positions(variables: dict, args: tuple) -> dict:
    """Return the positions a call passing ARGS binds (S144-Q-361).

    The words _func_words reads; position n is the n-th word, empty past
    the last, and unknown (_UNSET) past the last when a word's count is
    unknown. Pure.
    """
    values, known = _func_words(variables, args)
    fill = "" if known else _UNSET
    return {key: values[n] if n < len(values) else fill
            for n, key in enumerate(_FUNC_POSITIONS)}


def _func_bind(variables: dict, args: "tuple | None",
               text: str = "") -> dict:
    """Return VARIABLES with ARGS bound to the positions (S144-Q-361).

    A copy (_func_positions); VARIABLES itself when ARGS is None. TEXT is
    the body the call runs (_func_bound).
    """
    if args is None:
        return variables
    return {**variables, **_func_bound(variables, args, text)}


def _func_bound(variables: dict, args: tuple, text: str = "") -> dict:
    """Return what a call passing ARGS binds (S144-Q-361).

    The positions (_func_positions); S144-Q-368: under _FUNC_CALL_ALL
    their count too (_func_all_count, under _FUNC_ALL_COUNT). S144-Q-429:
    the count also when TEXT, the body the call runs, reads a position in
    a default form under _DEFAULT_EXPAND (_default_pos_unset reads it).
    Pure.
    """
    bound = _func_positions(variables, args)
    if _FUNC_CALL_ALL.get() is True or (
            _DEFAULT_EXPAND.get() is True
            and any(name.isdigit() for name in _default_names(text))):
        bound[_FUNC_ALL_COUNT] = _func_all_count(variables, args)
    return bound


def _func_moves(statements: "tuple | list") -> bool:
    """Return whether STATEMENTS may move their positions (S144-Q-361).

    True when a _FUNC_POS_MOVE word stands in one, read with quotes
    masked. Pure.
    """
    return any(_FUNC_POS_MOVE.search(_QUOTED.sub("''", statement))
               for statement in statements)


def _func_pos_refs(text: str) -> bool:
    """Return whether TEXT reads a bound position (S144-Q-361).

    S144-Q-368: or, under _FUNC_CALL_ALL, every position (_func_all_refs).
    S144-Q-429: or, under _DEFAULT_EXPAND, a position in a default form
    (`${1:-WORD}`, _default_names; S144-Q-452: past 9 too,
    _FUNC_DEFAULT_POS). S144-Q-449: or, under both, a
    `${@:-WORD}` / `${@-WORD}` (`*` too, _FUNC_ALL_DEFAULT_SCAN). Pure.
    """
    return (any(match.group(1) or match.group(2)
                for match in _FUNC_POS_REF.finditer(text))
            or (_FUNC_CALL_ALL.get() is True and _func_all_refs(text))
            or (_DEFAULT_EXPAND.get() is True
                and any(_FUNC_DEFAULT_POS.fullmatch(name)
                        for name in _default_names(text)))
            or (_DEFAULT_EXPAND.get() is True and _FUNC_CALL_ALL.get() is True
                and any(match.group(1)
                        for match in _FUNC_ALL_DEFAULT_SCAN.finditer(text))))


def _func_calls(state, statement, *, chained: bool = False):
    """S144-Q-330: update STATE (_func_call_state) for STATEMENT, the raw
    text of the walk's next statement, and return the name of the
    defined function it calls, or None. S144-Q-344: CHAINED tells
    whether STATEMENT is chained to its neighbours (_func_chained); an
    unconditional `return` is followed by _FUNC_RETURN_MARK in its body
    (_func_return_mark). As _func_frames: a
    statement-leading `}` closes the innermost frame (a closed function
    body is DEFINED under its name, replacing an earlier one); function
    heads, `{` group openers (a function body when a lone head came just
    before) and keyword heads open frames in any order; a lone head waits
    for its `{`. The statement is kept, whole, in the innermost open
    function body (_bare at replay), so a body's own nested definition
    stays out of the body that defines it. Only `{` bodies are "defs":
    S144-Q-357 (a): under _FUNC_CALL_SUB a subshell body (`f() ( ... )`,
    or a `(` after a lone head) opens a _SUB_FUNC frame, closed by the
    `)` its statements leave unmatched (_func_sub_closes) and defined in
    "subdefs"; a call to it is recorded as "subcall", and no name is
    returned for it. S144-Q-351: under _FUNC_PS_CLOSE the
    trailing `}`s of STATEMENT close frames too (_func_trailing_closes),
    once it is kept without them in the innermost open body."""
    frames = state["frames"]
    # S144-Q-357 (a): set below only for a statement that calls one
    # (S144-Q-357 (c): and "parencall").
    state["subcall"] = None
    state["parencall"] = None
    # S144-Q-379: set below only with "parencall" (_func_paren_record).
    state["parenopen"] = None
    # S144-Q-361: set below only for a statement that names a call.
    state["args"] = None
    # S144-Q-359: for the replay of a call STATEMENT makes.
    state["chained"] = chained
    pending = None
    if frames and frames[-1][0] == "head":
        pending = frames.pop()[1]
    text = statement.strip()
    if not text:
        if pending is not None:
            frames.append(("head", pending, None))
        return None
    # S144-Q-369: the keyword-headed names, as _FUNC_PS_CASE says.
    _func_ps_case_record(state, text)
    close = _BODY_CLOSE.match(text)
    if close is not None:
        if frames:
            _func_define(state, *frames.pop())
        text = text[close.end():].strip()
    # S144-Q-357 (a): a subshell body's `(` after a lone head.
    sub = (_SUB_OPEN.match(text)
           if pending is not None and _FUNC_CALL_SUB.get() is True
           else None)
    if sub is not None:
        frames.append((_SUB_FUNC, pending, []))
        text, pending = text[sub.end():], None
    text, opened = _past_heads(text)
    for opened_kind, opened_name in opened:
        kind, name = opened_kind, opened_name
        if kind == "group" and name is None and pending is not None:
            kind, name = "func", pending
        pending = None
        frames.append((kind, name, [] if kind in _FUNC_BODY_KINDS
                       else None))
    lone = _FUNC_LONE.fullmatch(text) if text else None
    if lone is not None and lone.group(2) not in _FUNC_RESERVED:
        frames.append(("head", lone.group(1) or lone.group(2), None))
        return None
    if not text:
        return None
    # S144-Q-351: the trailing `}`s that close frames, as _FUNC_PS_CLOSE
    # says; the body keeps the statement without them.
    statement, cut, closes = _func_close_split(statement, text)
    # S144-Q-352: and the closes of a statement inside a brace head.
    closes, reopen = _ps_brace_frames(frames, text, closes)
    text = cut
    for kind, _name, body in reversed(frames):
        if kind in _FUNC_BODY_KINDS:
            # S144-Q-360: a continuation of a split substitution as one.
            body.append(_func_cont_entry(state, body, statement))
            # S144-Q-382: read for moved positions and a `shift`.
            _func_shift_entry(state, frames, body, text, chained=chained)
            body.extend(_func_return_mark(frames, body, text,
                                          chained=chained))
            break
    _func_close_frames(state, closes)
    frames.extend([("group", _PS_BRACE_FRAME, None)] * reopen)
    # S144-Q-357 (a): a no-op with no subshell body open (always while
    # _FUNC_CALL_SUB is not True: none opens).
    _func_sub_closes(state, text)
    # S144-Q-357 (b): the call's prefix words, for _func_call_read.
    lead, name = _call_parts(text)
    state["prefix"] = lead
    # S144-Q-361: and the words it passes (None with the mode off).
    state["args"] = _call_args(text)
    # S144-Q-357 (a): a subshell body it calls, for _func_call_read (no
    # name is returned for it: a call replays none, S144-Q-330).
    state["subcall"] = (name if name in state.get("subdefs", {})
                        else None)
    # S144-Q-357 (c): a call inside `( ... )`, for _func_call_read (no
    # name is returned for it: a subshell keeps no assignment).
    # S144-Q-369: a call in another case, as _FUNC_PS_CASE says (read
    # before the paren record, which names no call STATEMENT itself makes).
    name = _func_ps_case_name(state, name)
    _func_paren_record(state, text, name)
    return name if name in state["defs"] else None


def _func_redef_note(state: dict, name: "str | None") -> None:
    """Note in STATE a call of NAME that runs a redefinition (S144-Q-428).

    Under _FUNC_SELF_REDEF, a call (_func_calls' answer, NAME) of a name
    STATE defines and holds a redefinition of ("redefs"), made outside
    every body being defined (bash runs it, and so the nested
    definition), sets "redefnext" for _func_redef_apply, which the next
    _func_call_read runs first. Pure but for STATE.
    """
    if (_FUNC_SELF_REDEF.get() is True and name in state["defs"]
            and name in state.get("redefs", {})
            and not any(kind in _FUNC_BODY_KINDS
                        for kind, _name, _body in state["frames"])):
        state["redefnext"] = name


def _func_redef_apply(state: dict) -> None:
    """Define the inner body a call left pending in STATE (S144-Q-428).

    A call of a name whose body redefines it ("redefnext", set by
    _func_redef_note) leaves the inner body ("redefs") defined under the name
    for every statement after the call (bash ran the nested definition),
    and the name holds no redefinition any more. Pure but for STATE.
    """
    name = state.pop("redefnext", None)
    redefs = state.get("redefs", {})
    if name is not None and name in redefs:
        state["defs"][name] = redefs.pop(name)
        state.setdefault("subdefs", {}).pop(name, None)


def _func_replay(state, name, variables, depth=0,
                 place: "dict | None" = None):
    """S144-Q-330: record into VARIABLES, in order, the assignments of the
    body STATE defines for NAME, as the walk records a statement's
    (_assigned, then a keyword head, then a function head); a call in it
    replays its own body. A function-local declaration (`local`, and
    `declare` / `typeset` without `-g`: _FUNC_LOCAL_DECLARE) is not
    replayed. Nothing past _FUNC_CALL_DEPTH. S144-Q-359: PLACE, when
    given (_func_replay_placed), is moved by each directory statement of
    the body, in order with the assignments (_func_cd_step); at
    _FUNC_CALL_DEPTH it is left unknown when any body STATE defines names
    a directory word (the bodies not read may move it). S144-Q-361: a
    call that binds no words (_func_replay_bound reads one that does)."""
    _func_replay_bound(state, (name, None), variables, depth, place)


def _func_replay_bound(state: dict, call: tuple, variables: dict,
                       depth: int = 0,
                       place: "dict | None" = None) -> None:
    """Replay CALL, (name, args), into VARIABLES, as _func_replay.

    S144-Q-361: ARGS, when not None (the raw words the call passes,
    _call_args), are bound to the positions while the body is read
    (_func_replay_bind) and the caller's restored after it; a call in
    the body binds its own words.
    """
    name, args = call
    if depth >= _FUNC_CALL_DEPTH:
        # S144-Q-360: a continuation entry as its bare piece.
        if place is not None and any(
                _FUNC_CALL_CD_HINT.search(_func_entry(entry))
                for body in state["defs"].values() for entry in body):
            place.update(here=None, moved=True)
        return
    statements = _func_statements(state, name)
    # S144-Q-359: a body that is not flat may skip a cd or run it in a
    # child (_func_flat, as S144-Q-344 reads a `return`).
    flat = place is None or all(_func_flat(entry) for entry in statements)
    # S144-Q-361: the caller's positions, restored after the body.
    saved = _func_replay_bind(variables, statements, args)
    try:
        # S144-Q-381: the loop reads no piece a split substitution runs.
        _func_replay_body(state, _func_replay_view(
            _func_statements(state, name, marks=True)), variables, depth,
                          (place, flat))
    finally:
        for key, value in saved.items():
            if value is _FUNC_POS_NONE:
                variables.pop(key, None)
            else:
                variables[key] = value


def _func_replay_bind(variables: dict, statements: tuple,
                      args: "tuple | None") -> dict:
    """Bind ARGS to the positions in VARIABLES; return what they held.

    S144-Q-361: nothing is bound (an empty answer) when ARGS is None,
    STATEMENTS read no position outside single quotes (_func_pos_refs:
    _assigned reads a value's `$` inside them too, so `C='$1'` would
    hold the word passed) or may move their positions (_func_moves);
    else each position's caller value, _FUNC_POS_NONE for one it held
    none for.
    """
    if (args is None or not _func_pos_refs("\n".join(statements))
            or _func_moves(statements)):
        return {}
    # S144-Q-368: and their count (_func_bound).
    bound = _func_bound(variables, args, "\n".join(statements))
    saved = {key: variables.get(key, _FUNC_POS_NONE) for key in bound}
    variables.update(bound)
    return saved


def _func_replay_body(state: dict, statements: tuple, variables: dict,
                      depth: int, where: tuple) -> None:
    """Replay STATEMENTS, one called body, into VARIABLES (S144-Q-330).

    S144-Q-361: _func_replay's loop, cut out so the positions
    _func_replay_bound binds are restored around it; WHERE is (place,
    flat) as it reads them, and a call in the body passes its own words
    (_call_args).
    """
    place, flat = where
    # S144-Q-344: nothing past an unconditional `return`.
    for statement in statements:
        bare = _bare(statement)
        if not bare:
            continue
        # Its text past every head is the body's own: a nested body's
        # statements are kept in that body only (_func_calls).
        rest, _opened = _past_heads(bare)
        # S144-Q-369: a call in another case, as _FUNC_PS_CASE says.
        called = _func_ps_case_name(state, _call_name(rest))
        if called in state["defs"]:
            # S144-Q-361: with the words this call passes.
            _func_replay_bound(state, (called, _call_args(rest)),
                               variables, depth + 1, place)
            continue
        if place is not None:
            _func_cd_step(place, statement, variables, flat=flat)
        if _FUNC_LOCAL_DECLARE.search(rest):
            read = _declare_reads(rest, local=True)
            if read is not None and "g" not in read[0]:
                continue
        if (not _assigned(bare, variables)
                and not _keyword_assigned(bare, variables)):
            _func_assigned(bare, variables)


# S144-Q-359: whether the placement walk's replay of a call (S144-Q-330)
# also moves the walk's directory by the cd / pushd / popd statements of
# the body it runs (`g(){ cd <rc>; }; C='git commit -n'; g; $C`: measured
# with Git Bash 5.2.37, bash runs the held command in <rc>: a `{` body
# runs in the calling shell). The directory after the call is unknown
# (None) when the call statement is chained (_func_chained: a child, or a
# call that may not run) or the move is not one the walk can follow
# (_func_cd_step). Read only by _placed_reading: _has_bypass tracks no
# directory, so it needs no OR layer and no memo key; _bypass_targets
# keeps the answer without it as its prefix (the OUTERMOST layer,
# _bypass_targets_func_cd). True reads it; False never (the walk before
# S144-Q-359).
_FUNC_CALL_CD = contextvars.ContextVar("stop_claim_gate_func_call_cd",
                                       default=True)
# S144-Q-359: a directory word (_DIR_WORDS) standing as a word.
_FUNC_CALL_CD_HINT = re.compile(
    r"(?i)(?<![\w-])(?:cd|chdir|pushd|popd|set-location|sl|push-location"
    r"|pop-location)(?![\w-])")


def _func_call_cd_hint(command: str) -> bool:
    """Return whether COMMAND may move its directory in a called body.

    S144-Q-359: only such a command (a function head, _func_head_hint,
    and a _FUNC_CALL_CD_HINT word) reads differently under
    _FUNC_CALL_CD. Pure.
    """
    return bool(_func_head_hint(command)
                and _FUNC_CALL_CD_HINT.search(command))


# S144-Q-378: whether a statement inside a function body (S144-Q-331
# _func_frames: a `{` body or an S144-Q-340 subshell body) moves no
# directory in the placement walk, since bash and PowerShell run a body
# at its call, never at its definition (S144-Q-359 replays it there).
# Measured with Git Bash 5.2.37 and Windows PowerShell 5.1: `cd ../rc;
# g(){ true; cd ../other; }; git commit -n` runs the commit in rc; the
# walk read the body's cd where it stands and placed it in other (a MISS
# at RC, fail open), and `g(){ cd ..; cd rc; }; g; git commit -n` was
# replayed from the wrong place. Read only by _placed_reading:
# _has_bypass tracks no directory, so it needs no OR layer and no memo
# key; _bypass_targets keeps the answer without it as its prefix (the
# OUTERMOST layer, _bypass_targets_func_body_cd), so the definition-time
# over-count `g(){ true; cd ../rc; }; git commit -n` keeps its count.
# True reads it; False never (the walk before S144-Q-378).
_FUNC_BODY_CD = contextvars.ContextVar("stop_claim_gate_func_body_cd",
                                       default=True)


def _func_body_cd_hint(command: str) -> bool:
    """Return whether COMMAND may move its directory inside a body.

    S144-Q-378: only such a command (_func_call_cd_hint: a function head
    and a directory word) reads differently under _FUNC_BODY_CD. Pure.
    """
    # Not through _func_call_cd_hint: a walk with _FUNC_CALL_CD off reads
    # no hint of it (its own layer's promise).
    return bool(_func_head_hint(command)
                and _FUNC_CALL_CD_HINT.search(command))


# S144-Q-386: whether _bypass_targets also keeps the targets the
# call-time body walk (S144-Q-342, _func_body_placed: the body's text
# walked from the walk's directory AT THE CALL) places for a COMMAND
# that may move a directory (_func_body_place_hint), not only for one
# that reads a held value (_func_call_body_hint). Measured with Git Bash
# 5.2.37 (each twin touched a RAN file, run from <tmp>/caller): `f(){ cd ../rc;
# git commit -n; }; f` and `f(){ eval 'cd ../rc'; git commit -n; }; f`
# run the commit in rc, and so does `f(){ git commit -n; }; cd ../rc; f`;
# the walk placed each body commit only where the definition stands
# (S144-Q-378: a body cd moves nothing there), in the caller (a MISS at
# RC, fail open). The targets come from ONE walk with every reading on
# (_func_body_call_targets: only those _func_body_placed adds), never
# from a layer's base walk: a base with a directory reading off starts
# the call-time walk from the wrong place (in the S144-Q-378 base, `f(){
# git commit -n; cd ../rc; }; f` reached its call in rc, an over-count;
# verifier round 2). Read only by the OUTERMOST layer,
# _bypass_targets_func_body_place, which keeps the answer without it as
# its prefix (so the definition-time over-count `cd ../rc; f(){ cd
# ../other; git commit -n; }; f` keeps its count) and appends no None: a
# body cd the call-time walk cannot follow keeps the answer before
# (S144-Q-414), and so does a command with a cd the S144-Q-359 replay
# does not follow (a subshell, a pipe, the background:
# _func_body_place_followed), which the call-time walk would read as
# moving (an over-count; verifier round 1). _has_bypass places nothing,
# so it needs no OR layer and no memo key. True reads it; False never
# (the walk before S144-Q-386).
_FUNC_BODY_PLACE = contextvars.ContextVar("stop_claim_gate_func_body_place",
                                          default=True)
# S144-Q-386: the list _func_body_placed records the targets of each
# call-time body walk in, while _func_body_call_targets walks (None: not
# recording).
_FUNC_BODY_SEEN = contextvars.ContextVar("stop_claim_gate_func_body_seen",
                                         default=None)


def _func_body_place_hint(command: str) -> bool:
    """Return whether COMMAND may place a called body's commit elsewhere.

    S144-Q-386: only such a command (a function head, _func_head_hint,
    and a _FUNC_CALL_CD_HINT word) reads differently under
    _FUNC_BODY_PLACE, and only when each of its directory statements is
    one the S144-Q-359 replay follows (_func_body_place_followed): the
    call-time walk reads a cd in a child (`f(){ (cd ../rc); git commit
    -n; }; f`: measured with Git Bash 5.2.37, the commit runs in the
    caller) as moving, so such a command keeps the answer before. Pure.
    """
    if not (_func_head_hint(command)
            and _FUNC_CALL_CD_HINT.search(command)):
        return False
    return _func_body_place_followed(command)


# S144-Q-386: a `}` or `)` that a pipe or a background `&` follows (a
# group or subshell run in a child, `{ cd ../rc; } | true`), not `||` or
# `&&`.
_FUNC_BODY_PLACE_CHILD = re.compile(r"[})][ \t]*(?:\|(?!\|)|&(?!&))")


def _func_body_place_followed(command: str) -> bool:
    """Return whether each directory statement of COMMAND is followed.

    S144-Q-386: False when a group or subshell close is piped or put in
    the background (_FUNC_BODY_PLACE_CHILD), or a statement holding a
    _FUNC_CALL_CD_HINT word moves the directory in a way the S144-Q-359
    replay cannot follow (_func_cd_step leaves it unknown: a paren, a
    backtick, a keyword or prefix head) or is chained (_func_chained: a
    pipe, a background `&`, or after `&&` / `||`). Pure.
    """
    if _FUNC_BODY_PLACE_CHILD.search(command):
        return False
    for begin, stop in _statement_spans(command):
        text = command[begin:stop]
        if not _FUNC_CALL_CD_HINT.search(text):
            continue
        place = {"here": ".", "moved": False}
        _func_cd_step(place, text, {}, flat=True)
        if place["moved"] and (place["here"] is None
                               or _func_chained(command, begin, stop)):
            return False
    return True


# S144-Q-379: whether the placement walk also replays a call made in the
# statement a subshell `(` opens and leaves open (`(g`, recorded as
# "parencall" by S144-Q-357 (c), which returns no name for it) as it
# replays a named call (S144-Q-359: the body's cd and assignments), and
# puts its directory back to what it was before that statement once a
# later statement closes the subshell (leaves fewer parens open than
# "parenopen"). Measured with Git Bash 5.2.37: `g(){ cd ../rc; };
# C='git commit -n'; (g; $C)` runs the commit in rc, and `(g; true); git
# commit -n` in the caller; the walk kept the caller's directory inside
# the subshell (a MISS at RC, fail open). A subshell body's call moves
# nothing (its cd never leaves it). The call is recorded whether
# _FUNC_PAREN_CALL is on or not (_func_paren_open): that mode's own layer
# walks only a command holding a `$`. Read only by _placed_reading, and
# only while _FUNC_CALL and _FUNC_CALL_CD are on (with no cd replay the
# call would replay assignments only): _has_bypass tracks no
# directory, so it needs no OR layer and no memo key; _bypass_targets
# keeps the answer without it as its prefix (the OUTERMOST layer,
# _bypass_targets_func_paren_cd). True reads it; False never (the walk
# before S144-Q-379).
_FUNC_PAREN_CD = contextvars.ContextVar("stop_claim_gate_func_paren_cd",
                                        default=True)
# S144-Q-379: a `(` that may open a subshell (not `$(`, `<(`, `>(`, `=(`
# or `@(`, not a `NAME()` head's `( )`). Wider than
# _FUNC_PAREN_CALL_HINT: a `{` or a keyword may follow it (`( { g; };
# ... )`).
_FUNC_PAREN_CD_HINT = re.compile(r"(?<![$<>=@])\((?![ \t]*\))")


def _func_paren_cd_hint(command: str) -> bool:
    """Return whether COMMAND may move its directory in a paren call.

    S144-Q-379: only such a command (a function head, a _FUNC_CALL_CD_HINT
    word and a _FUNC_PAREN_CD_HINT match) reads differently under
    _FUNC_PAREN_CD. Pure.
    """
    return bool(_func_head_hint(command)
                and _FUNC_CALL_CD_HINT.search(command)
                and _FUNC_PAREN_CD_HINT.search(command))


def _func_body_frames(frames: list, statement: str) -> bool:
    """Return _func_frames(FRAMES, STATEMENT) with subshell bodies read.

    S144-Q-378: a subshell body (`g() ( ... )`, S144-Q-340) is a function
    body whether or not the walk's own frames read one (_FUNC_SUBSHELL
    runs only for a command holding an `=`), since bash runs neither kind
    at its definition.
    """
    token = _FUNC_SUBSHELL.set(True)
    try:
        return _func_frames(frames, statement)
    finally:
        _FUNC_SUBSHELL.reset(token)


def _func_replay_placed(state: dict, name: str, variables: dict,
                        here: "str | None") -> "str | None":
    """Replay NAME's call (_func_replay) and return the directory after it.

    S144-Q-359, as _FUNC_CALL_CD says: HERE moved by the body's directory
    statements, HERE when it holds none, and None when it holds one and
    the call statement is chained (STATE["chained"], recorded by
    _func_calls). With the mode off: the replay alone, and HERE.
    """
    # S144-Q-361: with the words the call passes (None: binds none).
    args = state.get("args")
    if _FUNC_CALL_CD.get() is not True:
        _func_replay_bound(state, (name, args), variables)
        return here
    place = {"here": here, "moved": False}
    _func_replay_bound(state, (name, args), variables, place=place)
    if not place["moved"]:
        return here
    return None if state.get("chained") else place["here"]


def _func_cd_step(place: dict, statement: str, variables: dict, *,
                  flat: bool) -> None:
    """Move PLACE by STATEMENT, one statement of a called body (S144-Q-359).

    A statement whose words (past its heads, with VARIABLES) are a cd or
    pushd with a directory word moves PLACE["here"] there (_join, as the
    walk's own cd); any other statement a directory word heads in some
    reading (_keyword_readings), or behind a prefix (_prefixed_cd), leaves
    it unknown (None), and so does a cd when the body is not FLAT or the
    statement holds a paren or backtick past its heads (a subshell). Each
    sets PLACE["moved"].
    """
    raw, _opened = _past_heads(statement.strip())
    words = _tokens(_expand(_bare(raw), variables))
    if not words:
        return
    readings = _keyword_readings(words)
    prefixed = _prefixed_cd(readings)
    if not prefixed and not any(reading and reading[0].lower() in _DIR_WORDS
                                for reading in readings):
        return
    place["moved"] = True
    # S144-Q-434: a plain cd, split out so the test stays under PLR0916.
    plain_cd = (flat and not prefixed and readings == [words]
                and words[0].lower() in _CD_WORDS)
    if not plain_cd or "`" in raw or _paren_marks(raw):
        place["here"] = None
        return
    path = next((w for w in words[1:] if not w.startswith("-")), None)
    place["here"] = (_join(place["here"], path) if path is not None
                     else None)


# S144-Q-344: whether a call stops reading the body it calls at an
# unconditional `return` (_func_return_mark), so a statement bash never
# runs is not read (`f(){ C='git -C <rc> commit -n'; return; C=x; }; C=x;
# f; $C` runs the commit). True stops there; False never (the walk
# before S144-Q-344: no mark is recorded). It moves only the S144-Q-330
# replay and the S144-Q-342 body text, whose own layers keep the answer
# before them as the prefix, so it needs no layer of its own.
_FUNC_RETURN = contextvars.ContextVar("stop_claim_gate_func_return",
                                      default=True)
# S144-Q-344: the body entry recorded after an unconditional `return`
# (no statement can be so spelled, as _FUNC_SUB_KEY).
_FUNC_RETURN_MARK = "\x00return\x00"
# S144-Q-344: the `return` statements read (past their heads): none, a
# number or `$?` as its status, and no redirection (measured: each
# returns).
_FUNC_RETURN_WORD = re.compile(r"return(?:[ \t]+(?:-?\d+|\$\?))?[ \t]*")
# S144-Q-344: the words that make a body statement compound (a `return`
# after one may be one bash skips: `if false; then return; fi`), plus
# `!` and `time`.
_FUNC_COMPOUND_WORDS = frozenset({
    "if", "then", "elif", "else", "fi", "case", "esac", "in", "while",
    "until", "for", "select", "do", "done", "coproc", "!", "time"})
# S144-Q-344: a word of a quote-masked statement, for _func_flat.
_FUNC_FLAT_WORD = re.compile(r"[^\s;&|()<>]+")
# S144-Q-360: whether a function body keeps, as a continuation entry, a
# piece that starts inside a substitution an earlier piece of the reading
# opened and a statement break split (REACH, S144-Q-283 (a)), so the body
# text glues it back onto the statement it continues (`g(){ $C; };
# C='git -C <rc> commit -n'; h(){ r=$(true; g); }; h`: measured with Git
# Bash 5.2.37, bash runs the commit; the body text was `r=$(true` and
# g's `$C` on two lines). Only _func_body_text reads a continuation as
# one; every other reader of a body reads its bare piece (_func_entry),
# as before. True keeps it; False never (the walk before S144-Q-360). It
# moves _has_bypass, so the memo key reads it; _bypass_targets keeps the
# answer without it as its prefix (the OUTERMOST layer,
# _bypass_targets_func_split).
_FUNC_SPLIT_BODY = contextvars.ContextVar("stop_claim_gate_func_split_body",
                                          default=True)
# S144-Q-360: a continuation entry is the mark, the separator before its
# piece, the mark again and the piece (no statement can be so spelled, as
# _FUNC_RETURN_MARK).
_FUNC_CONT_MARK = "\x00cont\x00"


def _func_entry(entry: str) -> str:
    """Return the statement a body ENTRY holds (S144-Q-360).

    A continuation entry's piece, without its mark and separator; any
    other ENTRY as it is. Pure.
    """
    if not entry.startswith(_FUNC_CONT_MARK):
        return entry
    return entry.split(_FUNC_CONT_MARK, 2)[2]


def _func_cont_entry(state: dict, body: list, statement: str) -> str:
    """Return the entry BODY keeps for STATEMENT (S144-Q-360).

    A continuation entry (_FUNC_CONT_MARK) when the mode is on, STATE's
    "link" (the separator _inside_split records for a piece that
    continues a split substitution) is set and BODY already holds an
    entry (the statement the piece continues); else STATEMENT. Pure.
    """
    link = state.get("link")
    if link is None or not body or _FUNC_SPLIT_BODY.get() is not True:
        return statement
    return f"{_FUNC_CONT_MARK}{link}{_FUNC_CONT_MARK}{statement}"


def _func_keep_cont(state: dict, piece: str) -> None:
    """Keep PIECE in STATE's innermost open function body (S144-Q-360).

    For a piece a split body's walk skips (_IN_SPLIT): kept only as a
    continuation entry (_func_cont_entry), as _func_calls keeps a
    statement it reads; nothing else of STATE moves.
    """
    for kind, _name, body in reversed(state["frames"]):
        if kind in _FUNC_BODY_KINDS:
            entry = _func_cont_entry(state, body, piece)
            if entry != piece:
                body.append(entry)
            return


# S144-Q-381: whether what a split substitution runs (the pieces a
# statement break cuts inside a `$( ... )` or backtick body, S144-Q-283
# (a)) keeps its assignments in that substitution, as bash's subshell
# does: (1) the walks put back, at the first piece past a split body's
# reach, the variables they held at the first piece inside it
# (_split_scope), and (2) the S144-Q-330 call replay skips a body's
# continuation entries (S144-Q-360) up to the close of the substitution
# their chain opened (_func_replay_view). Measured with Git Bash 5.2.37:
# `C='git -C <rc> commit -n'; r=$(true; C=x); $C` and `g(){ $C; };
# C='git -C <rc> commit -n'; h(){ r=$(true; C=x); }; h; g` run the commit
# in rc; the walk read `C=x)` as a caller assignment (a MISS at RC, fail
# open). The directory is not scoped (a cd there still moves the walk,
# as before), and the replay's cd flatness and position binding still
# read every bare piece. It moves _has_bypass, so the memo key reads it
# and _has_bypass ORs the walk without it (OUTERMOST,
# _has_bypass_split_subshell); _bypass_targets keeps the answer without
# it as its prefix (the OUTERMOST layer, _bypass_targets_split_subshell).
# True reads it; False never (the walk before S144-Q-381).
_SPLIT_SUBSHELL = contextvars.ContextVar(
    "stop_claim_gate_split_subshell", default=True)


# S144-Q-381: a `$(` or backtick opener and the text up to the next `)`
# or backtick (non-overlapping, so the hint stays linear), and a
# statement break in it.
_SPLIT_SUBSHELL_SEGMENT = re.compile(r"(?:\$\(|`)([^`)]*)")
_SPLIT_SUBSHELL_BREAK = re.compile(r"[;&|\n]")


def _split_subshell_hint(command: str) -> bool:
    """Return whether COMMAND may read differently under _SPLIT_SUBSHELL.

    S144-Q-381: only such a command does: it holds an `=`, and some
    substitution segment (_SPLIT_SUBSHELL_SEGMENT) holds a statement
    break followed by an `=` (an assignment a split piece makes), or a
    statement break while COMMAND has a function head (a call or body
    piece the replay reads). Linear. Pure.
    """
    if "=" not in command or ("$(" not in command and "`" not in command):
        return False
    func = None
    for match in _SPLIT_SUBSHELL_SEGMENT.finditer(command):
        body = match.group(1)
        cut = _SPLIT_SUBSHELL_BREAK.search(body)
        if cut is None:
            continue
        if "=" in body[cut.end():]:
            return True
        if func is None:
            func = _func_head_hint(command)
        if func:
            return True
    return False


def _split_reach(variables: dict) -> list:
    """Return a fresh REACH for a walk reading VARIABLES.

    S144-Q-283 (a): items 0-4 are _split_bodies' ([0, False] and three
    slots it fills). S144-Q-381: item 5 is VARIABLES, the walk's own
    dict, and item 6 the copy _split_scope keeps (None outside a split
    body's reach).
    """
    return [0, False, None, None, None, variables, None]


def _split_scope(begin: int, reach: list) -> None:
    """Scope the walk's variables for its piece at BEGIN (S144-Q-381).

    As _SPLIT_SUBSHELL says: at the first piece inside a split body's
    REACH (S144-Q-283 (a): BEGIN before REACH[0]) a copy of the walk's
    variables (REACH[5]) is kept in REACH[6]; the pieces inside read and
    assign the walk's dict as before; the first piece past the reach puts
    the kept values back into it, in place, so whatever a split piece
    assigned is dropped. Nothing with the mode off or for a REACH
    _split_reach did not make.
    """
    # Item 6 is _split_reach's own (_split_bodies fills items 2-4 only).
    if _SPLIT_SUBSHELL.get() is not True or not reach[6:]:
        return
    within = begin < reach[0]
    if within and reach[6] is None:
        reach[6] = dict(reach[5])
    elif not within and reach[6] is not None:
        reach[5].clear()
        reach[5].update(reach[6])
        reach[6] = None


def _func_split_scan(text: str, stack: tuple) -> tuple:
    """Scan TEXT entered with the substitutions STACK holds open.

    S144-Q-381: return (close, left): CLOSE is the index just past the
    `)` or backtick that closes the last of STACK's openers (None when
    STACK is empty or TEXT closes it not), LEFT the openers open at the
    end of TEXT. A `(` (so a `$(`) or a backtick opens; a `)` closes an
    open `(`, a backtick an open backtick; any other `)` is skipped.
    Quotes and backslashes are read as _paren_marks reads them. Pure.
    """
    left = list(stack)
    close = None
    quote = None
    i = 0
    while i < len(text):
        char = text[i]
        if quote is not None:
            if char == quote:
                quote = None
            elif char == "\\" and quote == '"':
                i += 1
        elif char == "\\":
            i += 1
        elif char in "'\"":
            quote = char
        elif char in "(`" and not (char == "`" and left and left[-1] == "`"):
            left.append(char)
        elif (char in ")`" and left and left[-1] == ("(" if char == ")"
                                                      else "`")):
            left.pop()
            if not left and close is None and stack:
                close = i + 1
        i += 1
    return close, tuple(left)


def _func_replay_view(entries: tuple) -> tuple:
    """Return the statements the replay reads of a body's ENTRIES.

    S144-Q-381, as _SPLIT_SUBSHELL says: ENTRIES as _func_statements
    keeps them (MARKS). A continuation entry (_FUNC_CONT_MARK) the scan
    (_func_split_scan) finds a substitution open for is skipped up to the
    close of that substitution, and only its text past the close (when
    not blank) is read; one the scan finds nothing open for is read whole,
    as before. Any other entry is read as it is. With the mode off: each
    entry's bare piece (_func_entry). Pure.
    """
    if _SPLIT_SUBSHELL.get() is not True:
        return tuple(map(_func_entry, entries))
    view = []
    left = ()
    for entry in entries:
        piece = _func_entry(entry)
        if not entry.startswith(_FUNC_CONT_MARK) or not left:
            # S144-Q-360: a chain starts at a statement of the body.
            view.append(piece)
            left = _func_split_scan(piece, ())[1]
            continue
        # LEFT is then what the text past the close leaves open.
        close, left = _func_split_scan(piece, left)
        if close is not None and piece[close:].strip():
            view.append(piece[close:])
    return tuple(view)


def _func_statements(state: dict, name: str, *, sub: bool = False,
                     marks: bool = False) -> tuple:
    """Return the body STATE defines for NAME, up to its return.

    S144-Q-344: the statements before _FUNC_RETURN_MARK (all of them when
    the body holds none). S144-Q-357 (a): with SUB, the subshell body
    ("subdefs"). S144-Q-360: each as _func_entry reads it, or with MARKS
    as kept (a continuation entry keeps its mark). Pure.
    """
    body = state.get("subdefs" if sub else "defs", {}).get(name, ())
    body = (body[:body.index(_FUNC_RETURN_MARK)]
            if _FUNC_RETURN_MARK in body else body)
    return body if marks else tuple(map(_func_entry, body))


def _func_chained(raw: str, begin: int, stop: int) -> bool:
    """Return whether RAW[BEGIN:STOP] is chained to its neighbours.

    S144-Q-344: True when the piece follows `&&`, `||`, `|` or a
    backslash-newline (bash may skip it, or runs it in a child), or comes
    before a `|` or `&` that is no `||` / `&&` (a child). Pure.
    """
    head = raw[:begin].rstrip()
    tail = raw[stop:].lstrip(" \t")
    return (head.endswith(("&&", "||", "|", "\\"))
            or (tail.startswith(("|", "&"))
                and not tail.startswith(("||", "&&"))))


def _func_flat(statement: str, *, opens: int = 0) -> bool:
    """Return whether STATEMENT keeps a later `return` unconditional.

    S144-Q-344: no compound keyword, `!` or `time` word, balanced
    parentheses and backticks, and no here-document, read with quotes
    masked. S144-Q-357 (a): OPENS more `(` than `)` (a subshell body's
    opener). Pure.
    """
    masked = _QUOTED.sub(lambda m: "x" * len(m.group(0)), statement)
    return (masked.count("(") == masked.count(")") + opens
            and masked.count("`") % 2 == 0 and "<<" not in masked
            and _FUNC_COMPOUND_WORDS.isdisjoint(
                _FUNC_FLAT_WORD.findall(masked)))


def _func_return_mark(frames: list, body: list, text: str, *,
                      chained: bool) -> tuple:
    """Return the entries that follow TEXT in BODY: the mark or none.

    S144-Q-344: (_FUNC_RETURN_MARK,) when the mode is True and TEXT (the
    statement BODY ends with, past its heads) is a `return` bash takes
    here: unchained, a _FUNC_RETURN_WORD, the innermost frame the
    function itself (no `{` group), and every statement of BODY flat
    (_func_flat). Pure.
    """
    # S144-Q-357 (a): a subshell body's first entry holds its opening `(`.
    opener = frames[-1][0] == _SUB_FUNC
    if (_FUNC_RETURN.get() is not True or chained
            or frames[-1][0] not in _FUNC_BODY_KINDS
            or not _FUNC_RETURN_WORD.fullmatch(text)
            # S144-Q-360: a continuation entry as its bare piece.
            or not all(_func_flat(_func_entry(entry),
                                  opens=int(opener and not i))
                       for i, entry in enumerate(body))):
        return ()
    return (_FUNC_RETURN_MARK,)


# S144-Q-342: whether the walks also read, at a bash function call, the
# commands of the `{ ... }` body it calls with the walk's values AT THE
# CALL (_func_body_text), so a value set after the definition is the one
# read (`g(){ $C; }; C='git -C <rc> commit -n'; g`: bash looks C up when
# g runs). The body is still read where it is defined (S144-Q-318,
# S144-Q-341); this is one more reading, of the body's text walked as its
# own command seeded with the walk's variables. True reads it; False
# never (the walk before S144-Q-342). Read only under _FUNC_CALL (the
# walks find a call only there). In _has_bypass it only adds a walk to
# the walk's own OR, so it needs no OR layer; _bypass_targets keeps the
# answer without it as its prefix (the OUTERMOST layer,
# _bypass_targets_func_body).
_FUNC_CALL_BODY = contextvars.ContextVar("stop_claim_gate_func_call_body",
                                         default=True)


# S144-Q-357 (b): whether the call-time body walk (_FUNC_CALL_BODY) also
# reads the body behind the call's prefix assignments (`g(){ $C; };
# C='git -C <rc> commit -n' g`: bash makes C visible to the body for the
# call only; measured with Git Bash 5.2.37, nothing persists past it), and
# so does a nested call's callee text (_func_body_text). The text without
# them is still walked, so in _has_bypass it only adds a walk to the walk's
# own OR and needs no OR layer (a prefix that REPLACES a counted value,
# `C=<git>; C=true g`, stays counted: fail closed); _bypass_targets keeps
# the answer without it as its prefix (the OUTERMOST layer,
# _bypass_targets_call_prefix). True reads it; False never (the walk
# before S144-Q-357).
_FUNC_CALL_PREFIX = contextvars.ContextVar(
    "stop_claim_gate_func_call_prefix", default=True)
# S144-Q-357 (b): a bash assignment word (not a PowerShell `$NAME=` or
# `$scope:NAME=`), its value (quoted pieces, a `$( ... )` or backtick
# substitution, and characters that end no word), then a blank and a word
# that is no separator or closer: a prefix assignment on a command.
# S144-Q-374: a double-quoted piece keeps its backslash escapes (`\"`),
# and an unquoted backslash escapes any character, a newline included
# (bash removes a backslash-newline, so `C=<git>\<newline> g` still
# calls g; measured with Git Bash 5.2.37); a plain character is no
# backslash, so each piece is read one way (linear on an unclosed quote).
_FUNC_CALL_PREFIX_HINT = re.compile(
    r"(?<![$\w:.-])[A-Za-z_]\w*\+?="
    r"(?:'[^']*'|\"(?:[^\"\\]|\\[\s\S])*\"|\$\([^)]*\)|`[^`]*`"
    r"|\\[\s\S]|[^\s'\"`;&|()<>\\])*"
    r"[ \t]+(?![\s;&|)}])")


# S144-Q-357 (a): whether the call machinery (_func_calls) also defines a
# bash function whose body is a `( ... )` subshell (`g() ( $C ); C='git
# -C <rc> commit -n'; g`: measured with Git Bash 5.2.37, bash runs the
# held command for every head spelling, a lone head then `(`, nested
# parens and groups in the body, a `{` caller and callee, and a prefix on
# the call), so its call walks the body's text with the values at the
# call, as S144-Q-342 walks a `{` body's (_func_call_read). The body is
# held apart ("subdefs" of _func_call_state) and never replayed: a
# subshell keeps nothing it assigns (S144-Q-330, S144-Q-340). A subshell
# head opens its own frame (_past_heads), so a statement of a nested
# subshell function moves out of the `{` body that holds it, and that
# body's replay can lose a value it held before; so a top-level
# _has_bypass of a command _func_call_sub_hint names is the walk without
# the reading OR the walk with it, and _bypass_targets keeps the answer
# without it as its prefix (the OUTERMOST layer of both readers). True
# reads it; False never (the walk before S144-Q-357 (a)).
_FUNC_CALL_SUB = contextvars.ContextVar("stop_claim_gate_func_call_sub",
                                        default=True)
# S144-Q-357 (a): the frame kind of a subshell body in _func_calls, the
# kinds whose frame holds a function body, and the name a plain `(`
# frame inside a subshell body carries (no function name can spell it).
_SUB_FUNC = "sfunc"
_FUNC_BODY_KINDS = frozenset({"func", _SUB_FUNC})
_SUB_PAREN_FRAME = "\x00subparen\x00"
# S144-Q-357 (a): a subshell body's `(` behind a `NAME()` head, or a
# `function NAME` head with or without its `( )` (not an arithmetic
# `((`, not the `( )` of the head itself).
_FUNC_CALL_SUB_HINT = re.compile(
    r"\([ \t]*\)\s*\((?!\()"
    r"|(?<![\w-])function[ \t]+[^\s()]+[ \t]*(?:\([ \t]*\)\s*)?"
    r"\((?![ \t]*\))(?!\()")


def _func_call_sub_hint(command: str) -> bool:
    """Return whether COMMAND may call a subshell-bodied function.

    S144-Q-357 (a): only such a command (_func_call_body_hint, and a
    _FUNC_CALL_SUB_HINT match) reads differently under _FUNC_CALL_SUB.
    Pure.
    """
    return bool(_func_call_body_hint(command)
                and _FUNC_CALL_SUB_HINT.search(command))


def _func_call_prefix_hint(command: str) -> bool:
    """Return whether COMMAND may call a function behind a prefix word.

    S144-Q-357 (b): only such a command (_func_call_body_hint, and a
    _FUNC_CALL_PREFIX_HINT match) reads differently under
    _FUNC_CALL_PREFIX. Pure.
    """
    return bool(_func_call_body_hint(command)
                and _FUNC_CALL_PREFIX_HINT.search(command))


def _func_call_body_hint(command: str) -> bool:
    """Return whether COMMAND may read a held body command at a call.

    Only such a command (an `=`, a `$` and a function head, S144-Q-342;
    S144-Q-351: _func_head_hint) reads differently under _FUNC_CALL_BODY.
    S144-Q-361: under _FUNC_CALL_ARGS a positional reference stands for
    the `=` (a call binds it, _func_args_hint); S144-Q-368: so does,
    under _FUNC_CALL_ALL too, a `$@` / `$*` (_func_pos_hint). Pure.
    """
    if "=" not in command and not _func_pos_hint(command):
        return False
    return bool("$" in command and _func_head_hint(command))


# S144-Q-357 (c): whether the call machinery (_func_calls) also names a
# call made inside a `( ... )` subshell (`g(){ $C; }; C='git -C <rc>
# commit -n'; (g)`: measured with Git Bash 5.2.37, bash runs the held
# command), so its body text is walked with the values at the call, as
# S144-Q-342 walks a plain call's (_func_call_read). A statement opening
# with `(` (not `((`, an arithmetic command) is read past its leading
# parens, and one ending a subshell (an unmatched `)`) up to that `)`
# (_paren_call_text). The call is recorded as "parencall" and no name is
# returned for it, so nothing is replayed (a subshell keeps no
# assignment, S144-Q-330). In _has_bypass it only adds a walk to the
# walk's own OR, so it needs no OR layer; _bypass_targets keeps the
# answer without it as its prefix (the OUTERMOST layer,
# _bypass_targets_paren_call). True reads it; False never (the walk
# before S144-Q-357 (c)).
_FUNC_PAREN_CALL = contextvars.ContextVar("stop_claim_gate_func_paren_call",
                                          default=True)
# S144-Q-357 (c): a `(` that opens a subshell on a word (not `$(`, `<(`,
# `>(`, `=(` or `@(`, not a `NAME()` head's `( )`, not on a `$` value).
_FUNC_PAREN_CALL_HINT = re.compile(
    r"(?<![$<>=@])\((?![ \t]*\))[ \t(]*[\w'\"\\]")


def _func_paren_call_hint(command: str) -> bool:
    """Return whether COMMAND may call a function inside `( ... )`.

    S144-Q-357 (c): only such a command (_func_call_body_hint, and a
    _FUNC_PAREN_CALL_HINT match) reads differently under
    _FUNC_PAREN_CALL. Pure.
    """
    return bool(_func_call_body_hint(command)
                and _FUNC_PAREN_CALL_HINT.search(command))


def _paren_marks(text: str) -> list:
    """Return the (index, char) of each `(` / `)` TEXT holds unquoted.

    S144-Q-357 (c): a paren inside '...' or "..." or after a backslash is
    not one. Pure.
    """
    marks = []
    quote = None
    i = 0
    while i < len(text):
        char = text[i]
        if quote is not None:
            if char == quote:
                quote = None
            elif char == "\\" and quote == '"':
                i += 1
        elif char == "\\":
            i += 1
        elif char in "'\"":
            quote = char
        elif char in "()":
            marks.append((i, char))
        i += 1
    return marks


def _paren_close_at(text: str) -> "int | None":
    """Return the index of TEXT's first unmatched `)`, or None.

    S144-Q-357 (c): as _paren_marks counts them. Pure.
    """
    depth = 0
    for index, char in _paren_marks(text):
        depth += 1 if char == "(" else -1
        if depth < 0:
            return index
    return None


def _paren_lead_strip(text: str) -> "tuple[str, int]":
    """Return TEXT past its leading subshell parens, and their count.

    S144-Q-357 (c): each leading `(` and the blanks after it, stopping at
    `((` (an arithmetic command, measured: `((g))` calls nothing). Pure.
    """
    count = 0
    while text.startswith("(") and not text.startswith("(("):
        text = text[1:].lstrip()
        count += 1
    return text, count


def _paren_call_text(text: str, *, closes: bool = True) -> "str | None":
    """Return the subshell text TEXT (a statement past its heads) runs.

    S144-Q-357 (c): for TEXT opening with a subshell `(`
    (_paren_lead_strip), TEXT past its leading parens, up to its first
    unmatched `)`; with CLOSES, for other TEXT holding an unmatched `)`
    (it closes a subshell), TEXT up to it; None otherwise. Pure.
    """
    inner, count = _paren_lead_strip(text)
    if not count and not closes:
        return None
    cut = _paren_close_at(inner)
    if cut is None:
        return inner if count else None
    return inner[:cut]


def _paren_track(state: dict, text: str) -> bool:
    """Return whether TEXT's first unmatched `)` closes a subshell.

    S144-Q-357 (c): STATE's "parens" holds the parens the statements read
    so far left open, True for a subshell `(` that opens a statement
    (_paren_lead_strip), False for any other (`$(`, `<(`, `=(`, a head's
    `()`, `$((`); TEXT's parens update it. True when the first `)` TEXT
    leaves unmatched closes a subshell an earlier statement opened, so
    ` g)` in `(true; g)` reads as a call and ` g)` in `x=$(true; g)` (a
    substitution, S144-Q-343's) does not.
    """
    stack = state.setdefault("parens", [])
    body, count = _paren_lead_strip(text)
    stack.extend([True] * count)
    depth = 0
    closes = False
    for _index, char in _paren_marks(body):
        if char == "(":
            stack.append(False)
            depth += 1
            continue
        popped = stack.pop() if stack else False
        depth -= 1
        if depth == -1 and not count:
            closes = popped
    return closes


# S144-Q-357 (c): the heads _paren_heads_past drops in front of a `(`: the
# bash keyword heads (_KEYWORD_ASSIGN_HEADS) and `time` (measured with
# Git Bash 5.2.37: `time (g)` runs g).
_PAREN_CALL_HEADS = _KEYWORD_ASSIGN_HEADS | {"time"}
# S144-Q-430: the parts of `str.split(None, 1)` when a word has a rest
# (head and rest), named so the PLR2004 census stays level.
_HEAD_AND_REST = 2


def _paren_heads_past(text: str) -> str:
    """Return TEXT past the keyword heads in front of a `(`.

    S144-Q-357 (c): TEXT's leading _PAREN_CALL_HEADS words are dropped
    when a word opening with `(` follows them (`! (g)`, `then ! (g)`,
    `time (g)`): _past_heads reads that `(g)` as a case arm's pattern and
    keeps the heads. TEXT itself otherwise. S144-Q-377: under
    _PAREN_CASE_ARM a case arm's pattern (_paren_arm_past) is dropped too,
    in any order with the heads (`x) (g)`, `case x in x) ! (g)`). Pure.
    """
    arms = _PAREN_CASE_ARM.get() is True
    rest = text
    parts = rest.split(None, 1)
    while len(parts) == _HEAD_AND_REST:
        if parts[0] in _PAREN_CALL_HEADS:
            rest = parts[1]
        else:
            past = _paren_arm_past(rest) if arms else None
            if past is None:
                break
            rest = past
        parts = rest.split(None, 1)
    return rest if rest is not text and rest.startswith("(") else text


# S144-Q-377: whether _paren_heads_past also drops a case arm's pattern in
# front of a `(` (`g(){ $C; }; C='git -C <rc> commit -n'; case x in x)
# (g);; esac`: measured with Git Bash 5.2.37, bash runs the held command
# behind `case W in P)`, `P )`, `(P)`, a later arm, `P|Q)`, and `!`,
# `time` or `{` between the arm and the `(`). _past_heads reads the `(g)`
# behind such an arm as a second arm pattern, so it strips nothing, and
# _paren_heads_past dropped keyword heads only: no `(` opened the
# statement, the arm's `)` was read as its first unmatched close, and the
# body bash runs was never walked (fail open). The arm is read as
# _keyword_assign_split reads one (_case_arm_end, where
# _case_arm_is_syntax says the close is bash's), only when a word opening
# with `(` follows the heads, so a pattern `(g)` stays a pattern. The
# arm's `)` is no longer tracked as a close (_paren_track reads the text
# past it), which can change what a later statement's `)` closes, so a
# top-level _has_bypass of a command _paren_case_arm_hint names is the
# walk without the reading OR the walk with it, and _bypass_targets keeps
# the answer without it as its prefix (the OUTERMOST layer of both
# readers). A glued close (`x)(g)`) is one word and no arm here, as
# everywhere in the walk (S144-Q-403). True reads it; False never (the
# walk before S144-Q-377).
_PAREN_CASE_ARM = contextvars.ContextVar("stop_claim_gate_paren_case_arm",
                                         default=True)
# S144-Q-377: a `)` and blanks, then blank-separated words, then a `(`.
_PAREN_CASE_ARM_HINT = re.compile(r"\)[ \t]+(?:[^\s()]+[ \t]+)*\(")


def _paren_case_arm_hint(command: str) -> bool:
    """Return whether COMMAND may call a function in `( ... )` in an arm.

    S144-Q-377: only such a command (_func_paren_call_hint, and a
    _PAREN_CASE_ARM_HINT match) reads differently under _PAREN_CASE_ARM.
    Pure.
    """
    return bool(_func_paren_call_hint(command)
                and _PAREN_CASE_ARM_HINT.search(command))


def _paren_arm_past(text: str) -> "str | None":
    """Return TEXT past a leading case arm's pattern, or None.

    S144-Q-377: the arm _case_arm_end finds on TEXT's raw words (`case W
    in P)`, `P)` or `P )`), when _case_arm_is_syntax reads its close as
    bash's and a word follows it; None otherwise. Pure.
    """
    found = list(_TOKEN.finditer(text))
    raw = [match.group(0) for match in found]
    arm = _case_arm_end(raw)
    if not arm or arm >= len(raw):
        return None
    if not _case_arm_is_syntax(raw, arm, arm, None, raw):
        return None
    return text[found[arm].start():]


def _func_paren_record(state: dict, text: str, name: "str | None") -> None:
    """Record in STATE the function TEXT calls inside `( ... )`.

    S144-Q-357 (c), as _FUNC_PAREN_CALL says: TEXT's parens are tracked
    (_paren_track); "parencall" is (name, sub) for a call to a function
    STATE defines (SUB: only a subshell body, under _FUNC_CALL_SUB), made
    in a statement a subshell `(` opens or one whose unmatched `)` closes
    a subshell, and "prefix" its call's prefix words, when the old reading
    names no call (NAME, _call_parts' answer, is defined by neither
    kind). Nothing is recorded otherwise. S144-Q-379: under _FUNC_PAREN_CD
    (with _FUNC_PAREN_CALL on or off) the parens are tracked too, and
    "parenopen" is (name, the count of parens left open) when the call is
    to a `{` body and TEXT opens with a subshell `(` it leaves open (`(g`,
    not `(g)`), with "args" the words that call passes.
    """
    paren_call = _FUNC_PAREN_CALL.get() is True
    if not paren_call and _FUNC_PAREN_CD.get() is not True:
        return
    text = _paren_heads_past(text)
    closes = _paren_track(state, text)
    if name in state["defs"] or state.get("subcall") is not None:
        return
    inner = _paren_call_text(text, closes=closes)
    if inner is None:
        return
    rest, opened = _past_heads(inner.strip())
    lead, called = _call_parts(rest)
    # S144-Q-369: a call in another case, as _FUNC_PS_CASE says.
    called = _func_ps_case_name(state, called)
    _func_paren_open(state, text, (called, rest, opened))
    if not paren_call:
        return
    subdefs = (state.get("subdefs", {})
               if _FUNC_CALL_SUB.get() is True else {})
    if called in state["defs"]:
        state["parencall"] = (called, False)
    elif called in subdefs:
        state["parencall"] = (called, True)
    else:
        return
    state["prefix"] = lead
    # S144-Q-361: and the words that call passes.
    state["args"] = _call_args(rest)


def _func_paren_open(state: dict, text: str, call: tuple) -> None:
    """Record in STATE a call TEXT makes in the subshell it leaves open.

    S144-Q-379, as _FUNC_PAREN_CD says. CALL is (called, rest, opened):
    the name the call inside the parens runs, its text past its heads
    and the frames those heads open (_past_heads). "parenopen" is
    (CALLED, the count of parens left open, "parens") and "args" the
    words REST passes, when the mode is on, CALLED is a `{` body STATE
    defines, no function head stands in front of it (`(h(){ g`: a body,
    not a call) and TEXT (past its keyword heads) opens with a subshell
    `(` it does not close (`(g`, `( (g`; not `(g)` or `(g x) y`).
    Nothing is recorded otherwise.
    """
    called, rest, opened = call
    if (_FUNC_PAREN_CD.get() is not True or called not in state["defs"]
            or any(kind in {"func", _SUB_FUNC} for kind, _name in opened)):
        return
    body, count = _paren_lead_strip(text)
    if not count or _paren_close_at(body) is not None:
        return
    state["parenopen"] = (called, len(state.get("parens", ())))
    # S144-Q-361: the words that call passes (None: binds none).
    state["args"] = _call_args(rest)


def _func_glued(statements: tuple) -> list:
    """Return (text, glued) for each line STATEMENTS make (S144-Q-360).

    STATEMENTS are a body's entries as kept (_func_statements MARKS). A
    statement continuation entries follow is its text past its heads
    (_past_heads of _bare, as _func_body_text reads a statement) with
    each one's separator and piece appended, GLUED True: the
    substitution a statement break split, whole again. Any other
    statement is itself, GLUED False. Pure.
    """
    lines = []
    for entry in statements:
        if not entry.startswith(_FUNC_CONT_MARK) or not lines:
            lines.append((_func_entry(entry), False))
            continue
        _mark, link, piece = entry.split(_FUNC_CONT_MARK, 2)
        text, glued = lines[-1]
        if not glued:
            text = _past_heads(_bare(text))[0]
        lines[-1] = (text + link + piece, True)
    return lines


def _func_body_text(state: dict, name: str, depth: int = 0, *,
                    prefix: bool = False, sub: bool = False) -> str:
    """Return the text bash runs calling NAME, as STATE defines it.

    S144-Q-342: each statement of NAME's body past its heads
    (_past_heads, as _func_replay reads it), one per line; a statement
    calling a function STATE defines is replaced by that function's own
    text, nothing past _FUNC_CALL_DEPTH. S144-Q-357 (b): with PREFIX,
    that text follows the call's prefix assignment words, one per line
    (_call_parts), when it is not empty. S144-Q-357 (a): with SUB, NAME's
    subshell body; and, under _FUNC_CALL_SUB, a call to a name only a
    subshell body defines is replaced by that body's text too.
    S144-Q-360: a statement continuation entries follow is one line with
    them glued on (_func_glued), never replaced by a called body.
    S144-Q-428: a call read in NAME's `{` body resolves through
    _func_redef_view (NAME's own name: the inner body NAME defines). Pure.
    """
    lines = []
    subdefs = (state.get("subdefs", {})
               if _FUNC_CALL_SUB.get() is True else {})
    statements = _func_statements(state, name, sub=sub, marks=True)
    if not sub:
        state = _func_redef_view(state, name)
    # S144-Q-344: nothing past an unconditional `return`.
    for statement, glued in _func_glued(statements):
        if glued:
            lines.append(statement)
            continue
        rest, _opened = _past_heads(_bare(statement))
        lead, called = _call_parts(rest)
        called_sub = called not in state["defs"] and called in subdefs
        if called in state["defs"] or called_sub:
            if depth + 1 < _FUNC_CALL_DEPTH and _func_nested_kept(
                    state, called, depth + 1, sub=called_sub):
                # S144-Q-426: the call stays; the body's walk makes it.
                lines.append(rest)
            elif depth + 1 < _FUNC_CALL_DEPTH:
                text = _func_body_text(state, called, depth + 1,
                                       prefix=prefix, sub=called_sub)
                if prefix and text.strip():
                    text = "\n".join((*lead, text))
                lines.append(text)
            continue
        lines.append(_func_closed_line(statement, rest))
    return "\n".join(line for line in lines if line.strip())


def _func_closed_line(statement: str, rest: str) -> str:
    """Return the body-text line for STATEMENT, REST past its heads.

    S144-Q-437: under _PAREN_LOCAL_CLOSED, a statement holding a `local`
    word (_LOCAL_HINT) whose raw text past its heads leads with a `(`
    that closes in it (_paren_closed_here) keeps that raw text, so the
    body's walk sees the `(` close (_bare dropped the `)`, and `f(){ (
    local C=<git> )` read as an open `( local C=<git>`); else REST. Only
    such a statement: a subshell body's own `(` or `)` can sit in the raw
    text (`g()` then `( $C )`; `g() ( ( $C ) )`), which REST drops, and
    for a `local` either reading holds nothing past the statement. Pure.
    """
    if (_PAREN_LOCAL_CLOSED.get() is not True
            or _LOCAL_HINT.search(rest) is None):
        return rest
    raw, _opened = _past_heads(statement.strip())
    return raw if _paren_closed_here(raw) else rest


def _func_nested_kept(state: dict, called: str, depth: int, *,
                      sub: bool) -> bool:
    """Return whether a body's call to CALLED stays a statement (S144-Q-426).

    True under _FUNC_CALL_NESTED and _FUNC_CALL_ARGS when CALLED's own
    text at DEPTH (_func_body_text, with prefix words, as
    _func_pos_bindable reads it; SUB: its subshell body) reads a position:
    that position is bound by this call's words, not by the body's. Pure.
    """
    if (_FUNC_CALL_NESTED.get() is not True
            or _FUNC_CALL_ARGS.get() is not True):
        return False
    return _func_pos_refs(_func_body_text(state, called, depth, prefix=True,
                                          sub=sub))


def _func_call_nested_hint(command: str) -> bool:
    """Return whether COMMAND reads differently under _FUNC_CALL_NESTED.

    S144-Q-426: only a COMMAND _func_args_hint names (a function head and
    a positional reference) with a second function head (_FUNC_ASSIGN_HINT)
    does, and only with that mode and _FUNC_CALL_ARGS on. Pure.
    """
    return bool(_FUNC_CALL_NESTED.get() is True
                and _FUNC_CALL_ARGS.get() is True
                and (len(_FUNC_ASSIGN_HINT.findall(command))
                     >= _FUNC_NESTED_HEADS)
                and _func_args_hint(command))


def _func_nested_sdefs_hint(command: str) -> bool:
    """Return whether COMMAND may keep a call to a subshell body.

    S144-Q-426: a COMMAND _func_call_nested_hint names with a subshell
    function head (_FUNC_CALL_SUB_HINT): a call kept in a body
    (_func_nested_kept) to such a body is made by the body's walk, which
    needs the subshell bodies handed on (_FUNC_SUB_SDEFS). Pure.
    """
    return bool(_func_call_nested_hint(command)
                and _FUNC_CALL_SUB_HINT.search(command))


def _func_call_read(state: dict, statement: str,
                    on_call: functools.partial,
                    on_subs: "functools.partial | None" = None,
                    *, chained: bool = False) -> "str | None":
    """Return _func_calls' answer for STATEMENT, reading its body too.

    S144-Q-342, as _FUNC_CALL_BODY says: when STATEMENT calls a function
    STATE defines and the mode is True, ON_CALL gets the body's text
    (_func_body_text) before the walk reads the next statement.
    S144-Q-343: ON_SUBS, when given, first gets STATE and STATEMENT, so
    the bodies of STATEMENT are read with the functions defined before it
    (_func_sub_queue, _func_sub_placed). S144-Q-344: CHAINED is handed
    on to _func_calls. S144-Q-357 (b): under _FUNC_CALL_PREFIX, ON_CALL
    then gets the body's text behind the call's prefix assignments too
    (_func_body_text with prefix), when it differs. S144-Q-357 (c): so do
    the texts of a call inside `( ... )` ("parencall"). S144-Q-428: the
    inner body a call of the last statement defined is defined first
    (_func_redef_apply), and a call STATEMENT makes of a name whose body
    redefines it is noted for the next one (_func_redef_note).
    """
    _func_redef_apply(state)
    if on_subs is not None:
        # S144-Q-343: STATE still holds only the functions defined before.
        on_subs(state, statement)
    name = _func_calls(state, statement, chained=chained)
    _func_redef_note(state, name)
    if name is not None and _FUNC_CALL_BODY.get() is True:
        _func_call_texts(state, name, on_call, sub=False)
    # S144-Q-357 (a): a subshell body it calls (no name: no replay).
    sub = state.get("subcall")
    if (sub is not None and _FUNC_CALL_BODY.get() is True
            and _FUNC_CALL_SUB.get() is True):
        _func_call_texts(state, sub, on_call, sub=True)
    # S144-Q-357 (c): a call inside `( ... )` (no name: no replay).
    paren = state.get("parencall")
    if paren is not None and _FUNC_CALL_BODY.get() is True:
        _func_call_texts(state, paren[0], on_call, sub=paren[1])
    return name


def _func_call_texts(state: dict, name: str, on_call: functools.partial,
                     *, sub: bool) -> None:
    """Hand ON_CALL the texts bash runs calling NAME (_func_call_read).

    S144-Q-342: NAME's body text (_func_body_text; SUB: its subshell
    body, S144-Q-357 (a)), when not empty; S144-Q-357 (b): under
    _FUNC_CALL_PREFIX, then that text behind the call's prefix
    assignments, when it differs.
    """
    # S144-Q-361: the words the call passes, when the body binds them.
    args = (state.get("args")
            if _func_pos_bindable(state, name, sub=sub) else None)
    body = _func_body_text(state, name, sub=sub)
    lead, text = state.get("prefix", ()), ""
    if _FUNC_CALL_PREFIX.get() is True:
        text = _func_body_text(state, name, prefix=True, sub=sub)
        if text:
            text = "\n".join((*lead, text))
    # S144-Q-428: the body's walk gets the inner body NAME's own body
    # defines under NAME (_func_redef_view), only while it is handed on.
    view = state if sub else _func_redef_view(state, name)
    outer = state["defs"].get(name, _FUNC_POS_NONE)
    if view is not state:
        state["defs"][name] = view["defs"][name]
    try:
        if body:
            _func_on_call(on_call, body, args)
        if text and text != body:
            # S144-Q-361: a prefix word reads the caller's positions.
            _func_on_call(on_call, text,
                          None if _func_pos_refs(" ".join(lead)) else args)
    finally:
        if view is not state:
            if outer is _FUNC_POS_NONE:
                state["defs"].pop(name, None)
            else:
                state["defs"][name] = outer


def _func_on_call(on_call: functools.partial, text: str,
                  args: "tuple | None") -> None:
    """Hand ON_CALL TEXT, with ARGS bound when given (S144-Q-361).

    ON_CALL (_func_body_seed, _func_body_placed) gets ARGS as its
    keyword when they are not None, so a call that binds none hands
    exactly what it handed before.
    """
    if args is None:
        on_call(text)
    else:
        on_call(text, args=args)


def _func_pos_bindable(state: dict, name: str, *, sub: bool) -> bool:
    """Return whether NAME's body text binds its call's words (S144-Q-361).

    True when the mode is on, the body's own statements read a position
    (_func_pos_refs) and none may move them (_func_moves), and no body
    it calls, whose text _func_body_text puts in its own (with prefix
    words, as _FUNC_CALL_PREFIX reads it), reads one: that body's own
    call binds those, not this one. Pure.
    """
    if _FUNC_CALL_ARGS.get() is not True:
        return False
    statements = _func_statements(state, name, sub=sub)
    if (not _func_pos_refs("\n".join(statements))
            or _func_moves(statements)):
        return False
    if (_FUNC_CALL_NESTED.get() is True
            and _FUNC_CALL_ARGS.get() is True):
        # S144-Q-426: such a body's call stays a statement
        # (_func_nested_kept), so no body it calls puts its text in.
        return True
    subdefs = (state.get("subdefs", {})
               if _FUNC_CALL_SUB.get() is True else {})
    for statement in statements:
        _lead, called = _call_parts(_past_heads(_bare(statement))[0])
        called_sub = called not in state["defs"] and called in subdefs
        if ((called in state["defs"] or called_sub)
                and _func_pos_refs(_func_body_text(
                    state, called, 1, prefix=True, sub=called_sub))):
            return False
    return True


def _func_body_seed(split: list, variables: dict, body: str, *,
                    calls: "dict | None" = None,
                    args: "tuple | None" = None) -> None:
    """Queue BODY in SPLIT with VARIABLES' seed (S144-Q-342).

    _has_bypass_walk walks each (body, seed) of SPLIT once, after every
    reading, seeded with the walk's values at the call. S144-Q-343: and
    with the functions CALLS (the walk's _func_call_state) defines, when
    BODY names one (_func_sub_vars), so a substitution in it sees them.
    S144-Q-361: and with ARGS, when given, bound to the positions
    (_func_bind).
    """
    variables = _func_bind(variables, args, body)
    item = (body, _seed(_func_sub_vars(calls, body, variables)
                        or variables))
    if item not in split:
        split.append(item)


def _func_body_noted(called: set, on_call: functools.partial, body: str,
                     *, args: "tuple | None" = None) -> None:
    """Add BODY to CALLED, then hand it to ON_CALL (S144-Q-383).

    _has_bypass_walk walks each body in CALLED (a called body's text,
    _func_body_seed queues it) in local scope (_call_local_scope).
    """
    called.add(body)
    _func_on_call(on_call, body, args)


def _func_body_placed(targets: list, at: tuple, walk: tuple, body: str,
                      *, args: "tuple | None" = None) -> None:
    """Extend TARGETS with BODY's placed targets (S144-Q-342).

    BODY is walked from HERE with a copy of VARIABLES (_placed), AT
    being (here, variables), the walk's directory and values at the
    call; WALK is the caller's (depth, extra, expand, late, calls).
    S144-Q-343: and with the functions CALLS (its _func_call_state)
    defines, as _func_body_seed. S144-Q-361: and with ARGS, as
    _func_body_seed. S144-Q-383: in local scope (_call_local_scope).
    S144-Q-386: and recorded in _FUNC_BODY_SEEN, when it records.
    """
    here, variables = at
    variables = _func_bind(variables, args, body)
    depth, extra, expand, late, calls = walk
    placed = _call_local_scope(functools.partial(
        _placed, body, here, _func_sub_vars(calls, body, variables)
        or variables, depth + 1, extra=extra, expand=expand, late=late),
        scoped=True)
    targets.extend(placed)
    seen = _FUNC_BODY_SEEN.get()
    if seen is not None:
        seen.extend(placed)


# S144-Q-343: whether the walks also read a substitution body (a split
# one, S144-Q-283 (a), or a statement's, _statement_bodies) with the bash
# functions defined before it, as a subshell inherits them (`g(){ $C; };
# C='git -C <rc> commit -n'; x=$(g)` runs the commit). The body is walked
# once more with the walk's variables plus _FUNC_SUB_KEY, which holds the
# definitions (_func_sub_vars); the body's walk moves them into its own
# _func_call_state (_func_sub_load), so its call machinery (S144-Q-330,
# S144-Q-342) reads a call and nothing else does: no definition is read
# again where it stands. True reads it; False never (the walk before
# S144-Q-343). Read only under _FUNC_CALL (the walks keep definitions
# only there). In _has_bypass it only adds a walk to the walk's own OR,
# so it needs no OR layer; _bypass_targets keeps the answer without it as
# its prefix (the OUTERMOST layer, _bypass_targets_func_sub_defs).
_FUNC_SUB_DEFS = contextvars.ContextVar("stop_claim_gate_func_sub_defs",
                                        default=True)
# S144-Q-343: the variables key that hands a body's walk the functions
# defined before it: a tuple of (name, body statements), as
# _func_call_state's "defs" holds them (no variable can be named so, as
# _NAMEREF).
_FUNC_SUB_KEY = "\x00funcdefs\x00"
# S144-Q-369: the variables key that hands a body's walk the names a
# keyword head named before it (_func_call_state's "kw", in order), under
# _FUNC_PS_CASE, so a call in another case is looked up there too.
_FUNC_SUB_KW_KEY = "\x00funckw\x00"
# S144-Q-343: where a body is cut into the words a defined name is looked
# up among: blanks, operators, parentheses, quotes, `$`, braces and
# backslashes (`'g'`, `\g` and `$(g)` name g, as _call_name reads them).
_FUNC_SUB_WORD_CUT = re.compile(r"[\s;&|()<>`'\"{}$\\]+")
# S144-Q-376: whether the hand-off (_func_sub_vars) also names and carries
# the subshell bodies (_func_call_state's "subdefs", S144-Q-357 (a)), so a
# substitution calling a subshell-bodied function is walked with it
# (`g() ( $C ); C='git -C <rc> commit -n'; x=$(g)`: measured with Git
# Bash 5.2.37, bash runs the held command for every substitution opener,
# a `{` or subshell caller of either kind, each head spelling, a prefix
# on the call and a `{` body that runs the substitution at its own call).
# The hand-off named and carried the `{` bodies ("defs") only, so such a
# body was walked with no such function and the held command was missed
# (fail open). The bodies go under their own key (_FUNC_SUB_SDEFS_KEY)
# into the body walk's "subdefs" (_func_sub_load); a name defined both
# ways keeps the `{` body at the call, as the walk outside a substitution
# does. A loaded subshell body changes how the body walk reads a call it
# already walked, so a top-level _has_bypass of a command
# _func_sub_sdefs_hint names is the walk without the reading OR the walk
# with it, and _bypass_targets keeps the answer without it as its prefix
# (the OUTERMOST layer of both readers). True reads it; False never (the
# walk before S144-Q-376).
_FUNC_SUB_SDEFS = contextvars.ContextVar("stop_claim_gate_func_sub_sdefs",
                                         default=True)
# S144-Q-376: the variables key that hands a body's walk the subshell
# bodies defined before it, as _FUNC_SUB_KEY hands the `{` bodies.
_FUNC_SUB_SDEFS_KEY = "\x00funcsdefs\x00"


def _func_sub_sdefs_hint(command: str) -> bool:
    """Return whether COMMAND may call a subshell body in a substitution.

    S144-Q-376: only such a command (_func_sub_defs_hint, and a subshell
    function head, _FUNC_CALL_SUB_HINT) reads differently under
    _FUNC_SUB_SDEFS. Pure.
    """
    return bool(_func_sub_defs_hint(command)
                and _FUNC_CALL_SUB_HINT.search(command))


def _func_sub_sdefs(state: dict) -> dict:
    """Return the subshell bodies STATE hands on (S144-Q-376).

    STATE's "subdefs" (_func_call_state) under _FUNC_SUB_SDEFS; none with
    the mode off. Pure.
    """
    if _FUNC_SUB_SDEFS.get() is not True:
        return {}
    return state.get("subdefs", {})


def _func_sub_defs_hint(command: str) -> bool:
    """Return whether COMMAND may read a call inside a substitution.

    Only such a command (a function head and a substitution opener:
    `$(`, a backtick, `<(` or `>(`, S144-Q-343; S144-Q-351:
    _func_head_hint) reads differently under _FUNC_SUB_DEFS. Pure.
    """
    return bool(any(opener in command for opener in ("$(", "`", "<(", ">("))
                and _func_head_hint(command))


def _func_sub_names(state: "dict | None", text: str) -> bool:
    """Return whether TEXT names a function STATE defines (S144-Q-343).

    A name is a word of TEXT cut at _FUNC_SUB_WORD_CUT; False when the
    mode is off or STATE is None or defines none. S144-Q-376: a subshell
    body's name too (_func_sub_sdefs). Pure.
    """
    if state is None or _FUNC_SUB_DEFS.get() is not True:
        return False
    sdefs = _func_sub_sdefs(state)
    if not state["defs"] and not sdefs:
        return False
    words = set(_FUNC_SUB_WORD_CUT.split(text))
    if any(name in words for name in state["defs"]):
        return True
    if any(name in words for name in sdefs):
        return True
    # S144-Q-369: or names one in another case, as _FUNC_PS_CASE says.
    return any(_func_ps_case_name(state, word) in state["defs"]
               for word in words) if state.get("kw") else False


def _func_sub_vars(state: "dict | None", body: str,
                   variables: dict) -> "dict | None":
    """Return VARIABLES plus STATE's functions for BODY's walk, or None.

    S144-Q-343, as _FUNC_SUB_DEFS says: a copy of VARIABLES whose
    _FUNC_SUB_KEY holds every function STATE (_func_call_state) defines
    (a called body may call another), when BODY names one of them
    (_func_sub_names); None otherwise. S144-Q-369: under _FUNC_PS_CASE,
    and whose _FUNC_SUB_KW_KEY holds STATE's keyword-headed names, in
    order, when it has any. S144-Q-376: and whose _FUNC_SUB_SDEFS_KEY
    holds STATE's subshell bodies (_func_sub_sdefs), when it has any.
    Pure.
    """
    if not _func_sub_names(state, body):
        return None
    seeded = {**variables, _FUNC_SUB_KEY: tuple(state["defs"].items())}
    if _FUNC_PS_CASE.get() is True and state.get("kw"):
        seeded[_FUNC_SUB_KW_KEY] = tuple(state["kw"])
    sdefs = _func_sub_sdefs(state)
    if sdefs:
        seeded[_FUNC_SUB_SDEFS_KEY] = tuple(sdefs.items())
    return seeded


def _func_sub_defining(state: dict, statement: str) -> bool:
    """Return whether STATEMENT stands inside a function being defined.

    S144-Q-343: a function frame (or a lone head) STATE (_func_call_state,
    before STATEMENT) holds open, or a function head STATEMENT opens
    (_past_heads). Bash runs no substitution there until the function is
    called, and a call walks its body with the functions then defined
    (_func_body_seed), so the walk reads none there. Pure.
    """
    if any(kind != "group" for kind, _name, _body in state["frames"]):
        return True
    _rest, opened = _past_heads(_bare(statement))
    # S144-Q-357 (a): a subshell body's head too.
    return any(kind in _FUNC_BODY_KINDS for kind, _name in opened)


def _func_sub_bodies(state: "dict | None", statement: str) -> list:
    """Return the bodies of STATEMENT that name a function STATE defines.

    S144-Q-343: the bodies are _statement_bodies' (a substitution an
    assignment runs, an argument's, backticks), read only when STATEMENT
    names such a function at all and stands in no function being defined
    (_func_sub_defining).
    """
    if (not _func_sub_names(state, statement)
            or _func_sub_defining(state, statement)):
        return []
    return [body for body in _statement_bodies(statement)
            if _func_sub_names(state, body)]


def _func_sub_load(state: "dict | None", variables: dict) -> "dict | None":
    """Return STATE with VARIABLES' _FUNC_SUB_KEY functions (S144-Q-343).

    The key is always removed from VARIABLES, so no other reading sees
    it; the functions are defined in STATE (a _func_call_state, when
    read) as if defined before the walk's first statement.
    """
    defs = variables.pop(_FUNC_SUB_KEY, None)
    if defs and state is not None:
        state["defs"].update(defs)
    # S144-Q-369: and its keyword-headed names, before any the walk reads
    # (the key is always removed too).
    heads = variables.pop(_FUNC_SUB_KW_KEY, None)
    if heads and state is not None:
        state["kw"] = {**dict.fromkeys(heads, True),
                       **dict.fromkeys(
                           (name for name in state.get("kw", {})
                            if name not in heads), True)}
    # S144-Q-376: and its subshell bodies (the key is always removed too;
    # a name in both keeps its `{` body at the call, as _func_call_read
    # looks "defs" up first).
    sdefs = variables.pop(_FUNC_SUB_SDEFS_KEY, None)
    if sdefs and state is not None:
        state.setdefault("subdefs", {}).update(sdefs)
    return state


def _func_sub_queue_one(split: list, state: "dict | None", body: str,
                        variables: dict, piece: str) -> None:
    """Queue BODY in SPLIT with STATE's functions (S144-Q-343).

    _has_bypass_walk walks each (body, seed) of SPLIT once, after every
    reading; nothing is queued when BODY names no function STATE defines
    (_func_sub_vars) or PIECE, the statement that opens BODY, stands in a
    function being defined (_func_sub_defining).
    """
    seeded = _func_sub_vars(state, body, variables)
    if (seeded is not None and not _func_sub_defining(state, piece)
            and (body, _seed(seeded)) not in split):
        split.append((body, _seed(seeded)))


def _split_queue(split: list, state: "dict | None", body: str,
                 variables: dict, piece: str) -> None:
    """Queue the split BODY in SPLIT with VARIABLES' seed (S144-Q-283 (a)).

    S144-Q-343: then once more with STATE's functions
    (_func_sub_queue_one), PIECE being the statement that opens BODY.
    """
    split.append((body, _seed(variables)))
    _func_sub_queue_one(split, state, body, variables, piece)


def _func_sub_queue(split: list, variables: dict, state: "dict | None",
                    statement: str, *, extra: bool) -> None:
    """Queue each body of STATEMENT with STATE's functions (S144-Q-343).

    The bodies are _func_sub_bodies' (EXTRA only, as every body is), each
    queued in SPLIT with VARIABLES, the walk's values before STATEMENT
    (_func_sub_queue_one).
    """
    for body in _func_sub_bodies(state, statement) if extra else ():
        _func_sub_queue_one(split, state, body, variables, statement)


def _split_placed(state: "dict | None", opened: tuple, here: str,
                  variables: dict, depth: int, **walk: bool) -> list:
    """Return the placed targets of a split body (S144-Q-283 (a)).

    OPENED is (body, piece): the body is walked whole from HERE
    (_split_walk of _placed, its own copy of HERE and VARIABLES; WALK is
    _placed's extra / expand / late). S144-Q-343: then once more with
    STATE's functions (_func_sub_vars), unless PIECE, the statement that
    opens it, stands in a function being defined.
    """
    body, piece = opened
    targets = _split_walk(_placed, body, here, variables, depth, **walk)
    seeded = _func_sub_vars(state, body, variables)
    if seeded is not None and not _func_sub_defining(state, piece):
        targets.extend(_split_walk(_placed, body, here, seeded, depth,
                                   **walk))
    return targets


def _func_sub_placed(targets: list, variables: dict, walk: tuple,
                     state: "dict | None", statement: str) -> None:
    """Extend TARGETS with each body of STATEMENT placed (S144-Q-343).

    WALK is the caller's (here, depth, extra, expand, late): each body
    _func_sub_bodies names is placed from HERE with VARIABLES plus
    STATE's functions (_func_sub_vars), its own copy, as a body is; EXTRA
    False (EXTRA off or the legacy walk) reads none.
    """
    here, depth, extra, expand, late = walk
    for body in _func_sub_bodies(state, statement) if extra else ():
        targets.extend(_placed(body, here,
                               _func_sub_vars(state, body, variables),
                               depth + 1, extra=extra, expand=expand,
                               late=late))


def _func_sub_scan(seed: tuple) -> str:
    """Return the statements of the functions SEED hands on, or ''.

    S144-Q-343: the text _has_bypass_walk also scans for its git word and
    variable-use prechecks, so a body that only calls a function (`g`) is
    walked when that function's body holds them. S144-Q-376: the subshell
    bodies SEED hands on too (_FUNC_SUB_SDEFS_KEY), after the `{` ones.
    Pure.
    """
    found = dict.fromkeys((_FUNC_SUB_KEY, _FUNC_SUB_SDEFS_KEY), ())
    for name, value in seed:
        if name in found:
            found[name] = value
    # S144-Q-360: a continuation entry as its bare piece.
    return "\n".join(_func_entry(statement) for value in found.values()
                     for _name, body in value for statement in body)


def _nameref(variables, name):
    """S144-Q-327: the name bash reads or sets for NAME (lower-cased)
    through the references VARIABLES holds (_NAMEREF), followed to the
    end of the chain; NAME itself when it is none, None for a circular
    chain or one longer than _NAMEREF_DEPTH (bash: `warning: A: circular
    name reference`, nothing read). Pure."""
    refs = variables.get(_NAMEREF)
    if not refs:
        return name
    refs = dict(refs)
    seen = {name}
    while name in refs:
        name = refs[name]
        # S144-Q-349: a bare reference (no target yet) reads nothing.
        if not name or name in seen or len(seen) > _NAMEREF_DEPTH:
            return None
        seen.add(name)
    return name


def _nameref_bare(variables: dict, name: str) -> str:
    """Return the bare reference NAME's chain ends at, else "".

    S144-Q-349: NAME (lower-cased) followed through the references
    VARIABLES holds (_NAMEREF, as _nameref) to one with no target yet (a
    bare `declare -n D`); "" when the chain ends at a name, is no
    reference, or is circular. Pure.
    """
    refs = dict(variables.get(_NAMEREF) or ())
    seen = {name}
    while name in refs:
        target = refs[name]
        if not target:
            return name
        if target in seen or len(seen) > _NAMEREF_DEPTH:
            return ""
        seen.add(target)
        name = target
    return ""


def _nameref_aim(variables: dict, name: str, value: str) -> bool:
    """Return whether a bash write of VALUE to NAME aims a bare reference.

    S144-Q-349: measured with Git Bash 5.2, a write to a reference with no
    target (`declare -n D; D=C`, `D+=C`, `declare D=C`, `export D=C`)
    sets its target, never a value: NAME's chain (_nameref_bare) is aimed
    at VALUE (expanded) lower-cased when VALUE is a name; any other VALUE
    leaves it bare (bash: `not a valid identifier`, and the script stops).
    False, VARIABLES unchanged, when NAME's chain ends at no bare one.
    """
    bare = _nameref_bare(variables, name)
    if not bare:
        return False
    if _SH_NAME.fullmatch(value):
        _nameref_set(variables, bare, value.lower())
    return True


def _nameref_written(variables: dict, name: str, value: str) -> str:
    """Return the name a bash write of VALUE to NAME sets, "" for none.

    S144-Q-327 / S144-Q-349: NAME (lower-cased) read through its
    references (_nameref); "" for a circular chain, and for one ending at
    a bare reference, which the write aims instead (_nameref_aim).
    """
    if _nameref_aim(variables, name, value):
        return ""
    return _nameref(variables, name) or ""


def _nameref_declare_bare(variables: dict, name: str,
                          attributes: frozenset) -> None:
    """Record NAME as a bare reference, as a bare `declare -n NAME` does.

    S144-Q-349, measured with Git Bash 5.2: a reference keeps its target;
    an unset NAME, or a function-local one (_LOCAL_SCOPE, no `-g`: bash
    makes a new one), is bare; a NAME holding a name is aimed at it; one
    holding anything else (`D=`, `D=1`) is refused (`invalid variable
    name for name reference`) and stays a plain variable, as does any
    NAME under `-r` (bash refuses every later write to it).
    """
    if "r" in attributes or name in dict(variables.get(_NAMEREF, ())):
        return
    held = variables.get(name)
    if held is None or (_LOCAL_SCOPE.get() is True
                        and "g" not in attributes):
        _nameref_set(variables, name, "")
    elif _SH_NAME.fullmatch(held):
        _nameref_set(variables, name, held.lower())


def _nameref_get(variables, name, default=_UNSET):
    """S144-Q-327: the value NAME (lower-cased) reads in VARIABLES through
    its references (_nameref), DEFAULT when unset or circular."""
    target = _nameref(variables, name)
    if target is None:
        return default
    return variables.get(target, default)


def _nameref_set(variables, name, target):
    """S144-Q-327: record NAME as a reference to TARGET (both lower-cased),
    or drop NAME's reference when TARGET is None. A self reference is
    refused and the old one kept (bash: `nameref variable self references
    not allowed`); one closing a circle is recorded (bash warns; reads of
    it find nothing)."""
    if target == name:
        return
    refs = dict(variables.get(_NAMEREF, ()))
    if target is None:
        refs.pop(name, None)
    else:
        refs[name] = target
    variables[_NAMEREF] = tuple(sorted(refs.items()))


def _declare_reads(statement, local=False, *, bare: bool = False):
    """S144-Q-315: the assignments bash makes running STATEMENT when it is
    a declaration builtin command, as (attributes, [(name, value, append),
    ...], whole) with each name lower-cased and its value as written
    (quotes removed, unexpanded), else None. Pure. A word split inside a
    `$(...)` or backtick substitution is no operand
    (_substitution_marks); an operand holding one has the value None
    (unknown), and WHOLE is False when any word holds or sits inside one.
    Nothing but such values: None (`export r=$(git ...)` stays placed as
    before).

    Grammar, each part measured with Git Bash 5.2 (`declare -p C` after):
    leading prefix assignments (`D=1 declare C=x`); `builtin [--]` and
    `command [-p] [--]` leads; the builtin name read after quote and
    backslash removal (`'declare'`, `\\declare` run it); option words until
    the first other word or `--`, each letter one the builtin takes (any
    other refuses the whole command); then operands, each `NAME=VALUE` or
    `NAME+=VALUE` read after quote removal (`declare 'C=x'` sets C), any
    other operand refused alone (`declare C=x -n` still sets C).
    Nothing is set by `declare -p` / `typeset -p` (either sign: print
    mode), by a `-f` / `-F` (functions), or by `-n` with `-i`. A value
    whose raw text opens with `(` (an array literal; also a quoted one
    under `-a` / `-A`) is not read. ATTRIBUTES holds the declare /
    typeset option letters given with `-` and never with `+` (bash: a
    `+` removes one in either order, `-l +l` and `+l -l` both leave the
    value as written); empty for export and readonly, whose letters
    change no value (`export -n` unexports).

    S144-Q-331: LOCAL (the statement sits inside a function body) also
    reads a `local` builtin, exactly as `declare` (measured with Git Bash
    5.2: the same letters, `-p` / `-f` / `-i` / `-q` as declare's).

    S144-Q-338: the letters each builtin takes are _declare_options'
    (declare / typeset / `local` take `c` under _DECLARE_CAPCASE).

    S144-Q-349: BARE also reads each bare NAME operand of a `-n`
    declaration (`declare -n D`), its value _NAMEREF_BARE."""
    raw = _TOKEN.findall(statement)
    words = _tokens(statement)
    i = 0
    while (i < len(raw) and _BASH_APPEND_HEAD.match(raw[i])
           and _prefix_assign(words[i])):
        i += 1
    while i < len(words):
        lead = words[i].replace("\\", "")
        if lead == "builtin":
            i += 1
            i += i < len(words) and words[i] == "--"
        elif lead == "command":
            i += 1
            i += i < len(words) and words[i] == "-p"
            i += i < len(words) and words[i] == "--"
        else:
            break
    if i >= len(words):
        return None
    builtin = words[i].replace("\\", "")
    if local and builtin == "local":
        builtin = "declare"
    valid = _declare_options().get(builtin)
    if valid is None:
        return None
    i += 1
    minus, plus = set(), set()
    while i < len(words) and len(words[i]) > 1 and words[i][0] in "-+":
        if words[i] == "--":
            i += 1
            break
        letters = set(words[i][1:])
        if not letters <= valid:
            return None
        (minus if words[i][0] == "-" else plus).update(letters)
        i += 1
    if builtin in ("declare", "typeset") and "p" in minus | plus:
        return None
    if minus & {"f", "F"}:
        return None
    letters = minus - plus
    # Only declare / typeset letters change a value (`export -n` unexports).
    attributes = frozenset(letters if builtin in ("declare", "typeset")
                           else ())
    if {"n", "i"} <= attributes:
        return None
    marks, found = _substitution_marks(raw[i:]), []
    for word, token, mark in zip(words[i:], raw[i:], marks):
        if mark == "inside":
            # A word split inside a substitution is no operand.
            continue
        match = _BASH_APPEND.fullmatch(word)
        if not match or token.partition("=")[2].startswith("("):
            # S144-Q-349: a bare `-n` operand is read under BARE.
            found.extend(_declare_bare_operand(
                word, bare=bare and "n" in attributes))
            continue
        if letters & {"a", "A"} and match.group(3).startswith("("):
            # `declare -a C='(a b)'` is an array literal too (measured).
            continue
        found.append((match.group(1).lower(),
                      None if mark == "opens" else match.group(3),
                      bool(match.group(2))))
    if all(value is None for _name, value, _append in found):
        # Nothing but substituted values (`export r=$(git -C <rc>
        # commit)`): not read, as before (S144-Q-265 places it).
        return None
    return attributes, found, all(mark == "plain" for mark in marks)


def _declare_bare_operand(word: str, *, bare: bool) -> list:
    """Return the bare reference a declaration operand declares, as a list.

    S144-Q-349: WORD (an operand after quote removal that is no
    assignment) with BARE (a `-n` declaration read under _declare_reads'
    BARE) gives [(name, _NAMEREF_BARE, False)] when it is a NAME, else
    nothing.
    """
    if bare and _SH_NAME.fullmatch(word):
        return [(word.lower(), _NAMEREF_BARE, False)]
    return []


def _substitution_marks(raw):
    """S144-Q-315: for each of the _TOKEN words RAW, "inside" when it
    starts inside a `$(...)` or backtick substitution an earlier word
    opened, "opens" when it holds one (opened, and maybe closed, in it),
    else "plain". Single-quoted text (outside double quotes) opens
    nothing. Pure."""
    marks = []
    depth = 0
    tick = False
    for token in raw:
        inside = bool(depth or tick)
        opened = False
        single = double = False
        j = 0
        while j < len(token):
            ch = token[j]
            if single:
                single = ch != "'"
            elif ch == "\\":
                j += 1
            elif ch == "'" and not double:
                single = True
            elif ch == '"':
                double = not double
            elif ch == "`":
                tick = not tick
                opened = True
            elif token.startswith("$(", j):
                depth += 1
                opened = True
                j += 1
            elif ch == "(" and depth:
                depth += 1
            elif ch == ")" and depth:
                depth -= 1
            j += 1
        marks.append("inside" if inside else "opens" if opened else "plain")
    return marks


def _declare_value(value, append, attributes, name, variables):
    """S144-Q-315: the value bash holds in NAME after a declaration builtin
    assigns VALUE (as written; APPEND for `+=`) with ATTRIBUTES, or None
    when it sets nothing. `-n`: a reference, read as the value its target
    holds now (a target that is no name sets nothing). `-i`: arithmetic,
    an integer or an error that ends the script (no git word either way):
    _UNSET. Exactly one of `-l` / `-u` / `-c` lower-, upper-cases or
    capitalizes it; two or more leave it as written (measured). A VALUE
    of None (a substitution's output) is unknown: _UNSET."""
    if value is None:
        return _UNSET
    if "n" in attributes:
        if not _SH_NAME.fullmatch(value):
            return None
        return variables.get(value.lower(), _UNSET)
    if "i" in attributes:
        return _UNSET
    held = _expand(value, variables)
    if append:
        held = variables.get(name, "") + held
    case = attributes & {"l", "u", "c"}
    if case == {"l"}:
        held = held.lower()
    elif case == {"u"}:
        held = held.upper()
    elif case == {"c"}:
        held = held.capitalize()
    return held


def _declare_unbare(found: list, live: object) -> list:
    """Return FOUND (_declare_reads') as the _NAMEREF_LIVE mode LIVE reads.

    S144-Q-349: True reads every operand (FOUND as it is). A recording
    run (a list) records no reference: its bare `-n` operands are dropped
    ("nameref" appended to LIVE when there was one), and nothing is left
    when the rest holds only substituted values (the walk before this row
    read no such statement: _declare_reads None). With LIVE False no bare
    operand was read, so FOUND comes back as it is.
    """
    if live is True:
        return found
    kept = [entry for entry in found if entry[1] != _NAMEREF_BARE]
    if len(kept) != len(found):
        live.append("nameref")
    if all(value is None for _name, value, _append in kept):
        return []
    return kept


def _declare_aim(variables: dict, written: str, value: str,
                 attributes: frozenset) -> bool:
    """Return whether a declaration operand aims or declares a bare one.

    S144-Q-349: WRITTEN's operand VALUE (as _declare_reads gives it) with
    ATTRIBUTES, read under _NAMEREF_LIVE True: a bare `-n` operand is
    recorded (_nameref_declare_bare); a value written without `-n` to a
    bare reference aims it (_nameref_aim, the value as _declare_value
    holds it). False for any other operand, VARIABLES unchanged.
    """
    if value == _NAMEREF_BARE:
        _nameref_declare_bare(variables, written, attributes)
        return True
    if "n" in attributes or not _nameref_bare(variables, written):
        return False
    held = _declare_value(value, attributes=attributes, append=False,
                          name=written, variables=variables)
    if held is not None:
        _nameref_aim(variables, written, held)
    return True


def _declare_assigned(statement, variables):
    """S144-Q-315: record the assignments of STATEMENT when it is a bash
    declaration builtin command (_declare_reads), as _DECLARE_ASSIGN
    says. True when it recorded them and the statement holds no
    substitution; one that does is still placed as a command (its
    bodies walked, as before), so it records and returns False. Called
    by _assigned only for a statement no other reading of it records."""
    live = _NAMEREF_LIVE.get()
    # S144-Q-331: a `local` too, inside a function body (_LOCAL_SCOPE).
    # S144-Q-349: a bare `-n` operand too, unless the reading is off.
    # S144-Q-437: but not behind a `(` that closes in the statement.
    read = _declare_reads(statement, local=_LOCAL_SCOPE.get() is True
                          and _PAREN_LOCAL_SKIP.get() != statement,
                          bare=live is not False)
    mode = _DECLARE_ASSIGN.get()
    if read is None or mode is False:
        return False
    if mode is not True:
        mode.append("declare")
        return False
    attributes, found, whole = read
    # S144-Q-349: a recording run reads the statement as the walk before
    # it did (no bare operand).
    found = _declare_unbare(found, live)
    if not found:
        return False
    for written, value, append in found:
        if _declare_aim(variables, written, value, attributes):
            continue
        # S144-Q-327: a value declared through a reference sets its
        # target (`declare -n D=C; declare D=x` sets C); `-n` sets the
        # name itself (`declare -n D=E` re-points D).
        name = (written if "n" in attributes
                else _nameref(variables, written))
        if name is None:
            continue
        held = _declare_value(value, append, attributes, name, variables)
        if held is None:
            continue
        if "n" in attributes and live is True:
            # S144-Q-327: a reference, read at use (_nameref); a
            # substituted target drops it (nothing known to read). A self
            # reference is refused there; the value written below is
            # then NAME's own, unchanged.
            _nameref_set(variables, name,
                         None if value is None else value.lower())
        elif "n" in attributes and live is not False:
            live.append("nameref")
        variables[name] = held
        _held_kind(variables, name, powershell=False)
    return whole


# S144-Q-157: the names a PowerShell assignment set, kept in VARIABLES under
# a key no `$NAME` can spell (_VAR_REF names are \w+, so _expand never reads
# it). PowerShell passes a variable as ONE argument; bash splits an unquoted
# one into words, so _held_words expands the two differently.
_PS_HELD = "\x00ps-held\x00"
_HELD_SPLIT = re.compile(r"""[\s'"]""")


def _held_kind(variables, name, powershell):
    names = set(variables.get(_PS_HELD, ()))
    if powershell:
        names.add(name)
    else:
        names.discard(name)
    variables[_PS_HELD] = frozenset(names)
    # S144-Q-371: a new value is no array (_ps_array_set holds one after).
    arrays = variables.get(_PS_ARRAY)
    if arrays and any(held == name for held, _ in arrays):
        variables[_PS_ARRAY] = frozenset(
            entry for entry in arrays if entry[0] != name)


def _held_words(statement, variables):
    """S144-Q-157: STATEMENT's words after expansion, a PowerShell variable
    (_PS_HELD; `$env:NAME = ...` is one too) kept as one word, a bash one
    split."""
    return _tokens(_held_text(statement, variables))


def _held_raw(statement, variables):
    """S144-Q-306: _held_words(STATEMENT, VARIABLES) before _tokens removes
    their quotes: the same _TOKEN words, index for index."""
    return _TOKEN.findall(_held_text(statement, variables))


# S144-Q-367: whether a PowerShell subexpression whose body is one plain
# variable reference (`$($G)`, `$( $G )`, `$(${G})`, `$($global:G)`) is read
# as that reference, written `${NAME}` so a letter after it stays out of
# the name (`"$($G)t"` -> `"${G}t"`). The walk held a `$( ... )` unknown
# (S144-Q-346), so `$G='gi'; & "$($G)t" -C <rc> commit -n` and `$F='-n';
# git -C <rc> commit "$($F)"` were MISSES, fail open: powershell.exe 5.1
# runs `git -C <rc> commit -n` for both (measured, a `git` stub function).
# In bash `$($G)` RUNS the command `$G` names, so only a name a PowerShell
# statement assigned (_PS_HELD) or a PowerShell-only spelling is read
# (_ps_sub_ref_part). True reads it; False never (the walk before
# S144-Q-367). _has_bypass and _bypass_targets compute the answer with it
# off first and only add to it (_has_bypass_ps_sub_ref,
# _bypass_targets_ps_sub_ref).
_PS_SUB_REF = contextvars.ContextVar("stop_claim_gate_ps_sub_ref",
                                     default=True)
# S144-Q-367: an unescaped `$(` with a `$` as the first thing in its body.
_PS_SUB_REF_HINT = re.compile(r"(?<!`)\$\(\s*\$")
# S144-Q-367: an unescaped `$(` and the blanks after it; the blanks and the
# `)` that close a one-reference body.
_PS_SUB_REF_OPEN = re.compile(r"(?<!`)\$\(\s*")
_PS_SUB_REF_CLOSE = re.compile(r"\s*\)")
_PS_SUB_REF_END = re.compile(r"\s*\Z")
# S144-Q-367: a single-quoted span (read as it is), a double-quoted one, or
# a run of neither; an unclosed quote runs to the end.
_PS_SUB_REF_SPAN = re.compile(r"""'[^']*(?:'|\Z)|"[^"]*(?:"|\Z)|[^'"]+""")


def _ps_sub_ref_hint(command: str) -> bool:
    """Return whether COMMAND may hold a `$(` around a reference.

    S144-Q-367: only such a command reads differently under _PS_SUB_REF.
    Pure.
    """
    return _PS_SUB_REF_HINT.search(command) is not None


def _ps_sub_ref_part(part: str, powershell: frozenset, *,
                     final: bool) -> str:
    """Return PART with each one-reference subexpression as `${NAME}`.

    S144-Q-367: PART is a double-quoted span or an unquoted run. A `$(`
    whose body is one reference (_var_ref) with blanks around it and
    nothing else is rewritten `${NAME}` (its scope kept: `${global:G}`)
    when the name is in POWERSHELL (the walk's _PS_HELD names) or the
    spelling is PowerShell's own (`$global:G`, `$env:G`); anything else is
    left as it is (a member, an index, a `;`, a second word, a bash name
    or a name nothing assigned). The walk reads a _bare statement, whose
    trailing `)` closers are stripped (`git commit $($F`), so in a FINAL
    unquoted run a body that reaches the end is read closed; one with no
    `)` in the source is a parse error there (nothing runs), read the
    same: an over-count, fail closed (as S144-Q-365's _ps_literal_rest).
    """
    out = []
    at = 0
    for opened in _PS_SUB_REF_OPEN.finditer(part):
        if opened.start() < at:
            continue
        ref = _var_ref().match(part, opened.end())
        if ref is None:
            continue
        name = ref.group(1) or ref.group(2)
        close = _PS_SUB_REF_CLOSE.match(part, ref.end())
        if close is None and final and not part[ref.end():].strip():
            close = _PS_SUB_REF_END.match(part, ref.end())
        if name is None or close is None:
            continue
        written = ref.group(0)[1:]
        if ":" not in written and name.lower() not in powershell:
            continue
        if written.startswith("{"):
            written = written[1:-1]
        out.append(part[at:opened.start()] + "${" + written + "}")
        at = close.end()
    return "".join(out) + part[at:]


def _ps_sub_ref_text(statement: str, variables: dict) -> str:
    """Return STATEMENT with its one-reference subexpressions read.

    S144-Q-367: under _PS_SUB_REF, each double-quoted span and unquoted
    run of STATEMENT is read by _ps_sub_ref_part with the PowerShell
    names VARIABLES holds; a single-quoted span is kept as it is. With the
    mode off, or no such `$(` in STATEMENT, STATEMENT comes back as it is.
    """
    if _PS_SUB_REF.get() is not True or not _ps_sub_ref_hint(statement):
        return statement
    powershell = variables.get(_PS_HELD, frozenset())

    def read(span: "re.Match") -> str:
        part = span.group(0)
        if part.startswith("'"):
            return part
        return _ps_sub_ref_part(
            part, powershell,
            final=span.end() == len(statement) and not part.startswith('"'))
    return _PS_SUB_REF_SPAN.sub(read, statement)


# S144-Q-363: whether _held_text reads a word that is double quotes around
# PowerShell references whose values are all empty or unknown (`"$R"`
# after `$R=''`, `$R=$null` or `$R=$(true)`; `"$env:U"`) as those
# references unquoted, so the word is dropped as an unquoted one is
# (S144-Q-320, S144-Q-346). Windows PowerShell 5.1 passes no argument for
# an empty string to a native command, quoted or not: `$R=''; bash "$R"
# -c 'echo RAN'` runs the script (powershell.exe 5.1, measured). bash and
# pwsh 7 keep the empty word, so only a reference PowerShell owns is read
# (_ps_empty_word). True reads it; False never (the walk before
# S144-Q-363). _has_bypass and _bypass_targets compute the answer with it
# off first and only add to it (_has_bypass_ps_empty,
# _bypass_targets_ps_empty).
_PS_EMPTY_ARG = contextvars.ContextVar("stop_claim_gate_ps_empty_arg",
                                       default=True)
# S144-Q-363: a word that is double quotes around a `$`-led text (its
# references are checked by _ps_empty_word).
_PS_EMPTY_WORD = re.compile(r'"(\$[^"]+)"')
# S144-Q-363: the values such a reference drops with (empty or unknown).
_PS_EMPTY_VALUES = frozenset(("", _UNSET))


def _ps_empty_arg_hint(command: str) -> bool:
    """Return whether COMMAND may hold a double-quoted reference.

    S144-Q-363: only such a command (a `"` right before a `$`) reads
    differently under _PS_EMPTY_ARG. Pure.
    """
    return '"$' in command


def _ps_empty_word(word: str, variables: dict, powershell: frozenset) -> str:
    """Return WORD's references unquoted when PowerShell 5.1 drops it.

    S144-Q-363: WORD is a raw _TOKEN word. It is read as its references
    unquoted when it is double quotes around one or more references and
    nothing else, each a name a PowerShell statement assigned (in
    POWERSHELL, the walk's _PS_HELD names) or a PowerShell-only spelling
    (`$env:R`, `${env:R}`, `$global:R`: bash reads `$env:U` as `:U`),
    whose value in VARIABLES (an _OWN_MARK aside) is empty or unknown.
    Any other word comes back as it is: a bash name or a name nothing
    assigned (bash keeps `""`), text around a reference (`"x$R"`), a set
    value. Pure.
    """
    match = _PS_EMPTY_WORD.fullmatch(word)
    if match is None:
        return word
    inner = match.group(1)
    at = 0
    for ref in _var_ref().finditer(inner):
        name = ref.group(1) or ref.group(2)
        if ref.start() != at or name is None:
            return word
        if ":" not in ref.group(0) and name.lower() not in powershell:
            return word
        value = _nameref_get(variables, name.lower())
        if (not isinstance(value, str)
                or value.replace(_OWN_MARK, "") not in _PS_EMPTY_VALUES):
            return word
        at = ref.end()
    return inner if at == len(inner) else word


def _ps_empty_text(statement: str, variables: dict) -> str:
    """Return STATEMENT with each word PowerShell 5.1 drops unquoted.

    S144-Q-363: under _PS_EMPTY_ARG, each raw _TOKEN word of STATEMENT
    _ps_empty_word reads (a double-quoted run of PowerShell references
    whose values in VARIABLES are empty or unknown) loses its quotes, so
    the expansion that follows drops it as an unquoted one; with the mode
    off, or no `"$` in STATEMENT, STATEMENT comes back as it is.

    S144-Q-367: first, under _PS_SUB_REF, each `$(REF)` PowerShell reads
    as its reference is written `${NAME}` (_ps_sub_ref_text), so every
    reader of a statement's words (this one's callers) sees it.
    """
    statement = _ps_sub_ref_text(statement, variables)
    if _PS_EMPTY_ARG.get() is not True or not _ps_empty_arg_hint(statement):
        return statement
    powershell = variables.get(_PS_HELD, frozenset())
    return _TOKEN.sub(
        lambda m: _ps_empty_word(m.group(0), variables, powershell),
        statement)


def _ps_held_word(value: str) -> str:
    """Return VALUE as the one word _held_text writes for it (S144-Q-371)."""
    # As _held_text quotes a PowerShell value with a space or a quote.
    if _HELD_SPLIT.search(value):
        return "'" + value.replace("'", "") + "'"
    return value


def _held_text(statement, variables):
    """STATEMENT with each variable reference replaced as _held_words reads
    it (S144-Q-157). S144-Q-363: under _PS_EMPTY_ARG a double-quoted word
    PowerShell 5.1 drops is read unquoted first (_ps_empty_word).
    S144-Q-368: a `$@` / `$*` reads as the positions a call bound, as
    _expand reads it (_func_all_text)."""
    powershell = variables.get(_PS_HELD, frozenset())
    statement = _func_all_text(_ps_empty_text(statement, variables),
                               variables)

    def sub(match):
        name = match.group(1) or match.group(2)
        if name is None:
            return match.group(0)
        # S144-Q-371: a PowerShell array passes each element as a word.
        elements = (_ps_array(variables, name.lower())
                    if name.lower() in powershell else None)
        if elements is not None:
            return " ".join(_ps_held_word(element) for element in elements
                            if element)
        # S144-Q-327: read through a `declare -n` reference (_nameref).
        value = _nameref_get(variables, name.lower())
        if name.lower() in powershell and _HELD_SPLIT.search(value):
            # Quoted so _tokens keeps it one word; a value with no space or
            # quote is one word as it is (also inside "..." in PowerShell).
            return "'" + value.replace("'", "") + "'"
        return value
    # S144-Q-329: a scoped reference too (`$global:F`, _var_ref).
    # S144-Q-385: and a bare `${!NAME}` under _INDIRECT_EXPAND (_ref_sub).
    return _ref_sub(sub, statement, variables)


def _join(base, path):
    """PATH from directory BASE, or None when either cannot be placed."""
    if not path or _UNSET in path or any(ch in path for ch in "$`%"):
        return None
    path = _host_path(os.path.expanduser(path))
    if _WIN_ABS.match(path) or (not _WINDOWS and path.startswith("/")):
        return path
    # On Windows a non-drive `/x` is relative to Git Bash's own root: unknown.
    if path.startswith(("/", "\\")) or base is None:
        return None
    return base.rstrip("/\\") + "/" + path


def _git_target(here, words):
    """The directory a `git ...` statement acts on, from HERE."""
    return _git_target_at(here, words, _first_git_word(words))


def _hit_target(here, words, git_at):
    """_git_target, or (S144-Q-272) with GIT_AT (expanded words, index) set,
    the directory of the held whole git word at that index."""
    if git_at is None:
        return _git_target(here, words)
    return _git_target_at(here, *git_at)


def _first_git_word(words):
    """The index of the first word of WORDS named `git` / `git.exe` (the
    git word _git_target places from), or None."""
    return next((i for i, word in enumerate(words)
                 if re.split(r"[\\/]", word)[-1].lower() in ("git", "git.exe")),
                None)


def _git_target_at(here, words, start):
    """_git_target with WORDS[START] read as the git word (START None: no
    git word). S144-Q-261 (b) places a later git-named word with it."""
    if _wrapper_moves(words if start is None else words[:start]):
        return None  # S144-Q-136: `env -C dir git ...` runs elsewhere
    if start is None:
        return here
    if _sets_git_location(words[:start]):
        return None  # `GIT_DIR=x git -C y ...`: another repo, fail closed
    target, i = here, start + 1
    while i < len(words) and words[i].startswith("-"):
        word = words[i]
        option, eq, value = word.partition("=")
        if option in _GIT_PATH_OPTS:
            if not eq:
                value = words[i + 1] if i + 1 < len(words) else ""
                i += 1
            target = _join(target, value)
        elif option in _GIT_VALUE_OPTS and not eq:
            i += 1
        i += 1
    return target


# RM-698: ONE predicate, _has_bypass, decides every hook-bypass count (the
# Stop-time scan in audit, _note_bypass, and _bypass_targets, which answers []
# when it says no), so the three call sites cannot disagree. It is the OLD
# whole-command rule (_bypass_in_text: EV_BYPASS and a git word over the
# noise-stripped command) OR'd with one addition, so it only ever counts MORE:
#   MISS closed - strip_command_noise blanks quoted spans, so a bypass inside
#       a quoted script (`bash -c "git push --no-verify"`, `sh -c '...'`,
#       `pwsh -Command "..."`) stripped to the bare launcher. Each launcher
#       script is now judged by the same predicate as a nested command, at
#       most BYPASS_NEST_MAX levels deep; past that a bypass flag and a git
#       word anywhere in the raw script count (fail closed).
# The row's FALSE-HIT half - a flag in ANOTHER statement's argument
# (`rg --pattern=--no-verify . ; git status`, or an escaped quote that
# unpairs _QUOTED: `python -c "x = \"--no-verify\""; git status`) - is NOT
# narrowed, by decision (2026-11-08, s144 queue lane, decision record in the
# RM-698 LEDGER entry): six independent verifier rounds each found a REAL,
# executed `git push --no-verify` that a narrowing stopped counting - flag
# flow through variables, quoting, braces, arrays, `set --`, functions,
# grouped pipes (`{ echo --no-verify; } | xargs git push`), `printf -v`,
# `-OutVariable`, `$_`, `@(...)`. Alternatives measured and refuted: per-
# statement "flag after the git word" with variable tracking (rounds 1-5);
# sparing only INERT output / search statements (round 6). A false hit costs
# one advisory line; a false miss hides a hook bypass. Reverses if: the gate
# gains a real shell parser with measured coverage, or a false hook_bypass
# on an ordinary command is seen in a real session often enough to matter.
# Not a shell parser: RM-746's shapes (aliases, heredoc-fed shells, `eval`,
# a fake git on PATH) stay out; a command over COMMAND_PARSE_MAX keeps the
# old rule.
# S144-Q-127 adds a second OR, also count-only: a git statement's own words
# (quotes removed, _git_words_bypass) that carry a bypass the stripper hid or
# EV_BYPASS never spelled - a QUOTED flag (`git push '--no-verify'`,
# `git -c 'core.hooksPath=/dev/null' commit`) and `git commit -n`. A quoted
# flag that is the VALUE of a message / search option stays data. Past
# BYPASS_NEST_MAX an EV_BYPASS flag fails closed, and (S144-Q-287, which
# reversed "only an EV_BYPASS flag") so does a statement of the script read
# flat that _git_words_bypass flags (_capped_bypass); a bare `-n` beside a
# git word (`git status; echo -n x`) is still not counted blind. Part 2
# (_launcher_script, EXTRA
# only) reads more launchers: `env` / `wsl` wrappers, bash `--rcfile x` /
# `--init-file x`, `cmd /c` and `iex` / `Invoke-Expression`. Still missed,
# filed under the same id: a flag from a QUOTED assignment, a git call inside
# a quoted string that is not the whole value (`x="a $(git ...)"`),
# `Start-Process -ArgumentList`, `-EncodedCommand`, an escaped quote in a
# launcher. S144-Q-136 (_wrapper_moves, both walks): a git statement behind
# a moving `env -C dir` / `env -S` / `wsl --cd` is placed None, not at the
# caller's directory; env's options are read as getopt does (`-iC dir`,
# `--ch dir`, a split `-S` string; also for a launcher behind env); a
# GIT_DIR / GIT_WORK_TREE / GIT_COMMON_DIR word before the git word is
# None. S144-Q-135 (EXTRA only, _assignment_command) reads the command
# an assignment runs - `$r = bash -c '...'`, `r=$(bash -c '...')`,
# `x="$(git push --no-verify)"` - and a bash `NAME=x` prefix before a
# launcher. S144-Q-143 (EXTRA only, _env_split_bypass) reads a git command
# inside an `env -S` / `--split-string` string (`env -S "git commit -n"`),
# which the stripper blanked; such a statement is placed None. S144-Q-145
# (EXTRA only) also reads that string the way env splits it
# (_env_split_string: `\_` separates, quotes, escapes, `#`, `\c`), beside
# the plain reading, for a git command and for a launcher behind env -S.
# S144-Q-147 (EXTRA only): after `git commit` / merge / rebase / cherry-pick
# / revert / pull / am / commit-tree, `-S` (gpg-sign) and `-e` (edit) take no
# next-word value, so `git commit -S -n` counts (_GIT_FLAG_ONLY_IN).
# S144-Q-146 (EXTRA only, _prefix_unwrapped): a launcher behind a prefix
# command is read - `nohup` / `time` / `nice` / `sudo` / `stdbuf` /
# `timeout` / `exec` / `command` / `setsid`, each with its own options -
# so `nohup bash -c 'git push --no-verify'` counts; `sudo -D` / `-i` / `-R`
# place their statements None (also before a plain git word,
# _wrapper_moves), and `command -v` / `sudo -l` / `sudo -e` run nothing.
# S144-Q-149 (EXTRA only, _am_no_verify): `git am -n` is --no-verify, read
# with am's own short options (`-3n`, `-C <n>`, `-p <num>`); `-m` after
# `git am` (--message-id) or `git rebase` (--merge) is a flag, not a
# message option, so the word after it is read as an option.
# S144-Q-150 (EXTRA only): a second, FULL reading of prefix options is walked
# beside the S144-Q-146 one (getopt_long abbreviations: `nice --adj 5`,
# `timeout --sig KILL 5`; sudo `--auth-type` / `--login-class`; `sudo -h
# host`, placed None like `--host`); `xargs`, `doas` and `builtin` are
# prefix commands and `eval` runs its joined words as a script.
# S144-Q-156 (EXTRA only): a word an option took as its value is not judged
# as an option itself, so `git commit -m -am --no-verify` / `-m -- -n` count
# (git hands a value option the next word whatever it looks like).
# S144-Q-151 (EXTRA only, _long_abbrev_bypass): git takes an unambiguous
# prefix of a long option, so `git commit --no-veri` counts, from the
# shortest prefix git 2.53 accepted per subcommand (_BYPASS_LONG_MIN).
# S144-Q-154 (EXTRA only): more prefix commands, read from each tool's
# getopt string: ionice, chrt, taskset, flock (`file -c string` too),
# watch (its words joined for `sh -c` unless `-x`), unbuffer, su and
# util-linux script (a permuted `-c string`; a login su is placed None;
# BSD script runs the words after its file), and BSD xargs -J / -R / -S.
BYPASS_NEST_MAX = 4
# S144-Q-287: whether a script past BYPASS_NEST_MAX is also counted when a
# statement of it, read flat (_nest_flat), is a git statement whose own
# words carry a bypass (_capped_bypass). True counts it; False never (the
# walk before S144-Q-287); while _bypass_targets computes the answer before
# S144-Q-287 it holds a list instead: none is counted, and "cap" is
# appended when one would have been, so the walk with it runs only for a
# command that has one.
_NEST_CAP = contextvars.ContextVar("stop_claim_gate_nest_cap", default=True)
# S144-Q-287: what _nest_flat turns into a statement break (a substitution
# or group opener or closer, a backtick, a backslash) and what it drops (a
# quote character).
_NEST_FLAT_BREAK = re.compile(r"\$\(|[`(){}\\]")
_NEST_FLAT_QUOTE = re.compile(r"[\"']")


def _nest_flat(script):
    """S144-Q-287: SCRIPT read flat: each substitution or group opener and
    closer, backtick and backslash a statement break, each quote character
    dropped, so every command at any nesting depth is a statement of its
    own (`r=$(x=$(git commit -n))` reads `r=`, `x=`, `git commit -n`)."""
    return _NEST_FLAT_BREAK.sub(" ; ", _NEST_FLAT_QUOTE.sub("", script))


def _capped_bypass(script, late):
    """S144-Q-287: True when a statement of SCRIPT read flat (_nest_flat)
    is a git statement _git_words_bypass (with LATE) flags, as _NEST_CAP
    says: counted (True), never (False), or never while recording "cap" in
    its list, once, when it would have been.

    Past BYPASS_NEST_MAX the walk no longer reads a script's structure, so
    only an EV_BYPASS flag failed closed there, and a `git commit -n` five
    levels deep (`r=$(x=$(x=$(x=$(x=$(git -C <rc> commit -n)))))`, an
    escaped backtick nest, a PowerShell `$(` nest) was never counted. The
    flat reading is a fail-closed approximation, not a parse: a quoted git
    command that deep (`echo 'git commit -n'`) is counted too (decided: a
    false hit costs one advisory line, a false miss hides a hook bypass),
    and a flag held in a variable (`$F`) is not expanded there. Reverses
    if: a transcript shows a real command over-counted only through it."""
    mode = _NEST_CAP.get()
    if mode is False:
        return False
    hit = any(_git_words_bypass(_tokens(statement), late)
              for statement in _statements(_nest_flat(script)))
    if isinstance(mode, list):
        if hit and "cap" not in mode:
            mode.append("cap")
        return False
    return hit


_SHELL_LAUNCHERS = frozenset({"bash", "sh", "zsh", "dash"})
_PS_LAUNCHERS = frozenset({"pwsh", "powershell"})
_SHELL_VALUE_OPTS = frozenset({"-o", "+o", "-O", "+O"})
# S144-Q-127 part 2 (read only when EXTRA is on, so extra=False stays RM-698).
_BASH_LONG_VALUE_OPTS = frozenset({"--rcfile", "--init-file"})
_WRAPPERS = frozenset({"env", "wsl"})
_WSL_VALUE_OPTS = frozenset({"-d", "--distribution", "-u", "--user",
                             "--shell-type", "--distribution-id"})
_IEX_HEADS = frozenset({"iex", "invoke-expression"})
_CONTINUATION = re.compile(r"[\\`]\r?\n")
_BYPASS_GIT_WORD = re.compile(r"\bgit\b")
# S144-Q-145 (EXTRA only): a git word behind an `env -S` separator escape
# (`env\_-S\_git\\_commit`, `FOO=1\_git`), where `\b` sees no boundary.
_ENV_SPLIT_GIT_WORD = re.compile(r"(?<=\\_)git\b")
# S144-Q-328: whether the walk's git-word prechecks (_git_word_in,
# _env_split_git_word_in) match a git word in ANY case (True), as
# _head_name already compares a command head (lower-cased), or in lower
# case only (False: the prechecks before S144-Q-328). Measured with Git
# Bash 5.2 and PowerShell 5.1 on Windows: `GIT --version`, `Git.exe
# --version`, `G=GIT; $G --version` and `declare -l G=GIT; $G --version`
# all run git (the file system finds git.exe in any case), so a head in
# another case, or a git word only a `declare -l` / `-u` case attribute
# forms, never reached the walk: a miss, fail open. Both readers keep
# the answer before S144-Q-328 (_has_bypass_git_case,
# _bypass_targets_git_case), so this only adds.
_GIT_WORD_ANY_CASE = contextvars.ContextVar(
    "stop_claim_gate_git_word_any_case", default=True)
_BYPASS_GIT_WORD_ANY_CASE = re.compile(r"\bgit\b", re.IGNORECASE)
_ENV_SPLIT_GIT_WORD_ANY_CASE = re.compile(r"(?<=\\_)git\b", re.IGNORECASE)


def _git_word_in(text):
    """S144-Q-328: the first git word in TEXT, in the case
    _GIT_WORD_ANY_CASE reads (None when it has none)."""
    if _GIT_WORD_ANY_CASE.get() is True:
        return _BYPASS_GIT_WORD_ANY_CASE.search(text)
    return _BYPASS_GIT_WORD.search(text)


def _env_split_git_word_in(text):
    """S144-Q-328: _git_word_in for _ENV_SPLIT_GIT_WORD."""
    if _GIT_WORD_ANY_CASE.get() is True:
        return _ENV_SPLIT_GIT_WORD_ANY_CASE.search(text)
    return _ENV_SPLIT_GIT_WORD.search(text)


def _git_case_hint(command):
    """S144-Q-328: True when the any-case reading can read COMMAND
    differently from the lower-case one: COMMAND names a git word in
    another case (`GIT`, `Git`, `\\_GIT`), or holds a declare / typeset
    builtin (_NAMEREF_HINT) whose `-l` / `-u` attribute can form one."""
    for pattern in (_BYPASS_GIT_WORD_ANY_CASE, _ENV_SPLIT_GIT_WORD_ANY_CASE):
        if any(match.group(0) != "git"
               for match in pattern.finditer(command)):
            return True
    return bool(_NAMEREF_HINT.search(command))


# S144-Q-350: whether the walk's entry precheck (_has_bypass_walk) also
# admits a text that names no git word but may join one from held values:
# a standalone piece of `git` in any case (`g`, `gi`, `i`, `it`, `t`,
# _GIT_PIECE) and a variable use. Measured with Git Bash 5.2.37 (a git
# stub on PATH): `G=g; G+=it; $G -C <rc> commit -n`, `G=gi; H=t; $G$H
# ...`, `G=g; ${G}it ...`, `G=g; declare -c G+=IT; $G ...`, `G=gi;
# "$G"t ...`, `G=g; I=i; T=t; $G$I$T ...` and `A=gi; B=${A}t; $B ...`
# each run git; no git word is written, so the walk was never entered:
# a miss, fail open. True admits such a text; False never (the walk
# before S144-Q-350). The walk itself is unchanged, and a skipped walk
# answers False, so _has_bypass only adds and needs no layer of its own;
# _bypass_targets keeps the answer without it as its prefix
# (_bypass_targets_git_joined).
_GIT_JOINED = contextvars.ContextVar("stop_claim_gate_git_joined",
                                     default=True)
# S144-Q-350: a piece of `git` no letter, digit or `_` touches, and no
# variable name (one right after `$` or `${`).
_GIT_PIECE = re.compile(
    r"(?<![A-Za-z0-9_$])(?<!\$\{)(?:[Gg][Ii]?|[Ii][Tt]?|[Tt])"
    r"(?![A-Za-z0-9_])")


def _git_joined_hint(text: str, seed: tuple = ()) -> bool:
    """Return whether TEXT may join a git word from held values.

    S144-Q-350: a variable use (_var_use) in TEXT, and a standalone piece
    of `git` (_GIT_PIECE) in TEXT or in a string SEED (a walk's held
    values, _seed) holds. Pure.
    """
    if not _var_use().search(text):
        return False
    return bool(_GIT_PIECE.search(text) or any(
        isinstance(value, str) and _GIT_PIECE.search(value)
        for _name, value in seed))


# S144-Q-289 (a): a _lexical_memo key opens with its wrapper, so no
# _memo_has_bypass key (a command first) in the shared _BYPASS_MEMO dict
# can equal one. _LISTED marks a key whose list arguments were keyed by
# their contents, so it never equals the key of a call passing tuples;
# _UNREAD is the miss value.
_LISTED = object()
_UNREAD = object()


def _lexical_memo(func):
    """FUNC, whose answer is a function of its arguments alone (it reads
    no contextvar and records nothing), answered once per argument tuple
    inside a _BYPASS_MEMO scope (S144-Q-289 (a)): the walks of one
    top-level call re-read the same statements under every mode, and a
    repeated statement is read again by each. Outside a scope every call
    runs FUNC, and the scope closes with its top-level call, so a test
    that patches a helper between two calls sees its patch. The wrapper
    calls its own `__wrapped__` (looked up per call, so a test can count
    the reads) and hands out a copy of a list answer, so a caller that
    extends one cannot change the next. A list argument (a statement's
    words) is keyed by its contents at the call; an argument that cannot
    be keyed is read without the memo."""
    @functools.wraps(func)
    def memoized(*args, **kwargs):
        memo = _BYPASS_MEMO.get()
        if memo is None:
            return memoized.__wrapped__(*args, **kwargs)
        key = (memoized, args, tuple(kwargs.items()))
        try:
            found = memo.get(key, _UNREAD)
        except TypeError:
            key = (memoized, _LISTED,
                   tuple(tuple(arg) if isinstance(arg, list) else arg
                         for arg in args), key[2])
            try:
                found = memo.get(key, _UNREAD)
            except TypeError:
                return memoized.__wrapped__(*args, **kwargs)
        if found is _UNREAD:
            found = memo[key] = memoized.__wrapped__(*args, **kwargs)
        return list(found) if type(found) is list else found
    memoized.lexical_memo = True
    return memoized


def _bypass_in_text(text):
    """The pre-RM-698 rule: a bypass flag and a git word anywhere in TEXT."""
    stripped = strip_command_noise(text)
    return bool(EV_BYPASS.search(stripped) and _git_word_in(stripped))


@_lexical_memo
def _head_name(word):
    """WORD as a command name: basename, lower case, no `.exe`."""
    head = re.split(r"[\\/]", word)[-1].lower()
    return head.removesuffix(".exe")


# S144-Q-127. A raw-text hint that a short option cluster holding `n`, or a
# quote-split `'core.hooksPath'=x`, is present, so _has_bypass parses a
# command whose raw text EV_BYPASS does not match.
# S144-Q-145: or one behind an `env -S` separator escape (`git\_commit\_-n`).
# S144-Q-149: a digit may sit in the cluster (`git am -3n`).
# S144-Q-151: or an abbreviated `--no-verify` / `--no-gpg-sign` (`--no-veri`).
_PARSE_HINT = re.compile(
    r"(?:(?<![\w-])|(?<=\\_))(?:-[A-Za-z0-9]*n|--no-[gv])|core\.hooksPath",
    re.IGNORECASE)
_BYPASS_FLAG_WORD = re.compile(r"--no-verify|--no-gpg-sign|core\.hooksPath\s*=.*",
                               re.IGNORECASE | re.DOTALL)
# Options whose next word is a VALUE (a message, a search string, a file), so
# a quoted bypass flag there is data, not an option of the git statement.
# `-c` / `-C` are left out on purpose: before the subcommand they are git's
# own config / directory options, and `-c 'core.hooksPath=x'` IS the bypass.
_GIT_DATA_OPTS = frozenset({
    "-m", "--message", "-F", "--file", "-e", "--grep", "--author",
    "--committer", "-S", "-G", "--format", "--pretty", "-t", "--template",
    "--reuse-message", "--reedit-message", "--date", "--trailer",
    "--fixup", "--squash", "--cleanup", "--pathspec-from-file",
})
# `git commit` short options that take a value: the rest of a cluster after
# one of them is that value (`-mn` is the message "n", not `-n`).
_COMMIT_VALUE_SHORTS = frozenset("mFcCtSu")
# Of those, the ones whose value may be the NEXT word when a cluster ends in
# them (`-am msg`); -S / -u take only an attached value, -c / -C see above.
_DATA_SHORTS = frozenset("mFt")
# S144-Q-147: the subcommands where a _GIT_DATA_OPTS short is a FLAG, so the
# next word is not its value (measured `git <sub> -h`, git 2.53): `-S` is
# `--gpg-sign[=<key-id>]` (attached key id only), `-e` is `--edit`.
# Elsewhere (log / diff pickaxe `-S`, grep `-e`) they still take the next word.
# S144-Q-149: `-m` is `--message-id` in am and `--merge` in rebase (flags);
# a short cluster ending in a letter listed here is read the same way. In am,
# git takes `--message` / `--committer` as abbreviations of the flags
# `--message-id` / `--committer-date-is-author-date` (measured: `git am
# --message --abort` runs --abort); rebase takes `--committer` the same way
# (measured: `git rebase --committer --no-verify` skips pre-rebase).
_GIT_FLAG_ONLY_IN = {
    "-S": frozenset({"commit", "merge", "rebase", "cherry-pick", "revert",
                     "pull", "am", "commit-tree"}),
    "-e": frozenset({"commit", "merge", "cherry-pick", "revert", "tag"}),
    "-m": frozenset({"am", "rebase"}),
    # S144-Q-155: `-t` is `--tags` in pull (a flag), `--template <file>` in
    # commit (a value). fetch reads `-t` / `-m` as flags too but has no
    # hook-bypass option, so it is not listed. `-F` is a value in every
    # subcommand that has a hook-bypass option.
    "-t": frozenset({"pull"}),
    # Same root: `--squash` is a flag in merge / pull, `--squash <commit>`
    # in commit (measured `git <sub> -h`, git 2.53).
    "--squash": frozenset({"merge", "pull"}),
    "--message": frozenset({"am"}),
    "--committer": frozenset({"am", "rebase"}),
}


def _is_data_slot(prev, sub=None):
    """True when the word after PREV is an option's value. SUB is the git
    subcommand PREV belongs to (lower case), or None before / without one."""
    if prev is None:
        return False
    if prev in _GIT_DATA_OPTS:
        return sub not in _GIT_FLAG_ONLY_IN.get(prev, ())
    if not re.fullmatch(r"-[A-Za-z]+", prev):
        return False
    # S144-Q-152 (_SUB_VALUE_SHORTS, below): a value letter before the last
    # one took the rest of the cluster, so the next word is not its value.
    # Count-only: this only removes data slots.
    values = _SUB_VALUE_SHORTS.get(sub, frozenset())
    if any(letter in values for letter in prev[1:-1]):
        return False
    return (prev[-1] in _DATA_SHORTS
            and sub not in _GIT_FLAG_ONLY_IN.get("-" + prev[-1], ()))


def _commit_no_verify(words):
    """True when WORDS (after `commit`) carry `-n` in a short cluster."""
    prev = None
    for word in words:
        # S144-Q-156: a word an option took as its value (even "--") is not
        # an option, and the word after it is judged afresh (prev cleared).
        if _is_data_slot(prev, "commit"):
            prev = None
            continue
        if word == "--":
            return False
        if re.fullmatch(r"-[A-Za-z]+", word):
            for letter in word[1:]:
                if letter == "n":
                    return True
                if letter in _COMMIT_VALUE_SHORTS:
                    break
        prev = word
    return False


# S144-Q-149: `git am` options (measured `git am -h`, git 2.53). `-n` is
# --no-verify; `-C <n>` / `-p <num>` take a value (the rest of the cluster,
# or the next word when the cluster ends in them); `-S` takes only an
# attached key id; every other short (`-3`, `-i`, `-q`, `-s`, `-u`, `-k`,
# `-m`, `-c`, `-r`) is a flag. A long option is read only when spelled in
# full: an abbreviation (`--white -n`) reads its value as an option, which
# counts more, never less.
_AM_VALUE_SHORTS = frozenset("Cp")
_AM_LONG_VALUE_OPTS = frozenset({
    "--quoted-cr", "--whitespace", "--directory", "--exclude", "--include",
    "--patch-format", "--resolvemsg", "--empty",
})


# S144-Q-152: the short options that take a value (required or optional),
# per subcommand (measured `git <sub> -h`, git 2.53). git gives the rest of a
# cluster to the FIRST of them, so in `git commit -Cm x` the `-C` takes "m"
# and `x` is a free word, not a message. A subcommand not listed here reads
# a cluster by its last letter alone, as before. Integer-only shorts (commit
# `-U`, cherry-pick / revert `-m` mainline, rebase `-C`, pull `-j`) are left
# out: git refuses a letter value for them (measured), so a cluster that
# reaches them never runs. pull `-r` is listed: it takes an abbreviated mode
# (`-rm` = merges, `-ri` = interactive, measured). am `-C` / `-p` are listed
# (_AM_VALUE_SHORTS): am hands them to git apply, which takes `-pt`; `-Ct`
# fails only at the apply stage, after `--no-verify` has already skipped the
# applypatch-msg hook, so `git am --continue` can land the patch without it
# (pre-applypatch still runs on --continue; measured). tag is not listed: it
# has no hook-bypass option to count.
_SUB_VALUE_SHORTS = {
    "commit": _COMMIT_VALUE_SHORTS,
    "merge": frozenset("sXmFS"),
    "cherry-pick": frozenset("XS"),
    "revert": frozenset("XS"),
    "commit-tree": frozenset("pmFS"),
    "rebase": frozenset("xsXS"),
    "pull": frozenset("rsXSo"),
    "push": frozenset("o"),
    "am": _AM_VALUE_SHORTS | frozenset("S"),
}


def _am_no_verify(words):
    """S144-Q-149: True when WORDS (after `am`) carry `-n` in a short
    cluster that is not an option's value."""
    value_next = False
    for word in words:
        if value_next:
            value_next = False
            continue
        if word == "--":
            return False
        if word in _AM_LONG_VALUE_OPTS:
            value_next = True
            continue
        if re.fullmatch(r"-[A-Za-z0-9]+", word):
            for k, letter in enumerate(word[1:], 1):
                if letter == "n":
                    return True
                if letter == "S":
                    break
                if letter in _AM_VALUE_SHORTS:
                    value_next = k == len(word) - 1
                    break
    return False


# S144-Q-151: per subcommand, the shortest prefix of each bypass flag git
# accepts (measured with git 2.53.0 on real hooks / a failing gpg.program;
# a shorter one is refused as ambiguous, rc 129: `--no-ver` with
# `--no-verbose`, merge / pull `--no-verif` with `--no-verify-signatures`).
# cherry-pick / revert take only the full spelling, so they are not listed;
# the full flags stay counted everywhere by _BYPASS_FLAG_WORD. git reads long
# options case-sensitively and refuses `--no-veri=x`, so the match is exact.
_BYPASS_LONG_MIN = {
    "commit": (("--no-verify", 9), ("--no-gpg-sign", 6)),
    "push": (("--no-verify", 9),),
    "rebase": (("--no-verify", 9), ("--no-gpg-sign", 6)),
    "am": (("--no-verify", 6), ("--no-gpg-sign", 6)),
    "merge": (("--no-gpg-sign", 6),),
    "pull": (("--no-gpg-sign", 6),),
    "commit-tree": (("--no-gpg-sign", 6),),
}


def _long_abbrev_bypass(words, sub):
    """S144-Q-151: True when WORDS (after subcommand SUB) hold an accepted
    abbreviation of a bypass flag (_BYPASS_LONG_MIN) that is not an option's
    value; a "--" that is not a value ends the options."""
    table = _BYPASS_LONG_MIN.get(sub)
    if not table:
        return False
    prev = None
    for word in words:
        if _is_data_slot(prev, sub):
            prev = None
            continue
        if word == "--":
            return False
        if any(len(word) >= shortest and flag.startswith(word)
               for flag, shortest in table):
            return True
        prev = word
    return False


# S144-Q-261 (a): the git-named words of one statement _has_bypass reads
# (s144q363 measured an uncapped reading quadratic on the cost tests).
GIT_WORD_CANDIDATES_MAX = 4


def _git_word_starts(words):
    """The indexes of the first GIT_WORD_CANDIDATES_MAX words of WORDS whose
    basename is `git`."""
    starts = []
    for i, word in enumerate(words):
        if len(starts) >= GIT_WORD_CANDIDATES_MAX:
            break
        if _head_name(word) == "git":
            starts.append(i)
    return starts


def _git_words_bypass(words, late=False):
    """S144-Q-127: True when WORDS (one statement, quotes removed) hold a git
    word followed by an exact bypass flag that is not an option's value, or
    are a `git commit` or (S144-Q-149) `git am` whose options include `-n`.

    The git word is the FIRST git-named word, or (S144-Q-261 (a), LATE) any
    of the first GIT_WORD_CANDIDATES_MAX of them, so an option or assignment
    value ending in git (`sudo -u git git commit -n`, `GIT=/usr/bin/git git
    commit -n`) no longer hides the git command after it. LATE is for the
    _has_bypass predicate only; placement keeps the first word, and the
    separate S144-Q-261 (b) pass (_late_git_targets) appends the later
    words' targets."""
    starts = _git_word_starts(words)
    return any(_git_bypass_at(words, start)
               for start in (starts if late else starts[:1]))


def _git_bypass_at(words, start):
    """_git_words_bypass with WORDS[START] read as the git command."""
    rest = words[start + 1:]
    i = 0
    while i < len(rest) and rest[i].startswith("-"):
        option, eq, _value = rest[i].partition("=")
        if option in (_GIT_VALUE_OPTS | _GIT_PATH_OPTS) and not eq:
            i += 1
        i += 1
    sub = rest[i].lower() if i < len(rest) else None
    prev = None
    for k, word in enumerate(rest):
        # S144-Q-147: after the subcommand a data slot is judged by it.
        # S144-Q-156: a consumed value clears prev, so `-m -am --no-verify`
        # reads the flag as an option, as git's parse-options does.
        if _is_data_slot(prev, sub if k > i else None):
            prev = None
            continue
        if _BYPASS_FLAG_WORD.fullmatch(word):
            return True
        prev = word
    if _long_abbrev_bypass(rest[i + 1:], sub):
        return True
    if sub == "am":
        return _am_no_verify(rest[i + 1:])
    return sub == "commit" and _commit_no_verify(rest[i + 1:])


# S144-Q-136: GNU env's long options (getopt_long takes any unambiguous
# prefix, `--ch` = `--chdir`) and the ones that take a value.
_ENV_LONG_OPTS = ("argv0", "block-signal", "chdir", "debug", "default-signal",
                  "ignore-environment", "ignore-signal", "list-signal-handling",
                  "null", "split-string", "unset")
# `-a` / `--argv0` (coreutils 9.x) is NOT read as taking a value: this
# box's env 8.32 rejects it, and reading `env -a bash -c '...'` as argv0
# `bash` would stop counting a script the older walk counted.
_ENV_LONG_VALUE_OPTS = frozenset({"chdir", "split-string", "unset"})
_ENV_SHORT_VALUE_OPTS = "CSu"


def _env_long_name(name):
    """The env long option NAME abbreviates, or None (unknown / ambiguous)."""
    if name in _ENV_LONG_OPTS:
        return name
    found = [option for option in _ENV_LONG_OPTS if option.startswith(name)]
    return found[0] if name and len(found) == 1 else None


# S144-Q-145: the backslash escapes env's `-S` string reads outside single
# quotes (measured on env 8.32; any other escape is refused, exit 125).
_ENV_SPLIT_ESCAPES = {"f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
                      "#": "#", "$": "$", '"': '"', "'": "'", "\\": "\\"}
_ENV_SPLIT_SPACE = string.whitespace
_ENV_SPLIT_VAR = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}")


def _env_split_string(text):
    r"""S144-Q-145: the arguments GNU env's `-S` / `--split-string` makes of
    TEXT, or None for a string env refuses (exit 125). Measured on env 8.32:
    whitespace separates; outside quotes `\_` separates too (a run of
    separators is one) and inside double quotes it is a space; `\t` and
    the other _ENV_SPLIT_ESCAPES are that character inside an argument; a
    single-quoted string reads only `\\` and `\'` and keeps the other
    known escapes as written (`'\_'`); `#` starting a word
    and `\c` (outside double quotes) end the string; `${NAME}` is kept as
    written (env expands it). Refused: any other escape (in single quotes
    too, verifier round 1: `'\q'`, `'\ '`), a trailing
    backslash, an unterminated quote, `\c` in double quotes and a `$`
    that does not start `${NAME}`."""
    words, word, quote, i = [], None, None, 0
    while i < len(text):
        ch = text[i]
        if quote == "'":
            if ch == "'":
                quote = None
            elif ch == "\\" and text[i + 1:i + 2] in ("\\", "'"):
                i += 1
                word += text[i]
            elif ch == "\\" and text[i + 1:i + 2] not in (*_ENV_SPLIT_ESCAPES, "_", "c"):
                return None  # env refuses `'\q'` / `'\ '` even in single quotes
            else:
                word += ch
            i += 1
            continue
        if ch == "\\":
            escape = text[i + 1:i + 2]
            i += 2
            if escape == "_" and not quote:
                if word is not None:
                    words.append(word)
                    word = None
            elif escape == "_":
                word += " "
            elif escape == "c" and not quote:
                return words if word is None else [*words, word]
            elif escape and escape in _ENV_SPLIT_ESCAPES:
                word = (word or "") + _ENV_SPLIT_ESCAPES[escape]
            else:
                return None
            continue
        if ch == "$":
            var = _ENV_SPLIT_VAR.match(text, i)
            if var is None:
                return None
            word = (word or "") + var.group(0)
            i = var.end()
            continue
        if quote == '"':
            if ch == '"':
                quote = None
            else:
                word += ch
        elif ch in _ENV_SPLIT_SPACE:
            if word is not None:
                words.append(word)
                word = None
        elif ch == "#" and word is None:
            return words
        elif ch in "'\"":
            quote, word = ch, word or ""
        else:
            word = (word or "") + ch
        i += 1
    if quote:
        return None
    return words if word is None else [*words, word]


def _env_options(rest, escapes=False):
    r"""S144-Q-136: GNU `env`'s options and NAME=VALUE words in REST, read as
    getopt reads them (a short cluster `-iC dir` / `-iCdir`, a long
    abbreviation `--ch dir`): (its command words, the `-C` / `--chdir`
    values in order, whether `-S` / `--split-string` split a string). A
    split string's words are read as more of env's arguments, as env does:
    with the plain tokenizer, or with ESCAPES (S144-Q-145) the way env
    splits it (_env_split_string; a string env refuses keeps the plain
    reading), a bash `\ ` gluing the string's next word back on."""
    rest, dirs, split, i = list(rest), [], False, 0
    while i < len(rest) and rest[i].startswith("-"):
        word = rest[i]
        if word == "--":
            i += 1
            break
        option, value, step = None, "", 1
        if word.startswith("--"):
            name, eq, value = word[2:].partition("=")
            option = _env_long_name(name)
            if option in _ENV_LONG_VALUE_OPTS and not eq:
                value = rest[i + 1] if i + 1 < len(rest) else ""
                step = 2
        else:
            for k, letter in enumerate(word[1:], 1):
                if letter in _ENV_SHORT_VALUE_OPTS:
                    option, value = letter, word[k + 1:]
                    if not value:
                        value = rest[i + 1] if i + 1 < len(rest) else ""
                        step = 2
                    break
        if option in ("chdir", "C"):
            dirs.append(value)
        if option in ("split-string", "S"):
            split = True
            # S144-Q-145: bash reads `env -S git\ commit` as one argument;
            # the gate's tokenizer split it at the escaped space.
            while (escapes and i + step < len(rest)
                   and (len(value) - len(value.rstrip("\\"))) % 2):
                value = f"{value[:-1]} {rest[i + step]}"
                step += 1
            words = _env_split_string(value) if escapes else None
            rest[i:i + step] = _tokens(value) if words is None else words
            continue
        i += step
    while i < len(rest) and _env_assign(rest[i]):
        i += 1
    return rest[i:], dirs, split


def _env_unwrapped(rest, escapes=False):
    """`env`'s command words after its options and NAME=VALUE words (a
    `-S` string split into them, with env's escapes when ESCAPES), and
    whether `-C` / `--chdir` moved it."""
    command, dirs, _split = _env_options(rest, escapes)
    return command, bool(dirs)


# Variables that point git at a repository other than the working directory.
_GIT_LOCATION_VARS = frozenset({"GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR"})


def _sets_git_location(words):
    """True when a NAME=VALUE word in WORDS sets a _GIT_LOCATION_VARS name
    (upper-cased: Windows environment names are case-insensitive)."""
    return any(match.group(1).upper() in _GIT_LOCATION_VARS
               for match in map(_prefix_assign, words) if match)


# A command word as a wrapper name: basename, lower case, no `.exe`, and
# no `NAME=` / `$(` / `(` / backtick in front (`r=$(env -C dir git ...)`).
_WRAPPER_WORD = re.compile(r"[\\/=(`]")


def _wrapper_moves(words):
    """S144-Q-136: True when an `env` / `wsl` word in WORDS (the words in
    front of a git word) runs what follows elsewhere: `env -C` / `--chdir`
    in any spelling, `env -S` (its string may hold a `-C`), `wsl --cd` /
    `wsl ~`. Every such word counts, not only a leading one (`nohup env -C`,
    `time env -C`, `if env -C`, `r=$(env -C ...)`, verifier round 5). Such
    a git statement is placed None (fail closed), never at the `-C`
    directory, by decision (2026-11-09, s144 queue lane): verifier rounds
    1-3 found real RC commits that a placement - or a narrower git-word
    search - stopped counting (an earlier `export GIT_DIR=<rc>`,
    `env -C W nohup env GIT_DIR=<rc> git`), because a repo can be named in
    more ways than this walk reads. Against the pre-S144-Q-136 walk it
    counts less ONLY where no git bypass runs against RC (verifier round 4,
    147,596 commands): an env option cluster a real env 8.32 rejects
    (`env -iu bash -c ...`), or a statement no shell runs as git
    (`cd git commit -n`) whose old catch-all None a newly read env launcher
    placed outside RC now displaces. Reverses if: the walk tracks every git
    location source (environment, config, `-c`)."""
    for i, word in enumerate(words):
        name = _WRAPPER_WORD.split(word)[-1].lower().removesuffix(".exe")
        if name == "env":
            _command, dirs, split = _env_options(words[i + 1:])
            if dirs or split:
                return True
        elif name == "wsl" and _wsl_unwrapped(words[i + 1:])[1]:
            return True
        elif name in _PREFIX_MOVES and any(
                _prefix_unwrapped(name, words[i + 1:], full)[1] for full in (False, True)):
            # S144-Q-146: `sudo -D dir git ...`, `sudo -i git ...`; S144-Q-150:
            # either reading (`sudo --chd dir git ...`, `sudo -h host git ...`)
            return True
    return False


def _env_split_words(words):
    """S144-Q-143: env's command words for each `env` word in WORDS (every
    one, as in _wrapper_moves) whose `-S` / `--split-string` string env
    splits into more arguments, with a nested `env -S` string spliced in
    too. S144-Q-145: read twice, with the plain tokenizer and with env's
    own escapes (_env_options ESCAPES), and both kept (count-only,
    monotone by construction: the S144-Q-143 reading is never replaced).
    One left-to-right pass per reading: each splice drops the `-S` word
    and the string's quotes, so it ends, and a run of `env -S` words costs
    a list copy each, not a walk per suffix."""
    found = []
    for escapes in (False, True):
        spliced, starts, i = list(words), [], 0
        while i < len(spliced):
            if _WRAPPER_WORD.split(spliced[i])[-1].lower().removesuffix(".exe") == "env":
                command, _dirs, split = _env_options(spliced[i + 1:], escapes)
                if split:
                    spliced[i + 1:] = command
                    starts.append(i + 1)
            i += 1
        found.extend(c for c in (spliced[start:] for start in starts) if c not in found)
    return found


@_lexical_memo
def _env_split_bypass(words):
    """S144-Q-143: True when a git command that an `env -S` string in WORDS
    (one statement, quotes removed) splits out carries a bypass
    (_git_words_bypass): `env -S "git commit --no-verify"`."""
    return any(_git_words_bypass(command) for command in _env_split_words(words))


def _wsl_unwrapped(rest):
    """`wsl`'s command words after its options, and whether `--cd` or `~`
    moved it (the distribution's own path namespace is not placed)."""
    moved, i = False, 0
    while i < len(rest):
        word = rest[i]
        if word in ("-e", "--exec", "--"):
            return rest[i + 1:], moved
        if word == "~":
            moved = True
        elif word == "--cd":
            moved = True
            i += 1
        elif word in _WSL_VALUE_OPTS:
            i += 1
        elif not word.startswith("-"):
            break
        i += 1
    return rest[i:], moved


# S144-Q-146 (read only when EXTRA is on): commands that run the command
# after their own options, read like a wrapper: name -> (short options that
# take a value, long options that take a value). Measured from each tool's
# usage (GNU coreutils nohup / nice / stdbuf / timeout, GNU time, sudo
# 1.9, bash's `time` / `exec` / `command`, util-linux setsid).
_PREFIX_COMMANDS = {
    "nohup": ("", frozenset()),
    "time": ("of", frozenset({"output", "format"})),
    "nice": ("n", frozenset({"adjustment"})),
    "sudo": ("acgpCDrtTuUR", frozenset({
        "user", "group", "prompt", "close-from", "chdir", "role", "type",
        "command-timeout", "other-user", "host", "chroot"})),
    "stdbuf": ("ioe", frozenset({"input", "output", "error"})),
    "timeout": ("sk", frozenset({"signal", "kill-after"})),
    "exec": ("a", frozenset()),
    "command": ("", frozenset()),
    "setsid": ("", frozenset()),
    # S144-Q-150: GNU findutils xargs (-e / -i / -l and --eof / --replace /
    # --max-lines take an OPTIONAL attached value only), OpenBSD doas, and
    # bash's `builtin` (in front of `exec` / `command` / `eval`).
    "xargs": ("aEdILnPs", frozenset({
        "arg-file", "delimiter", "max-args", "max-procs", "max-chars",
        "process-slot-var"})),
    "doas": ("auC", frozenset()),
    "builtin": ("", frozenset()),
    # S144-Q-154, read from each tool's getopt string (none is installed on
    # this box): util-linux ionice `+n:c:p:P:u:tVh`, chrt
    # `+abdD:fiphmoP:T:rRvV` (then a numeric priority), taskset `+apchV`
    # (then a mask), flock `+sexnoFuw:E:hV?` (then a lock file, and an exact
    # `-c string` or the command), su `c:fg:G:lmpPs:hVw:` and script
    # `ac:B:eE:fI:O:o:qm:T:t::Vh` (both permute; `-c` runs a string through
    # a shell), procps-ng watch `+bCced::ghq:n:prs:tvwx` (joins its words
    # for `sh -c` unless `-x`), and expect's `unbuffer [-p]`.
    "ionice": ("ncpPu", frozenset({"class", "classdata", "pid", "pgid", "uid"})),
    "chrt": ("DPT", frozenset({"sched-runtime", "sched-period",
                               "sched-deadline"})),
    "taskset": ("", frozenset()),
    "flock": ("wE", frozenset({"timeout", "wait", "conflict-exit-code"})),
    "watch": ("nqs", frozenset({"interval", "equexit", "shotsdir"})),
    "unbuffer": ("", frozenset()),
    "su": ("cCgGsw", frozenset({
        "command", "session-command", "group", "supp-group", "shell",
        "whitelist-environment"})),
    "script": ("cEIOBTmo", frozenset({
        "command", "echo", "log-in", "log-out", "log-io", "log-timing",
        "logging-format", "output-limit"})),
}
# Options after which the prefix runs no command (`command -v` prints a
# path, `sudo -l` lists, `sudo -e` edits files, `sudo -v` / `-K` / `-V`,
# `doas -C` checks a config file, `doas -L` clears its persisted login).
_PREFIX_NO_RUN = {
    "command": frozenset({"v", "V"}),
    "sudo": frozenset({"e", "l", "v", "K", "V", "edit", "list", "validate",
                       "remove-timestamp", "version", "help"}),
    "xargs": frozenset({"help", "version"}),
    "doas": frozenset({"C", "L"}),
    # S144-Q-154: ionice / chrt / taskset `-p` (and ionice `-P` / `-u`)
    # act on running processes; chrt `-m` prints the priority limits.
    "ionice": frozenset({"p", "P", "u", "pid", "pgid", "uid", "h", "V",
                         "help", "version"}),
    "chrt": frozenset({"p", "pid", "m", "max", "h", "V", "help", "version"}),
    "taskset": frozenset({"p", "pid", "h", "V", "help", "version"}),
    "flock": frozenset({"h", "V", "help", "version"}),
    "watch": frozenset({"h", "v", "help", "version"}),
    "su": frozenset({"h", "V", "help", "version"}),
    "script": frozenset({"h", "V", "help", "version"}),
}
# Options that run the command somewhere else (`sudo -D dir`, `sudo -i`
# starts in the target user's home, `sudo -R` a chroot; S144-Q-150: `sudo
# -h host` / `--host` on a remote host).
_PREFIX_MOVES = {"sudo": frozenset({"D", "chdir", "R", "chroot", "i", "login",
                                    "h", "host"}),
                 # S144-Q-154: a login su (`-l`, `--login`, or a bare `-`,
                 # read in _script_prefix_unwrapped) starts in the target
                 # user's home.
                 "su": frozenset({"l", "login"})}
# Prefixes that take bash `NAME=VALUE` words before the command (`time` is
# a keyword in front of a simple command; sudo reads them as environment).
_PREFIX_ASSIGNS = frozenset({"time", "sudo"})
# S144-Q-150, read only by the FULL reading of _prefix_unwrapped: sudo
# value options S144-Q-146 did not list (sudo 1.9 `--auth-type` = -a,
# `--login-class` = -c), and sudo's `-h`, which takes a following word that
# is no option as a remote host (`-h host`; a NAME=VALUE word read as the
# host is dropped by _PREFIX_ASSIGNS anyway).
_PREFIX_LONG_MORE = {"sudo": frozenset({"auth-type", "login-class"})}
# S144-Q-154, read only in a THIRD reading (FULL_BSD: the full reading plus
# these letters): BSD xargs `-J replstr` / `-R replacements` / `-S
# replsize` take a value (GNU xargs has none of the three). Read in the
# plain reading they stopped counting `xargs -R bash -c '...'` (verifier
# round 1), and read in the full one `xargs -R nice --adj 5 bash -c '...'`
# (round 2), so both keep them flags and FULL_BSD is walked beside them.
_PREFIX_SHORT_MORE = {"xargs": "JRS"}
FULL_BSD = 2
_PREFIX_HOST_SHORT = {"sudo": "h"}
# Short options declared with an OPTIONAL value (getopt `x::`): the rest of
# the cluster is the value (`xargs -en`, `xargs -id`, `sudo -hhost`), so the
# letter ends the cluster; only sudo's `-h` also takes a next word. xargs
# `-l` is optional too, but its value is a number, which holds no letter.
_PREFIX_OPTIONAL_SHORTS = {"sudo": "h", "xargs": "ei", "watch": "d",
                           "script": "t"}
# S144-Q-154: the options that hand a prefix a STRING a shell runs (su `-c`
# / `-C`, util-linux script `-c`), read wherever they stand (both tools
# permute their arguments); getopt keeps the last one.
_PREFIX_SCRIPT_OPTS = {
    "su": (frozenset("cC"), frozenset({"command", "session-command"})),
    "script": (frozenset("c"), frozenset({"command"})),
}
# The BSD `script [-adkpqr] [-t time] [file [command ...]]` value options.
_SCRIPT_BSD_VALUES = "tT"
_PRIORITY = re.compile(r"[+-]?\d+")


def _long_names(name, option, long_values):
    """S144-Q-150: the long options OPTION names for prefix NAME as GNU
    getopt_long reads it: an exact name first, else every known name it
    abbreviates (an ambiguous abbreviation is an error to the tool; the
    plain reading is walked beside this one, so naming all can only add)."""
    known = (long_values | _PREFIX_NO_RUN.get(name, frozenset())
             | _PREFIX_MOVES.get(name, frozenset()))
    known = {o for o in known if len(o) > 1}
    if option in known or not option:
        return {option}
    return {o for o in known if o.startswith(option)} or {option}


def _prefix_unwrapped(name, rest, full=False):
    """S144-Q-146: the command words of prefix command NAME (a
    _PREFIX_COMMANDS key) after its options REST, and whether it moved the
    command; ([], False) when it runs none. FULL (S144-Q-150, EXTRA only,
    walked BESIDE the plain reading, never instead of it) reads the options
    as getopt_long does: an abbreviated long option (`nice --adj 5`,
    `timeout --sig KILL`), _PREFIX_LONG_MORE, and `sudo -h host`."""
    if name in _PREFIX_SCRIPT_OPTS:
        return _script_prefix_unwrapped(name, rest, full)
    short_values, long_values = _PREFIX_COMMANDS[name]
    host = _PREFIX_HOST_SHORT.get(name, "") if full else ""
    optional = _PREFIX_OPTIONAL_SHORTS.get(name, "") if full else ""
    if full:
        long_values = long_values | _PREFIX_LONG_MORE.get(name, frozenset())
    if full == FULL_BSD:
        short_values = short_values + _PREFIX_SHORT_MORE.get(name, "")
    seen, i = set(), 0
    interleave = name == "sudo" and _SUDO_INTERLEAVE
    while i < len(rest):
        word = rest[i]
        if not word.startswith("-") or word == "-":
            if interleave and _sudo_assign(word):
                # S144-Q-309: sudo takes its VAR=value words between its
                # options (`sudo a=1 -u root cmd`) until a `--`; getopt
                # reads an option word first (`--chdir=/tmp` is one).
                i += 1
                continue
            break
        if word == "--":
            i += 1
            break
        if word.startswith("--"):
            option, eq, _value = word[2:].partition("=")
            names = _long_names(name, option, long_values) if full else {option}
            seen |= names
            if names & long_values and not eq:
                i += 1
        else:
            for k, letter in enumerate(word[1:], 1):
                seen.add(letter)
                if letter in short_values:
                    if k == len(word) - 1:
                        i += 1  # `-n 5`; `-n5` carries its value
                    break
                if letter in optional:
                    # An optional attached value ends the cluster; sudo's
                    # `-h` also takes the next word that is no option as
                    # its host (`-h host`; `-hhost` and `-h=host` attach).
                    if letter == host and k == len(word) - 1 and i + 1 < len(rest) \
                            and not rest[i + 1].startswith("-"):
                        i += 1
                    break
        i += 1
    if seen & _PREFIX_NO_RUN.get(name, frozenset()):
        return [], False
    rest = rest[i:]
    if name in ("timeout", "taskset"):
        rest = rest[1:]  # its DURATION / its mask or cpu list
    elif name == "chrt" and rest and _PRIORITY.fullmatch(rest[0]):
        rest = rest[1:]  # its priority (optional for some policies)
    elif name == "flock":
        rest = rest[1:]  # its lock file or descriptor
        if rest and rest[0] in ("-c", "--command"):
            # flock runs the one word after an exact -c through $SHELL -c
            return (["sh", "-c", rest[1]] if len(rest) > 1 else []), False
    elif name == "watch" and not ("x" in seen or any(
            len(o) > 1 and "exec".startswith(o) for o in seen)):
        # without -x, watch joins its words and runs them through sh -c
        return (["sh", "-c", " ".join(rest)] if rest else []), False
    if name in _PREFIX_ASSIGNS:
        # S144-Q-309: sudo's own words were read with its options above,
        # so for sudo this strip only acts past a `--`, where sudo takes
        # no VAR=value word; the bash-grammar strip the walk before this
        # row made there is kept (a conservative over-count).
        while len(rest) > 1 and _prefix_assign(rest[0]):
            rest = rest[1:]
    return rest, bool(seen & _PREFIX_MOVES.get(name, frozenset()))


def _script_options(name, rest, full):
    """S144-Q-154: the options of permuting prefix NAME (su, script) read
    wherever they stand: (the last script string, the letters / names seen,
    the words that are no option, in order)."""
    short_values, long_values = _PREFIX_COMMANDS[name]
    script_short, script_long = _PREFIX_SCRIPT_OPTS[name]
    optional = _PREFIX_OPTIONAL_SHORTS.get(name, "")
    script, seen, positional, i = None, set(), [], 0
    while i < len(rest):
        word = rest[i]
        if word == "--":
            positional.extend(rest[i + 1:])
            break
        if word == "-" or not word.startswith("-"):
            positional.append(word)
        elif word.startswith("--"):
            option, eq, value = word[2:].partition("=")
            names = _long_names(name, option, long_values) if full else {option}
            seen |= names
            if names & long_values and not eq:
                value = rest[i + 1] if i + 1 < len(rest) else None
                i += 1
            if names & script_long and value is not None:
                script = value
        else:
            for k, letter in enumerate(word[1:], 1):
                seen.add(letter)
                if letter in short_values:
                    value = word[k + 1:]
                    if not value:
                        value = rest[i + 1] if i + 1 < len(rest) else None
                        i += 1
                    if letter in script_short and value is not None:
                        script = value
                    break
                if letter in optional:
                    break
        i += 1
    return script, seen, positional


def _script_prefix_unwrapped(name, rest, full):
    """S144-Q-154: _prefix_unwrapped for su and script. su runs its `-c`
    string through the target user's shell (a login su - `-`, `-l`,
    `--login` - in that user's home: moved) and no visible command without
    one (a `-c string` handed on to that shell after the user counts too);
    util-linux script runs its `-c` string through `sh -c`, the BSD script
    the words after its file."""
    script, seen, positional = _script_options(name, rest, full)
    if seen & _PREFIX_NO_RUN.get(name, frozenset()):
        return [], False
    if name == "su":
        moved = bool(seen & _PREFIX_MOVES["su"]) or "-" in positional
        if script is None:
            # the words after the user go to the shell: a short cluster
            # holding `c` (`-c`, `-lc`) hands it the next word as a script
            script = next((positional[j + 1] for j in range(1, len(positional) - 1)
                           if positional[j][:1] == "-" and positional[j][1:2] != "-"
                           and "c" in positional[j][1:]), None)
        return (["sh", "-c", script] if script is not None else []), moved
    if script is not None:
        return ["sh", "-c", script], False
    i = 0
    while i < len(rest) and rest[i].startswith("-") and rest[i] != "-":
        word = rest[i]
        i += 1
        if word == "--":
            break
        if not word.startswith("--"):
            for k, letter in enumerate(word[1:], 1):
                if letter in _SCRIPT_BSD_VALUES:
                    i += k == len(word) - 1  # `-t 0`; `-t0` carries it
                    break
    return rest[i + 1:], False


# S144-Q-153 (read only when EXTRA is on): reserved words that open a
# statement and run the command after them, measured with GNU bash 5.2
# (`if true; then bash -c '...'; fi`, `while x; do ...`, `else ...`,
# `elif ...`, `until ...`, `! ...`, `{ ...; }`, `( ... )`); compared in
# lower case, so a PowerShell statement that STARTS `else { ... }` or
# `do { ... }` reads too.
_SH_KEYWORD_HEADS = frozenset({"then", "do", "else", "elif", "if", "while",
                               "until", "!", "{", "("})
# S144-Q-158 (read only when EXTRA is on): PowerShell runs the block after
# a condition head and its `( ... )` (`if ($x) {`, `elseif`, `while`,
# `foreach`) or a block head (`else {`, `do {`, `try {`, `finally {`,
# `catch [Type] {`), and a statement may open with the `}` that closes the
# block before it (`} else {`); measured with Windows PowerShell 5.1.
_PS_CONDITION_HEADS = frozenset({"if", "elseif", "while", "foreach"})
_PS_BLOCK_HEADS = frozenset({"else", "do", "try", "finally", "catch"})
# The same heads at the start of a statement's raw text, for an assignment
# behind them (`then r=$(bash -c '...')`).
_SH_KEYWORD_HEAD_TEXT = re.compile(
    r"^(?:(?:then|do|else|elif|if|while|until|!|\{)(?=\s)\s*|\(\s*)*",
    re.IGNORECASE)
# S144-Q-158: the brace reading of the same, beside it (never instead):
# `} else { $r = bash -c '...'`, `if ($x) { $r = ...` (a condition nests
# its parentheses at most two deep here).
_PS_CONDITION_TEXT = r"\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)"
_PS_BRACE_HEAD_TEXT = re.compile(
    r"^(?:\}\s*|(?:if|elseif|while|foreach)\s*" + _PS_CONDITION_TEXT
    + r"\s*\{\s*|(?:else|do|try|finally|catch(?:\s*\[[^\]]*\])*)\s*\{\s*"
    r"|(?:then|do|else|elif|if|while|until|!|\{)(?=\s)\s*|\(\s*)*",
    re.IGNORECASE)
# S144-Q-352: one PowerShell brace head of _PS_BRACE_HEAD_TEXT's set, its
# `{` and the blanks after it (_FUNC_PS_BRACE), and a `}` that closes a
# block before the next block's head (`} else {`).
_PS_BRACE_OPEN = re.compile(
    r"(?:(?:if|elseif|while|foreach)\s*" + _PS_CONDITION_TEXT
    + r"\s*|(?:else|do|try|finally|catch(?:\s*\[[^\]]*\])*)\s*)\{\s*",
    re.IGNORECASE)
_PS_BRACE_NEXT = re.compile(
    r"\}\s*(?=(?:elseif|else|catch|finally)(?![\w-]))", re.IGNORECASE)


def _ps_brace_head_end(words):
    """S144-Q-158: the index of the first word after a PowerShell brace head
    at the start of WORDS, and that word with a glued `{` removed (`{bash`,
    `($x){bash`), or None when WORDS do not open with one. A condition head
    needs its balanced `( ... )` and then `{`; a block head needs its `{`
    (`catch` may name `[Type]` words first). Anything else is None, so the
    S144-Q-153 reading of `if (bash -c '...')` is kept."""
    head = words[0].lower()
    i = 1
    if head in _PS_CONDITION_HEADS:
        if i >= len(words) or not words[i].startswith("("):
            return None
        depth = 0
        while i < len(words):
            word = words[i]
            for k, char in enumerate(word):
                depth += (char == "(") - (char == ")")
                if depth == 0:
                    tail = word[k + 1:]
                    break
            else:
                i += 1
                continue
            i += 1
            if tail:
                # `($x){` / `($x){bash`: the block opens in this word
                if not tail.startswith("{"):
                    return None
                return (i, None) if tail == "{" else (i - 1, tail[1:])
            break
        else:
            return None
    elif head in _PS_BLOCK_HEADS:
        while head == "catch" and i < len(words) and words[i].startswith("["):
            i += 1
    else:
        return None
    if i >= len(words) or not words[i].startswith("{"):
        return None
    return (i + 1, None) if words[i] == "{" else (i, words[i][1:])


def _keyword_unwrapped(words, braces=False):
    """S144-Q-153: WORDS without leading shell keyword heads
    (_SH_KEYWORD_HEADS) and the `(` of a subshell glued to the first word
    (`(bash -c '...')`; bash reads `((bash ...) )` as two subshells too).
    S144-Q-158: BRACES is a second reading that also drops a leading `}`
    and PowerShell brace heads with their condition and `{`
    (_ps_brace_head_end). It is walked BESIDE the first, never instead:
    PowerShell runs the condition too (`if (bash -c '...') { ... }`)."""
    words = list(words)
    i = 0
    while i < len(words):
        if braces and words[i] == "}":
            i += 1
            continue
        brace = _ps_brace_head_end(words[i:]) if braces else None
        if brace is not None:
            step, glued = brace
            i += step
            if glued is not None:
                words[i] = glued
            continue
        if words[i].lower() not in _SH_KEYWORD_HEADS:
            break
        i += 1
    rest = words[i:]
    if rest and rest[0].startswith("(") and rest[0].lstrip("("):
        rest[0] = rest[0].lstrip("(")
    return rest


def _keyword_readings(words):
    """S144-Q-158: _keyword_unwrapped's reading of WORDS, then its BRACES
    reading when that differs."""
    plain = _keyword_unwrapped(words)
    braced = _keyword_unwrapped(words, braces=True)
    return [plain] if braced == plain else [plain, braced]


def _unwrap_lead(words, braces=False):
    """_unwrapped's first steps: WORDS without keyword heads
    (_keyword_unwrapped) and then bash `NAME=VALUE` prefixes."""
    words = _keyword_unwrapped(words, braces)
    while words and len(words) > 1 and _prefix_assign(words[0]):
        words = words[1:]
    return words


def _wrapped_head(words, braces=False):
    """S144-Q-163: True when _unwrapped would read a wrapper or prefix
    command at the head of WORDS. Only those read ESCAPES (`env`) and FULL
    (a prefix command), so with False every option pair gives _unwrapped's
    plain answer."""
    lead = _unwrap_lead(words, braces)
    return bool(lead) and ((head := _head_name(lead[0])) in _WRAPPERS
                           or head in _PREFIX_COMMANDS)


def _unwrapped(words, escapes=False, full=False, braces=False):
    """WORDS without leading `env` / `wsl` wrappers, bash `NAME=VALUE`
    environment prefixes (S144-Q-135) or prefix commands (S144-Q-146:
    `nohup`, `time`, `nice`, `sudo`, ... with their options), and whether
    one changed directory; WORDS is None when a wrapper cannot be read.
    ESCAPES (S144-Q-145) reads an `env -S` string with env's own escapes;
    FULL (S144-Q-150) reads each prefix's options as getopt_long does.
    S144-Q-153: shell keyword heads first (`then`, `do`, `!`, ...), and
    the `!` bash allows after `time` (`time ! cmd`); BRACES reads them with
    _keyword_unwrapped's S144-Q-158 brace reading."""
    moved = False
    words = _unwrap_lead(words, braces)
    while words and ((head := _head_name(words[0])) in _WRAPPERS
                     or head in _PREFIX_COMMANDS):
        if head == "env":
            words, step = _env_unwrapped(words[1:], escapes)
        elif head == "wsl":
            words, step = _wsl_unwrapped(words[1:])
        else:
            words, step = _prefix_unwrapped(head, words[1:], full)
            if head == "time":
                while words and words[0] == "!":
                    words = words[1:]
        moved = moved or step
    return words, moved


# S144-Q-135 (read only when EXTRA is on). An assignment statement whose
# value RUNS a command: PowerShell runs a bare command, `(...)`, `$(...)` or
# `@(...)` on the right side; bash runs a value that is one `$(...)` or
# `` `...` `` substitution; both run a substitution inside double quotes. A
# single-quoted value is a literal in both shells, and bash `r=(...)` is an
# array of words. Only a substitution that is the WHOLE value is read
# (`x="a $(cmd) b"` is not, filed under S144-Q-127).
# S144-Q-262: a value that OPENS with a substitution is also read to that
# substitution's matching close (_assignment_cut_commands), so text after
# it in the same statement - an assignment prefix before a command
# (`r=$(git commit -n) true`), a suffix, a PowerShell expression (`$r =
# (git commit -n) + 1`) - is no longer read as part of the body.
# S144-Q-141: a PowerShell target may carry type literals (`[string]$r`,
# `[List[string]]$r`, `[ValidateNotNull()][string]$r`), a scope or drive
# (`$global:r`, `$env:R`), braces (`${r}`, `${my var}`), an index or a
# member (`$r[0]`, `$o.p`), several targets (`$a, $b`), a compound operator
# (`-=`, `*=`, `/=`, `%=`, `??=`), and a chain (`$a = $b = cmd`).
_PS_TYPE = r"\[(?:[^\[\]]|\[(?:[^\[\]]|\[[^\[\]]*\])*\])*\]"
_PS_TARGET = (rf"(?:{_PS_TYPE}\s*)*(?:\$\{{[^}}]+\}}|\$(?:\w+:)?\w+)"
              r"(?:\.\w+|\[[^\]]*\])*")
_PS_ASSIGN_HEAD = re.compile(
    rf"{_PS_TARGET}(?:\s*,\s*{_PS_TARGET})*\s*(?:[-+*/%]|\?\?)?=(?!=)\s*",
    re.IGNORECASE)
_SH_ASSIGN_HEAD = re.compile(
    r"(?:(?:export|local|readonly|declare|typeset)(?:\s+-\w+)*\s+)?[A-Za-z_]\w*\+?=")

# S144-Q-329: whether _assigned also records a PowerShell assignment whose
# target carries a scope or drive (`$global:F`, `$script:F`, `$local:F`,
# `$private:F`, `$variable:F`), braces (`${F}`, `${global:F}`,
# `${env:F}`) or type literals (`[string]$F`, `[string] $F`), as its plain
# `$F` twin is read, and whether _expand, _held_text and _body_reads_seed
# read a scoped reference (`$global:F`, `${global:F}`, `${env:F}`) as the
# variable it names; all measured with powershell.exe 5.1 (`$function:F`
# defines a function and `$using:F` is a parse error, so neither is read).
# True reads them; False never (the walk before S144-Q-329, which read such
# a target as a command and `$global:F` as `$global` then `:F`). A value
# recorded this way REPLACES what the walk held before, which can change
# an old answer, so both readers keep the walk without it: a top-level
# _has_bypass is the walk without the reading OR, for a COMMAND
# _PS_SCOPED_HINT names, the walk with it, and _bypass_targets keeps the
# answer without it as its prefix.
_PS_SCOPED_ASSIGN = contextvars.ContextVar("stop_claim_gate_ps_scoped_assign",
                                           default=True)
_PS_SCOPE = r"(?:global|local|script|private|variable)"
# S144-Q-329: a cheap precheck for a command that may hold a scoped,
# braced or typed target or a scoped reference (a plain `${NAME}`
# reference reads the same either way, so it alone is no hint).
# S144-Q-353: a braced target opening a list (`${F}, $G = ...`) too.
_PS_SCOPED_HINT = re.compile(
    rf"\$\{{(?:{_PS_SCOPE}|env):|\$\{{\w+\}}\s*(?:\+?=|,)|\${_PS_SCOPE}:|\]\s*\$",
    re.IGNORECASE)
# S144-Q-329: _VAR_REF and _VAR_USE with a scope or drive read.
_VAR_REF_SCOPED = re.compile(
    rf"'[^']*'|\$\{{(?:(?:{_PS_SCOPE}|env):)?(\w+)\}}"
    rf"|\$(?:(?:{_PS_SCOPE}|env):)?(\w+)", re.IGNORECASE)
_VAR_USE_SCOPED = re.compile(
    rf"\$(?:\{{(?:(?:{_PS_SCOPE}|env):)?\w+\}}|(?:env:)?\w+)", re.IGNORECASE)
# S144-Q-329: an assignment target (type literals, then a scoped, braced or
# plain name) ending the name: no member, index or longer name follows.
_PS_SCOPED_TARGET = re.compile(
    rf"((?:{_PS_TYPE}\s*)*)\$(?:\{{(?:(?:{_PS_SCOPE}|env):)?(\w+)\}}"
    rf"|(?:({_PS_SCOPE}|env):)?(\w+))(?![\w:.\[{{])", re.IGNORECASE)
# S144-Q-339: a global-, script- or env-scoped assignment target opening
# a PowerShell function body (_ps_func_scoped_rest): type literals, then
# a scoped or braced scoped name, then an assignment operator; no member,
# index or longer name follows the name.
_PS_FUNC_SCOPED_TARGET = re.compile(
    rf"(?:{_PS_TYPE}\s*)*\$(?:\{{(?:global|script|env):\w+\}}"
    r"|(?:global|script|env):\w+)(?![\w:.\[{])"
    r"(?=\s*(?:[-+*/%]|\?\?)?=(?!=))", re.IGNORECASE)

# S144-Q-353: whether _assigned also records a PowerShell assignment with
# several targets (`$F, $G = '-n', 'x'`) or a chain (`$F = $G = '-n'`),
# as powershell.exe 5.1 sets them (measured): the targets take the values
# in order, a target with none left gets `$null`, and the last one every
# value left over (an array, held unknown here); the right side is read
# before a target is set; a parenthesised list (`('a', 'b')`, `@('a',
# 'b')`) is split like a bare one; one literal value is not split; a
# chain sets every target to its one value. True reads them; False never
# (the walk before S144-Q-353: a list was no assignment, and a chain held
# its first target unknown and the rest not at all). A value recorded
# this way REPLACES what the walk held, so a top-level _has_bypass of a
# command _ps_multi_hint names is the walk without the reading OR the
# walk with it, and _bypass_targets keeps the answer without it as its
# prefix.
_PS_MULTI_ASSIGN = contextvars.ContextVar("stop_claim_gate_ps_multi_assign",
                                          default=True)
# S144-Q-353: a plain or env target, its name ended (S144-Q-329's scoped,
# braced and typed targets are _PS_SCOPED_TARGET, read only while
# _PS_SCOPED_ASSIGN is on).
_PS_PLAIN_TARGET = re.compile(r"\$(?:env:)?(\w+)(?![\w:.\[{])",
                              re.IGNORECASE)
_PS_MULTI_COMMA = re.compile(r"\s*,\s*")
# S144-Q-353: _PS_FUNC_SCOPED_TARGET's target opening a list instead (a
# comma follows it), for _ps_func_scoped_rest.
_PS_FUNC_SCOPED_LIST = re.compile(
    rf"(?:{_PS_TYPE}\s*)*\$(?:\{{(?:global|script|env):\w+\}}"
    r"|(?:global|script|env):\w+)(?![\w:.\[{])(?=\s*,)", re.IGNORECASE)
_PS_MULTI_EQUALS = re.compile(r"\s*=(?!=)\s*")
# S144-Q-371: a PowerShell list whose first target is plain or local and a
# later one global-, script- or env-scoped (_ps_func_scoped_rest): the
# scoped one escapes the function when it is called (powershell.exe 5.1
# measured: `function f { $G, $global:F = 'x', '-n' }; $F='x'; f; git
# commit $F` passed `-n`). The local target is recorded too: an
# over-count, fail closed, as for S144-Q-353's body chain.
_PS_FUNC_LATER_SCOPED = re.compile(
    rf"(?:(?:{_PS_TYPE}\s*)*\$(?:\{{[^}}]+\}}|[\w:]+)\s*,\s*)+"
    rf"(?:{_PS_TYPE}\s*)*\$(?:\{{(?:global|script|env):\w+\}}"
    r"|(?:global|script|env):\w+)(?![\w:.\[{])", re.IGNORECASE)
# S144-Q-353: one value _ps_multi_reads reads as a scalar (a quoted
# string with no expansion, or a number): PowerShell does not split it.
_PS_MULTI_LITERAL = re.compile(r"'[^']*'|\"[^\"`$]*\"|-?\d+(?:\.\d+)?")
# S144-Q-353: _ps_multi_hint's pattern: a target, then a comma and
# another target, or `=` and another target and its own `=`.
_PS_MULTI_HINT_TARGET = rf"(?:{_PS_TYPE}\s*)*(?:\$\{{[^}}]+\}}|\$[\w:]+)"
_PS_MULTI_HINT = re.compile(
    rf"(?:\$\{{[^}}]+\}}|\$[\w:]+)\s*(?:,\s*{_PS_MULTI_HINT_TARGET}"
    rf"|=(?!=)\s*{_PS_MULTI_HINT_TARGET}\s*=(?!=))", re.IGNORECASE)


def _ps_multi_hint(command: str) -> bool:
    """Return whether COMMAND may hold a list or chain assignment.

    S144-Q-353: only such a command reads differently under
    _PS_MULTI_ASSIGN. Pure.
    """
    return "$" in command and _PS_MULTI_HINT.search(command) is not None


def _ps_multi_target(text: str, pos: int) -> "tuple | None":
    """Return the (name, end) of the assignment target at TEXT[POS].

    S144-Q-353: a plain or env target (`$F`, `$env:F`), or, while
    _PS_SCOPED_ASSIGN is on, a scoped, braced or typed one as S144-Q-329
    reads it (`$global:F`, `${F}`, `[string]$F`); the name lower-cased,
    as _assigned records it. None for any other text (an index or member
    target, a longer name).
    """
    if _PS_SCOPED_ASSIGN.get() is True:
        match = _PS_SCOPED_TARGET.match(text, pos)
        if match is None:
            return None
        braced, plain = match.group(2), match.group(4)
        return (braced if braced is not None else plain).lower(), match.end()
    match = _PS_PLAIN_TARGET.match(text, pos)
    if match is None:
        return None
    return match.group(1).lower(), match.end()


def _ps_split_values(text: str) -> "list | None":
    """Return TEXT's comma-separated PowerShell values, each stripped.

    S144-Q-353: a comma inside quotes, parentheses, brackets or braces,
    or after a backtick, splits nothing; None when a value is empty
    (`'a', , 'b'`, `'a',`) or a quote is not closed. Pure.
    """
    values = []
    depth = 0
    start = j = 0
    while j < len(text):
        ch = text[j]
        if ch == "`":
            j += 2
            continue
        if ch in "'\"":
            close = j + 1
            while close < len(text) and text[close] != ch:
                close += 2 if ch == '"' and text[close] == "`" else 1
            if close >= len(text):
                return None
            j = close + 1
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and not depth:
            values.append(text[start:j].strip())
            start = j + 1
        j += 1
    values.append(text[start:].strip())
    return None if "" in values else values


def _ps_multi_values(value: str, count: int) -> "list | None":
    """Return the value text each of COUNT list targets takes from VALUE.

    S144-Q-353: VALUE is the text after a list's `=`; a parenthesised
    list (`('a', 'b')`, `@('a', 'b')`) is read as its inside. Each target
    takes its value in order, None (`$null`) when none is left, and the
    last one _UNSET when more are left (an array). One value that is no
    literal (_PS_MULTI_LITERAL: `$X` may be an array PowerShell splits)
    gives None, and so does a value _ps_split_values refuses. Pure.
    """
    value = value.strip()
    opener = 1 if value.startswith("@(") else 0
    if value[opener:opener + 1] == "(":
        # A sentinel (`.`) tells a list closed at its last character from one
        # never closed (the walk cuts a statement at a `)`: `$F, $G =
        # ('a', 'b'` reaches here); either is read as its inside.
        end = _ps_subexpression_end(value + ".", opener)
        if end == len(value):
            value = value[opener + 1:-1]
        elif end > len(value):
            value = value[opener + 1:]
    items = _ps_split_values(value)
    if items is None:
        return None
    if len(items) == 1 and _PS_MULTI_LITERAL.fullmatch(items[0]) is None:
        return None
    taken = [items[i] if i < len(items) else None for i in range(count)]
    if len(items) > count:
        taken[-1] = _UNSET
    return taken


def _ps_multi_reads(statement: str) -> "tuple | None":
    """Return STATEMENT read as a PowerShell list or chain assignment.

    S144-Q-353: ("list", names, values) for `$F, $G = 'a', 'b'` (VALUES
    from _ps_multi_values, one per name), ("chain", names, last) for `$F
    = $G = 'a'` (LAST the text of the last link, `$G = 'a'`, read as a
    single assignment), names lower-cased in order. None for any other
    statement: one target, a target _ps_multi_target refuses, a compound
    operator, a list behind a chain or a chain behind a list (the value
    is itself an assignment head), or a value list _ps_multi_values
    refuses. Reads _PS_SCOPED_ASSIGN (which targets are one) and no
    other mode.
    """
    if "=" not in statement:
        return None
    text = statement.strip()
    names = []
    target = _ps_multi_target(text, 0)
    while target is not None:
        names.append(target[0])
        comma = _PS_MULTI_COMMA.match(text, target[1])
        if comma is None:
            break
        target = _ps_multi_target(text, comma.end())
    equals = (None if target is None
              else _PS_MULTI_EQUALS.match(text, target[1]))
    if equals is None:
        return None
    if len(names) > 1:
        return _ps_multi_list(text[equals.end():], names)
    return _ps_multi_chain(text, names, equals.end())


def _ps_multi_list(value: str, names: list) -> "tuple | None":
    """Return ("list", NAMES, values) for a list's VALUE text, or None.

    S144-Q-353: for _ps_multi_reads; None when VALUE is itself an
    assignment head (a chain behind a list) or _ps_multi_values refuses
    it. Reads no mode contextvar.
    """
    if _PS_ASSIGN_HEAD.match(value) is not None:
        return None
    values = _ps_multi_values(value, len(names))
    return None if values is None else ("list", names, values)


def _ps_multi_chain(text: str, names: list, pos: int) -> "tuple | None":
    """Return ("chain", names, last) for the chain TEXT holds, or None.

    S144-Q-353: for _ps_multi_reads; NAMES holds the first target, read
    up to its `=`, which ends at POS. Each further target followed by a
    plain `=` is a link; LAST is the text of the last one. None when
    there is no second link, or when the value is itself an assignment
    head (a list or a compound operator behind the chain). Reads
    _PS_SCOPED_ASSIGN (through _ps_multi_target) only.
    """
    last = 0
    while (target := _ps_multi_target(text, pos)) is not None:
        equals = _PS_MULTI_EQUALS.match(text, target[1])
        if equals is None:
            break
        names.append(target[0])
        last = pos
        pos = equals.end()
    if len(names) == 1 or _PS_ASSIGN_HEAD.match(text, pos) is not None:
        return None
    return "chain", names, text[last:]


def _ps_multi_assigned(statement: str, variables: dict) -> bool:
    """Record STATEMENT's list or chain targets; True if it did.

    S144-Q-353: each value is read as _assigned reads its single-target
    twin (`$NAME = VALUE`) against VARIABLES as they were before the
    statement (PowerShell reads the right side first), `$null` and the
    leftovers as _UNSET; a chain's last link is read once and its value
    copied to every target. Nothing is recorded (False) when a value is
    not one _assigned reads, or when _ps_multi_reads reads no such
    statement.
    """
    read = _ps_multi_reads(statement)
    if read is None:
        return False
    form, names, values = read
    if form == "chain":
        scratch = dict(variables)
        if not _assigned(values, scratch) or names[-1] not in scratch:
            return False
        held = [scratch[names[-1]]] * len(names)
    else:
        held = []
        for name, value in zip(names, values, strict=True):
            if value is None or value == _UNSET:
                held.append(_UNSET)
                continue
            scratch = dict(variables)
            if not _assigned(f"${name} = {value}", scratch):
                return False
            held.append(scratch[name])
    for name, value in zip(names, held, strict=True):
        variables[name] = value
        _held_kind(variables, name, powershell=True)
    return True


# S144-Q-371: whether _assigned also holds a PowerShell ARRAY value as its
# elements, so a reference passes each element to a native command as its
# own argument (powershell.exe 5.1 measured: `$F = '-n', 'x'; git commit
# $F` passes `-n` and `x`). Read: a single-target list (`$F = '-n', 'x'`,
# `@(...)`, `(...)`, a leading `,`), the leftovers the last list target
# takes (`$F, $G = 'x', '-n', 'y'`), a copy (`$F = $X`, `@($X)`), a list
# spreading one value (`$F, $G = $X`), `+=` onto an array or a null
# target, and a chain behind either (`$F = $G += '-n'`, `$F = $G = '-n',
# 'x'`). An array nested in another is one element, its elements joined
# with a space; an empty element passes nothing. True holds them; False
# never (the walk before S144-Q-371: such a value was _UNSET, or the
# statement not read). A held array REPLACES what the walk held, so a
# top-level _has_bypass of a command _ps_array_hint names is the walk
# without the reading OR the walk with it, and _bypass_targets keeps the
# answer without it as its prefix (the OUTERMOST layer of both readers).
_PS_ARRAY_VALUE = contextvars.ContextVar("stop_claim_gate_ps_array_value",
                                         default=True)
# S144-Q-371: the arrays, kept in VARIABLES under a key no `$NAME` can
# spell (as _PS_HELD): a frozenset of (name, (value, elements)) pairs,
# VALUE the plain value the name held when it was set (the elements joined
# with a space, or _UNSET when one is unknown), so a dict(variables) copy
# shares nothing mutable and a _seed stays hashable.
_PS_ARRAY = "\x00ps-array\x00"
_PS_ARRAY_PLUS = re.compile(r"\s*\+=\s*")
# S144-Q-371: _ps_array_hint's pattern: a target, `=` or `+=`, then a
# top-level comma or an `@(` / `(` value in the same statement.
_PS_ARRAY_HINT = re.compile(
    r"\$[\w:{}]+\s*\+?=(?!=)\s*(?:@?\(|,|[^;\n=]*?,)", re.IGNORECASE)
# S144-Q-371: a chain link ending in `+=` (`$F = $G += 'x'`).
_PS_ARRAY_PLUS_LINK = re.compile(
    r"=(?!=)\s*(?:\[[^\]]*\]\s*)*\$[\w:{}]+\s*\+=")


def _ps_array_hint(command: str) -> bool:
    """Return whether COMMAND may hold a PowerShell array value.

    S144-Q-371: only such a command (an array-forming assignment, a chain
    ending in `+=`, or a list or chain _ps_multi_hint names) reads
    differently under _PS_ARRAY_VALUE. Pure.
    """
    return "$" in command and (
        _PS_ARRAY_HINT.search(command) is not None
        or _PS_ARRAY_PLUS_LINK.search(command) is not None
        or _ps_multi_hint(command))


def _ps_array(variables: dict, name: str) -> "tuple | None":
    """Return the elements of the array NAME holds in VARIABLES, or None.

    S144-Q-371: None when NAME holds no array, or its value is no longer
    the one it held when the array was set (written behind the walk).
    """
    for held, (value, elements) in variables.get(_PS_ARRAY, ()):
        if held == name:
            return elements if variables.get(name) == value else None
    return None


def _ps_array_set(variables: dict, name: str,
                  value: "str | tuple") -> None:
    """Hold VALUE (a string, or a tuple of elements) as NAME's value.

    S144-Q-371: a PowerShell value (_held_kind); a tuple is kept in
    _PS_ARRAY, its plain value the elements joined with a space (_UNSET
    when one is unknown).
    """
    if isinstance(value, tuple):
        joined = " ".join(value)
        plain = _UNSET if _UNSET in joined else joined
    else:
        plain = value
    variables[name] = plain
    _held_kind(variables, name, powershell=True)
    if isinstance(value, tuple):
        variables[_PS_ARRAY] = variables.get(_PS_ARRAY, frozenset()) | {
            (name, (plain, value))}


def _ps_array_element(value: "str | tuple") -> str:
    """Return VALUE as one element of an array (a nested one joined)."""
    return " ".join(value) if isinstance(value, tuple) else value


def _ps_array_item(item: str, variables: dict,
                   name: str) -> "str | tuple | None":
    """Return ITEM's value: a string, a tuple (an array), or None.

    S144-Q-371: a literal (_PS_MULTI_LITERAL) is read as _assigned reads
    `$NAME = ITEM`; a plain reference is the value (or array) it holds,
    _UNSET when nothing assigned it; a parenthesised value is read by
    _ps_array_value. None for any other item (a subexpression, a command,
    an expanding string): the statement is left to the walk before
    S144-Q-371.
    """
    if _PS_MULTI_LITERAL.fullmatch(item) is not None:
        scratch = dict(variables)
        token = _PS_ARRAY_VALUE.set(False)
        try:
            read = _assigned(f"${name} = {item}", scratch)
        finally:
            _PS_ARRAY_VALUE.reset(token)
        return scratch[name] if read else None
    ref = _var_ref().fullmatch(item)
    if ref is not None and (ref.group(1) or ref.group(2)):
        held = (ref.group(1) or ref.group(2)).lower()
        elements = _ps_array(variables, held)
        return elements if elements is not None else variables.get(held,
                                                                   _UNSET)
    read = (_ps_array_value(item, variables, name)
            if item.startswith(("(", "@(")) else None)
    if read is None:
        return None
    values, is_array = read
    if is_array:
        return tuple(_ps_array_element(v) for v in values)
    return values[0]


def _ps_array_value(text: str, variables: dict, name: str) -> "tuple | None":
    """Return (values, is_array) for the value TEXT after an `=`, or None.

    S144-Q-371: VALUES are the elements a list of targets takes in order
    (each a string or a tuple); IS_ARRAY whether a single target holds an
    array: a top-level comma, a leading `,` or an `@(...)` makes one, and
    so does one value that is itself an array (`$X`, `($X)`). None when an
    item is one _ps_array_item does not read, or the list is malformed.
    """
    text = text.strip()
    forced = False
    if text.startswith(","):
        text, forced = text[1:].lstrip(), True
    opener = 1 if text.startswith("@(") else 0
    if text[opener:opener + 1] == "(":
        # As _ps_multi_values: a list the walk cut at its `)` is read as
        # its inside too; one closed before its end is no value here.
        end = _ps_subexpression_end(text + ".", opener)
        if end < len(text):
            return None
        inner = text[opener + 1:-1] if end == len(text) else text[opener + 1:]
        text, forced = inner.strip(), forced or opener == 1
        if not text and opener:
            return [], True
    items = _ps_split_values(text)
    if items is None:
        return None
    values = []
    for item in items:
        value = _ps_array_item(item, variables, name)
        if value is None:
            return None
        values.append(value)
    if len(values) == 1 and isinstance(values[0], tuple):
        # One array value: its elements (`$F, $G = $X` spreads it).
        return list(values[0]), True
    return values, forced or len(values) > 1


def _ps_array_links(text: str) -> "tuple | None":
    """Return (names, plus, value) for an assignment or a chain, or None.

    S144-Q-371: NAMES the targets in order (_ps_multi_target), each
    followed by `=` except that the last may be `+=` (PLUS True), VALUE
    the text after the last operator. None for no such statement or a
    VALUE that is itself an assignment head.
    """
    names = []
    pos = 0
    plus = False
    while (target := _ps_multi_target(text, pos)) is not None:
        equals = _PS_MULTI_EQUALS.match(text, target[1])
        added = _PS_ARRAY_PLUS.match(text, target[1])
        if equals is None and added is None:
            break
        names.append(target[0])
        pos = (equals or added).end()
        if added is not None:
            plus = True
            break
    if not names or _PS_ASSIGN_HEAD.match(text, pos) is not None:
        return None
    return names, plus, text[pos:]


def _ps_array_chain(text: str, variables: dict) -> "tuple | None":
    """Return (names, held) for a one-target or chain assignment, or None.

    S144-Q-371: the last link is read (`=`: an array value; `+=`: the
    elements appended to an array the target holds, or to a null target)
    and every target takes its value. A scalar `=` link, and `+=` onto a
    string, are read as _assigned reads them before S144-Q-371 (a chain
    only when the last link is `+=`); None when neither applies.
    """
    links = _ps_array_links(text)
    if links is None:
        return None
    names, plus, value = links
    last = names[-1]
    read = _ps_array_value(value, variables, last)
    held = None
    if read is not None:
        values, is_array = read
        current = _ps_array(variables, last)
        if plus and current is not None:
            held = current + tuple(_ps_array_element(v) for v in values)
        elif is_array and (not plus or last not in variables):
            held = tuple(_ps_array_element(v) for v in values)
        if (isinstance(held, tuple) and len(held) <= 1
                and value.lstrip().startswith(("(", "@("))):
            # A zero- or one-element `@(...)` passes what its scalar
            # does; S144-Q-346 and S144-Q-365 read it (left to them).
            held = None
    if held is None and plus and len(names) > 1:
        scratch = dict(variables)
        start = text.lower().rfind("$", 0, len(text) - len(value))
        if start < 0 or not _assigned(text[start:], scratch):
            return None
        held = _ps_array(scratch, last) or scratch.get(last, _UNSET)
    if held is None:
        return None
    return names, [held] * len(names)


def _ps_array_reads(statement: str, variables: dict) -> "tuple | None":
    """Return (names, held) for STATEMENT read with arrays, or None.

    S144-Q-371: a list of targets is _ps_array_list's; a one-target or
    chain assignment is _ps_array_chain's. None for any other statement.
    """
    if "=" not in statement:
        return None
    text = statement.strip()
    names = []
    target = _ps_multi_target(text, 0)
    while target is not None:
        names.append(target[0])
        comma = _PS_MULTI_COMMA.match(text, target[1])
        if comma is None:
            break
        target = _ps_multi_target(text, comma.end())
    if target is None:
        return None
    if len(names) > 1:
        return _ps_array_list(text, names, target[1], variables)
    # A chain of `=` links is S144-Q-353's reading, so it needs that mode
    # too; one ending in `+=` that reading never reads (its hint names
    # none), so this mode alone reads it.
    chain = _ps_array_chain(text, variables)
    if (chain is not None and len(chain[0]) > 1
            and _PS_MULTI_ASSIGN.get() is not True
            and _PS_ARRAY_PLUS_LINK.search(text) is None):
        return None
    return chain


def _ps_array_list(text: str, names: list, pos: int,
                   variables: dict) -> "tuple | None":
    """Return (names, held) for the list of targets NAMES, or None.

    S144-Q-371: under _PS_MULTI_ASSIGN, the targets (the last ending at
    POS in TEXT, before its `=`) take the values _ps_array_value gives in
    order, `$null` (_UNSET) when none is left, and the last one the
    leftovers as an array. None for no plain `=`, a value that is itself
    an assignment head, or one _ps_array_value does not read.
    """
    equals = _PS_MULTI_EQUALS.match(text, pos)
    if equals is None or _PS_MULTI_ASSIGN.get() is not True:
        return None
    rest = text[equals.end():]
    read = (None if _PS_ASSIGN_HEAD.match(rest) is not None
            else _ps_array_value(rest, variables, names[0]))
    if read is None:
        return None
    values = read[0]
    held = [values[i] if i < len(values) else _UNSET
            for i in range(len(names))]
    if len(values) > len(names):
        held[-1] = tuple(_ps_array_element(v)
                         for v in values[len(names) - 1:])
    return names, held


def _ps_array_assigned(statement: str, variables: dict) -> bool:
    """Record STATEMENT's targets with their arrays; True if it did.

    S144-Q-371: only a statement whose reading holds an array, or one the
    readings before it do not read (a list spreading one scalar value, a
    chain ending in `+=`); any other is left to them (False).
    """
    if _PS_ARRAY not in variables and not _ps_array_hint(statement):
        return False
    read = _ps_array_reads(statement, variables)
    if read is None:
        return False
    names, held = read
    if not any(isinstance(value, tuple) for value in held) and (
            len(names) == 1 or _ps_multi_reads(statement) is not None):
        return False
    for name, value in zip(names, held, strict=True):
        _ps_array_set(variables, name, value)
    return True


def _var_ref():
    """S144-Q-329: the variable-reference pattern the walk reads, as
    _PS_SCOPED_ASSIGN says (same groups either way)."""
    return _VAR_REF_SCOPED if _PS_SCOPED_ASSIGN.get() is True else _VAR_REF


def _var_use():
    """S144-Q-329: the variable-use precheck the walk reads, as
    _PS_SCOPED_ASSIGN says. S144-Q-385: under _INDIRECT_EXPAND it also
    finds a bare `${!NAME}`. S144-Q-429: under _DEFAULT_EXPAND it also
    finds a `${NAME:-WORD}` / `${NAME-WORD}` (_default_use)."""
    if _INDIRECT_EXPAND.get() is True:
        base = (_VAR_USE_SCOPED_INDIRECT if _PS_SCOPED_ASSIGN.get() is True
                else _VAR_USE_INDIRECT)
    else:
        base = (_VAR_USE_SCOPED if _PS_SCOPED_ASSIGN.get() is True
                else _VAR_USE)
    if _DEFAULT_EXPAND.get() is True:
        return _default_use(base)
    return base


def _ps_scoped_statement(statement):
    """S144-Q-329: STATEMENT with a scoped, braced or typed PowerShell
    target at its head rewritten as the plain `$NAME` (`[string]$global:F
    = '-n'` -> `$F = '-n'`), or None when its head is no such target (a
    plain `$NAME` needs none; `$env:NAME` is rewritten, as _assigned reads
    both as one name). Reads no mode contextvar."""
    text = statement.strip()
    match = _PS_SCOPED_TARGET.match(text)
    if match is None:
        return None
    types, braced, scope, plain = match.groups()
    if not types and braced is None and scope is None:
        return None
    return "$" + (braced if braced is not None else plain) + text[match.end():]


@_lexical_memo
def _substituted(value, powershell):
    """The command of a VALUE that is one command substitution, or None."""
    if value.startswith('"'):
        value = value[1:-1] if len(value) > 1 and value.endswith('"') else value[1:]
        # In double quotes `(...)` / `@(...)` are literal text, and a
        # backtick is PowerShell's escape character, not a substitution.
        if not value.startswith("$(" if powershell else ("$(", "`")):
            return None
    opens = ("$(", "(", "@(") if powershell else ("$(",)
    for opener in opens:
        if value.startswith(opener):
            body = value[len(opener):]
            return body.removesuffix(")")
    if not powershell and value.startswith("`"):
        body = value[1:]
        return body.removesuffix("`")
    return None


@_lexical_memo
def _assignment_command(statement, braces=False):
    """S144-Q-135: the command an assignment STATEMENT (raw text) runs, or
    None when it is not an assignment or its value runs nothing.
    S144-Q-153: read behind shell keyword heads (`then r=$(...)`).
    S144-Q-158: BRACES reads behind PowerShell brace heads instead
    (_PS_BRACE_HEAD_TEXT); see _assignment_commands."""
    found = _assignment_value(statement, braces)
    if found is None:
        return None
    value, powershell = found
    body = _substituted(value, powershell=powershell)
    if powershell and body is None and value and value[0] not in "'\"$":
        body = value  # `$r = bash -c '...'`: PowerShell runs it
    return body or None


@_lexical_memo
def _assignment_value(statement, braces=False):
    """The (value, powershell) of an assignment STATEMENT (raw text), read
    as _assignment_command reads it, or None when it is not one."""
    head_text = _PS_BRACE_HEAD_TEXT if braces else _SH_KEYWORD_HEAD_TEXT
    text = head_text.sub("", statement.strip())
    ps = _PS_ASSIGN_HEAD.match(text)
    if ps:
        value = text[ps.end():].strip()
        while (chained := _PS_ASSIGN_HEAD.match(value)) is not None:
            value = value[chained.end():].strip()  # `$a = $b = cmd`
        return value, True
    sh = _SH_ASSIGN_HEAD.match(text)
    if sh:
        return text[sh.end():].strip(), False
    return None


@_lexical_memo
def _assignment_commands(statement):
    """S144-Q-158: _assignment_command's body, then its BRACES body when it
    differs (`if ($x) { $r = bash -c '...'`); both are walked, so the
    S144-Q-153 body (`if ($r = bash -c '...') { ...`) is never lost."""
    bodies = [_assignment_command(statement)]
    braced = _assignment_command(statement, braces=True)
    if braced not in bodies:
        bodies.append(braced)
    return [body for body in bodies if body is not None]


# S144-Q-262: how deep _substitution_close follows a substitution opened
# inside double quotes before it stops (no cut: the old body still reads).
_SUB_CUT_MAX = 32
# S144-Q-262: whether _statement_bodies adds the cut bodies. True except
# while _bypass_targets_walk computes the answer without them (its base).
_CUT_BODIES = contextvars.ContextVar("stop_claim_gate_cut_bodies",
                                     default=True)
# S144-Q-262: a command with no assignment whose value opens with a
# substitution has no cut body, so _bypass_targets_walk skips its second
# walk (its answer is the base answer exactly).
_CUT_CANDIDATE = re.compile(r"=\s*\"?(?:[$@]?\(|`)")
# S144-Q-266: while _bypass_targets_walk computes its base (_CUT_BODIES
# False) this holds a list, and _statement_bodies appends "cut" for each
# statement whose cut walk would read more than the base reads
# (_cut_body_pending); None otherwise. The cut walk runs only when one
# was appended: with none, it is the base walk again (the same bodies,
# no other side effect), so its answer adds nothing.
_CUT_SEEN = contextvars.ContextVar("stop_claim_gate_cut_seen", default=None)


def _cut_body_pending(statement):
    """S144-Q-266: True when _statement_bodies(STATEMENT) with the cut
    bodies on reads anything the base does not: an _assignment_cut_commands
    body, or an S144-Q-270 later prefix assignment's (as a body, or as the
    "later" recording _later_bodies makes; neither while _LATER_ASSIGN is
    False). Pure: it records nothing."""
    if _assignment_cut_commands(statement):
        return True
    return (_LATER_ASSIGN.get() is not False
            and bool(_later_assignment_commands(statement)))


# S144-Q-283 (b): the characters after which a `#` starts a word, so a
# comment to the end of its line (bash and PowerShell; measured with GNU
# bash 5.2: `$(echo a # )<NL>echo b)` runs both echoes).
_COMMENT_AFTER = frozenset(" \t\r\n;&|()")
# S144-Q-283 (b): a bash heredoc operator inside a substitution body
# (`<<WORD`, `<<-WORD`, `<<'WORD'`, `<<"WORD"`), matched at the first `<`
# of a run (_LT_RUN), which is skipped whole when it does not match, so a
# `<<<` here-string is not read as one at its second `<`.
_SUB_HEREDOC = re.compile(r"<<(-?)[ \t]*(['\"]?)(\w+)\2")
_LT_RUN = re.compile(r"<+")


def _heredoc_bodies_end(text, i, pending):
    """S144-Q-283 (b): the index where the heredoc bodies PENDING (a list
    of (word, tabs stripped)) end when the first starts at the line I in
    TEXT, or None when a terminator line is missing. A terminator line is
    the word alone (after its leading tabs for `<<-`); a word glued to a
    `)` (`EOF)`) ends the body too, and the index is that `)`, since bash
    closes the substitution there."""
    n = len(text)
    for word, tabs in pending:
        while True:
            if i >= n:
                return None
            stop = text.find("\n", i)
            stop = n if stop < 0 else stop
            line = text[i:stop].rstrip("\r")
            if tabs:
                line = line.lstrip("\t")
            if line == word:
                i = stop + 1
                break
            if line.startswith(word + ")"):
                return text.index(")", i)
            i = stop + 1
    return min(i, n)


def _substitution_close(text, i, powershell, depth=0):
    """S144-Q-262: the index after the `)` that closes the substitution or
    group whose body starts at I in TEXT, or None when it does not close
    (or nests past _SUB_CUT_MAX). Quote-aware: a single-quoted span is
    literal, the escape character (a backslash in bash, a backtick in
    PowerShell) skips the next one, and in double quotes only a `$(`
    nests (followed whole); outside quotes every `(` nests. A `#` comment
    or a heredoc body is NOT skipped: _substitution_close_aware reads
    those, as an added reading only (S144-Q-283 (b))."""
    return _substitution_scan(text, i, powershell, depth, False)


def _substitution_close_aware(text, i, powershell):
    """S144-Q-283 (b): _substitution_close with a `#` comment and a bash
    heredoc body inside the substitution skipped (_substitution_scan
    AWARE), so `cat <<EOF<NL>(<NL>EOF<NL>)` and `a # (<NL> b)` close at
    their real `)`, or None when that reading does not close. Only
    _argument_substitution_commands reads it, and only to ADD a body
    (_SUB_AWARE): measured (verifier rounds 1-2), a close that replaced
    the old one turned counts into misses, e.g. an unended comment, or a
    glued `EOF)` closing before the old close."""
    return _substitution_scan(text, i, powershell, 0, True)


@_lexical_memo
def _substitution_scan(text, i, powershell, depth, aware):
    """_substitution_close's scan. S144-Q-283 (b), when AWARE: outside
    quotes a `#` that starts a word (_COMMENT_AFTER before it, or the
    text's first character) comments out the rest of its line, and in
    bash a heredoc's body (_SUB_HEREDOC, read from the next line to its
    terminator, _heredoc_bodies_end) is data, so neither a `(` nor a `)`
    in them counts. A `<<` inside `(( ... ))` / `$(( ... ))` is a shift,
    not a heredoc, and an unended comment or heredoc does not close.
    Not AWARE, it is the scan before S144-Q-283 (b) exactly."""
    if depth > _SUB_CUT_MAX:
        return None
    escape = "`" if powershell else "\\"
    level, quoted, n = 1, False, len(text)
    pending, arith = [], None
    while i < n:
        char = text[i]
        if char == escape:
            i += 2
            continue
        if aware and not quoted:
            if char == "#" and (i == 0 or text[i - 1] in _COMMENT_AFTER):
                i = text.find("\n", i)
                if i < 0:
                    return None
                continue
            if char == "\n" and pending:
                i = _heredoc_bodies_end(text, i + 1, pending)
                if i is None:
                    return None
                pending = []
                continue
            if char == "<" and not powershell:
                run = _LT_RUN.match(text, i).end() - i
                heredoc = (_SUB_HEREDOC.match(text, i)
                           if arith is None else None)
                if heredoc:
                    pending.append((heredoc.group(3),
                                    bool(heredoc.group(1))))
                    i = heredoc.end()
                else:
                    i += run
                continue
        if quoted:
            if char == '"':
                quoted = False
            elif text.startswith("$(", i):
                i = _substitution_scan(text, i + 2, powershell, depth + 1,
                                       aware)
                if i is None:
                    return None
                continue
            i += 1
            continue
        if char == "'":
            end = text.find("'", i + 1)
            if end < 0:
                return None
            i = end + 1
            continue
        if char == '"':
            quoted = True
        elif char == "(":
            if arith is None and (text.startswith("((", i)
                                  or (i and text[i - 1] == "(")):
                arith = level if text.startswith("((", i) else level - 1
            level += 1
        elif char == ")":
            level -= 1
            if arith is not None and level <= arith:
                arith = None
            if level == 0:
                return i + 1
        i += 1
    return None


def _cut_substitution(value, powershell):
    """S144-Q-262: the command of the substitution a VALUE opens with, read
    to its matching close (the openers _substituted reads), or None."""
    start = 1 if value.startswith('"') else 0
    opens = ("$(",)
    if powershell and start == 0:
        opens = ("$(", "@(", "(")
    for opener in opens:
        if value.startswith(opener, start):
            body = start + len(opener)
            end = _substitution_close(value, body, powershell)
            return value[body:end - 1] if end is not None else None
    if not powershell and value.startswith("`", start):
        i = body = start + 1
        while i < len(value):
            if value[i] == "\\":
                i += 2
                continue
            if value[i] == "`":
                return value[body:i]
            i += 1
    return None


@_lexical_memo
def _assignment_cut_commands(statement):
    """S144-Q-262: the command of the substitution an assignment STATEMENT's
    value opens with, cut at its matching close, for each reading of
    _assignment_commands, when it differs from every body that reads (an
    added body: those are still walked, so nothing placed before is lost)."""
    old = _assignment_commands(statement)
    cuts = []
    for braces in (False, True):
        found = _assignment_value(statement, braces)
        body = _cut_substitution(*found) if found is not None else None
        if body and body not in old and body not in cuts:
            cuts.append(body)
    return cuts


# S144-Q-279 (ruling B, an over-count removal): whether _statement_bodies
# reads a plain glued uncut body (_glue_split) with a statement break at
# its close. False (the default, and every read outside _bypass_targets,
# so _has_bypass alone is unchanged) never; True does; while
# _bypass_targets_glue computes the answer before S144-Q-279 it holds a
# list instead: no body is split, and "glue" is appended for each
# statement that has one, so the walk with the split runs only for a
# command that has one.
_GLUE_SPLIT = contextvars.ContextVar("stop_claim_gate_glue_split",
                                     default=False)
# S144-Q-279: a byte that makes a glued value not plain: a quote, an escape
# (a backslash; a backtick is checked apart), a comment, a redirection or
# heredoc, a brace (`${F}`, a PowerShell block), or a control byte. The
# outer words may not hold a `$` either (_glue_split): a variable's value
# is not known from the text (an exported one, a prefix assignment or a
# conditional one).
_GLUE_UNPLAIN = re.compile(r"[^\x20-\x7e]|[\"'\\#<>{}]")
# S144-Q-279: an outer word that could glue a flag onto the body's last
# command: one that starts with `-` (`-n`, glued `)-n` too).
_GLUE_FLAG_WORD = re.compile(r"(?:^|\s)-")


@_lexical_memo
def _glue_split(statement, body):
    """S144-Q-279: BODY, an uncut assignment body of STATEMENT (raw text)
    that holds outer words past the substitution's close, with that close
    written as ` ; ` (a statement break), or None when BODY is not a PLAIN
    glued one.

    BODY reads as one command, so the outer words are glued onto its last
    command (`r=$(git -C <rc> commit -m x) -n` reads `git -C <rc> commit
    -m x) -n`). No shell gives them to it (measured: bash runs the body
    with its own words, then the outer words as a command of their own;
    Windows PowerShell 5.1 and PowerShell 7 never run `r=$(...)` and refuse
    `$r = $(...) -n` at parse time). The split ends the body's last command
    at the close and reads the outer words as the command bash runs them
    as (`r=$(x) git -C <rc> commit -n` still reads the outer commit), and
    keeps every other word. Plain, so the close the scan finds is the
    shell's: the value opens with `$(` / `(` / `@(` and holds no other
    paren, or is a backtick pair with no paren and no third backtick, and
    holds nothing _GLUE_UNPLAIN names; and the outer words hold no `$` and
    one could glue a flag (_GLUE_FLAG_WORD). Anything else (ambiguous) is
    not split, so it stays
    counted (fail closed): `F=-n; r=$(git -C <rc> commit -m x) $F` among
    them, since F may hold anything when the command runs."""
    for braces in (False, True):
        if _assignment_command(statement, braces) != body:
            continue
        found = _assignment_value(statement, braces)
        value, powershell = found
        cut = _cut_substitution(value, powershell)
        if not cut or not body.startswith(cut) or len(body) <= len(cut):
            continue
        close, tail = body[len(cut)], body[len(cut) + 1:]
        if (_GLUE_UNPLAIN.search(value) or "$" in tail
                or not _GLUE_FLAG_WORD.search(tail)):
            continue
        if close == "`":
            plain = value.count("`") == 2 and not set(value) & set("()")
        else:
            plain = (close == ")" and "`" not in value
                     and value.count("(") == 1 and value.count(")") == 1)
        if plain:
            return cut + " ; " + tail
    return None


def _glued_bodies(statement, bodies):
    """S144-Q-279: BODIES (STATEMENT's _assignment_commands) as
    _GLUE_SPLIT says: as they are (False, or a list, which records "glue"
    when one is a plain glued body), or each plain glued one split
    (True)."""
    mode = _GLUE_SPLIT.get()
    if mode is False:
        return bodies
    split = [_glue_split(statement, body) for body in bodies]
    if isinstance(mode, list):
        if any(split):
            mode.append("glue")
        return bodies
    return [new or body for new, body in zip(split, bodies, strict=True)]


# S144-Q-270: whether _statement_bodies (with the cut bodies) and
# _hit_bodies add the bodies of a bash statement's LATER prefix
# assignments (_later_assignment_commands). True adds them; False never
# (the walk before S144-Q-270); while _bypass_targets computes the answer
# before S144-Q-270 it holds a list instead: none is added, and "later" is
# appended when one would have been, so the walk with them runs only for
# a command that has one.
_LATER_ASSIGN = contextvars.ContextVar("stop_claim_gate_later_assign",
                                       default=True)
# S144-Q-270: the next prefix assignment's name after a bash word. No cap
# on how many are read: each step moves past one whole word (at least two
# characters), so the scan is bounded by the statement (COMMAND_PARSE_MAX),
# and a cap would leave a bypass past it uncounted (fail open).
_SH_NEXT_ASSIGN = re.compile(r"\s+[A-Za-z_]\w*\+?=")


def _sh_backtick_end(text, i):
    """S144-Q-270: the index after the backtick closing the `` `...` ``
    substitution whose body starts at I in TEXT, or None."""
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "`":
            return i + 1
        i += 1
    return None


def _sh_word_end(text, i):
    """S144-Q-270: the index where the bash word starting at I in TEXT
    ends (unquoted whitespace or an operator character), or None when a
    quote, substitution or group in it does not close. A backslash escapes
    the next character, a single-quoted span is literal, a double-quoted
    span ends at its unescaped `"` (a `$(` or backtick in it is followed
    whole), and `$(` / `(` outside quotes reads to the matching close
    (_substitution_close)."""
    n = len(text)
    while i < n:
        char = text[i]
        if char == "\\":
            i += 2
            continue
        if char.isspace() or char in ";|&<>":
            return i
        if char == "'":
            end = text.find("'", i + 1)
            i = end + 1 if end >= 0 else None
        elif char == '"':
            i = _sh_quoted_end(text, i + 1)
        elif char == "`":
            i = _sh_backtick_end(text, i + 1)
        elif char == "(":
            i = _substitution_close(text, i + 1, False)
        else:
            i += 1
        if i is None:
            return None
    return n


def _sh_quoted_end(text, i):
    """S144-Q-270: the index after the `"` closing the double-quoted span
    whose text starts at I in TEXT, or None."""
    n = len(text)
    while i < n:
        char = text[i]
        if char == "\\":
            i += 2
            continue
        if char == '"':
            return i + 1
        if text.startswith("$(", i):
            i = _substitution_close(text, i + 2, False)
        elif char == "`":
            i = _sh_backtick_end(text, i + 1)
        else:
            i += 1
        if i is None:
            return None
    return None


@_lexical_memo
def _later_assignment_commands(statement):
    """S144-Q-270: the command of the substitution each LATER prefix
    assignment of a bash STATEMENT (raw text) opens its value with, cut at
    its matching close (_cut_substitution; an unclosed one runs the rest
    of the statement, _substituted), in order, each once. Bash runs every
    prefix assignment's substitution before the command (`a=1 r=$(git
    commit -n) true`), and _assignment_value reads only the first. Read
    for each reading of _assignment_value (keyword and brace heads); the
    prefix ends at the first word that is not an assignment, or at a
    first value that does not close. PowerShell has no prefix
    assignments."""
    bodies, seen = [], set()
    for head_text in (_SH_KEYWORD_HEAD_TEXT, _PS_BRACE_HEAD_TEXT):
        # A PowerShell assignment opens with `$` or a type literal, which
        # _SH_ASSIGN_HEAD never matches.
        head = _SH_ASSIGN_HEAD.match(head_text.sub("", statement.strip()))
        if head is None:
            continue
        text, i = head.string, head.end()
        while True:
            end = _sh_word_end(text, i)
            nxt = _SH_NEXT_ASSIGN.match(text, end) if end is not None else None
            if nxt is None:
                break
            i = nxt.end()
            value = text[i:]
            body = (_cut_substitution(value, False)
                    or _substituted(value, powershell=False))
            if body and body not in seen:
                seen.add(body)
                bodies.append(body)
    return bodies


def _later_bodies(statement):
    """S144-Q-270: _later_assignment_commands(STATEMENT) as _LATER_ASSIGN
    says: all of them (True), none (False), or none while recording
    "later" in its list when there is one."""
    mode = _LATER_ASSIGN.get()
    if mode is False:
        return []
    bodies = _later_assignment_commands(statement)
    if isinstance(mode, list):
        if bodies:
            mode.append("later")
        return []
    return bodies


# S144-Q-274: whether _statement_bodies and _hit_bodies add the commands
# of the substitutions in a statement's ARGUMENTS (_argument_bodies). True
# adds them; False never (the walk before S144-Q-274); while
# _bypass_targets computes the answer before S144-Q-274 it holds a list
# instead: none is added, and "arg" is appended when one would have been,
# so the walk with them runs only for a command that has one.
_ARG_SUBS = contextvars.ContextVar("stop_claim_gate_arg_subs", default=True)
# S144-Q-283 (b): whether _argument_bodies adds the bodies cut where
# _substitution_close_aware closes them (a `#` comment and a heredoc body
# skipped). True adds them; False never (the walk before S144-Q-283 (b));
# while _bypass_targets computes the answer before S144-Q-283 (b) it holds
# a list instead: none is added, and "aware" is appended when one would
# have been, so the walk with them runs only for a command that has one.
_SUB_AWARE = contextvars.ContextVar("stop_claim_gate_sub_aware",
                                    default=True)
# The openers _argument_substitution_commands reads outside quotes (inside
# double quotes only `$(` and a backtick substitute).
_ARG_SUB_OPENERS = ("$(", "<(", ">(")


@_lexical_memo
def _argument_substitution_commands(statement, aware=False):
    """S144-Q-274: the command of each substitution in a STATEMENT's (raw
    text) words, in order, each once: a `$( ... )` or backtick anywhere
    outside single quotes (inside double quotes too), and a `<( ... )` /
    `>( ... )` outside quotes. Bash runs every one before the command
    (`echo $(git commit -n)`), and PowerShell runs a `$( ... )` in an
    argument the same way. Each is cut at its matching close
    (_substitution_close / _sh_backtick_end); an unclosed one runs to the
    end of the statement. A backslash escapes the next character, a
    single-quoted span is literal, and an unquoted `#` that opens a word
    starts a comment (nothing after it runs). A body's own nested
    substitutions are read when the body is walked.

    A backtick is PowerShell's escape character, so the twins earlier rows
    keep as data stay data: a statement that opens with a PowerShell
    assignment (`$r = "`...`"`, behind any keyword or brace head) is read
    with PowerShell's rules (a backtick escapes the next character, a
    backslash is literal, only `$( ... )` substitutes), and elsewhere an
    UNCLOSED backtick escapes the next character too (`"a `$(x)"`, `b `}
    until (..)`): bash rejects an unclosed backtick, so nothing it would
    run is lost. Its cost was a miss: a backtick substitution split at a
    `;` inside it (`echo `git commit -n; true``) is not read here;
    S144-Q-282 walks it whole (_split_bodies, _SPLIT_TICKS).

    S144-Q-283 (b): with AWARE, instead the ADDED bodies: each `$( ... )` /
    `<( ... )` / `>( ... )` cut where _substitution_close_aware closes it
    (a `#` comment and a heredoc body skipped) when that differs from the
    close above, in order, each once, none already a body above (the scan
    itself, and so the bodies above, are unchanged)."""
    powershell = _substitution_powershell(statement)
    bodies, extra = [], []
    for start, end, width in _substitution_spans(statement):
        body = statement[start:] if end is None else statement[start:end - 1]
        if body.strip() and body not in bodies:
            bodies.append(body)
        if aware and width == 2:
            alt = _substitution_close_aware(statement, start, powershell)
            if alt is not None and alt != end:
                extra.append(statement[start:alt - 1])
    if aware:
        return [body for body in dict.fromkeys(extra)
                if body.strip() and body not in bodies]
    return bodies


def _substitution_powershell(lead):
    """True when LEAD (a statement's text) opens with a PowerShell
    assignment, behind any keyword or brace head: its substitutions are
    read with PowerShell's rules (see _argument_substitution_commands)."""
    return any(
        _PS_ASSIGN_HEAD.match(head.sub("", lead.strip()))
        for head in (_SH_KEYWORD_HEAD_TEXT, _PS_BRACE_HEAD_TEXT))


def _substitution_spans(statement, i=0, lead=None, held=None, quoted_ticks=None):
    """The scan of _argument_substitution_commands (see there), lazily:
    (START, END, WIDTH) for each substitution in STATEMENT's words from
    index I on, in order, START the index its body starts at, END the
    index after its matching close or None when it does not close (the
    last span then), WIDTH 2 for a `$(` / `<(` / `>(` opener and 1 for a
    backtick. LEAD (default STATEMENT) is the text whose head decides
    PowerShell's rules. S144-Q-283 (a) reads it lazily from a statement
    piece's start in the whole command (LEAD the piece), so it stops at
    the first span past that piece.

    HELD (S144-Q-283 (a), _split_bodies's REACH) is a list whose item 1
    says whether this reading closes a `$(` / `<(` / `>(` with
    _substitution_close_aware (True) instead of _substitution_close: an
    opener the plain close leaves unclosed is closed the aware way (a `#`
    comment and a heredoc body skipped: `echo $(cat <<EOF<NL>(<NL>EOF<NL>)`
    closes at its real `)`), and item 1 then turns True for the rest of
    the reading, so at most one plain scan per reading runs to the end
    (a later aware scan that runs to the end ends the reading: none closes
    it, and bash rejects the command).

    QUOTED_TICKS (S144-Q-282, _split_bodies's REACH item 4), a set, gets
    the START of each backtick span opened inside double quotes."""
    lead = statement if lead is None else lead
    powershell = _substitution_powershell(lead)
    escape = "`" if powershell else "\\"
    openers = ("$(",) if powershell else _ARG_SUB_OPENERS
    first, n, quoted = i, len(statement), False
    while i < n:
        char = statement[i]
        if char == escape or (char == "`" and _sh_backtick_end(
                statement, i + 1) is None):
            i += 2
            continue
        width = 0
        if quoted:
            if char == '"':
                quoted = False
            elif statement.startswith("$(", i):
                width = 2
            elif char == "`":
                width = 1
        elif char == "'":
            end = statement.find("'", i + 1)
            if end < 0:
                break
            i = end + 1
            continue
        elif char == '"':
            quoted = True
        elif char == "#" and (i == first or statement[i - 1].isspace()):
            break
        elif statement.startswith(openers, i):
            width = 2
        elif char == "`":
            width = 1
        if not width:
            i += 1
            continue
        start = i + width
        if width != 2:
            end = _sh_backtick_end(statement, start)
            if quoted and quoted_ticks is not None:
                quoted_ticks.add(start)
        elif held is not None and held[1]:
            end = _substitution_close_aware(statement, start, powershell)
        else:
            end = _substitution_close(statement, start, powershell)
            if end is None and held is not None:
                held[1] = True
                end = _substitution_close_aware(statement, start,
                                                powershell)
        yield start, end, width
        if end is None:
            break
        i = end


def _argument_bodies(statement):
    """S144-Q-274: _argument_substitution_commands(STATEMENT) as _ARG_SUBS
    says, less each body an assignment reader or the PowerShell condition
    scan already reads for STATEMENT (in any mode): all of them (True),
    none (False), or none while recording "arg" in its list when there is
    one.

    S144-Q-283 (b): then, as _SUB_AWARE says, the bodies cut at the close
    that skips comments and heredoc bodies (_argument_substitution_commands
    AWARE) that are not read yet: all of them (True), none (False), or none
    while recording "aware" in its list when there is one."""
    mode = _ARG_SUBS.get()
    if mode is False:
        return []
    found = _argument_substitution_commands(statement)
    if not found:
        return []
    known = set(_assignment_commands(statement))
    known.update(_assignment_cut_commands(statement))
    known.update(_later_assignment_commands(statement))
    for part in _ps_condition_scan(statement):
        known.update(part)
    bodies = [body for body in found if body not in known]
    aware = _SUB_AWARE.get()
    if aware is not False:
        added = [body for body in _argument_substitution_commands(
            statement, aware=True) if body not in known and body not in bodies]
        if isinstance(aware, list):
            if added:
                aware.append("aware")
        else:
            bodies.extend(added)
    if isinstance(mode, list):
        if bodies:
            mode.append("arg")
        return []
    return bodies


# S144-Q-286: whether _statement_bodies, _hit_bodies and _split_bodies also
# return the un-escaped copy of each bash backtick body (_tick_bodies). True
# returns them; False never (the walk before S144-Q-286); while
# _bypass_targets computes the answer before S144-Q-286 it holds a list
# instead: none is returned, and "unescape" is appended when one would have
# been, so the walk with them runs only for a command that has one.
_TICK_UNESCAPE = contextvars.ContextVar("stop_claim_gate_tick_unescape",
                                        default=True)
# S144-Q-286: the escapes bash drops from a backtick body before it runs
# it; inside double quotes a `\"` too (measured with GNU bash: `echo "`printf
# \"R%sN\" A`"` prints RAN).
_TICK_ESCAPE = re.compile(r"\\([$`\\])")
_TICK_ESCAPE_QUOTED = re.compile(r"\\([$`\\\"])")


def _tick_unescape(body, quoted=False):
    """S144-Q-286: BODY, the text of a bash backtick substitution, as bash
    runs it: inside `` `...` `` a backslash keeps its literal meaning except
    before `$`, a backtick or a backslash (and, with QUOTED, a span opened
    inside double quotes, a `"`), where bash drops it. Read left to right,
    so `\\\\\\`` is one backslash and a bare backtick."""
    return (_TICK_ESCAPE_QUOTED if quoted else _TICK_ESCAPE).sub(r"\1", body)


def _tick_mode_bodies(bodies):
    """S144-Q-286: BODIES (un-escaped backtick bodies) as _TICK_UNESCAPE
    says: all of them (True), none (False), or none while recording
    "unescape" in its list, once, when there is one."""
    mode = _TICK_UNESCAPE.get()
    if mode is False:
        return []
    if isinstance(mode, list):
        if bodies and "unescape" not in mode:
            mode.append("unescape")
        return []
    return bodies


def _tick_bodies(statement):
    """S144-Q-286: the un-escaped copy (_tick_unescape) of each backtick
    substitution body in a STATEMENT's (raw text) words, the scan of
    _argument_substitution_commands (_substitution_spans), when it differs
    from the raw body, in order, each once, as _TICK_UNESCAPE says.

    Bash drops the backslash of a `\\``, `\\$` or `\\\\` in a backtick body
    before it runs the body, so `echo `echo \\`git -C <rc> commit -n\\```
    runs the commit (and `echo `echo \\$(git -C <rc> commit -n)`` too); the
    raw body reads `\\`` as an escaped backtick (data) and was never
    counted. The raw body is still walked (every reader before this row is
    unchanged), so the costs, both decided: a raw reading's over-count stays
    (`echo `echo \\\\$(git -C <rc> commit -n)`` runs nothing in bash, since
    `\\\\` un-escapes to one backslash that then escapes the `$`, but the raw
    body reads `\\\\` then `$(` and is counted, as before this row); and a
    PowerShell statement that is not an assignment still has its backtick
    pairs read as bash spans (S144-Q-274's decided twin), so an un-escaped
    copy of such a pair's text may add a count. Reverses if: a transcript
    shows a PowerShell command counted only through an un-escaped body.
    A body _hit_bodies_before_git looks up as written in its statement is
    never an un-escaped one (it is not found there; the walk before this
    row)."""
    if (_TICK_UNESCAPE.get() is False or "`" not in statement
            or "\\" not in statement):
        return []
    bodies, quoted = [], set()
    for start, end, width in _substitution_spans(statement, 0, None, None,
                                                 quoted):
        if width != 1 or end is None:
            continue
        body = statement[start:end - 1]
        plain = _tick_unescape(body, start in quoted)
        if plain != body and plain.strip() and plain not in bodies:
            bodies.append(plain)
    return _tick_mode_bodies(bodies)


# S144-Q-280: whether _statement_bodies and _hit_bodies add the body of each
# PowerShell argument-mode group in a statement's words (_ps_argument_bodies).
# True adds them; False never (the walk before S144-Q-280); while
# _bypass_targets computes the answer before S144-Q-280 it holds a list
# instead: none is added, and "group" is appended when one would have been,
# so the walk with them runs only for a command that has one.
_PS_ARG_GROUPS = contextvars.ContextVar("stop_claim_gate_ps_arg_groups",
                                        default=True)


# S144-Q-280: the first words whose statement _ps_argument_groups does not
# read: a bash `case` pattern (`case x in (a)`), a `for` / `select` list and
# a function head are no command's argument groups (decided; PowerShell
# rejects `for x in (..)` and a `function f (..)` with no body).
_PS_ARG_GROUP_SKIP = frozenset(
    ("case", "for", "select", "function", "filter", "workflow"))


@_lexical_memo
def _ps_argument_groups(statement):
    """S144-Q-280: the body of each `( ... )` / `@( ... )` that opens an
    argument word of STATEMENT (raw text), in order, each once. PowerShell
    runs such a group before the command (`echo (git commit -n)`,
    `Write-Output @(git commit -n)`); bash rejects a bare one, and runs one
    after `time` / `coproc`. The statement is read behind a bash keyword
    head and behind a PowerShell brace head (`if ($x) { echo (..) }`), and
    only when what follows opens with a command name (_ps_pipeline_mode
    "command"): a leading group is the walk's subshell or an expression,
    and a statement whose first word is in _PS_ARG_GROUP_SKIP is not read.

    A group is read only at a WORD START (after a space or tab that is not
    escaped), so a `(`
    glued to the word before it is not: a bash array value (`a=(..)`,
    `declare -a a=(..)`, `arr+=(..)`) is data, as bash keeps it (decided,
    S144-Q-280). Every other group or block (`$( )`, `<( )`, `x(..)`,
    `{ .. }`) is skipped whole: a substitution body is read when it is
    walked (S144-Q-274), and a block is a value or a definition. A
    single-quoted or double-quoted span is data, a backslash or backtick
    escapes the next character, an unquoted `#` that opens a word starts
    a comment. An unmatched `)` or `}`, escaped or not, ends the scan (the
    S144-Q-170 / S144-Q-174 twins stay data), and so does an empty `( )`
    (a bash function head `f () (..)`, a PowerShell parse error). A `( ... )` that does not close is a parse error and is not
    read; an unclosed `@( ... )` (it holds statements, so a `;` inside it
    splits the statement) runs to the end of STATEMENT. The cost of the
    word-start rule is a PowerShell miss: a glued member or array paren
    (`a.b(..)`, `a,(..)`) and a group inside a scriptblock argument
    (`Invoke-Command { (..) }`) stay unread, and so does a group after an
    escaped close (`echo `} (..)`). Reverses if: a PowerShell
    transcript shows one of those shapes bypassing a hook in RC."""
    bodies = []
    text = statement.strip()
    rests = []
    for head in (_SH_KEYWORD_HEAD_TEXT, _PS_BRACE_HEAD_TEXT):
        rest = head.sub("", text, count=1)
        first = rest.split(None, 1)[0].lower() if rest.strip() else ""
        if (rest not in rests and first not in _PS_ARG_GROUP_SKIP
                and _ps_pipeline_mode(rest, 0) == "command"):
            rests.append(rest)
    for rest in rests:
        for body in _ps_argument_group_scan(rest):
            if body.strip() and body not in bodies:
                bodies.append(body)
    return bodies


def _ps_argument_group_scan(text):
    """The scan of _ps_argument_groups over TEXT (a statement from its
    command word on): each word-start group body, in order."""
    bodies = []
    i, n, quoted, escaped = 0, len(text), False, -1
    while i < n:
        char = text[i]
        if char in "`\\":
            if not quoted and text[i + 1:i + 2] in (")", "}"):
                break  # an escaped close is a twin's close too (below)
            i += 2
            escaped = i  # the character before I is escaped
            continue
        if quoted:
            if char == '"':
                quoted = False
            i += 1
            continue
        if char == '"':
            quoted = True
        elif char == "'":
            end = text.find("'", i + 1)
            if end < 0:
                break
            i = end + 1
            continue
        elif char == "#" and (i == 0 or text[i - 1] in " \t"):
            break
        elif char in ")}":
            # An unmatched close ends the group or block an earlier piece or
            # a head opened (`(a) (b)`, `$x = { a; b } until (..)`): what
            # follows it is no argument of this command, and the S144-Q-170 /
            # S144-Q-174 twins (`b } until (..)`, `b `} until (..)`) stay data.
            break
        elif char in "({@":
            at = char == "@"
            if at and not text.startswith("(", i + 1):
                i += 1
                continue
            word = (i > 0 and text[i - 1] in " \t" and escaped != i
                    and char != "{")
            start = i + (2 if at else 1)
            end = _ps_group(text, start, "}" if char == "{" else ")", [], 1)
            if (char == "(" and end is not None and not text[start:end - 1].strip()
                    and text[i - 1:i] not in ("$", "<", ">")):
                # an empty `( )`: a bash function head (`f () (..)`), a
                # PowerShell parse error
                break
            if word and (end is not None or at):
                bodies.append(text[start:] if end is None
                              else text[start:end - 1])
            if end is None:
                break
            i = end
            continue
        i += 1
    return bodies


def _ps_argument_bodies(statement):
    """S144-Q-280: _ps_argument_groups(STATEMENT) as _PS_ARG_GROUPS says:
    all of them (True), none (False), or none while recording "group" in
    its list when there is one."""
    mode = _PS_ARG_GROUPS.get()
    if mode is False:
        return []
    found = _ps_argument_groups(statement)
    if isinstance(mode, list):
        if found:
            mode.append("group")
        return []
    return found


# S144-Q-283 (a): whether the walks (_has_bypass_walk, _placed_reading; EXTRA
# only) also walk each substitution a statement piece opens and a statement
# break splits (_split_bodies). True walks them; False never (the walks
# before S144-Q-283 (a)); while _bypass_targets computes the answer before
# S144-Q-283 (a) it holds a list instead: none is walked, and "split" is
# appended when one would have been, so the walk with them runs only for a
# command that has one.
_SPLIT_SUBS = contextvars.ContextVar("stop_claim_gate_split_subs",
                                     default=True)
# A `$(` / `<(` / `>(` opener (_ARG_SUB_OPENERS): a piece with none splits
# no substitution, so _split_bodies does not scan it.
_SPLIT_OPENER = re.compile(r"[$<>]\(")
# S144-Q-283 (a): True while a split body is walked (_split_walk). Such a walk
# skips each piece that lies inside a deeper split body it walks whole
# (_inside_split), so each character is walked at most once below the
# top-level walk, whatever the nesting; the top-level walk (False) walks
# every piece as before, so the answer it gave is kept.
_IN_SPLIT = contextvars.ContextVar("stop_claim_gate_in_split", default=False)
# S144-Q-283 (c): whether _split_bodies resumes a reading in a piece that
# starts inside a split body it already returned (REACH items 2 and 3).
# True resumes it; False never (the walk before S144-Q-283 (c)); while
# _bypass_targets computes the answer before S144-Q-283 (c) it holds a list
# instead: none is resumed, and "resume" is appended when such a piece holds
# an opener past REACH, so the walk with it runs only for a command that has
# one.
_SPLIT_RESUME = contextvars.ContextVar("stop_claim_gate_split_resume",
                                       default=True)
# S144-Q-282: whether _split_bodies also returns the body of a backtick span
# a statement piece opens and a statement break splits (`echo `cd <rc>; git
# commit -n` x`). True returns them; False never (the walk before
# S144-Q-282); while _bypass_targets computes the answer before S144-Q-282
# it holds a list instead: none is returned, and "ticks" is appended when
# one would have been, so the walk with them runs only for a command that
# has one.
_SPLIT_TICKS = contextvars.ContextVar("stop_claim_gate_split_ticks",
                                      default=True)
# S144-Q-282: the characters a split backtick span's opener may follow (a
# word start), and the text its body must open with (a command word: a
# letter, digit, `_`, `.`, `/`, `~`, or a `$` before a name or `{`).
_TICK_WORD_START = frozenset(" \t\n=;|&(")
_TICK_BODY_HEAD = re.compile(r"[A-Za-z0-9_./~]|\$[A-Za-z_{]")


def _split_tick_opens(raw, start, quoted_ticks):
    """S144-Q-282: True when the backtick span whose body starts at START
    in RAW can only be a bash substitution: its opener is outside double
    quotes (START not in QUOTED_TICKS), at a word start (the start of RAW,
    or after a _TICK_WORD_START character), and its body opens with
    _TICK_BODY_HEAD. A backtick is PowerShell's escape character, so the
    twins stay data (decided): a quoted opener (`"a `$(x)"; "`b"`), a glued
    one (`a`$(x); b``), an escaped `$(` (``$(x); b``) and an escaped `}`
    (`b `} until (..); `x``). The costs, both decided: a bash miss, since
    a split span whose opener is quoted or glued, or whose body opens with
    any character _TICK_BODY_HEAD does not match (a space, `(`, `{`, `!`,
    `-`, `:`, `@`, `$(`, a quote or a redirection), is not walked whole, so
    a cd inside it never reaches the command after it (`echo `(cd <rc>; git
    commit -n)``, `echo ` cd <rc>; git commit -n` x` stay uncounted; a git
    word a piece reading places in the piece itself is still counted, as
    before S144-Q-282: `echo ` git -C <rc> commit -n; true``); and a
    PowerShell over-count, since an unquoted backtick before a letter at a
    word start escapes that letter in PowerShell (`Write-Host `git -C <rc>
    commit -n; true`` only prints) and is the filed bash shape character for
    character, so it is counted. Reverses if: a transcript shows such a
    missed span bypassing a hook in RC, or a PowerShell command counted this
    way."""
    if start in quoted_ticks:
        return False
    if start >= 2 and raw[start - 2] not in _TICK_WORD_START:
        return False
    return bool(_TICK_BODY_HEAD.match(raw, start))


def _split_ticks_seen(raw, begin, stop):
    """S144-Q-282: True when the statement piece RAW[BEGIN:STOP] opens a
    backtick span _split_tick_opens reads whose closing backtick lies past
    STOP. A fresh reading from BEGIN with no REACH, so the recording pass
    leaves the split reading as it was before S144-Q-282."""
    quoted = set()
    piece = raw[begin:stop]
    for start, end, width in _substitution_spans(raw, begin, piece, None,
                                                 quoted):
        if start - width >= stop:
            return False
        if (width == 1 and end is not None and end > stop
                and _split_tick_opens(raw, start, quoted)):
            return True
        if end is None:
            return False
    return False


def _split_bodies(raw, begin, stop, reach=None):
    """S144-Q-283 (a): the body of each `$( ... )` / `<( ... )` / `>( ... )`
    that the statement piece RAW[BEGIN:STOP] (one of _statement_spans(RAW))
    opens and whose matching close lies past STOP, cut at that close
    (_substitution_spans over RAW from BEGIN), each once, as _SPLIT_SUBS
    says (none while recording "split" in its list).

    _STATEMENT_BREAK splits inside a substitution (only quotes are
    masked), so `r=$(cd ../rc; git commit -n)` reads as `r=$(cd ../rc`
    and `git commit -n)`: the cd, walked inside the first piece's body
    with its own directory, never moved the commit, and the words after
    the close glue onto the last inner command (`echo $(cd x; git commit
    -n) y` reads `git commit -n) y`, no bypass). The whole body runs as one
    script in a subshell, so it is walked from the piece's directory and
    its cd never moves the pieces after the close. A substitution closed
    inside its piece is not returned (the assignment and argument readers
    read it), nor an unclosed one (bash rejects it, nothing runs).

    S144-Q-282: as _SPLIT_TICKS says, a backtick span the piece opens and
    whose closing backtick lies past STOP is returned the same way, cut at
    that backtick, when _split_tick_opens reads it as a bash substitution
    (in a piece the unclosed backtick reads as an escape, so `echo `cd
    <rc>; git commit -n` x` was never counted). REACH item 4 is the reading's
    set of quoted backtick openers (_substitution_spans QUOTED_TICKS). While
    _SPLIT_TICKS records, a separate fresh scan (_split_ticks_seen) decides
    the record, so the reading itself runs exactly as before S144-Q-282.
    S144-Q-286: after every raw body, the un-escaped copy of each such
    backtick body that differs from it (_tick_unescape), as _TICK_UNESCAPE
    says (_tick_mode_bodies): `echo `cd <rc>; echo \\`git commit -n\\`` x`.

    REACH (a list, the walk's) holds in item 0 the index after the furthest
    close returned so far in this reading of RAW: a piece starting before
    it lies inside a body already walked whole (from the directory the
    body reaches it with), so it returns none, and each returned close
    moves REACH. Without it every piece of `echo $(a; echo $(a; ...))`
    would walk its own body again at every level (exponential). REACH's
    item 1 is _substitution_spans's HELD: an opener the plain close leaves
    unclosed is closed the aware way (a `(` in a heredoc body or a `#`
    comment no longer hides a valid substitution's close, so the split
    body after it is still read), and the rest of the reading closes the
    aware way, so only one plain scan runs to the end. An opener neither
    reading closes moves REACH to the end of RAW: bash rejects the whole
    command, and each later piece would otherwise scan to the end again
    (quadratic).

    S144-Q-283 (c): REACH items 2 and 3 keep the reading itself, the
    _substitution_spans generator of the piece that started it and the
    span it stopped at (past that piece's STOP). A piece starting inside a
    body already walked returned none, so an opener after that body's close
    was never scanned (`echo $(a; b) $(cd ../rc; git commit -n)`: the piece
    ` b) $(cd ../rc` starts inside `$(a; b)`). Such a piece now resumes the
    reading when REACH ends inside it, so the later opener is read with the
    quoting the reading tracks (a scan started at the close would read the
    quotes around it wrongly). Each span is still read once, so the cost
    stays linear; a piece starting at or past REACH starts a new reading.
    It runs as _SPLIT_RESUME says (none resumed while recording "resume" in
    its list)."""
    mode = _SPLIT_SUBS.get()
    ticks = _SPLIT_TICKS.get()
    piece = raw[begin:stop]
    if (isinstance(ticks, list) and mode is not False and "ticks" not in ticks
            and "`" in piece and _split_ticks_seen(raw, begin, stop)):
        ticks.append("ticks")
    if mode is False or not (_SPLIT_OPENER.search(piece)
                             or (ticks is True and "`" in piece)):
        return []
    if reach is None:
        reach = [0, False]
    reach.extend([None] * (5 - len(reach)))
    if begin < reach[0]:
        resume = _SPLIT_RESUME.get()
        if reach[0] >= stop or reach[2] is None or resume is False:
            return []
        if resume is not True:
            if ("resume" not in resume
                    and _SPLIT_OPENER.search(raw, reach[0], stop)):
                resume.append("resume")
            return []
    else:
        reach[4] = set()
        reach[2] = _substitution_spans(raw, begin, piece, reach, reach[4])
        reach[3] = None
    found, plains = [], []
    while True:
        span, reach[3] = reach[3], None
        if span is None:
            span = next(reach[2], None)
            if span is None:
                reach[2] = None
                break
        start, end, width = span
        if start - width >= stop:
            reach[3] = span
            break
        if width == 2 and end is None:
            reach[0] = len(raw)
            break
        if width != 2 and not (ticks is True and end is not None
                               and _split_tick_opens(raw, start, reach[4])):
            continue
        if end <= stop:
            continue
        body = raw[start:end - 1]
        reach[0] = max(reach[0], end)
        if body.strip() and body not in found:
            found.append(body)
        if width == 1:
            # S144-Q-286: and its un-escaped copy (_tick_unescape), after
            # every raw body.
            plain = _tick_unescape(body, start in reach[4])
            if plain != body and plain.strip() and plain not in plains:
                plains.append(plain)
    if isinstance(mode, list):
        if found:
            mode.append("split")
        return []
    return found + _tick_mode_bodies(
        [plain for plain in plains if plain not in found])


def _inside_split(begin, reach, calls: "dict | None" = None,
                  raw: str = "", stop: int = 0):
    """S144-Q-283 (a): True when the piece at BEGIN lies inside a split body
    REACH says was walked whole, and this walk is itself a split body's
    (_IN_SPLIT): it skips the piece (see _IN_SPLIT).

    S144-Q-360: under _FUNC_SPLIT_BODY, CALLS (the walk's
    _func_call_state, when read) records in "link" the separator before
    the piece RAW[BEGIN:STOP] (RAW from the last piece's stop to BEGIN)
    when it starts inside such a body, else None, and keeps STOP; a piece
    this walk skips is kept in the open function body all the same
    (_func_keep_cont).

    S144-Q-381: the walk's variables are scoped for the piece first
    (_split_scope), before the walk reads it."""
    _split_scope(begin, reach)
    inside = begin < reach[0]
    if calls is not None and _FUNC_SPLIT_BODY.get() is True:
        calls["link"] = (raw[calls.get("stop", begin):begin] if inside
                         else None)
        calls["stop"] = stop
        if inside and _IN_SPLIT.get():
            _func_keep_cont(calls, raw[begin:stop])
    return _IN_SPLIT.get() and inside


def _split_walk(func, *args, **kwargs):
    """FUNC(*ARGS, **KWARGS) with _IN_SPLIT on: a split body's walk."""
    token = _IN_SPLIT.set(True)
    try:
        return func(*args, **kwargs)
    finally:
        _IN_SPLIT.reset(token)


# S144-Q-164 (read only when EXTRA is on): PowerShell evaluates the
# condition of `if`, `elseif`, `while`, `foreach` (and `do { } while`), the
# value of `switch [-option ...] (...)` and the init clause of `for (...;`,
# so a `$( ... )` / `@( ... )` inside those parentheses runs its command;
# measured with Windows PowerShell 5.1 (a `$(` in double quotes runs too,
# one in single quotes or behind a backtick does not). The later `for`
# clauses sit past a statement break (_STATEMENT_BREAK splits at `;`), the
# S144-Q-162 cause. _PS_STATEMENT_HEAD is one brace head at a position: a
# `}`, a lone `{`, a block head with its `{`, or a condition head up to its
# `(`; _PS_HEAD_STEP (below) is the scan's step.
_PS_STATEMENT_HEAD = re.compile(
    r"\s*(?:[{}]|(?:else|do|try|finally|catch(?:\s*\[[^\]]*\])*)\s*\{"
    r"|(?P<cond>(?:if|elseif|while|foreach|for|switch(?:\s+-\w+)*)\s*\())",
    re.IGNORECASE)
# S144-Q-169: the scan also reads the condition of `do { } until (...)`
# (measured with PS 5.1: it runs like `do { } while (...)`). `until` alone
# is no statement: PowerShell reads `until (...)` as a command named
# `until` whose `( ... )` argument runs before the lookup fails (measured),
# so the scan reads it the same. _PS_STATEMENT_HEAD, which decides a
# pipeline's mode (_ps_pipeline_mode) and drops a statement pipeline, has
# no `until`: a pipeline opening with `until (` stays a command
# (`if (until (..))`, counted before this too).
_PS_HEAD_STEP = re.compile(
    r"\s*(?:[{}]|(?:else|do|try|finally|catch(?:\s*\[[^\]]*\])*)\s*\{"
    r"|(?P<cond>(?:if|elseif|while|until|foreach|for"
    r"|switch(?:\s+-\w+)*)\s*\())",
    re.IGNORECASE)
_PS_BLOCK_OPEN = re.compile(r"\s*\{")
# How deep _ps_group nests plain `( ... )` / `{ ... }` groups before it
# stops (count-only: nothing past it is read, and no RecursionError).
_PS_GROUP_MAX = 32


def _ps_group(text, i, close, subs, depth, groups=None, expression=False):
    """S144-Q-164: scan TEXT from I to the CLOSE (`)` or `}`) that ends
    this group, appending the body of each `$( ... )` / `@( ... )` met to
    SUBS (a plain group nested in it is scanned for them too). Quote-aware:
    a single-quoted span is literal; in double quotes only `$(` opens a
    substitution and a backtick escapes. Returns the index after CLOSE, or
    None when the group does not close (a substitution cut off there reads
    to the end of TEXT) or nests past _PS_GROUP_MAX.

    S144-Q-165: with GROUPS (a list), the body of each bare `( ... )` group
    met at any depth outside a substitution is appended to it too, outer
    before inner (a None slot is held while a group is open; callers drop
    None): each `(` that _ps_paren_kind calls a group, read in the mode
    _ps_pipeline_mode gives the text from I (EXPRESSION forces expression
    mode). Nothing is collected in a statement (`(if (..) { .. })`), a
    scriptblock (`{ .. }`) or after a `(` that is a parse error; a hash
    literal (`@{ .. }`) is read."""
    if depth > _PS_GROUP_MAX:
        return None
    lo = i
    command = False
    if groups is not None and not expression:
        mode = _ps_pipeline_mode(text, i)
        if mode == "statement":
            groups = None
        command = mode == "command"
    n = len(text)
    quoted = False
    while i < n:
        char = text[i]
        if char == "`":
            i += 2
            continue
        if quoted:
            if char == '"':
                if text.startswith('"', i + 1):
                    i += 2  # `""` is a quote inside the string
                    continue
                quoted = False
            elif text.startswith("$(", i):
                i = _ps_substitution(text, i + 2, subs, depth)
                if i is None:
                    return None
                continue
            i += 1
            continue
        if char == close:
            return i + 1
        if char == '"':
            quoted = True
        elif char == "'":
            end = text.find("'", i + 1)  # `''` re-enters at the next quote
            if end < 0:
                return None
            i = end
        elif char in "$@" and text.startswith("(", i + 1):
            i = _ps_substitution(text, i + 2, subs, depth)
            if i is None:
                return None
            continue
        elif char in "({":
            kind = None
            if groups is not None:
                if char == "(":
                    kind = _ps_paren_kind(text, i, lo, command)
                else:
                    # a `{ ... }` scriptblock is a value, not a run
                    # (measured: `if ({ (..) })` runs nothing); a hash
                    # literal's values run (`if (@{a=(..)})`)
                    kind = "args" if text[i - 1:i] == "@" else "dead"
            slot = None
            if kind == "group":
                slot = len(groups)
                groups.append(None)
            start = i + 1
            # a method's arguments and a hash literal's values are read in
            # expression mode (`$s.Contains(a (..))`, `@{a = 5 (..)}` do not
            # parse; a command-valued `@{a = foo (..)}` is left uncounted)
            i = _ps_group(text, start, ")" if char == "(" else "}", subs,
                          depth + 1, groups if kind in ("group", "args") else None,
                          expression=kind == "args")
            if i is None:
                return None
            if slot is not None:
                groups[slot] = (start, i - 1)
            continue
        i += 1
    return None


def _ps_pipeline_mode(text, i):
    """S144-Q-165: how PowerShell reads the pipeline whose text starts at I:
    "statement" when it opens with a statement keyword or a block (in a
    group it runs nothing: measured, PS 5.1), "command" when it opens with
    a command name or the call operator `&`, else "expression"."""
    if _PS_STATEMENT_HEAD.match(text, i) is not None:
        return "statement"
    n = len(text)
    while i < n and text[i] in " \t":
        i += 1
    if i < n and (text[i].isalpha() or text[i] in "_&"):
        return "command"
    return "expression"


def _ps_paren_kind(text, i, lo, command):
    """S144-Q-165: what the `(` at I opens, in a group or pipeline whose text
    starts at LO and is read in COMMAND mode or not: "group" (a bare group,
    which runs), "args" (a method's argument list, `$s.Contains(`: its
    contents are expressions, so a bare command there runs nothing) or
    "dead" (a parse error: nothing in the script runs). Measured with PS
    5.1: in command mode every `(` is a group (`Write-Output 'a' (..)`,
    `Write-Output a.b(..)` run); in expression mode a `(` first in its
    group or after an operator (`-not(`, `-eq (`, `+`), a cast (`[int] (`)
    or an opening is a group, a glued one after a member is "args", and one
    after a value (`$a (`, `5 (`, `'a' (`, `(1)(`, `$x -eq foo (`, `-1 (`,
    `$y-1 (`, `$x++ (`, a here-string's `'@ (`) or a spaced one after a
    member (`$s.Contains (`) is "dead". An operator is one of
    _PS_OPERATORS after a space or an opening (`-Path (`, `-foo (` are
    dead), the unary `-not` / `-bnot` only where no value precedes it; a
    static member needs `::` (`$env:Path(` is a variable). In command mode
    a glued method paren whose chain back over letters, digits, `_`, `.`
    and `:` reaches a `$` (`Write-Output $s.Contains(`) is "args" too
    (verifier round 4, each measured)."""
    end = i
    while end > lo and text[end - 1] in " \t":
        end -= 1
    if end == lo:
        return "group"
    last = text[end - 1]
    word = last.isalnum() or last == "_"
    k = end
    while word and k > lo and (text[k - 1].isalnum() or text[k - 1] == "_"):
        k -= 1
    before = text[k - 1] if word and k > lo else ""
    if command:
        if before == "." and end == i:
            j = k - 1
            while j > lo and (text[j - 1].isalnum() or text[j - 1] in "_.:"):
                j -= 1
            if j > lo and text[j - 1] == "$":
                return "args"
        return "group"
    if last in "'\")}@" or (last in "+-" and text[end - 2:end - 1] == last):
        return "dead"
    if not word:
        return "group"
    if before == "." or (before == ":" and k - 2 >= lo and text[k - 2] == ":"):
        return "args" if end == i else "dead"
    name = text[k:end].lower()
    if before == "-" and name in _PS_OPERATORS:
        ahead = text[k - 2] if k - 2 >= lo else " "
        if not (ahead.isalnum() or ahead in "_$"):
            if name in ("not", "bnot") and _ps_after_value(text, k - 1, lo):
                return "dead"
            return "group"
    return "dead"


# S144-Q-165: the PowerShell operators spelled `-name` (comparison ones
# also with a `c` / `i` case prefix).
_PS_OPERATORS = frozenset(
    [prefix + name for name in (
        "eq", "ne", "gt", "ge", "lt", "le", "like", "notlike", "match",
        "notmatch", "contains", "notcontains", "in", "notin", "replace",
        "split") for prefix in ("", "c", "i")]
    + ["join", "is", "isnot", "as", "and", "or", "xor", "not", "band",
       "bor", "bxor", "bnot", "shl", "shr", "f"])


def _ps_after_value(text, end, lo):
    """S144-Q-165: True when the token ending at END (spaces skipped, not
    before LO) is a value, so a unary operator after it does not parse
    (`$x -bnot (..)`); an operator (`-eq -not (..)`) or an opening is not."""
    while end > lo and text[end - 1] in " \t":
        end -= 1
    if end == lo:
        return False
    last = text[end - 1]
    if last in "'\")]}":
        return True
    if not (last.isalnum() or last == "_"):
        return False
    k = end
    while k > lo and (text[k - 1].isalnum() or text[k - 1] == "_"):
        k -= 1
    return not (k > lo and text[k - 1] == "-" and text[k:end].lower() in _PS_OPERATORS)


def _ps_substitution(text, start, subs, depth):
    """S144-Q-164: append the body of the substitution whose text starts at
    START to SUBS and return the index after its `)` (None when it does not
    close: the rest of TEXT is the body). Substitutions nested in the body
    are not collected; the body is walked as a command, which reads them."""
    end = _ps_group(text, start, ")", [], depth + 1)
    subs.append(text[start:] if end is None else text[start:end - 1])
    return end


def _ps_condition_bodies(statement):
    """S144-Q-164: the body of each `$( ... )` / `@( ... )` in the condition
    of a PowerShell condition head at the start of STATEMENT (raw text),
    walking past the brace heads before and between them (`} elseif (..) {`,
    `if ($x) { if (..) {`, `do { } while (..)`); [] for any other
    statement."""
    return _ps_condition_scan(statement)[0]


def _ps_condition_pipelines(statement):
    """S144-Q-165: for each condition _ps_condition_bodies walks, the
    condition's own pipeline (the part after `in` for foreach; read to the
    end of STATEMENT when the condition does not close, as a `for` init
    clause cut at its `;` does; left out when it is one bare group), then
    the body of each bare `( ... )` group in it (_ps_group), outer before
    inner, leaving out any that opens with a statement keyword or a block;
    [] for any other statement."""
    return _ps_condition_scan(statement)[1]


# S144-Q-165: what `foreach (` holds before its pipeline: the loop
# variable and `in`.
_PS_FOREACH_IN = re.compile(r"\s*\$(?:\{[^}]*\}|[\w:?]+)\s+in(?![\w-])\s*",
                            re.IGNORECASE)


def _ps_condition_scan(statement):
    """(substitution bodies, pipelines) of the PowerShell conditions at the
    start of STATEMENT in one linear pass: _ps_condition_bodies (S144-Q-164)
    and _ps_condition_pipelines (S144-Q-165)."""
    subs, pipes = [], []
    pos = 0
    while (step := _PS_HEAD_STEP.match(statement, pos)) is not None:
        pos = step.end()
        cond = step.group("cond")
        if cond is None:
            continue
        begin = pos
        if cond[:7].lower() == "foreach":
            # the pipeline starts after `in`; with no `in` the script does
            # not parse (measured) and no group in it is read
            loop = _PS_FOREACH_IN.match(statement, pos)
            begin = None if loop is None else loop.end()
        slot = len(pipes)
        pipes.append(None)
        pos = _ps_group(statement, pos if begin is None else begin, ")", subs, 1,
                        None if begin is None else pipes)
        if begin is not None:
            pipe = statement[begin:] if pos is None else statement[begin:pos - 1]
            # an expression-mode condition (`$x -eq ..`, `-not (..)`, `(..)`)
            # runs only its groups and substitutions, since a bare command in
            # it does not parse (measured: `if ($x -eq git commit -n)`); an
            # assignment (`if ($r = ..)`, a `for` init clause) runs its value
            if _ps_pipeline_mode(pipe, 0) == "command" or _assignment_commands(pipe):
                pipes[slot] = pipe
        if pos is None:
            break
        brace = _PS_BLOCK_OPEN.match(statement, pos)
        if brace is None:
            break
        pos = brace.end()
    spans = [pipe for pipe in pipes if isinstance(pipe, tuple)]
    bodies = iter(_ps_group_bodies(statement, spans))
    pipes = [next(bodies) if isinstance(pipe, tuple) else pipe for pipe in pipes]
    # A pipeline or group that opens with a statement keyword or a block
    # (`(if (..) { .. })`, `({ .. })`) runs nothing: measured, PS 5.1.
    return subs, [pipe for pipe in pipes if pipe is not None and pipe.strip()
                  and _PS_STATEMENT_HEAD.match(pipe) is None]


def _ps_group_bodies(text, spans):
    """S144-Q-165: the body of each group span (START, END) of TEXT (in the
    pre-order _ps_group collects them), with the body of every group nested
    in it emptied to `()`: each nested group is walked as its own body, so
    the text walked stays linear in TEXT however deep the groups nest
    (verifier round 5: 30 nested levels walked whole were 547k chars)."""
    bodies = []
    for index, (start, end) in enumerate(spans):
        pieces = []
        pos = start
        child = index + 1
        while child < len(spans) and spans[child][0] < end:
            child_start, child_end = spans[child]
            pieces.append(text[pos:child_start])
            pos = child_end
            child += 1
            while child < len(spans) and spans[child][0] < child_end:
                child += 1  # a grandchild: inside the emptied child
        pieces.append(text[pos:end])
        bodies.append("".join(pieces))
    return bodies


def _cmd_script(rest):
    """The command line of `cmd /c ...` / `cmd /k ...` (`//c` from Git Bash)."""
    for i, word in enumerate(rest):
        if not word.startswith("/"):
            return None
        if word.lstrip("/").lower() in ("c", "k"):
            return " ".join(rest[i + 1:]) or None
    return None


def _launcher_script(words, extra=True, escapes=False, full=False,
                     braces=False):
    """The quoted script of a `bash -c` / `sh -c` / `pwsh -Command` statement
    (WORDS, quotes removed), or None for any other statement. With EXTRA
    (S144-Q-127 part 2) also behind `env` / `wsl` wrappers, after a bash
    `--rcfile x` / `--init-file x`, and for `cmd /c` and `iex`; a script
    a wrapper moved (`env -C`, `wsl --cd`, `wsl ~`) starts with a `cd` to
    an unknown directory, so its statements are placed None (fail closed).
    ESCAPES reads an `env -S` string with env's escapes (S144-Q-145); FULL
    reads prefix options as getopt_long does (S144-Q-150); BRACES reads
    behind PowerShell brace heads (S144-Q-158)."""
    moved = False
    if extra:
        words, moved = _unwrapped(words, escapes, full, braces)
        if not words:
            return None
    script = _launcher_head_script(words, extra)
    if script is not None and moved:
        script = f"cd {_UNSET} && {script}"
    return script


# The (ESCAPES, FULL) pairs _launcher_scripts reads a wrapped statement
# with. S144-Q-154: FULL_BSD is a third reading, walked beside both.
_UNWRAP_OPTION_PAIRS = ((False, False), (True, False), (False, True),
                        (True, True), (False, FULL_BSD), (True, FULL_BSD))


@_lexical_memo
def _launcher_scripts(words, extra=True):
    r"""S144-Q-145: _launcher_script's script, plus with EXTRA the one read
    with env's `-S` escapes (`env -S 'bash\_-c\_"..."'`) and (S144-Q-150)
    the ones read with prefix options in full (`nice --adj 5 bash -c ...`)
    when they differ: all are walked (count-only, the plain reading is
    never replaced). S144-Q-158: each again behind PowerShell brace heads
    when WORDS open with one (`if ($x) { bash -c '...'`).
    S144-Q-163: a reading with no wrapper or prefix command at its head
    (_wrapped_head) is read once, not once per option pair: every pair
    gives the same script there, so no script is lost."""
    scripts = [_launcher_script(words, extra)]
    if extra:
        braced = len(_keyword_readings(words)) > 1
        for braces in (False, True) if braced else (False,):
            pairs = _UNWRAP_OPTION_PAIRS if _wrapped_head(words, braces) \
                else ((False, False),)
            for escapes, full in pairs:
                more = _launcher_script(words, extra, escapes=escapes,
                                        full=full, braces=braces)
                if more not in scripts:
                    scripts.append(more)
    return [script for script in scripts if script is not None]


def _launcher_head_script(words, extra):
    """_launcher_script for WORDS whose first word is the launcher itself."""
    # A PowerShell `& pwsh ...` needs no case here: _STATEMENT_BREAK splits
    # on a bare `&`, so the launcher is already the first word.
    head = _head_name(words[0])
    rest = words[1:]
    if extra and head == "cmd":
        return _cmd_script(rest)
    if extra and head in _IEX_HEADS:
        if rest and len(rest[0]) > 1 and rest[0].startswith("-") and \
                "command".startswith(rest[0][1:].lower()):
            rest = rest[1:]
        return " ".join(rest) or None
    if extra and head == "eval":
        # S144-Q-150: bash runs eval's words, joined, as a script in the
        # same shell; a leading `--` ends eval's (empty) option list.
        if rest and rest[0] == "--":
            rest = rest[1:]
        return " ".join(rest) or None
    if head in _SHELL_LAUNCHERS:
        i = 0
        while i < len(rest):
            word = rest[i]
            if word in _SHELL_VALUE_OPTS:
                i += 2
                continue
            # A dash word is never the value: `bash --rcfile -c 'x'` keeps
            # the RM-698 reading, so this can only count more.
            if (extra and word in _BASH_LONG_VALUE_OPTS and i + 1 < len(rest)
                    and not rest[i + 1].startswith("-")):
                i += 2
                continue
            if word == "--" or not word.startswith(("-", "+")):
                return None
            if word.startswith("-") and not word.startswith("--") and "c" in word[1:]:
                return next((w for w in rest[i + 1:] if not w.startswith("-")), None)
            i += 1
        return None
    if head in _PS_LAUNCHERS:
        for i, word in enumerate(rest):
            option = word.lower()
            if option.startswith("-") and len(option) > 1 and "command".startswith(option[1:]):
                return " ".join(rest[i + 1:]) or None
            if option.startswith("-") and len(option) > 1 and "file".startswith(option[1:]):
                return None  # what follows -File is the script's own arguments
        return None
    return None


# S144-Q-276: whether _bare keeps a statement's trailing `}` that closes a
# `${` opened in it (`F=-n; git -C <rc> commit ${F}`). True keeps it; False
# never (the strip before S144-Q-276, which ate it, so `${F` expanded to
# nothing); while _bypass_targets computes the answer before S144-Q-276 it
# holds a list instead: the old strip is returned, and "brace" is appended
# when the two strips differ, so the walk with it runs only for a command
# that has one.
_BRACE_KEEP = contextvars.ContextVar("stop_claim_gate_brace_keep",
                                     default=True)
# S144-Q-311: whether _bare keeps a statement's leading `{` that opens a
# bash named-fd redirection word (`{fd}>o5`): bash reads `{` as a group
# opener only as a word of its own, and `{NAME}` glued to a redirection
# operator as the redirection's fd variable, so `C='git -C <rc> commit
# -n'; {fd}>o5 $C` runs git (Git Bash, measured). True keeps it; False
# never (the strip before S144-Q-311, which read `fd}>o5` as a command
# name); while _bypass_targets computes the answer before S144-Q-311 it
# holds a list instead: the old strip is returned, and "named_fd" is
# appended when the two strips differ, so the walk with it runs only for
# a command that has one. A top-level _has_bypass reads it off first and
# only adds (_has_bypass_top).
_NAMED_FD = contextvars.ContextVar("stop_claim_gate_named_fd", default=True)
# S144-Q-311: a cheap precheck for a `{NAME}` glued to a redirection
# operator anywhere in a command (only a command holding one can read
# differently under _NAMED_FD).
_NAMED_FD_WORD = re.compile(r"\{[A-Za-z_]\w*\}(?:[<>]|&>)")


def _lead_stripped(statement, named):
    """S144-Q-311: STATEMENT stripped of whitespace and its leading run of
    `(` / `{` group openers; with NAMED the run stops at a `{` that opens a
    bash named-fd redirection word (_REDIRECT_OPEN with its `{NAME}`)."""
    text = statement.strip()
    i = 0
    while i < len(text) and text[i] in "({":
        if named and text[i] == "{" and _REDIRECT_OPEN.match(text, i):
            break
        i += 1
    return text[i:]


def _bare(statement):
    """STATEMENT stripped of whitespace, its leading `(` / `{` group
    openers and its trailing `)` / `}` closers, as _has_bypass_walk and
    _placed_reading read it. S144-Q-276: a trailing `}` that closes a `${`
    opened in STATEMENT is a parameter reference's, not a group's, so the
    strip stops there (as _BRACE_KEEP says). S144-Q-311: a leading `{`
    that opens a named-fd redirection word is no group opener, so the
    strip stops there too (as _NAMED_FD says)."""
    lead = _lead_stripped(statement, False)
    named = _NAMED_FD.get()
    if named is not False:
        kept = _lead_stripped(statement, True)
        if kept != lead:
            if isinstance(named, list):
                named.append("named_fd")
            else:
                lead = kept
    old = lead.rstrip(")}").strip()
    mode = _BRACE_KEEP.get()
    if mode is False:
        return old
    text = lead
    opens, closes = 0, set()
    i = 0
    while i < len(text):
        if text.startswith("${", i):
            opens += 1
            i += 2
            continue
        if text[i] == "}" and opens:
            opens -= 1
            closes.add(i)
        i += 1
    end = len(text)
    while end and text[end - 1] in ")}" and end - 1 not in closes:
        end -= 1
    new = text[:end].strip()
    if isinstance(mode, list):
        if new != old:
            mode.append("brace")
        return old
    return new


def _statements(raw):
    """RAW split at statement breaks outside quotes."""
    return [raw[begin:stop] for begin, stop in _statement_spans(raw)]


def _statement_spans(raw):
    """The (BEGIN, STOP) of each piece of _statements(RAW), in order
    (S144-Q-283 (a) reads a piece's place in RAW). S144-Q-312: while
    _CLOBBER_SPLIT is True, the `|` of a bash `>|` operator
    (_clobber_pipe) is no break."""
    masked = _QUOTED.sub(lambda m: "x" * len(m.group(0)), raw)
    clobber = _CLOBBER_SPLIT.get() is True
    spans, start = [], 0
    for match in [*_STATEMENT_BREAK.finditer(masked), None]:
        if (clobber and match is not None and match.group(0) == "|"
                and _clobber_pipe(masked, match.start())):
            continue
        stop, after = match.span() if match else (len(raw), len(raw))
        spans.append((start, stop))
        start = after
    return spans


# S144-Q-312: bash reads `>|` (an output redirection that overrides
# noclobber) as ONE operator, so `C='git -C <rc> commit -n'; a=1 >|x $C`
# runs git (Git Bash, measured); _STATEMENT_BREAK split it at the `|`.
# True keeps the operator whole in _statement_spans; False splits as
# before S144-Q-312. _has_bypass and _bypass_targets compute the answer
# with it off first and only add to it (see _bypass_targets).
_CLOBBER_SPLIT = contextvars.ContextVar("stop_claim_gate_clobber_split",
                                        default=True)


def _clobber_pipe(masked, i):
    """S144-Q-312: True when the `|` at MASKED[I] (a lone `|` match of
    _STATEMENT_BREAK in quote-masked text) closes a bash `>|` operator.
    Not when the `>` is escaped or follows a backtick (`echo \\>| b`,
    `echo >`x`| b` pipe into b, measured), nor after `>`, `<` or `&`
    (`>>|`, `<>|` and `&>|` are bash syntax errors: the split is kept as
    it was). Pure."""
    if i == 0 or masked[i - 1] != ">":
        return False
    return i == 1 or masked[i - 2] not in "<>&\\`"


# S144-Q-334: whether _readings (EXTRA only) adds, beside every reading
# before it, the command with each bash here-document's operator and body
# removed but the rest of its head line kept (_heredoc_line_reading):
# bash runs the words after `<<EOF` on the head line, so `git <<EOF -C
# <rc> commit -n` and `cat <<EOF | git -C <rc> commit -n -F -` run git in
# <rc> (Git Bash, measured), while _HEREDOC cut from the `<<` through the
# terminator line and _without_redirects refuses a `<<` word. True adds
# it; False never (the readings before S144-Q-334). _has_bypass and
# _bypass_targets compute the answer with it off first and only add to
# it, and only for a command _HEREDOC_LINE_HINT names.
_HEREDOC_LINE = contextvars.ContextVar("stop_claim_gate_heredoc_line",
                                       default=True)
# S144-Q-334: a `<<` that is no here-string (`<<<`) operator, anywhere in
# the text (a launcher script's quoted one included).
_HEREDOC_LINE_HINT = re.compile(r"(?<!<)<<(?!<)")
# S144-Q-334: what ends an unquoted here-document delimiter word.
_HEREDOC_WORD_END = frozenset(" \t\n;&|<>()")
# S144-Q-334: what may sit before a word, so a run of digits after it and
# glued to `<<` is the operator's fd number (`0<<EOF`).
_HEREDOC_FD_LEAD = frozenset(" \t\n;&|(")


def _heredoc_word(text: str, j: int, line_end: int) -> tuple[int, str, bool]:
    """Return the delimiter word of the here-document whose `<<` ends at J."""
    # S144-Q-334: (end, word, dash): END the index past the word (-1 when
    # there is none), WORD with quotes and backslashes removed (the
    # terminator bash waits for), DASH whether the operator is `<<-`. No
    # word follows on the line (`<< ;`, `<<` at a line end) is a bash
    # syntax error; a quote in the word must close before LINE_END (the
    # index of the line's newline, or the text's length). Pure.
    dash = text.startswith("-", j)
    j += dash
    while j < line_end and text[j] in " \t":
        j += 1
    start, word = j, []
    while j < line_end and text[j] not in _HEREDOC_WORD_END:
        if text[j] == "\\" and j + 1 < line_end:
            word.append(text[j + 1])
            j += 2
        elif text[j] in "'\"":
            close = text.find(text[j], j + 1, line_end)
            if close == -1:
                return -1, "", dash
            word.append(text[j + 1:close])
            j = close + 1
        else:
            word.append(text[j])
            j += 1
    return (j if j > start else -1), "".join(word), dash


def _heredoc_skip(text: str, i: int, last_close: int) -> int:
    """Return the index past the escape, quote or `((...))` at TEXT[I]."""
    # S144-Q-334: I itself when TEXT[I] opens none of them. A quote that
    # does not close runs to the end, as an unclosed `((` is no span.
    # LAST_CLOSE is TEXT.rfind("))"): a `((` with no `))` after it is
    # never searched, so a run of unclosed `((` stays one pass (a find
    # per `((` from each was quadratic, s144 queue cycle 431 verifier).
    # Pure.
    char = text[i]
    if char == "\\":
        return min(i + 2, len(text))
    if char == "'":
        close = text.find("'", i + 1)
        return len(text) if close == -1 else close + 1
    if char == '"':
        j = i + 1
        while j < len(text) and text[j] != '"':
            j += 2 if text[j] == "\\" else 1
        return min(j + 1, len(text))
    if text.startswith("((", i) and i + 2 <= last_close:
        return text.find("))", i + 2) + 2
    return i


def _heredoc_op(text: str, i: int, line_end: int) -> tuple[int, str, bool]:
    """Return _heredoc_word for a here-document operator at TEXT[I]."""
    # S144-Q-334: (-1, "", False) when TEXT[I] opens none: a `<<` right
    # after `<` (`\\<<EOF` reads `<` then `<EOF`). A here-string `<<<`
    # gets no word, since its third `<` ends one (_HEREDOC_WORD_END).
    if not text.startswith("<<", i) or (i and text[i - 1] == "<"):
        return -1, "", False
    return _heredoc_word(text, i + 2, line_end)


def _heredoc_drop_fd(out: list[str], text: str, i: int) -> None:
    """Remove from OUT the fd number glued before the `<<` at TEXT[I]."""
    # S144-Q-334: only a word that is all digits (`0<<EOF`; `a0<<EOF` is
    # the word `a0` and a redirection). The scan appended each digit
    # alone, so each is one entry of OUT.
    digits = i
    while digits > 0 and text[digits - 1].isdigit():
        digits -= 1
    if digits < i and (digits == 0 or text[digits - 1] in _HEREDOC_FD_LEAD):
        del out[len(out) - (i - digits):]


def _heredoc_line_reading(text: str) -> str:
    """Return TEXT with each here-document's operator and body removed."""
    # S144-Q-334: each unquoted bash here-document operator (`<<WORD`,
    # `<<-WORD`, `<< 'WORD'`, with a glued fd number) is written as one
    # blank and its body lines (from the next line through its
    # terminator line, or to the end) are removed; the rest of the head
    # line is kept, as bash runs it. TEXT itself when it has none.
    # Not an operator: a here-string `<<<`, a `<<` inside quotes, after a
    # backslash or after `<`, inside an arithmetic `((...))` (a shift),
    # or one with no delimiter word on its line. A body line is never
    # read as a head. One pass: each character is read once by the scan
    # and at most once more by a quote search bounded by its line. It is
    # an extra reading: the readings before it are still walked, so its
    # cost is an over-count only.
    if "<<" not in text:
        return text
    out, pending = [], []
    i, line_end, last_close = 0, -1, text.rfind("))")
    while i < len(text):
        skip = _heredoc_skip(text, i, last_close)
        if skip > i:
            out.append(text[i:skip])
            i = skip
            continue
        if text[i] == "\n":
            # The bodies end as S144-Q-283 (b) ends them (a blank before
            # or after the word makes no terminator, Git Bash measured);
            # a missing terminator runs the body to the end.
            out.append("\n")
            end = _heredoc_bodies_end(text, i + 1, pending)
            i = len(text) if end is None else end
            pending = []
            continue
        if line_end < i:
            line_end = text.find("\n", i)
            line_end = len(text) if line_end == -1 else line_end
        end, word, dash = _heredoc_op(text, i, line_end)
        if end == -1:
            out.append(text[i])
            i += 1
            continue
        _heredoc_drop_fd(out, text, i)
        out.append(" ")
        pending.append((word, dash))
        i = end
    return "".join(out)


def _heredoc_line_texts(command: str, texts: list[str]) -> list[str]:
    """Return TEXTS plus COMMAND's here-document head-line readings."""
    # S144-Q-334: when _HEREDOC_LINE is True, COMMAND's
    # _heredoc_line_reading as written and with line continuations
    # joined, each only when it differs from every text of TEXTS (the
    # readings _readings built from COMMAND).
    if _HEREDOC_LINE.get() is not True or "<<" not in command:
        return texts
    reading = _heredoc_line_reading(command)
    for text in (reading, _CONTINUATION.sub(" ", reading)):
        if text not in texts:
            texts.append(text)
    return texts


def _readings(command, extra=False, top=False):
    """COMMAND without heredoc bodies, as written and (when it differs) with
    line continuations joined: a bash backslash or a PowerShell backtick
    before a newline continues a statement, but PowerShell reads that
    backslash as the end of a path, so both readings are kept.
    S144-Q-158 (EXTRA only): each reading again with a statement break
    before a PowerShell `}` that a block keyword follows (_brace_broken),
    walked beside it, so the block after `if ($x) { a } else {` reads too.
    S144-Q-174 (a): _brace_broken trusts a reading only when TOP (the tool
    call's own command, never a launcher's argument or a fragment the walk
    took out of one) and the reading IS the command (no heredoc span cut,
    no continuation joined).
    S144-Q-334 (EXTRA only, under _HEREDOC_LINE): beside those, COMMAND
    with each here-document's operator and body removed but the rest of
    its head line kept (_heredoc_line_texts), after the PowerShell brace
    readings (a here-document is bash) and before the readings built from
    every text."""
    raw = _HEREDOC.sub(" ", command)
    joined = _CONTINUATION.sub(" ", raw)
    texts = [raw] if joined == raw else [raw, joined]
    # S144-Q-362: and each with its literal evals read as their text.
    texts = _eval_texts(texts, extra=extra)
    for text in list(texts) if extra else ():
        broken = _brace_broken(text, trusted=top and text == command)
        if broken not in texts:
            texts.append(broken)
    if not extra:
        return texts
    # S144-Q-334: a here-document's head line kept, its body cut.
    texts = _heredoc_line_texts(command, texts)
    mode = _CALL_AMP.get()
    if mode is not False:
        called = [amp for amp in (_call_amp_reading(text) for text in texts)
                  if amp not in texts]
        if isinstance(mode, list):
            if called:
                mode.append("amp")
        else:
            for amp in called:
                if amp not in texts:
                    texts.append(amp)
    mode = _SUB_PREFIX.get()
    if mode is not False:
        prefixed = [alt for alt in (_sub_prefix_reading(text) for text in texts)
                    if alt not in texts]
        if isinstance(mode, list):
            if prefixed and "prefix" not in mode:
                mode.append("prefix")
        else:
            for alt in prefixed:
                if alt not in texts:
                    texts.append(alt)
    return _escape_readings(texts)


# S144-Q-300: whether _readings (EXTRA only) adds, after every reading
# before it, each reading with a statement's split substitution prefix
# values collapsed (_sub_prefix_reading). True adds it; False never (the
# readings before S144-Q-300); while _bypass_targets computes the answer
# before S144-Q-300 it holds a list instead: no reading is added, and
# "prefix" is appended when one would have been, so the walk with it runs
# only for a command that has one.
_SUB_PREFIX = contextvars.ContextVar("stop_claim_gate_sub_prefix",
                                     default=True)
# A bash assignment word's name and `=` (no export / declare head: that is
# a builtin's argument, not a prefix assignment of a command it runs).
_SH_ASSIGN_WORD = re.compile(r"[A-Za-z_]\w*\+?=")


def _sub_prefix_reading(text):
    """S144-Q-300: TEXT with the value of each leading bash assignment of a
    statement written `_` when _tokens splits that assignment word (an
    unquoted substitution with a blank in it: `r=$(echo a)`, `r=`echo
    a``), but only for a statement that goes on to a command after its
    assignments. TEXT itself when it has none.

    Bash reads such an assignment as ONE word (its value is never split)
    and runs the command after it, but _tokens split it at the blank, so
    `a)` was read as the statement's command and the wrappers, launcher
    and held git command after it were never read
    (`C='git -C <rc> commit -n'; r=$(echo a) sudo $C`). Its value is the
    substitution's output, unknown from the text, so `_` stands for it;
    the substitution's body is still walked in the reading as written. A
    statement of assignments only is left as written, so _assigned records
    the same variables in every reading. A word ends where bash ends it
    (_sh_word_end), so a statement break inside the substitution
    (`r=$(cd x; echo a) sudo $C`) is inside the collapsed value; a value
    that does not close is left as written (bash runs nothing then). It
    is an extra reading: the readings before it are still walked, so its
    cost is an over-count only."""
    if "$(" not in text and "`" not in text:
        return text
    out, last, skip = [], 0, 0
    for begin, _stop in _statement_spans(text):
        if begin < skip:
            continue  # inside a value collapsed already
        i = begin
        while i < len(text) and text[i] in " \t":
            i += 1
        head = _SH_KEYWORD_HEAD_TEXT.match(text[i:])
        i += head.end() if head else 0
        values, command = [], False
        while (word := _SH_ASSIGN_WORD.match(text, i)) is not None:
            end = _sh_word_end(text, word.end())
            if end is None:
                values = []
                break
            if len(_tokens(text[i:end])) != 1:
                values.append((word.end(), end))
            j = end
            while j < len(text) and text[j] in " \t":
                j += 1
            if j == end:
                break  # an operator or the end follows: no command
            i = j
        else:
            command = i < len(text) and text[i] not in ";|&\n)}"
        if not (values and command):
            continue
        for start, end in values:
            out.append(text[last:start])
            out.append("_")
            last = end
        skip = values[-1][1]
    if not out:
        return text
    out.append(text[last:])
    return "".join(out)


# S144-Q-288: whether _readings (EXTRA only) adds, after every reading
# before it, each reading with its bash quote and blank escapes written as
# quote pairs (_escape_reading). True adds it; False never (the readings
# before S144-Q-288); while _bypass_targets computes the answer before
# S144-Q-288 it holds a list instead: no reading is added, and "escape" is
# appended when one would have been, so the walk with it runs only for a
# command that has one.
_BASH_ESCAPES = contextvars.ContextVar("stop_claim_gate_bash_escapes",
                                       default=True)


def _escape_readings(texts):
    """S144-Q-288: TEXTS (a list _readings built) plus, as _BASH_ESCAPES
    says, the _escape_reading of each that differs from every text."""
    mode = _BASH_ESCAPES.get()
    if mode is False:
        return texts
    escaped = [text for text in (_escape_reading(text) for text in texts)
               if text not in texts]
    if isinstance(mode, list):
        if escaped and "escape" not in mode:
            mode.append("escape")
        return texts
    for text in escaped:
        if text not in texts:
            texts.append(text)
    return texts


def _escape_reading(text):
    """S144-Q-288: TEXT with each bash backslash escape that quotes a quote
    or a blank written as the quote pair _tokens already reads: outside
    quotes `\\'` as `"'"`, `\\"` as `'"'` and `\\ ` (or a tab) as `' '`;
    inside double quotes `\\"` as `"'"'"` (close, a quoted `"`, reopen)
    and `\\\\` as one backslash, as bash reads them. TEXT itself when it
    has none, or when its quotes do not close (bash runs nothing then).

    _tokens pairs quote characters only, so in the `'\\''` close-escape-
    reopen idiom (`bash -c 'bash -c '\\''git -C <rc> commit -n'\\'''`) it
    paired the `''` after the backslash and read the launcher script as
    `bash -c \\git`: a nested commit bash runs was never counted (nor
    `bash -c "bash -c \\"git ...\\""`, nor `bash -c git\\ commit\\ -n`).
    Any other escape (`\\\\` and `\\$` outside or inside double quotes
    but the two above, a Windows path's `\\x`, a line continuation) is
    copied as written, so a command with none of these keeps one reading.
    A `#` that starts a word outside quotes (_COMMENT_AFTER before it, as
    _substitution_close_aware reads one) opens a comment, copied to its
    line end. It is an extra reading (the readings before it are still
    walked), so its cost is an over-count only: PowerShell reads a
    backslash literally, yet a PowerShell command so written is read as
    bash would read it. Reverses if: a transcript shows a PowerShell
    command counted only through this reading."""
    out, quote, changed = [], None, False
    i, size = 0, len(text)
    while i < size:
        char = text[i]
        pair = text[i:i + 2]
        if quote == "'":
            quote = None if char == "'" else quote
            out.append(char)
            i += 1
        elif quote == '"':
            if pair == '\\"':
                out.append('"\'"\'"')
                changed = True
            elif pair == "\\\\":
                out.append("\\")
            elif char == "\\":
                out.append(pair)
            else:
                quote = None if char == '"' else quote
                out.append(char)
                i += 1
                continue
            i += 2
        elif char == "\\":
            follow = pair[1:]
            if follow == "'":
                out.append('"\'"')
            elif follow and follow in '" \t':
                out.append("'" + follow + "'")
            else:
                out.append(pair)
            changed = changed or (follow != "" and follow in "'\" \t")
            i += 2
        elif char == "#" and (i == 0 or text[i - 1] in _COMMENT_AFTER):
            end = text.find("\n", i)
            end = size if end < 0 else end
            out.append(text[i:end])
            i = end
        else:
            if char in "'\"":
                quote = char
            out.append(char)
            i += 1
    if quote is not None or not changed:
        return text
    return "".join(out)


# S144-Q-273: whether _readings (EXTRA only) adds, after every reading
# before it, each reading with a PowerShell `&` call operator right after a
# `(` blanked (_call_amp_reading). True adds it; False never (the readings
# before S144-Q-273); while _bypass_targets computes the answer before
# S144-Q-273 it holds a list instead: no reading is added, and "amp" is
# appended when one would have been, so the walk with it runs only for a
# command that has one.
_CALL_AMP = contextvars.ContextVar("stop_claim_gate_call_amp", default=True)
# An unquoted `&` (not `&&`, not a bash `&>` redirect) right after a `(` or
# an `=`, spaces between: PowerShell's call operator (`if ($(& git ...))
# { }`, `if (& git ...) { }`, `if ($($r = & git ...)) { }`).
_CALL_AMP_AT = re.compile(r"[(=]\s*(&)(?![>&])")


def _call_amp_reading(text):
    """S144-Q-273: TEXT with each _CALL_AMP_AT `&` outside quotes blanked,
    so _STATEMENT_BREAK does not split a PowerShell condition at its call
    operator (`if ($(& git -C <rc> commit -n)) { x }` became ` if ($(` and
    ` git -C <rc> commit -n)) { x }`, read by nothing). It is an extra
    reading: the readings before it are still walked, so a bash `a & b` or
    `a= & b` still splits there and keeps every count it made. Its cost is
    an over-count only: after a `(` a bash `&` is a syntax error (nothing
    runs), yet a bash script so written (`bash -c 'if ($(& git -C <rc>
    commit -n)) ...'`) is counted, as PowerShell would run it."""
    masked = _QUOTED.sub(lambda m: "x" * len(m.group(0)), text)
    spots = [match.start(1) for match in _CALL_AMP_AT.finditer(masked)]
    if not spots:
        return text
    chars = list(text)
    for spot in spots:
        chars[spot] = " "
    return "".join(chars)


# S144-Q-362: whether _readings (EXTRA only) adds, beside each reading,
# the reading with each `eval` of literal words replaced by the text it
# runs (_eval_reading). bash joins eval's words and runs them in the SAME
# shell, so an assignment or a cd in them holds for the statements after
# it (`eval "C='git -C <rc> commit -n'"; $C`, and the same in a called
# body: Git Bash, measured); the walk read eval's text only as a launcher
# script with no variables, whose assignments and cd reached nothing after
# it. True adds it; False never (the readings before S144-Q-362).
# _has_bypass and _bypass_targets compute the answer with it off first and
# only add to it (_has_bypass_eval_text, _bypass_targets_eval_text).
_EVAL_TEXT = contextvars.ContextVar("stop_claim_gate_eval_text", default=True)
# S144-Q-362: an `eval` word (its head is checked by _eval_head_start).
_EVAL_WORD = re.compile(r"(?<![\w$.\-/])eval(?=[ \t])")
# S144-Q-362: the characters that end an eval statement outside quotes.
_EVAL_STOP = frozenset(";&|)\n")
# S144-Q-362: the characters outside quotes whose expansion the reading
# cannot follow (a substitution, a parameter, a glob, a brace or tilde
# expansion, a group): an eval holding one is not read.
_EVAL_UNREAD = frozenset("$`(*?[{~")
# S144-Q-362: the characters a word-of-its-own `{` follows ("" is the
# text's start).
_EVAL_GROUP_AFTER = frozenset(("", " ", "\t", "\n", ";", "&", "|", "(",
                               ")"))
# S144-Q-362: the characters a backslash escapes inside double quotes.
_EVAL_DQ_ESCAPED = frozenset('$`"\\\n')
# S144-Q-362: the characters that end a word outside quotes.
_EVAL_WORD_END = _EVAL_STOP | frozenset(" \t<>")
# S144-Q-362: the keywords a command may follow in the same statement.
_EVAL_KEYWORDS = frozenset(("if", "then", "else", "elif", "do", "while",
                            "until"))
# S144-Q-362: a redirection operator at a word's start (its operand is the
# rest of the word or, when that is empty, the next word); a here-document
# is not read.
_EVAL_REDIRECT = re.compile(r"\d*(?:&>>?|[<>]&|>>|>\||<<<|<>|[<>])(?![<>])")
# S144-Q-388: the redirection characters an `&` or `|` of a redirection
# operator follows (_eval_lead_stop).
_EVAL_ANGLE = frozenset("<>")
# S144-Q-388: whether _eval_head_start reads every lead bash runs eval
# behind in the current shell (`!` words, `time [-p] [--]`, prefix
# assignments, redirections, `builtin` / `command [-p]` chains:
# _eval_leads_end), so `time eval 'F=-n'; git -C <rc> commit $F` counts.
# True reads them; False reads one `builtin` / `command` word only (the
# heads before S144-Q-388). It changes only the _EVAL_TEXT readings, so it
# is folded into that layer; no layer sets it inside a walk, so the walk
# memo is not keyed by it.
_EVAL_FULL_HEADS = contextvars.ContextVar("stop_claim_gate_eval_full_heads",
                                          default=True)
# S144-Q-388 (quotes slice): whether _eval_part reads an ANSI-C `$'...'`
# span with its escapes (_ansi_c_span, S144-Q-384; the span's text ends at
# a NUL, as bash 5.2 ends it) and a locale `$"..."` span as "..." (no
# message catalog), so `eval $'F=-n'; git -C <rc> commit $F` and `eval
# $'cd <rc>'; git commit -n` count at rc (Git Bash 5.2.37, measured).
# True reads them; False leaves such an eval unread (the reading before
# this slice). It changes only the _EVAL_TEXT readings, so it is folded
# into that layer; no layer sets it inside a walk, so the walk memo is not
# keyed by it.
_EVAL_ANSI_C = contextvars.ContextVar("stop_claim_gate_eval_ansi_c",
                                      default=True)
# S144-Q-362: how often _eval_reading rereads its own result (an eval in
# eval's text is read on the next pass).
_EVAL_PASSES = 3
# S144-Q-387: the PowerShell sibling, under the same mode (_EVAL_TEXT).
# `iex` / `Invoke-Expression` runs its string in the CALLER's scope, so an
# assignment or a Set-Location in it holds for the statements after it
# (`iex '$F = "-n"'; git -C <rc> commit $F`: Windows PowerShell 5.1,
# measured); _eval_reading reads an iex of one literal string as the
# string's text (_iex_reading_once). An iex word (its head is checked by
# _iex_statement).
_IEX_WORD = re.compile(r"(?<![\w$.\-/\\:])(?:iex|invoke-expression)(?=[ \t])",
                       re.IGNORECASE)
# S144-Q-387: what an iex that heads a statement follows, blanks skipped
# ("" is the text's start).
_IEX_HEAD_AFTER = frozenset(("", ";", "\n", "{", "("))
# S144-Q-387: what ends the iex statement right after its string, blanks
# skipped ("" is the text's end; a pipeline's first command runs in the
# caller's scope too: measured).
_IEX_END = frozenset(("", ";", "\n", "\r", "}", ")", "|"))
# S144-Q-387: the backtick escapes in a double-quoted string read as the
# character they make; those in _IEX_TICK_UNREAD are not read, and any
# other backtick keeps the character after it.
_IEX_TICK = {"n": "\n", "t": "\t", "r": "\r"}
_IEX_TICK_UNREAD = frozenset("0abfv")
# S144-Q-387: the blanks between an iex's words.
_IEX_BLANK = frozenset(" \t")


def _eval_text_hint(command: str) -> bool:
    """Return whether COMMAND may hold an eval _eval_reading reads.

    S144-Q-362: only such a command reads differently under _EVAL_TEXT.
    S144-Q-387: and so may a PowerShell iex (_IEX_WORD). Pure.
    """
    return bool(_EVAL_WORD.search(command) or _IEX_WORD.search(command))


def _eval_ansi_c_hint(command: str) -> bool:
    """Return whether COMMAND may hold an eval with an ANSI-C `$'...'` span.

    S144-Q-388 (quotes slice, under _EVAL_ANSI_C): its escapes can form
    the git word or the flag only in the eval's reading. Pure.
    """
    return bool(_EVAL_ANSI_C.get() is True and "$'" in command
                and _EVAL_WORD.search(command))


def _eval_lead_stop(masked: str, at: int) -> bool:
    """Return whether MASKED[AT] ends the words in front of an eval.

    S144-Q-388: a separator or a paren; an `&` or `|` that is part of a
    redirection operator (`2>&1`, `<&0`, `&>x`, `>|x`) is its word's.
    Pure.
    """
    ch = masked[at]
    after = masked[at + 1:at + 2]
    before = masked[at - 1:at] if at else ""
    if ch == "&":
        return not (before in _EVAL_ANGLE or after == ">")
    if ch == "|":
        return before != ">"
    return ch in ";()\n"


def _eval_lead_words(masked: str, at: int) -> tuple:
    """Return (WORDS, STARTS) of the words in front of the eval at AT.

    S144-Q-388: read back from AT over blank-split words of MASKED to the
    text's start, a separator or paren (_eval_lead_stop), a `{` word or a
    keyword (_EVAL_KEYWORDS), neither of which is taken. STARTS are the
    words' indexes in MASKED. Pure.
    """
    words = []
    starts = []
    i = at
    while True:
        j = len(masked[:i].rstrip(" \t"))
        k = j
        while (k > 0 and masked[k - 1] not in _IEX_BLANK
               and not _eval_lead_stop(masked, k - 1)):
            k -= 1
        word = masked[k:j]
        if not word or word == "{" or word in _EVAL_KEYWORDS:
            return words, starts
        words.insert(0, word)
        starts.insert(0, k)
        i = k


def _eval_redirect_width(words: list, i: int) -> int:
    """Return how many of WORDS the redirection at I takes, or 0.

    S144-Q-388: 1 with its operand glued on, 2 with the operand in the
    next word (_EVAL_REDIRECT; a here-document is none). A width past the
    words' end leaves _eval_leads_end short of it (the eval is the
    operand: `command > eval x` runs no eval). Pure.
    """
    redirect = _EVAL_REDIRECT.match(words[i])
    if redirect is None:
        return 0
    return 1 if redirect.end() < len(words[i]) else 2


def _eval_leads_end(words: list) -> int:
    """Return the index in WORDS just past the leads bash runs eval behind.

    S144-Q-388: any `!` words, then the `time` keyword heads
    (_time_heads_end, S144-Q-310), then prefix assignments
    (_prefix_assign) and redirections in any order, then the `builtin` /
    `command` heads (_builtin_heads_end, redirections between them). The
    eval runs in the current shell only when this is len(WORDS)
    (measured in Git Bash 5.2: `time -p -- command -p -- eval`, `X=1
    >/dev/null command eval`, `! time eval` run it; `command -v eval`,
    `X=1 time eval`, `builtin time eval`, `time -v eval` do not). Pure.
    """
    full = [*words, "eval"]
    i = 0
    while i < len(words) and words[i] == "!":
        i += 1
    i += _time_heads_end(full[i:])
    while i < len(words):
        if _prefix_assign(words[i]):
            i += 1
            continue
        width = _eval_redirect_width(words, i)
        if not width:
            break
        i += width
    return _builtin_heads_end(full, i, _eval_redirect_width)


def _eval_head_start(masked: str, at: int) -> "int | None":
    """Return where the command whose `eval` word starts at AT begins.

    S144-Q-362: MASKED is the text with quotes masked. The command starts
    at AT, or at a `builtin` / `command` word right before it; it must
    follow the text's start, a separator or group opener (not a `${`, not
    the `|` of a pipeline) or a keyword. None otherwise. Pure.
    S144-Q-388 (under _EVAL_FULL_HEADS): the words in front of it
    (_eval_lead_words) may be any leads bash runs eval behind in the
    current shell (_eval_leads_end); it starts at the first that is not a
    `!` word (at AT when all are), and what they follow is checked as
    above. Behind a `|&` (a pipeline: eval runs in a child) the heads
    are read as before S144-Q-388, so `x |& time eval` is not read.
    """
    if _EVAL_FULL_HEADS.get() is True:
        words, starts = _eval_lead_words(masked, at)
        if words and _eval_leads_end(words) == len(words):
            bangs = 0
            while bangs < len(words) and words[bangs] == "!":
                bangs += 1
            start = starts[bangs] if bangs < len(words) else at
            before = masked[:starts[0]].rstrip(" \t")
            if not before.endswith("|&"):
                return _eval_head_follows(before, start)
    start = at
    before = masked[:at].rstrip(" \t")
    for lead in ("builtin", "command"):
        if before.endswith(lead) and (
                len(before) == len(lead)
                or masked[len(before) - len(lead) - 1] in " \t;&|()\n!{"):
            start = len(before) - len(lead)
            before = before[:start].rstrip(" \t")
            break
    return _eval_head_follows(before, start)


def _eval_head_follows(before: str, start: int) -> "int | None":
    """Return START when an eval command may follow BEFORE, else None.

    S144-Q-362: BEFORE is the masked text in front of the command, blanks
    stripped: the text's start, a separator or group opener (not a `${`,
    not the `|` of a pipeline) or a keyword (split out of _eval_head_start
    by S144-Q-388). Pure.
    """
    if not before:
        return start
    last = before[-1]
    if last == "|":
        # A pipeline runs eval in a child; `||` chains.
        return start if before.endswith("||") else None
    if last in ";&()\n!":
        return start
    if last == "{":
        # A group opener is a word of its own (`${` is a parameter's).
        return start if before[-2:-1] in _EVAL_GROUP_AFTER else None
    word = before.rsplit(None, 1)[-1]
    return start if word in _EVAL_KEYWORDS else None


def _eval_dquoted(text: str, i: int, out: list) -> "int | None":
    """Return the index past the double-quoted span that opens at I.

    S144-Q-362: its characters, quotes removed as bash removes them, are
    appended to OUT. None when it holds a `$` or a backtick (an expansion
    the reading cannot follow) or never closes.
    """
    i += 1
    while i < len(text) and text[i] != '"':
        if text[i] in "$`":
            return None
        if text[i] == "\\" and text[i + 1:i + 2] in _EVAL_DQ_ESCAPED:
            # A backslash-newline is removed; the others keep the char.
            out.append(text[i + 1].replace("\n", ""))
            i += 2
            continue
        out.append(text[i])
        i += 1
    return i + 1 if i < len(text) else None


def _eval_part(text: str, i: int, out: list) -> "int | None":
    """Return the index past the word part at I, its value added to OUT.

    S144-Q-362: a single-quoted span, a double-quoted one
    (_eval_dquoted), a backslash and its character, or one plain
    character. None for an open quote, a trailing backslash or a plain
    character in _EVAL_UNREAD. S144-Q-388 (under _EVAL_ANSI_C): an
    ANSI-C `$'...'` span read with its escapes up to a NUL, a locale
    `$"..."` span read as "...".
    """
    ch = text[i]
    if (ch == "$" and text[i + 1:i + 2] in {"'", '"'}
            and _EVAL_ANSI_C.get() is True):
        return _eval_dollar_quoted(text, i, out)
    if ch == "'":
        close = text.find("'", i + 1)
        if close >= 0:
            out.append(text[i + 1:close])
        return close + 1 if close >= 0 else None
    if ch == '"':
        return _eval_dquoted(text, i, out)
    if ch == "\\" and i + 1 < len(text):
        out.append(text[i + 1].replace("\n", ""))
        return i + 2
    if ch == "\\" or ch in _EVAL_UNREAD:
        return None
    out.append(ch)
    return i + 1


def _eval_dollar_quoted(text: str, i: int, out: list) -> "int | None":
    """Return the index past the `$'...'` or `$"..."` span that opens at I.

    S144-Q-388 (quotes slice): an ANSI-C span's text is read with its
    escapes (_ansi_c_span) and cut at a NUL, as bash 5.2 cuts it; a
    locale span is read as "..." (_eval_dquoted; no message catalog).
    The text is appended to OUT. None when the span is not read.
    """
    if text[i + 1] == '"':
        return _eval_dquoted(text, i + 1, out)
    span = _ansi_c_span(text, i)
    if span is None:
        return None
    out.append(span[0].split("\x00", 1)[0])
    return span[1]


def _eval_word_value(text: str, i: "int | None") -> "tuple | None":
    """Return (VALUE, END) of the literal word at I, quotes removed.

    S144-Q-362: as bash removes quotes (_eval_part); a word ends at a
    blank, a separator or a redirection operator outside quotes. None
    when a part is not read. Pure.
    """
    out = []
    while i is not None and i < len(text) and text[i] not in _EVAL_WORD_END:
        i = _eval_part(text, i, out)
    return None if i is None else ("".join(out), i)


def _eval_redirect_skip(text: str, i: int) -> "int | None":
    """Return the index past a redirection that starts at I, or I.

    S144-Q-362: the operator (_EVAL_REDIRECT) and its operand, the rest of
    the word or the next word. I when no redirection starts there; None
    when its operand is empty or not literal. Pure.
    """
    redirect = _EVAL_REDIRECT.match(text, i)
    if redirect is None:
        return i
    j = redirect.end()
    while j < len(text) and text[j] in " \t":
        j += 1
    operand = _eval_word_value(text, j)
    return operand[1] if operand is not None and operand[0] else None


def _eval_words(text: str, i: int) -> "tuple | None":
    """Return (WORDS, END) of the eval statement whose words start at I.

    S144-Q-362: WORDS are the literal words (quotes removed, redirection
    words dropped, _eval_redirect_skip) up to END, the separator or `)`
    that ends the statement (or the text's end). None when a word is not
    literal (_eval_word_value), a comment or a here-document opens, or
    eval runs in the background or in a pipeline (a child: its
    assignments and cd hold for nothing after it). Pure.
    """
    words = []
    while True:
        while i < len(text) and text[i] in " \t":
            i += 1
        skipped = i if i >= len(text) else _eval_redirect_skip(text, i)
        if skipped is None or skipped > i:
            if skipped is None:
                return None
            i = skipped
            continue
        if i >= len(text) or text[i] in ";)\n":
            return words, i
        if text[i] in "&|":
            # `&&` / `||` chain; a lone `&` or `|` (or `|&`) does not.
            return (words, i) if text[i + 1:i + 2] == text[i] else None
        if text[i] == "#" or text.startswith("<<", i):
            return None
        word = _eval_word_value(text, i)
        if word is None:
            return None
        words.append(word[0])
        i = word[1]


def _eval_reading_once(text: str) -> str:
    """Return TEXT with each eval of literal words read as its text.

    S144-Q-362: each `eval` at a command's head (_eval_head_start) whose
    words are literal (_eval_words) is replaced, with its `builtin` /
    `command` word, by a blank, `{ <its words, a leading `--` dropped,
    joined by a blank>` and a newline `}`: a group runs in the same
    shell, as eval does (the blank keeps `$(eval ...)` from reading as
    `$({`, whose assignment the walk keeps after the substitution). An
    eval with no words, or one not so read, stays. Pure.
    """
    masked = _QUOTED.sub(lambda m: "x" * len(m.group(0)), text)
    spans = []
    for match in _EVAL_WORD.finditer(masked):
        start = _eval_head_start(masked, match.start())
        read = None if start is None else _eval_words(text, match.end())
        if read is None:
            continue
        words, end = read
        if words[:1] == ["--"]:
            words = words[1:]
        script = " ".join(words)
        if script.strip():
            spans.append((start, end, script))
    for start, end, script in reversed(spans):
        if any(start < other_end and other_start < end
               for other_start, other_end, _ in spans
               if (other_start, other_end) != (start, end)):
            continue
        text = text[:start] + " { " + script + "\n}" + text[end:]
    return text


def _eval_texts(texts: list, *, extra: bool) -> list:
    """Return TEXTS, each followed in turn by its _eval_reading.

    S144-Q-362: only with EXTRA under _EVAL_TEXT, and only a reading not
    in the list yet; otherwise TEXTS itself.
    """
    if not extra or _EVAL_TEXT.get() is not True:
        return texts
    out = list(texts)
    for text in texts:
        evaluated = _eval_reading(text)
        if evaluated not in out:
            out.append(evaluated)
    return out


def _eval_reading(text: str) -> str:
    """Return TEXT with each eval of literal words read as its text.

    S144-Q-362: _eval_reading_once, again on its own result (an eval in
    eval's text) up to _EVAL_PASSES times. S144-Q-387: each pass reads
    the PowerShell iex statements too (_iex_reading_once). Pure.
    """
    for _ in range(_EVAL_PASSES):
        read = _iex_reading_once(_eval_reading_once(text))
        if read == text:
            break
        text = read
    return text


def _iex_squoted(text: str, i: int) -> "tuple | None":
    """Return (VALUE, END) of the single-quoted string that opens at I.

    S144-Q-387: as PowerShell reads it (`''` is a quote). None when it
    never closes. Pure.
    """
    out = []
    i += 1
    while i < len(text):
        if text[i] == "'":
            if text[i + 1:i + 2] != "'":
                return "".join(out), i + 1
            i += 1
        out.append(text[i])
        i += 1
    return None


def _iex_dquoted(text: str, i: int) -> "tuple | None":
    """Return (VALUE, END) of the double-quoted string that opens at I.

    S144-Q-387: as PowerShell reads it (`""` is a quote, a backtick
    escape per _IEX_TICK). None when it holds an unescaped `$` (an
    expansion the reading cannot follow), an escape in _IEX_TICK_UNREAD,
    or never closes. Pure.
    """
    out = []
    i += 1
    while i < len(text):
        ch = text[i]
        if ch == '"':
            if text[i + 1:i + 2] != '"':
                return "".join(out), i + 1
            i += 1
        elif ch == "`":
            nxt = text[i + 1:i + 2]
            if not nxt or nxt in _IEX_TICK_UNREAD:
                return None
            ch = _IEX_TICK.get(nxt, nxt)
            i += 1
        elif ch == "$":
            return None
        out.append(ch)
        i += 1
    return None


def _iex_statement(text: str, masked: str, at: int,
                   end: int) -> "tuple | None":
    """Return (SCRIPT, END) of the iex whose word spans AT..END in TEXT.

    S144-Q-387: MASKED is TEXT with quotes masked. The iex must head a
    statement (_IEX_HEAD_AFTER; not a `${` variable's brace), take an
    optional `-Command` word (any prefix, any case; not `-Command:`) and
    ONE literal string (_iex_squoted, _iex_dquoted), and the statement
    must end right after it (_IEX_END). SCRIPT is the string's text, END
    the index past the string. None otherwise. Pure.
    """
    before = masked[:at].rstrip(" \t")
    if before[-1:] not in _IEX_HEAD_AFTER or before.endswith("${"):
        return None
    i = end
    while text[i:i + 1] in _IEX_BLANK:
        i += 1
    if text[i:i + 1] == "-":
        word = re.match(r"-(\w+)(?=[ \t])", text[i:])
        if word is None or not "command".startswith(word.group(1).lower()):
            return None
        i += word.end()
        while text[i:i + 1] in _IEX_BLANK:
            i += 1
    opener = text[i:i + 1]
    read = (_iex_squoted(text, i) if opener == "'" else
            _iex_dquoted(text, i) if opener == '"' else None)
    if read is None:
        return None
    j = read[1]
    while text[j:j + 1] in _IEX_BLANK:
        j += 1
    return read if text[j:j + 1] in _IEX_END else None


def _iex_reading_once(text: str) -> str:
    """Return TEXT with each iex of one literal string read as its text.

    S144-Q-387: each iex _iex_statement reads is replaced, with its
    `-Command` word and string, by a blank, the string's text with its
    comments removed (_comment_free: the walk removed the command's own
    before this reading was built) and a newline (so a `#` comment it
    keeps ends there): PowerShell runs it in the caller's scope. An iex
    with an empty or blank text, or one not so read, stays. Pure.
    """
    if not _IEX_WORD.search(text):
        return text
    masked = _QUOTED.sub(lambda m: "x" * len(m.group(0)), text)
    spans = []
    for match in _IEX_WORD.finditer(masked):
        read = _iex_statement(text, masked, match.start(), match.end())
        script = "" if read is None else _comment_free(read[0])
        if script.strip():
            spans.append((match.start(), read[1], script))
    for start, end, script in reversed(spans):
        text = text[:start] + " " + script + "\n" + text[end:]
    return text


# S144-Q-158: a `}` that closes a PowerShell block another block follows
# in the same statement (`if ($x) { a } else { b }`, `} catch {`).
_PS_BLOCK_CLOSE = re.compile(r"\}(?=\s*(?:else|elseif|catch|finally)\b)",
                             re.IGNORECASE)
# S144-Q-170: a `}` that a `while` / `until` condition follows
# (`do { a; b } until (..)`, `}until(..)`). PowerShell evaluates it (a
# do-loop condition, or a bare `until (..)` command whose argument runs:
# S144-Q-169), but a `;` or `|` inside the block left it in a statement
# that opens with a command, and the condition scan reads only from a
# statement's start. Measured with Windows PowerShell 5.1.
_PS_LOOP_CLOSE = re.compile(r"\}(?=\s*(while|until)\s*\()", re.IGNORECASE)
# S144-Q-170: the statement heads whose block a `while` / `until` condition
# may follow, by the kind of block they open: a head before a `( ... )`
# and one before the `{` itself. "try" is a statement block, but a `try`
# with no catch / finally is a parse error, so no break follows it; only
# a "do" block takes a `while (..)` with no body after it (a `while` after
# any other block is a statement that needs its `{ }`: measured).
_PS_PAREN_BLOCK_KINDS = {"if": "if", "elseif": "if", "while": "loop",
                         "foreach": "loop", "for": "loop"}
_PS_WORD_BLOCK_KINDS = {"do": "do", "try": "try", "else": "loop",
                        "catch": "catch", "finally": "loop"}
# The block a head must follow (`} else {`, `} catch {`), by head. A
# second untyped catch is a parse error (verifier round 2), so a catch
# follows only the try.
_PS_AFTER_KINDS = {"elseif": ("if",), "else": ("if",),
                   "catch": ("try",), "finally": ("try", "catch")}


def _ps_back(masked, i, newlines=False):
    """S144-Q-170: I moved back over spaces and tabs (and line breaks with
    NEWLINES) before it."""
    gap = " \t\r\n" if newlines else " \t"
    while i > 0 and masked[i - 1] in gap:
        i -= 1
    return i


def _ps_word_back(masked, i):
    """S144-Q-170: (start, lower-cased text) of the word ending before I,
    spaces and tabs skipped (the text is "" when no word ends there)."""
    end = _ps_back(masked, i)
    start = end
    while start > 0 and (masked[start - 1].isalnum() or masked[start - 1] in "_-:"):
        start -= 1
    return start, masked[start:end].lower()


def _ps_statement_start(masked, k, kinds, context, head=""):
    """S144-Q-170: True when the word at K opens a statement. CONTEXT is the
    stack of open brackets ((char, statements allowed) pairs); statements
    start only at the top level, in a `$( )` / `@( )` or in a statement
    block, never in a hash literal, a class / enum / switch body, a
    scriptblock value, a group or an argument list (verifier round 2). There
    the word stands first, or after a `;`, a line break, the `$(` / `@(`, or
    the `{` / `}` of a statement block (KINDS; a `try` block's `}` does not:
    a `try` needs its catch / finally; S144-Q-174 (a): nor a "top-do"
    block's, where only its `while` / `until` condition may follow). A `do`
    also counts after `=` or a
    single `|` (measured, PS 5.1: `$x = do { .. } until (..)` runs, and
    `1 | do` reads `do` as a command whose arguments run)."""
    if context and not context[-1][1]:
        return False
    j = _ps_back(masked, k)
    if j == 0:
        return True
    char = masked[j - 1]
    if char in ";\n(":
        return True  # a `(` here is the `$(` / `@(` that CONTEXT allowed
    if char == "{":
        return kinds.get(j - 1) is not None
    if char == "}":
        return kinds.get(j - 1) not in (None, "try", "top-do")
    if head == "do" and char == "=":
        return True
    return head == "do" and char == "|" and masked[j - 2:j - 1] != "|"


def _ps_block_kind(masked, i, kinds, opens, context):
    """S144-Q-170: the kind of block the `{` at I opens ("if", "do", "try",
    "catch", "loop"), or None when it is no statement block _brace_broken
    knows: `if` / `elseif` / `while` / `foreach` / `for` and their `( ... )`,
    `do`, `try`, `else`, `catch` (with at most one `[Type]`), `finally`,
    `function NAME`, `filter NAME`, each where PowerShell reads it as that
    statement (_ps_statement_start, or right after the block it belongs
    to). OPENS maps each `)` / `]` index to its opening one; CONTEXT is
    _ps_statement_start's."""
    j = _ps_back(masked, i)
    if j > 0 and masked[j - 1] == ")":
        o = opens.get(j - 1)
        if o is None:
            return None
        k, word = _ps_word_back(masked, o)
        kind = _PS_PAREN_BLOCK_KINDS.get(word)
    elif j > 0 and masked[j - 1] == "]":  # `catch [Type] {`
        o = opens.get(j - 1)
        if o is None:
            return None
        k, word = _ps_word_back(masked, o)
        kind = "catch" if word == "catch" else None
    else:
        k, word = _ps_word_back(masked, j)
        kind = _PS_WORD_BLOCK_KINDS.get(word)
        if kind is None and word:
            k, head = _ps_word_back(masked, k)  # `function NAME {`
            if head not in ("function", "filter"):
                return None
            kind, word = "loop", head
    if kind is None:
        return None
    if word in _PS_AFTER_KINDS:
        # the block before is a statement block only where CONTEXT allows one
        j = _ps_back(masked, k, newlines=True)
        after = j > 0 and masked[j - 1] == "}" and kinds.get(j - 1) in _PS_AFTER_KINDS[word]
        return kind if after else None
    return kind if _ps_statement_start(masked, k, kinds, context, word) else None


def _ps_top_do(masked, k, context):
    """S144-Q-174 (a): True when the `do` at K is certainly a do statement:
    in no bracket at all (CONTEXT empty), and first in MASKED, right after a
    `;`, or first on a line whose last non-blank character before it is a
    `)`, `}` or `;`. Anything else may be a command, an argument word or a
    NAME, or continue an expression (measured, PS 5.1, cycle 227: `1 | do`,
    `x=do`, `}` + ` do` on one line, a `do` on the line after a trailing `|`
    or `,`, a `do` in a `( )` the scan takes for a subexpression; this
    cycle's verifier round 1: after a line ending in a word, since a
    keyword that takes a name reads the `do` on the next line as that name
    - `data` + line break + `do { } if (1) { a; b } until (S)` parses as a
    data statement, an `if` and an `until` command, and runs S; so do
    `function`, `filter`, `workflow`, `configuration`, `class` and
    `enum`). Narrower than PowerShell on purpose: a missed do statement
    keeps the S144-Q-170 reading."""
    if context:
        return False
    j = _ps_back(masked, k)
    if j == 0 or masked[j - 1] == ";":
        return True
    if masked[j - 1] != "\n":
        return False
    j = _ps_back(masked, k, newlines=True)
    return j == 0 or masked[j - 1] in ")};"


# S144-Q-174 (a): text this scan cannot read as PowerShell does (cycle
# 227's verifier rounds 1 to 7): a comment (`#`, `<# #>`), an escape or a
# line continuation (a backtick), any `$` (a braced name `${x'}` whose
# quote _QUOTED pairs, a `$( )` whose quotes it pairs wrongly, a bash
# expansion before PowerShell reads the text), any backslash (a bash
# `$'..'` or `".."` escape: `\x20` is a space to PowerShell), the
# stop-parsing token `--%`, a here-string (`@"`, `@'`), or any character but
# printable ASCII, tab, LF and CR (a typographic quote or dash, a vertical
# tab or a form feed PowerShell reads as a space).
_PS_UNREAD = re.compile(r"[#`$\\]|--%|@[\"']|[^\t\n\r\x20-\x7e]")


def _ps_trusted(text):
    """S144-Q-174 (a): True when TEXT holds nothing _PS_UNREAD names. A
    measured list, not a proof; outside it every do block keeps kind
    "do"."""
    return not _PS_UNREAD.search(text)


def _ps_loop_block_closes(masked, trusted=False):
    """S144-Q-170: {index of each `}` in MASKED (quotes masked) that closes a
    statement block (_ps_block_kind) other than a `try` block: its kind}.
    After such a `}` a `until (..)` runs (a do-loop condition, or a bare
    `until` command whose argument runs), and after a "do" block a
    `while (..)` does too (measured, PS 5.1: `do { a; b } until (..)`,
    `do { a; b } while (..)`, `if (..) { a; b } until (..)`,
    `function f { a; b } until (..)`, `try { } catch { a; b } until (..)`).
    Any other block is left alone: a scriptblock or hash value before the
    keyword is a parse error (`{ a; b } until (..)`, `$x = { .. } until
    (..)`, `-not { .. } until (..)`, `[void] { .. } until (..)`,
    `return { .. } until (..)`), and so is `try { a; b } until (..)`. A
    backtick-escaped bracket is no bracket; text whose `( )` / `{ }` do not
    balance is a parse error, so nothing is returned for it. One forward
    pass; each backward look reads only the gap and word next to one
    bracket, so the cost stays linear.

    S144-Q-174 (a): when TRUSTED (the caller's word that this is the tool
    call's own command as written and _ps_trusted), a "do" block whose `do`
    is _ps_top_do is "top-do": its `}` opens no statement, so in `do { }
    if (1) { a; b } until (..)` (a parse error, nothing runs) the `if`
    block is none and its `until` is not broken out."""
    kinds, braces, opens, squares, context = {}, [], {}, [], []
    i, n = 0, len(masked)
    while i < n:
        char = masked[i]
        if char == "`":
            i += 2
            continue
        if char == "(":
            context.append(("(", i > 0 and masked[i - 1] in "$@", i))
        elif char == "[":
            squares.append(i)
        elif char == "]":
            if squares:
                opens[i] = squares.pop()
        elif char == "{":
            kind = _ps_block_kind(masked, i, kinds, opens, context)
            if kind == "do" and trusted:
                k, _word = _ps_word_back(masked, _ps_back(masked, i))
                if _ps_top_do(masked, k, context):
                    kind = "top-do"
            kinds[i] = kind
            braces.append(kind)
            context.append(("{", kind is not None, i))
        elif char in ")}":
            if not context or context[-1][0] != ("(" if char == ")" else "{"):
                return {}
            opens[i] = context.pop()[2]
            if char == "}":
                kinds[i] = braces.pop()
        i += 1
    if context:
        return {}
    return {i: kind for i, kind in kinds.items()
            if masked[i] == "}" and kind not in (None, "try")}


def _brace_broken(text, trusted=False):
    """S144-Q-158: TEXT with a newline (a statement break) before each
    _PS_BLOCK_CLOSE outside quotes; the `}` opens the next statement, where
    _keyword_unwrapped drops it with the block head after it.

    S144-Q-170: and before each _PS_LOOP_CLOSE whose block is a statement
    block (_ps_loop_block_closes; a `while` only after a `do` block), so
    the `} while (..)` / `} until (..)` condition opens its statement and
    the condition scan (_ps_condition_scan) reads it.

    S144-Q-174 (a): TRUSTED (from _readings) and _ps_trusted(TEXT) let the
    scan name a "top-do" block (_ps_loop_block_closes), a do block too."""
    masked = _QUOTED.sub(lambda m: "x" * len(m.group(0)), text)
    closes = [match.start() for match in _PS_BLOCK_CLOSE.finditer(masked)]
    loops = [(match.start(), match.group(1).lower())
             for match in _PS_LOOP_CLOSE.finditer(masked)]
    if loops:
        blocks = _ps_loop_block_closes(masked, trusted and _ps_trusted(text))
        closes = sorted(closes + [i for i, word in loops if i in blocks
                                  and (word == "until"
                                       or blocks[i] in ("do", "top-do"))])
    pieces, start = [], 0
    for close in closes:
        j = close
        while j > 0 and masked[j - 1].isspace():
            j -= 1
        if j == 0 or masked[j - 1] in ";\n|&":
            continue  # the `}` already opens its statement
        pieces.extend((text[start:close], "\n"))
        start = close
    pieces.append(text[start:])
    return "".join(pieces)


# S144-Q-157: a variable reference (`$F`, `${F}`, `$env:F`), so _has_bypass
# also walks a command whose bypass flag is held in a variable.
_VAR_USE = re.compile(r"\$(?:\{\w+\}|(?:env:)?\w+)", re.IGNORECASE)


# S144-Q-385: whether the walk reads a bash indirect expansion `${!NAME}`
# (the value of the variable whose name NAME holds; measured with Git
# Bash 5.2.37: `D=C; C='git -C <rc> commit -n'; ${!D}` runs the commit).
# Only the bare form is read (_indirect_value); `${!NAME*}`, `${!NAME@}`,
# `${!arr[@]}` and an operator form (`${!D:-x}`) stay unread. True reads
# it; False never (the walk before S144-Q-385). It moves _has_bypass, so
# the memo key reads it; a top-level _has_bypass of a command
# _indirect_hint names is the walk without it OR the walk with it
# (_has_bypass_indirect, the OUTERMOST layer), and _bypass_targets keeps
# the answer without it as its prefix (the OUTERMOST layer,
# _bypass_targets_indirect).
_INDIRECT_EXPAND = contextvars.ContextVar("stop_claim_gate_indirect_expand",
                                          default=True)
# S144-Q-385: one bare indirect reference.
_INDIRECT_REF = r"\$\{!(\w+)\}"
_INDIRECT_HINT = re.compile(_INDIRECT_REF)
# S144-Q-385: _VAR_REF / _VAR_REF_SCOPED with an indirect reference in
# front (its name is group 1; the others follow, shifted by one), and
# _VAR_USE / _VAR_USE_SCOPED that also find one.
_VAR_REF_INDIRECT = re.compile(_INDIRECT_REF + "|" + _VAR_REF.pattern,
                               re.IGNORECASE)
_VAR_REF_SCOPED_INDIRECT = re.compile(
    _INDIRECT_REF + "|" + _VAR_REF_SCOPED.pattern, re.IGNORECASE)
_VAR_USE_INDIRECT = re.compile(_VAR_USE.pattern + r"|\$\{!\w+\}",
                               re.IGNORECASE)
_VAR_USE_SCOPED_INDIRECT = re.compile(
    _VAR_USE_SCOPED.pattern + r"|\$\{!\w+\}", re.IGNORECASE)
# S144-Q-385: a value bash takes as a variable name for `${!NAME}`.
_BASH_NAME = re.compile(r"[A-Za-z_]\w*")


# S144-Q-429: whether the walk reads a bash default expansion
# `${NAME:-WORD}` / `${NAME-WORD}` (measured with Git Bash 5.2.37: `f(){
# git -C <rc> commit ${1:-}; }; f -n` and `X=-n; git -C <rc> commit
# ${X:-}` run the commit). NAME's value as `${NAME}` reads it, or WORD
# when it is empty (`:-` only) or unset (_default_value). Only a WORD of
# plain characters is read; one holding a `$`, a quote, a backslash or a
# `}`, and every other operator (`:+`, `:=`, `:?`, `#`, `%`, `/`), stay
# unread. True reads it; False never (the walk before S144-Q-429). It
# moves _has_bypass, so the memo key reads it; a top-level _has_bypass of
# a command _default_hint names is the walk without it OR the walk with
# it (_has_bypass_default, the OUTERMOST layer), and _bypass_targets
# keeps the answer without it as its prefix (the OUTERMOST layer,
# _bypass_targets_default).
_DEFAULT_EXPAND = contextvars.ContextVar("stop_claim_gate_default_expand",
                                         default=True)
# S144-Q-429: one default form; its groups are named (_default_ref).
_DEFAULT_REF = (r"\$\{(?P<dname>[A-Za-z_]\w*|[0-9]+)(?P<dcolon>:?)-"
                r"(?P<dword>[^}'\"$`\\]*)\}")
_DEFAULT_HINT = re.compile(_DEFAULT_REF)
# S144-Q-429: the default forms past single-quoted spans (a span matches
# with no name).
_DEFAULT_SCAN = re.compile(r"'[^']*'|" + _DEFAULT_REF)
# S144-Q-429: the variable-use alternative _var_use adds under the mode.
# S144-Q-449: a `${@:-WORD}` / `${@-WORD}` (`*` too) is one as well: its
# WORD may be the flag (`f(){ git -C <rc> commit ${@:--n}; }; f`, measured
# with Git Bash 5.2.37, runs the commit in <rc>).
_DEFAULT_USE = r"|\$\{(?:[A-Za-z_]\w*|[0-9]+|[@*]):?-[^}'\"$`\\]*\}"
# S144-Q-451: that form, a piece of a call word _call_words keeps whole
# (_call_default_span): its WORD may hold a blank.
_CALL_DEFAULT_SPAN = re.compile(_DEFAULT_USE[1:])
# S144-Q-451: that form with a blank in its WORD (_func_call_words_hint).
_CALL_DEFAULT_BLANK = re.compile(
    r"\$\{(?:[A-Za-z_]\w*|[0-9]+|[@*]):?-[^}'\"$`\\]*\s[^}'\"$`\\]*\}")


@functools.cache
def _default_use(base: re.Pattern) -> re.Pattern:
    """Return BASE that also finds a _DEFAULT_REF form (S144-Q-429). Pure."""
    return re.compile(base.pattern + _DEFAULT_USE, base.flags)


def _default_names(text: str) -> list:
    """Return the names TEXT's _DEFAULT_REF forms read (S144-Q-429).

    Past single-quoted spans, lower-cased. Pure.
    """
    return [match.group("dname").lower()
            for match in _DEFAULT_SCAN.finditer(text)
            if match.group("dname") is not None]


def _indirect_hint(command: str) -> bool:
    """Return whether COMMAND holds a bare `${!NAME}` (S144-Q-385).

    Only such a command reads differently under _INDIRECT_EXPAND. Pure.
    """
    return _INDIRECT_HINT.search(command) is not None


def _ref_sub(sub: Callable[[re.Match], str], text: str,
             variables: dict) -> str:
    """Return TEXT with each _var_ref reference replaced by SUB.

    S144-Q-385: under _INDIRECT_EXPAND a bare `${!NAME}` is replaced too,
    in the same pass (a value is never read again), by _indirect_value.
    SUB takes a _var_ref match; with the mode off, or with no `${!` in
    TEXT, this is `_var_ref().sub(SUB, TEXT)` exactly.

    S144-Q-429: under _DEFAULT_EXPAND a `${NAME:-WORD}` / `${NAME-WORD}`
    (_DEFAULT_REF) is replaced too, in the same pass, by _default_value;
    with that mode off, or with no such form in TEXT, this is the reading
    before S144-Q-429 exactly.
    """
    pattern = _var_ref()
    indirect = _INDIRECT_EXPAND.get() is True and "${!" in text
    default = (_DEFAULT_EXPAND.get() is True
               and _DEFAULT_HINT.search(text) is not None)
    if not indirect and not default:
        return pattern.sub(sub, text)
    inner = pattern
    if indirect:
        inner = (_VAR_REF_SCOPED_INDIRECT if pattern is _VAR_REF_SCOPED
                 else _VAR_REF_INDIRECT)

    def read(match: re.Match) -> str:
        if inner is pattern:
            return sub(match)
        if match.group(1) is None:
            # The same alternatives in the same order: the same match.
            return sub(pattern.match(text, match.start()))
        return _indirect_value(sub, pattern, variables,
                               match.group(1).lower())
    if not default:
        return inner.sub(read, text)
    both = _default_ref(inner)

    def read_default(match: re.Match) -> str:
        if match.group("dname") is None:
            # The default form failed here, so INNER's alternatives match
            # as they do alone.
            return read(inner.match(text, match.start()))
        return _default_value(sub, pattern, variables, match)
    return both.sub(read_default, text)


@functools.cache
def _default_ref(inner: re.Pattern) -> re.Pattern:
    """Return INNER with a _DEFAULT_REF form in front (S144-Q-429).

    The default form's groups are named, so INNER's are read by matching
    INNER itself again at the same place. Pure.
    """
    return re.compile(_DEFAULT_REF + "|" + inner.pattern, inner.flags)


def _default_value(sub: Callable[[re.Match], str], pattern: re.Pattern,
                   variables: dict, match: re.Match) -> str:
    """Return what bash expands a _DEFAULT_REF MATCH to (S144-Q-429).

    Each case measured with Git Bash 5.2.37: NAME's value as `${NAME}`
    reads it (SUB over PATTERN, the _var_ref pattern SUB reads), or WORD
    when that value is empty and the form has the `:`, or when NAME is a
    position past the count a call bound (_FUNC_ALL_COUNT: unset, so
    both forms read WORD). An unknown value stays unknown (_UNSET), as an
    unknown `${NAME}` does.
    """
    name = match.group("dname")
    word = match.group("dword")
    if name.isdigit() and _default_pos_unset(variables, name):
        return word
    value = sub(pattern.match("${" + name + "}"))
    # An unknown value (_UNSET) is never empty, so it is returned as is.
    if not value and match.group("dcolon"):
        return word
    return value


def _default_pos_unset(variables: dict, name: str) -> bool:
    """Return whether position NAME is past the count a call bound.

    S144-Q-429: True when VARIABLES hold a known count (_FUNC_ALL_COUNT,
    S144-Q-368, tagged or not) below NAME; False with no count or an
    unknown one (a position past the last word then reads empty, as
    `${N}` does). Pure.
    """
    count = variables.get(_FUNC_ALL_COUNT)
    if not isinstance(count, str) or _UNSET in count:
        return False
    count = count.replace(_OWN_MARK, "")
    return count.isdigit() and int(name) > int(count)


def _default_hint(command: str) -> bool:
    """Return whether COMMAND holds a _DEFAULT_REF form (S144-Q-429).

    Only such a command reads differently under _DEFAULT_EXPAND. Pure.
    S144-Q-449: or a `${@:-WORD}` / `${@-WORD}` (`*` too) head
    (_FUNC_ALL_DEFAULT_HINT), which _func_all_text reads under the mode.
    """
    return (_DEFAULT_HINT.search(command) is not None
            or _FUNC_ALL_DEFAULT_HINT.search(command) is not None)


def _indirect_value(sub: Callable[[re.Match], str], pattern: re.Pattern,
                    variables: dict, name: str) -> str:
    """Return what bash expands `${!NAME}` to, as SUB reads a reference.

    S144-Q-385, each case measured with Git Bash 5.2.37: a NAME that is a
    `declare -n` reference expands to the name its chain ends at
    (`declare -n D=C; ${!D}` runs `C`); otherwise NAME's value (read
    through its references) must be a variable name, and the expansion is
    the one `${VALUE}` reads (SUB, so a reference VALUE is read through
    and a held PowerShell array as SUB reads one). Anything else (unset,
    empty, a digit, `C:-x`, `C[0]`, a circular chain) is _UNSET, as an
    unknown `$NAME` is. PATTERN is the _var_ref pattern SUB reads.
    """
    if name in dict(variables.get(_NAMEREF, ())):
        target = _nameref(variables, name)
        return target or _UNSET
    value = _nameref_get(variables, name)
    if not isinstance(value, str) or not _BASH_NAME.fullmatch(value):
        return _UNSET
    return sub(pattern.match("${" + value + "}"))


# S144-Q-284: text in which a word-start `#` may not be a comment to both
# bash and PowerShell, or whose quoting this flat reader does not model,
# so _comment_free reads it unchanged (measured with GNU bash 5.2): an
# escape (`\ #x` is one word; `$'a\' # x'` one string), a carriage return
# (bash reads it as a word character), a heredoc (its body pairs no
# quotes), arithmetic (`(( 1 # 2 ))`, `$[ ]`, a `[ ]` subscript) and
# `${ }` (no comment inside them), a backtick, a PowerShell block
# comment, here-string or stop-parsing token.
_COMMENT_UNREAD = re.compile(r"[\\`\r\[]|<<|<#|@[\"']|\(\(|\$\{|--%")
# S144-Q-284: the characters after which _comment_free reads a `#` as a
# comment: _COMMENT_AFTER less `\r` (refused above) and `)`. After the
# close of a substitution a `#` is inside the word (bash runs both in
# `echo $(echo a)#$(echo b)` and `echo <(true)#x` is one word), so only a
# reading that knows which `(` a `)` closes may cut there.
_COMMENT_START = frozenset(" \t\n;&|(")


def _comment_free(command):
    """S144-Q-284: COMMAND with each `#` comment removed, up to (not
    including) its line end, or COMMAND itself when it has none or holds
    text _COMMENT_UNREAD names, a `$(` inside double quotes (a new quoting
    context), or a quote that does not close.

    A `#` outside quotes that starts the text or follows a _COMMENT_START
    character opens a comment in bash and PowerShell alike, and nothing
    after it on its line runs: `echo a # git -C <rc> commit -n` runs no
    commit, yet the walk read the comment as words and counted it. Only
    the outermost _has_bypass / _bypass_targets call reads this text, so
    every command without such a comment keeps its answer exactly. A
    launcher script's own comment (`bash -c 'echo a # git ...'`) is not
    read: it stays counted (fail closed)."""
    if "#" not in command or _COMMENT_UNREAD.search(command):
        return command
    out, quote, cut = [], None, False
    i, size = 0, len(command)
    while i < size:
        char = command[i]
        if quote is not None:
            if quote == '"' and command.startswith("$(", i):
                return command
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "#" and (i == 0 or command[i - 1] in _COMMENT_START):
            end = command.find("\n", i)
            i = size if end < 0 else end
            cut = True
            continue
        out.append(char)
        i += 1
    if quote is not None or not cut:
        return command
    return "".join(out)


def _has_bypass(command, depth=0, extra=True, expand=True, late=True,
                seed=()):
    """True when COMMAND runs a hook-bypassing git statement (RM-698): the
    old whole-command rule, or a launcher script that passes this test, or
    (S144-Q-127, unless EXTRA is False) a statement _git_words_bypass flags.
    The old rule runs FIRST and alone decides a True, so this can never count
    less than it did: a raw-text precheck in front of it lost `git -c
    core.hooksPath""=x`, which only matches once the quotes are stripped.

    S144-Q-157 (EXTRA and EXPAND only): each reading's assignments are
    recorded (_assigned) and a statement whose words change under _expand
    is walked again on the expanded words (`F=-n; git commit $F`). The raw
    walk is unchanged and runs exactly when it did, so this only adds. A
    launcher script is walked with no variables: a child shell does not
    see the parent's unexported assignments (`bash -c '... $F'`).

    S144-Q-163: each (COMMAND, DEPTH, EXTRA, EXPAND) is walked once per
    top-level call (_memo_scope); the walk is a pure function of the four,
    so a repeat (a nested launcher's script, named by the raw walk and the
    held walk at every level) returns what the walk would.

    S144-Q-261 (a): LATE (the default) reads each statement's own words
    with _git_words_bypass(late=True), so `sudo -u git git commit -n` is
    counted; LATE=False is the first-word walk _bypass_targets places by.
    The held reading and the env -S split keep the first word either way,
    so the LATE walk counts every command the first-word walk counts.

    S144-Q-269: SEED (a tuple of a walk's variable items, _seed) starts
    each reading's variables; only a statement body's walk passes one
    (_seeded_bodies_bypass), since a substitution runs in the same shell.
    A launcher script is still walked with none.

    S144-Q-284: at DEPTH 0 with no SEED (the whole command, never a
    launcher script or a statement body) the walk reads COMMAND with its
    `#` comments removed (_comment_free); a command without one is read
    as it was. A count REMOVAL, under the s144 queue cycle 396 ruling
    (scoped, only where the shell provably runs nothing).

    S144-Q-312: at DEPTH 0 with no SEED the walk is first run with the
    `>|` reading off (_CLOBBER_SPLIT False: the answer before S144-Q-312
    exactly), and only a COMMAND holding `>|` that it does not count is
    walked again with it on (_has_bypass_clobber), so it only adds.

    S144-Q-328: around that, at DEPTH 0 with no SEED the walk is first
    run with the lower-case git-word prechecks (_GIT_WORD_ANY_CASE False:
    the answer before S144-Q-328 exactly), and only a COMMAND
    _git_case_hint names that it does not count is walked again with the
    any-case prechecks on (_has_bypass_git_case), so it only adds.

    S144-Q-329: around that, at DEPTH 0 with no SEED the walk is first
    run with the scoped PowerShell reading off (_PS_SCOPED_ASSIGN False:
    the answer before S144-Q-329 exactly), and only a COMMAND
    _PS_SCOPED_HINT names that it does not count is walked again with it
    on (_has_bypass_ps_scoped), so it only adds.

    S144-Q-331: around that, at DEPTH 0 with no SEED the walk is first
    run with the function-body `local` reading off (_LOCAL_ASSIGN False:
    the answer before S144-Q-331 exactly), and only a COMMAND _local_hint
    names that it does not count is walked again with it on
    (_has_bypass_local), so it only adds.

    S144-Q-330: around that, at DEPTH 0 with no SEED the walk is first
    run with the function-call replay off (_FUNC_CALL False: the answer
    before S144-Q-330 exactly), and only a COMMAND _func_call_hint names
    that it does not count is walked again with it on
    (_has_bypass_func_call), so it only adds.

    S144-Q-332: around that, at DEPTH 0 with no SEED the walk is first
    run with a substituted value held as written (_SUB_VALUE False: the
    answer before S144-Q-332 exactly), and only a COMMAND _sub_value_hint
    names that it does not count is walked again with the value held
    unknown (_has_bypass_sub_value), so it only adds.

    S144-Q-334: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run without the here-document head-line reading
    (_HEREDOC_LINE False: the answer before S144-Q-334 exactly), and only
    a COMMAND _HEREDOC_LINE_HINT names that it does not count is walked
    again with it (_has_bypass_heredoc), so it only adds.

    S144-Q-338: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run refusing a declaration's `c` letter
    (_DECLARE_CAPCASE False: the answer before S144-Q-338 exactly), and
    only a COMMAND _declare_capcase_hint names that it does not count is
    walked again taking it (_has_bypass_capcase), so it only adds.

    S144-Q-339: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run without the scoped PowerShell function-body
    reading (_FUNC_PS_SCOPED False: the answer before S144-Q-339 exactly),
    and only a COMMAND _func_ps_scoped_hint names that it does not count
    is walked again with it (_has_bypass_ps_func), so it only adds.

    S144-Q-340: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run without the subshell function-body reading
    (_FUNC_SUBSHELL False: the answer before S144-Q-340 exactly), and
    only a COMMAND _func_subshell_hint names that it does not count is
    walked again with it (_has_bypass_func_sub), so it only adds.

    S144-Q-341: inside every walk, under _FUNC_HEAD_CMD, a statement's
    text past a function head is also read as a held command
    (_func_head_held), one more reading inside the walk's own OR, so it
    only adds and needs no layer here.

    S144-Q-342: likewise, under _FUNC_CALL_BODY, a call's body is also
    walked with the walk's values at the call (_func_call_read), one more
    walk inside the walk's own OR.

    S144-Q-351: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run closing a function body only at a
    statement-leading `}` (_FUNC_PS_CLOSE False: the answer before
    S144-Q-351 exactly), and only a COMMAND _func_ps_close_hint names that
    it does not count is walked again closing one at a trailing `}` too
    (_has_bypass_ps_close), so it only adds.

    S144-Q-352: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run without the brace-head function reading
    (_FUNC_PS_BRACE False: the answer before S144-Q-352 exactly), and
    only a COMMAND _func_ps_brace_hint names that it does not count is
    walked again with it (_has_bypass_ps_brace), so it only adds.

    S144-Q-353: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run without the PowerShell list and chain
    assignment reading (_PS_MULTI_ASSIGN False: the answer before
    S144-Q-353 exactly), and only a COMMAND _ps_multi_hint names that it
    does not count is walked again with it (_has_bypass_ps_multi), so it
    only adds.

    S144-Q-354: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run without the reading past a plain `(` behind a
    function head (_FUNC_PAREN False: the answer before S144-Q-354
    exactly), and only a COMMAND _func_paren_hint names that it does not
    count is walked again with it (_has_bypass_func_paren), so it only
    adds.

    S144-Q-357 (b): inside every walk, under _FUNC_CALL_PREFIX, a call's
    body is also walked behind the call's prefix assignments
    (_func_call_read), one more walk inside the walk's own OR, so it only
    adds and needs no layer here.

    S144-Q-357 (a): around that, the OUTERMOST layer: at DEPTH 0 with no
    SEED the walk is first run without the subshell-body call reading
    (_FUNC_CALL_SUB False: the answer before S144-Q-357 (a) exactly), and
    only a COMMAND _func_call_sub_hint names that it does not count is
    walked again with it (_has_bypass_call_sub), so it only adds.

    S144-Q-357 (c): inside every walk, under _FUNC_PAREN_CALL, the body of
    a function called inside `( ... )` is also walked (_func_call_read),
    one more walk inside the walk's own OR, so it only adds and needs no
    layer here.

    S144-Q-361: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run binding no call's words to positions
    (_FUNC_CALL_ARGS False: the answer before S144-Q-361 exactly), and
    only a COMMAND _func_args_hint names that it does not count is
    walked again binding them (_has_bypass_func_args), so it only adds.

    S144-Q-362: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run without the eval-text reading (_EVAL_TEXT
    False: the answer before S144-Q-362 exactly), and only a COMMAND
    _eval_text_hint names that it does not count is walked again with it
    (_has_bypass_eval_text), so it only adds.

    S144-Q-363: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run keeping every double-quoted empty reference
    (_PS_EMPTY_ARG False: the answer before S144-Q-363 exactly), and only
    a COMMAND _ps_empty_arg_hint names that it does not count is walked
    again dropping the ones PowerShell 5.1 drops (_has_bypass_ps_empty),
    so it only adds.

    S144-Q-367: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run holding every `$(REF)` unknown (_PS_SUB_REF
    False: the answer before S144-Q-367 exactly), and only a COMMAND
    _ps_sub_ref_hint names that it does not count is walked again reading
    each as its reference (_has_bypass_ps_sub_ref), so it only adds.

    S144-Q-368: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run reading no `$@` / `$*` as a call's words
    (_FUNC_CALL_ALL False: the answer before S144-Q-368 exactly), and
    only a COMMAND _func_all_hint names that it does not count is walked
    again reading them (_has_bypass_call_all), so it only adds.

    S144-Q-369: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run looking every call up by its exact spelling
    (_FUNC_PS_CASE False: the answer before S144-Q-369 exactly), and only
    a COMMAND _func_ps_case_hint names that it does not count is walked
    again looking a call up in any case among the keyword-headed
    functions (_has_bypass_ps_case), so it only adds.

    S144-Q-370: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run reading no scoped target behind a brace head
    inside a PowerShell function body (_FUNC_PS_BODY_BRACE False: the
    answer before S144-Q-370 exactly), and only a COMMAND
    _func_ps_body_brace_hint names that it does not count is walked again
    reading them (_has_bypass_ps_body_brace), so it only adds.

    S144-Q-371: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run holding no PowerShell array (_PS_ARRAY_VALUE
    False: the answer before S144-Q-371 exactly), and only a COMMAND
    _ps_array_hint names that it does not count is walked again holding
    them (_has_bypass_ps_array), so it only adds.

    S144-Q-372: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run reading nothing past a plain `(` behind a
    keyword head (_KEYWORD_PAREN False: the answer before S144-Q-372
    exactly), and only a COMMAND _keyword_paren_hint names that it does
    not count is walked again reading it (_has_bypass_keyword_paren), so
    it only adds.

    S144-Q-373: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run reading no `local` in a split substitution body
    inside a function body (_SUB_LOCAL False: the answer before
    S144-Q-373 exactly), and only a COMMAND _sub_local_hint names that it
    does not count is walked again reading it (_has_bypass_sub_local), so
    it only adds.

    S144-Q-376: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run handing a substitution body no subshell body
    (_FUNC_SUB_SDEFS False: the answer before S144-Q-376 exactly), and
    only a COMMAND _func_sub_sdefs_hint names that it does not count is
    walked again handing them on (_has_bypass_func_sub_sdefs), so it only
    adds.

    S144-Q-377: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run dropping no case arm in front of a `(`
    (_PAREN_CASE_ARM False: the answer before S144-Q-377 exactly), and
    only a COMMAND _paren_case_arm_hint names that it does not count is
    walked again dropping them (_has_bypass_paren_case_arm), so it only
    adds.

    S144-Q-381: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run reading a split substitution's pieces as the
    caller's (_SPLIT_SUBSHELL False: the answer before S144-Q-381
    exactly), and only a COMMAND _split_subshell_hint names that it does
    not count is walked again keeping them in its subshell
    (_has_bypass_split_subshell), so it only adds.

    S144-Q-382: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run reading no `shift` in a function body
    (_FUNC_CALL_SHIFT False: the answer before S144-Q-382 exactly), and
    only a COMMAND _func_shift_hint names that it does not count is
    walked again reading them (_has_bypass_call_shift), so it only
    adds.

    S144-Q-383: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run reading no `local` in a called body's text
    (_FUNC_CALL_LOCAL False: the answer before S144-Q-383 exactly), and
    only a COMMAND _func_call_local_hint names that it does not count is
    walked again reading them (_has_bypass_call_local), so it only
    adds.

    S144-Q-384: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run reading a call's words as before
    (_FUNC_CALL_WORDS False: the answer before S144-Q-384 exactly), and
    only a COMMAND _func_call_words_hint names that it does not count is
    walked again reading them as bash does (_has_bypass_call_words), so
    it only adds.

    S144-Q-385: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run reading no `${!NAME}` (_INDIRECT_EXPAND False:
    the answer before S144-Q-385 exactly), and only a COMMAND
    _indirect_hint names that it does not count is walked again reading
    them (_has_bypass_indirect), so it only adds.

    S144-Q-424: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run reading a `$'...'` span's control escape as before
    (_ANSI_C_CTRL False: the answer before S144-Q-424 exactly), and only
    a COMMAND _ansi_c_ctrl_hint names that it does not count is walked
    again reading it as bash does (_has_bypass_ansi_c_ctrl), so it only
    adds.

    S144-Q-425: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run splitting a call's words with _TOKEN
    (_CALL_ARGS_SPLIT False: the answer before S144-Q-425 exactly), and
    only a COMMAND _call_args_split_hint names that it does not count is
    walked again splitting them as bash does (_has_bypass_call_args_split),
    so it only adds.

    S144-Q-426: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run replacing a body's call by its callee's text
    (_FUNC_CALL_NESTED False: the answer before S144-Q-426 exactly), and
    only a COMMAND _func_call_nested_hint names that it does not count is
    walked again keeping such a call (_has_bypass_func_call_nested), so it
    only adds.

    S144-Q-429: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run reading no `${NAME:-WORD}` / `${NAME-WORD}`
    (_DEFAULT_EXPAND False: the answer before S144-Q-429 exactly), and
    only a COMMAND _default_hint names that it does not count is walked
    again reading them (_has_bypass_default), so it only adds.

    S144-Q-428: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run recording no body's redefinition of its own
    name (_FUNC_SELF_REDEF False: the answer before S144-Q-428 exactly),
    and only a COMMAND _func_self_redef_hint names that it does not count
    is walked again recording them (_has_bypass_self_redef), so it only
    adds.

    S144-Q-427: around that, the OUTERMOST layer: at DEPTH 0 with no SEED
    the walk is first run reading a call word's `${NAME}` as a brace
    (_FUNC_ARGS_PARAM False: the answer before S144-Q-427 exactly), and
    only a COMMAND _func_args_param_hint names that it does not count is
    walked again reading it as the expansion (_has_bypass_func_args_param),
    so it only adds."""
    if depth == 0 and not seed:
        command = _comment_free(command)
        if _FUNC_ARGS_PARAM.get() is True:
            return _memo_scope(functools.partial(
                _has_bypass_func_args_param, extra=extra, expand=expand,
                late=late), command)
        return _has_bypass_func_args_param_walk(command, extra=extra,
                                                expand=expand, late=late)
    return _memo_scope(_memo_has_bypass, command, depth, extra, expand, late,
                       seed)


def _has_bypass_func_args_param(command: str, *, extra: bool, expand: bool,
                                late: bool) -> bool:
    """Return the walk without the S144-Q-427 call-word reading, or with it."""
    # S144-Q-427: the top-level walk with _FUNC_ARGS_PARAM False (the
    # answer before S144-Q-427 exactly) OR, for a COMMAND
    # _func_args_param_hint names, the walk with it. Inside a memo scope.
    token = _FUNC_ARGS_PARAM.set(False)
    try:
        found = _has_bypass_func_args_param_walk(command, extra=extra,
                                                 expand=expand, late=late)
    finally:
        _FUNC_ARGS_PARAM.reset(token)
    if found or not _func_args_param_hint(command):
        return found
    return _has_bypass_func_args_param_walk(command, extra=extra,
                                            expand=expand, late=late)


def _has_bypass_func_args_param_walk(command: str, *, extra: bool,
                                     expand: bool, late: bool) -> bool:
    """Return the top-level walk under the _FUNC_ARGS_PARAM mode."""
    # S144-Q-427: COMMAND has its comments removed; S144-Q-428 is the
    # layer inside it.
    if _FUNC_SELF_REDEF.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_self_redef, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_self_redef_walk(command, extra=extra,
                                       expand=expand, late=late)


def _has_bypass_self_redef(command: str, *, extra: bool, expand: bool,
                           late: bool) -> bool:
    """Return the walk without the S144-Q-428 redefinition, or with it."""
    # S144-Q-428: the top-level walk with _FUNC_SELF_REDEF False (the
    # answer before S144-Q-428 exactly) OR, for a COMMAND
    # _func_self_redef_hint names, the walk with it. Inside a memo scope.
    token = _FUNC_SELF_REDEF.set(False)
    try:
        found = _has_bypass_self_redef_walk(command, extra=extra,
                                            expand=expand, late=late)
    finally:
        _FUNC_SELF_REDEF.reset(token)
    if found or not _func_self_redef_hint(command):
        return found
    return _has_bypass_self_redef_walk(command, extra=extra, expand=expand,
                                       late=late)


def _has_bypass_self_redef_walk(command: str, *, extra: bool, expand: bool,
                                late: bool) -> bool:
    """Return the top-level walk under the _FUNC_SELF_REDEF mode."""
    # S144-Q-428: COMMAND has its comments removed; S144-Q-429 is the
    # layer inside it.
    if _DEFAULT_EXPAND.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_default, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_default_walk(command, extra=extra,
                                    expand=expand, late=late)


def _has_bypass_default(command: str, *, extra: bool, expand: bool,
                        late: bool) -> bool:
    """Return the walk without the S144-Q-429 default reading, or with it."""
    # S144-Q-429: the top-level walk with _DEFAULT_EXPAND False (the
    # answer before S144-Q-429 exactly) OR, for a COMMAND _default_hint
    # names, the walk with it. Inside a memo scope.
    token = _DEFAULT_EXPAND.set(False)
    try:
        found = _has_bypass_default_walk(command, extra=extra,
                                         expand=expand, late=late)
    finally:
        _DEFAULT_EXPAND.reset(token)
    if found or not _default_hint(command):
        return found
    return _has_bypass_default_walk(command, extra=extra, expand=expand,
                                    late=late)


def _has_bypass_default_walk(command: str, *, extra: bool, expand: bool,
                             late: bool) -> bool:
    """Return the top-level walk under the _DEFAULT_EXPAND mode."""
    # S144-Q-429: COMMAND has its comments removed; S144-Q-426 is the
    # layer inside it.
    if _FUNC_CALL_NESTED.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_func_call_nested, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_func_call_nested_walk(command, extra=extra,
                                             expand=expand, late=late)


def _has_bypass_func_call_nested(command: str, *, extra: bool, expand: bool,
                                 late: bool) -> bool:
    """Return the walk without the S144-Q-426 kept call, or with it."""
    # S144-Q-426: the top-level walk with _FUNC_CALL_NESTED False (the
    # answer before S144-Q-426 exactly) OR, for a COMMAND
    # _func_call_nested_hint names, the walk with it. Inside a memo scope.
    token = _FUNC_CALL_NESTED.set(False)
    try:
        found = _has_bypass_func_call_nested_walk(command, extra=extra,
                                                  expand=expand, late=late)
    finally:
        _FUNC_CALL_NESTED.reset(token)
    if found or not _func_call_nested_hint(command):
        return found
    return _has_bypass_func_call_nested_walk(command, extra=extra,
                                             expand=expand, late=late)


def _has_bypass_func_call_nested_walk(command: str, *, extra: bool,
                                      expand: bool, late: bool) -> bool:
    """Return the top-level walk under the _FUNC_CALL_NESTED mode."""
    # S144-Q-426: COMMAND has its comments removed; S144-Q-425 is the
    # layer inside it.
    if _CALL_ARGS_SPLIT.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_call_args_split, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_call_args_split_walk(command, extra=extra,
                                            expand=expand, late=late)


def _has_bypass_call_args_split(command: str, *, extra: bool, expand: bool,
                                late: bool) -> bool:
    """Return the walk without the S144-Q-425 word split, or with it."""
    # S144-Q-425: the top-level walk with _CALL_ARGS_SPLIT False (the
    # answer before S144-Q-425 exactly) OR, for a COMMAND
    # _call_args_split_hint names, the walk with it. Inside a memo scope.
    token = _CALL_ARGS_SPLIT.set(False)
    try:
        found = _has_bypass_call_args_split_walk(command, extra=extra,
                                                 expand=expand, late=late)
    finally:
        _CALL_ARGS_SPLIT.reset(token)
    if found or not _call_args_split_hint(command):
        return found
    return _has_bypass_call_args_split_walk(command, extra=extra,
                                            expand=expand, late=late)


def _has_bypass_call_args_split_walk(command: str, *, extra: bool,
                                     expand: bool, late: bool) -> bool:
    """Return the top-level walk under the _CALL_ARGS_SPLIT mode."""
    # S144-Q-425: COMMAND has its comments removed; S144-Q-424 is the
    # layer inside it.
    if _ANSI_C_CTRL.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_ansi_c_ctrl, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_ansi_c_ctrl_walk(command, extra=extra,
                                        expand=expand, late=late)


def _has_bypass_ansi_c_ctrl(command: str, *, extra: bool, expand: bool,
                            late: bool) -> bool:
    """Return the walk without the S144-Q-424 span reading, or with it."""
    # S144-Q-424: the top-level walk with _ANSI_C_CTRL False (the answer
    # before S144-Q-424 exactly) OR, for a COMMAND _ansi_c_ctrl_hint
    # names, the walk with it. Inside a memo scope.
    token = _ANSI_C_CTRL.set(False)
    try:
        found = _has_bypass_ansi_c_ctrl_walk(command, extra=extra,
                                             expand=expand, late=late)
    finally:
        _ANSI_C_CTRL.reset(token)
    if found or not _ansi_c_ctrl_hint(command):
        return found
    return _has_bypass_ansi_c_ctrl_walk(command, extra=extra, expand=expand,
                                        late=late)


def _has_bypass_ansi_c_ctrl_walk(command: str, *, extra: bool, expand: bool,
                                 late: bool) -> bool:
    """Return the top-level walk under the _ANSI_C_CTRL mode."""
    # S144-Q-424: COMMAND has its comments removed; S144-Q-385 is the
    # layer inside it.
    if _INDIRECT_EXPAND.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_indirect, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_indirect_walk(command, extra=extra,
                                     expand=expand, late=late)


def _has_bypass_indirect(command: str, *, extra: bool, expand: bool,
                         late: bool) -> bool:
    """Return the walk without the `${!NAME}` reading, or with it."""
    # S144-Q-385: the top-level walk with _INDIRECT_EXPAND False (the
    # answer before S144-Q-385 exactly) OR, for a COMMAND _indirect_hint
    # names, the walk with it. Inside a memo scope.
    token = _INDIRECT_EXPAND.set(False)
    try:
        found = _has_bypass_indirect_walk(command, extra=extra,
                                          expand=expand, late=late)
    finally:
        _INDIRECT_EXPAND.reset(token)
    if found or not _indirect_hint(command):
        return found
    return _has_bypass_indirect_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_indirect_walk(command: str, *, extra: bool, expand: bool,
                              late: bool) -> bool:
    """Return the top-level walk under the _INDIRECT_EXPAND mode."""
    # S144-Q-385: COMMAND has its comments removed; S144-Q-384 is the
    # layer inside it.
    if _FUNC_CALL_WORDS.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_call_words, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_call_words_walk(command, extra=extra,
                                       expand=expand, late=late)


def _has_bypass_call_words(command: str, *, extra: bool, expand: bool,
                           late: bool) -> bool:
    """Return the walk without the call-word reading, or with it."""
    # S144-Q-384: the top-level walk with _FUNC_CALL_WORDS False (the
    # answer before S144-Q-384 exactly) OR, for a COMMAND
    # _func_call_words_hint names, the walk with it. Inside a memo scope.
    token = _FUNC_CALL_WORDS.set(False)
    try:
        found = _has_bypass_call_words_walk(command, extra=extra,
                                            expand=expand, late=late)
    finally:
        _FUNC_CALL_WORDS.reset(token)
    if found or not _func_call_words_hint(command):
        return found
    return _has_bypass_call_words_walk(command, extra=extra, expand=expand,
                                       late=late)


def _has_bypass_call_words_walk(command: str, *, extra: bool, expand: bool,
                                late: bool) -> bool:
    """Return the top-level walk under the _FUNC_CALL_WORDS mode."""
    # S144-Q-384: COMMAND has its comments removed; S144-Q-383 is the
    # layer inside it.
    if _FUNC_CALL_LOCAL.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_call_local, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_call_local_walk(command, extra=extra,
                                       expand=expand, late=late)


def _has_bypass_call_local(command: str, *, extra: bool, expand: bool,
                           late: bool) -> bool:
    """Return the walk without the called-body `local` reading, or with it."""
    # S144-Q-383: the top-level walk with _FUNC_CALL_LOCAL False (the
    # answer before S144-Q-383 exactly) OR, for a COMMAND
    # _func_call_local_hint names, the walk with it. Inside a memo scope.
    token = _FUNC_CALL_LOCAL.set(False)
    try:
        found = _has_bypass_call_local_walk(command, extra=extra,
                                            expand=expand, late=late)
    finally:
        _FUNC_CALL_LOCAL.reset(token)
    if found or not _func_call_local_hint(command):
        return found
    return _has_bypass_call_local_walk(command, extra=extra, expand=expand,
                                       late=late)


def _has_bypass_call_local_walk(command: str, *, extra: bool, expand: bool,
                                late: bool) -> bool:
    """Return the top-level walk under the _FUNC_CALL_LOCAL mode."""
    # S144-Q-383: COMMAND has its comments removed; S144-Q-382 is the
    # layer inside it.
    if _FUNC_CALL_SHIFT.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_call_shift, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_call_shift_walk(command, extra=extra,
                                       expand=expand, late=late)


def _has_bypass_call_shift(command: str, *, extra: bool, expand: bool,
                           late: bool) -> bool:
    """Return the walk without the `shift` reading, or with it."""
    # S144-Q-382: the top-level walk with _FUNC_CALL_SHIFT False (the
    # answer before S144-Q-382 exactly) OR, for a COMMAND
    # _func_shift_hint names, the walk with it. Inside a memo scope.
    token = _FUNC_CALL_SHIFT.set(False)
    try:
        found = _has_bypass_call_shift_walk(command, extra=extra,
                                            expand=expand, late=late)
    finally:
        _FUNC_CALL_SHIFT.reset(token)
    if found or not _func_shift_hint(command):
        return found
    return _has_bypass_call_shift_walk(command, extra=extra, expand=expand,
                                       late=late)


def _has_bypass_call_shift_walk(command: str, *, extra: bool, expand: bool,
                                late: bool) -> bool:
    """Return the top-level walk under the _FUNC_CALL_SHIFT mode."""
    # S144-Q-382: COMMAND has its comments removed; S144-Q-381 is the
    # layer inside it.
    if _SPLIT_SUBSHELL.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_split_subshell, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_split_subshell_walk(command, extra=extra,
                                           expand=expand, late=late)


def _has_bypass_split_subshell(command: str, *, extra: bool,
                                  expand: bool, late: bool) -> bool:
    """Return the walk without the subshell reading, or with it."""
    # S144-Q-381: the top-level walk with _SPLIT_SUBSHELL False (the
    # answer before S144-Q-381 exactly) OR, for a COMMAND
    # _split_subshell_hint names, the walk with it. Inside a memo scope.
    token = _SPLIT_SUBSHELL.set(False)
    try:
        found = _has_bypass_split_subshell_walk(command, extra=extra,
                                                   expand=expand, late=late)
    finally:
        _SPLIT_SUBSHELL.reset(token)
    if found or not _split_subshell_hint(command):
        return found
    return _has_bypass_split_subshell_walk(command, extra=extra,
                                              expand=expand, late=late)


def _has_bypass_split_subshell_walk(command: str, *, extra: bool,
                                       expand: bool, late: bool) -> bool:
    """Return the top-level walk under the _SPLIT_SUBSHELL mode."""
    # S144-Q-381: COMMAND has its comments removed; S144-Q-377 is the
    # layer inside it.
    if _PAREN_CASE_ARM.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_paren_case_arm, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_paren_case_arm_walk(command, extra=extra,
                                           expand=expand, late=late)


def _has_bypass_paren_case_arm(command: str, *, extra: bool, expand: bool,
                               late: bool) -> bool:
    """Return the walk without the case-arm reading, or with it."""
    # S144-Q-377: the top-level walk with _PAREN_CASE_ARM False (the
    # answer before S144-Q-377 exactly) OR, for a COMMAND
    # _paren_case_arm_hint names, the walk with it. Inside a memo scope.
    token = _PAREN_CASE_ARM.set(False)
    try:
        found = _has_bypass_paren_case_arm_walk(command, extra=extra,
                                                expand=expand, late=late)
    finally:
        _PAREN_CASE_ARM.reset(token)
    if found or not _paren_case_arm_hint(command):
        return found
    return _has_bypass_paren_case_arm_walk(command, extra=extra,
                                           expand=expand, late=late)


def _has_bypass_paren_case_arm_walk(command: str, *, extra: bool,
                                    expand: bool, late: bool) -> bool:
    """Return the top-level walk under the _PAREN_CASE_ARM mode."""
    # S144-Q-377: COMMAND has its comments removed; S144-Q-376 is the
    # layer inside it.
    if _FUNC_SUB_SDEFS.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_func_sub_sdefs, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_func_sub_sdefs_walk(command, extra=extra,
                                           expand=expand, late=late)


def _has_bypass_func_sub_sdefs(command: str, *, extra: bool, expand: bool,
                               late: bool) -> bool:
    """Return the walk without the subshell hand-off, or with it."""
    # S144-Q-376: the top-level walk with _FUNC_SUB_SDEFS False (the
    # answer before S144-Q-376 exactly) OR, for a COMMAND
    # _func_sub_sdefs_hint names, the walk with it. Inside a memo scope.
    token = _FUNC_SUB_SDEFS.set(False)
    try:
        found = _has_bypass_func_sub_sdefs_walk(command, extra=extra,
                                                expand=expand, late=late)
    finally:
        _FUNC_SUB_SDEFS.reset(token)
    # S144-Q-426: or a call kept in a body to a subshell body.
    if found or not (_func_sub_sdefs_hint(command)
                     or _func_nested_sdefs_hint(command)):
        return found
    return _has_bypass_func_sub_sdefs_walk(command, extra=extra,
                                           expand=expand, late=late)


def _has_bypass_func_sub_sdefs_walk(command: str, *, extra: bool,
                                    expand: bool, late: bool) -> bool:
    """Return the top-level walk under the _FUNC_SUB_SDEFS mode."""
    # S144-Q-376: COMMAND has its comments removed; S144-Q-373 is the
    # layer inside it.
    if _SUB_LOCAL.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_sub_local, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_sub_local_walk(command, extra=extra,
                                      expand=expand, late=late)


def _has_bypass_sub_local(command: str, *, extra: bool, expand: bool,
                          late: bool) -> bool:
    """Return the walk without the substitution `local` reading, or with it."""
    # S144-Q-373: the top-level walk with _SUB_LOCAL False (the answer
    # before S144-Q-373 exactly) OR, for a COMMAND _sub_local_hint names,
    # the walk with it. Inside a memo scope.
    token = _SUB_LOCAL.set(False)
    try:
        found = _has_bypass_sub_local_walk(command, extra=extra,
                                           expand=expand, late=late)
    finally:
        _SUB_LOCAL.reset(token)
    if found or not _sub_local_hint(command):
        return found
    return _has_bypass_sub_local_walk(command, extra=extra, expand=expand,
                                      late=late)


def _has_bypass_sub_local_walk(command: str, *, extra: bool, expand: bool,
                               late: bool) -> bool:
    """Return the top-level walk under the _SUB_LOCAL mode."""
    # S144-Q-373: COMMAND has its comments removed; S144-Q-372 is the
    # layer inside it.
    if _KEYWORD_PAREN.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_keyword_paren, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_keyword_paren_walk(command, extra=extra,
                                          expand=expand, late=late)


def _has_bypass_keyword_paren(command: str, *, extra: bool, expand: bool,
                              late: bool) -> bool:
    """Return the walk without the keyword `(` reading, or with it."""
    # S144-Q-372: the top-level walk with _KEYWORD_PAREN False (the answer
    # before S144-Q-372 exactly) OR, for a COMMAND _keyword_paren_hint
    # names, the walk with it. Inside a memo scope.
    token = _KEYWORD_PAREN.set(False)
    try:
        found = _has_bypass_keyword_paren_walk(command, extra=extra,
                                               expand=expand, late=late)
    finally:
        _KEYWORD_PAREN.reset(token)
    if found or not _keyword_paren_hint(command):
        return found
    return _has_bypass_keyword_paren_walk(command, extra=extra,
                                          expand=expand, late=late)


def _has_bypass_keyword_paren_walk(command: str, *, extra: bool,
                                   expand: bool, late: bool) -> bool:
    """Return the top-level walk under the _KEYWORD_PAREN mode."""
    # S144-Q-372: COMMAND has its comments removed; S144-Q-371 is the
    # layer inside it.
    if _PS_ARRAY_VALUE.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_ps_array, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_ps_array_walk(command, extra=extra,
                                     expand=expand, late=late)


def _has_bypass_ps_array(command: str, *, extra: bool, expand: bool,
                         late: bool) -> bool:
    """Return the walk holding no PowerShell array, or holding them."""
    # S144-Q-371: the top-level walk with _PS_ARRAY_VALUE False (the
    # answer before S144-Q-371 exactly) OR, for a COMMAND _ps_array_hint
    # names, the walk with it. Inside a memo scope.
    token = _PS_ARRAY_VALUE.set(False)
    try:
        found = _has_bypass_ps_array_walk(command, extra=extra,
                                          expand=expand, late=late)
    finally:
        _PS_ARRAY_VALUE.reset(token)
    if found or not _ps_array_hint(command):
        return found
    return _has_bypass_ps_array_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_ps_array_walk(command: str, *, extra: bool, expand: bool,
                              late: bool) -> bool:
    """Return the top-level walk under the _PS_ARRAY_VALUE mode."""
    # S144-Q-371: COMMAND has its comments removed; S144-Q-370 is the
    # layer inside it.
    if _FUNC_PS_BODY_BRACE.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_ps_body_brace, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_ps_body_brace_walk(command, extra=extra,
                                          expand=expand, late=late)


def _has_bypass_ps_body_brace(command: str, *, extra: bool, expand: bool,
                              late: bool) -> bool:
    """Return the walk without the body brace-head reading, or with it."""
    # S144-Q-370: the top-level walk with _FUNC_PS_BODY_BRACE False (the
    # answer before S144-Q-370 exactly) OR, for a COMMAND
    # _func_ps_body_brace_hint names, the walk with it. Inside a memo
    # scope.
    token = _FUNC_PS_BODY_BRACE.set(False)
    try:
        found = _has_bypass_ps_body_brace_walk(command, extra=extra,
                                               expand=expand, late=late)
    finally:
        _FUNC_PS_BODY_BRACE.reset(token)
    if found or not _func_ps_body_brace_hint(command):
        return found
    return _has_bypass_ps_body_brace_walk(command, extra=extra,
                                          expand=expand, late=late)


def _has_bypass_ps_body_brace_walk(command: str, *, extra: bool,
                                   expand: bool, late: bool) -> bool:
    """Return the top-level walk under the _FUNC_PS_BODY_BRACE mode."""
    # S144-Q-370: COMMAND has its comments removed; S144-Q-369 is the
    # layer inside it.
    if _FUNC_PS_CASE.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_ps_case, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_ps_case_walk(command, extra=extra, expand=expand,
                                    late=late)


def _has_bypass_ps_case(command: str, *, extra: bool, expand: bool,
                        late: bool) -> bool:
    """Return the walk calling by exact spelling, or in any case."""
    # S144-Q-369: the top-level walk with _FUNC_PS_CASE False (the answer
    # before S144-Q-369 exactly) OR, for a COMMAND _func_ps_case_hint
    # names, the walk with it. Inside a memo scope.
    token = _FUNC_PS_CASE.set(False)
    try:
        found = _has_bypass_ps_case_walk(command, extra=extra,
                                         expand=expand, late=late)
    finally:
        _FUNC_PS_CASE.reset(token)
    if found or not _func_ps_case_hint(command):
        return found
    return _has_bypass_ps_case_walk(command, extra=extra, expand=expand,
                                    late=late)


def _has_bypass_ps_case_walk(command: str, *, extra: bool, expand: bool,
                             late: bool) -> bool:
    """Return the top-level walk under the _FUNC_PS_CASE mode in force."""
    # S144-Q-369: COMMAND has its comments removed; S144-Q-368 is the
    # layer inside it.
    if _FUNC_CALL_ALL.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_call_all, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_call_all_walk(command, extra=extra,
                                     expand=expand, late=late)


def _has_bypass_call_all(command: str, *, extra: bool, expand: bool,
                         late: bool) -> bool:
    """Return the walk reading no `$@` / `$*` at a call, or reading them."""
    # S144-Q-368: the top-level walk with _FUNC_CALL_ALL False (the
    # answer before S144-Q-368 exactly) OR, for a COMMAND _func_all_hint
    # names, the walk with it. Inside a memo scope.
    token = _FUNC_CALL_ALL.set(False)
    try:
        found = _has_bypass_call_all_walk(command, extra=extra,
                                          expand=expand, late=late)
    finally:
        _FUNC_CALL_ALL.reset(token)
    if found or not _func_all_hint(command):
        return found
    return _has_bypass_call_all_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_call_all_walk(command: str, *, extra: bool, expand: bool,
                              late: bool) -> bool:
    """Return the top-level walk under the _FUNC_CALL_ALL mode in force."""
    # S144-Q-368: COMMAND has its comments removed; S144-Q-367 is the
    # layer inside it.
    if _PS_SUB_REF.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_ps_sub_ref, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_ps_sub_ref_walk(command, extra=extra,
                                       expand=expand, late=late)


def _has_bypass_ps_sub_ref(command: str, *, extra: bool, expand: bool,
                           late: bool) -> bool:
    """Return the walk holding `$(REF)` unknown, or reading it."""
    # S144-Q-367: the top-level walk with _PS_SUB_REF False (the answer
    # before S144-Q-367 exactly) OR, for a COMMAND _ps_sub_ref_hint
    # names, the walk with it. Inside a memo scope.
    token = _PS_SUB_REF.set(False)
    try:
        found = _has_bypass_ps_sub_ref_walk(command, extra=extra,
                                            expand=expand, late=late)
    finally:
        _PS_SUB_REF.reset(token)
    if found or not _ps_sub_ref_hint(command):
        return found
    return _has_bypass_ps_sub_ref_walk(command, extra=extra, expand=expand,
                                       late=late)


def _has_bypass_ps_sub_ref_walk(command: str, *, extra: bool, expand: bool,
                                late: bool) -> bool:
    """Return the top-level walk under the _PS_SUB_REF mode in force."""
    # S144-Q-367: COMMAND has its comments removed; S144-Q-363 is the
    # layer inside it.
    if _PS_EMPTY_ARG.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_ps_empty, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_ps_empty_walk(command, extra=extra,
                                     expand=expand, late=late)


def _has_bypass_ps_empty(command: str, *, extra: bool, expand: bool,
                         late: bool) -> bool:
    """Return the walk keeping quoted empty references, or dropping them."""
    # S144-Q-363: the top-level walk with _PS_EMPTY_ARG False (the answer
    # before S144-Q-363 exactly) OR, for a COMMAND _ps_empty_arg_hint
    # names, the walk with it. Inside a memo scope.
    token = _PS_EMPTY_ARG.set(False)
    try:
        found = _has_bypass_ps_empty_walk(command, extra=extra,
                                          expand=expand, late=late)
    finally:
        _PS_EMPTY_ARG.reset(token)
    if found or not _ps_empty_arg_hint(command):
        return found
    return _has_bypass_ps_empty_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_ps_empty_walk(command: str, *, extra: bool, expand: bool,
                              late: bool) -> bool:
    """Return the top-level walk under the _PS_EMPTY_ARG mode in force."""
    # S144-Q-363: COMMAND has its comments removed; S144-Q-362 is the
    # layer inside it.
    if _EVAL_TEXT.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_eval_text, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_eval_text_walk(command, extra=extra,
                                      expand=expand, late=late)


def _has_bypass_eval_text(command: str, *, extra: bool, expand: bool,
                          late: bool) -> bool:
    """Return the walk without the eval-text reading, or with it."""
    # S144-Q-362: the top-level walk with _EVAL_TEXT False (the answer
    # before S144-Q-362 exactly) OR, for a COMMAND _eval_text_hint names,
    # the walk with it. Inside a memo scope.
    token = _EVAL_TEXT.set(False)
    try:
        found = _has_bypass_eval_text_walk(command, extra=extra,
                                           expand=expand, late=late)
    finally:
        _EVAL_TEXT.reset(token)
    if found or not _eval_text_hint(command):
        return found
    return _has_bypass_eval_text_walk(command, extra=extra, expand=expand,
                                      late=late)


def _has_bypass_eval_text_walk(command: str, *, extra: bool, expand: bool,
                               late: bool) -> bool:
    """Return the top-level walk under the _EVAL_TEXT mode in force."""
    # S144-Q-362: COMMAND has its comments removed; S144-Q-361 is the
    # layer inside it.
    if _FUNC_CALL_ARGS.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_func_args, extra=extra, expand=expand, late=late),
            command)
    return _has_bypass_func_args_walk(command, extra=extra, expand=expand,
                                      late=late)


def _has_bypass_func_args(command: str, *, extra: bool, expand: bool,
                          late: bool) -> bool:
    """Return the walk binding no call's words, or binding them."""
    # S144-Q-361: the top-level walk with _FUNC_CALL_ARGS False (the
    # answer before S144-Q-361 exactly) OR, for a COMMAND _func_args_hint
    # names, the walk with it. Inside a memo scope.
    token = _FUNC_CALL_ARGS.set(False)
    try:
        found = _has_bypass_func_args_walk(command, extra=extra,
                                           expand=expand, late=late)
    finally:
        _FUNC_CALL_ARGS.reset(token)
    if found or not _func_args_hint(command):
        return found
    return _has_bypass_func_args_walk(command, extra=extra, expand=expand,
                                      late=late)


def _has_bypass_func_args_walk(command: str, *, extra: bool, expand: bool,
                               late: bool) -> bool:
    """Return the top-level walk under the _FUNC_CALL_ARGS mode in force."""
    # S144-Q-361: COMMAND has its comments removed; S144-Q-357 (a) is the
    # layer inside it.
    if _FUNC_CALL_SUB.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_call_sub, extra=extra, expand=expand, late=late),
            command)
    return _has_bypass_call_sub_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_call_sub(command: str, *, extra: bool, expand: bool,
                         late: bool) -> bool:
    """Return the walk without the subshell-body call reading, or with it."""
    # S144-Q-357 (a): the top-level walk with _FUNC_CALL_SUB False (the
    # answer before S144-Q-357 (a) exactly) OR, for a COMMAND
    # _func_call_sub_hint names, the walk with it. Inside a memo scope.
    token = _FUNC_CALL_SUB.set(False)
    try:
        found = _has_bypass_call_sub_walk(command, extra=extra,
                                          expand=expand, late=late)
    finally:
        _FUNC_CALL_SUB.reset(token)
    if found or not _func_call_sub_hint(command):
        return found
    return _has_bypass_call_sub_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_call_sub_walk(command: str, *, extra: bool, expand: bool,
                              late: bool) -> bool:
    """Return the top-level walk under the _FUNC_CALL_SUB mode in force."""
    # S144-Q-357 (a): COMMAND has its comments removed; S144-Q-354 is the
    # layer inside it.
    if _FUNC_PAREN.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_func_paren, extra=extra, expand=expand,
            late=late), command)
    return _has_bypass_func_paren_walk(command, extra=extra,
                                       expand=expand, late=late)


def _has_bypass_outer(command: str) -> bool:
    """Return the top-level _has_bypass walk of COMMAND (S144-Q-357).

    COMMAND has its comments removed; the walk runs under the modes in
    force (_FUNC_PAREN's layer included, and S144-Q-357 (a):
    _FUNC_CALL_SUB's; S144-Q-361: and _FUNC_CALL_ARGS'; S144-Q-362: and
    _EVAL_TEXT's; S144-Q-363: and _PS_EMPTY_ARG's; S144-Q-367: and
    _PS_SUB_REF's), inside the caller's memo scope. S144-Q-367: below
    _PS_SUB_REF's layer the chain is _has_bypass_ps_sub_ref_walk's (each
    `*_walk` dispatches to the layer inside it, and _memo_scope opens no
    new scope inside the caller's), so it is not spelled out again here.
    S144-Q-368: the outermost layer is now _FUNC_CALL_ALL's.
    S144-Q-369: the outermost layer is now _FUNC_PS_CASE's.
    S144-Q-370: the outermost layer is now _FUNC_PS_BODY_BRACE's.
    S144-Q-371: the outermost layer is now _PS_ARRAY_VALUE's.
    S144-Q-372: the outermost layer is now _KEYWORD_PAREN's.
    S144-Q-373: the outermost layer is now _SUB_LOCAL's.
    S144-Q-376: the outermost layer is now _FUNC_SUB_SDEFS's.
    S144-Q-377: the outermost layer is now _PAREN_CASE_ARM's.
    S144-Q-381: the outermost layer is now _SPLIT_SUBSHELL's.
    S144-Q-382: the outermost layer is now _FUNC_CALL_SHIFT's.
    S144-Q-383: the outermost layer is now _FUNC_CALL_LOCAL's.
    S144-Q-384: the outermost layer is now _FUNC_CALL_WORDS's.
    S144-Q-385: the outermost layer is now _INDIRECT_EXPAND's.
    S144-Q-424: the outermost layer is now _ANSI_C_CTRL's.
    S144-Q-425: the outermost layer is now _CALL_ARGS_SPLIT's.
    S144-Q-426: the outermost layer is now _FUNC_CALL_NESTED's.
    S144-Q-429: the outermost layer is now _DEFAULT_EXPAND's.
    S144-Q-428: the outermost layer is now _FUNC_SELF_REDEF's.
    S144-Q-427: the outermost layer is now _FUNC_ARGS_PARAM's.
    """
    if _FUNC_ARGS_PARAM.get() is True:
        return _has_bypass_func_args_param(command, extra=True, expand=True,
                                           late=True)
    return _has_bypass_func_args_param_walk(command, extra=True,
                                            expand=True, late=True)


def _has_bypass_func_paren(command: str, *, extra: bool, expand: bool,
                           late: bool) -> bool:
    """Return the walk without the `(` reading, or with it."""
    # S144-Q-354: the top-level walk with _FUNC_PAREN False (the answer
    # before S144-Q-354 exactly) OR, for a COMMAND _func_paren_hint names,
    # the walk with it. Inside a memo scope.
    token = _FUNC_PAREN.set(False)
    try:
        found = _has_bypass_func_paren_walk(command, extra=extra,
                                            expand=expand, late=late)
    finally:
        _FUNC_PAREN.reset(token)
    if found or not _func_paren_hint(command):
        return found
    return _has_bypass_func_paren_walk(command, extra=extra, expand=expand,
                                       late=late)


def _has_bypass_func_paren_walk(command: str, *, extra: bool, expand: bool,
                                late: bool) -> bool:
    """Return the top-level walk under the _FUNC_PAREN mode in force."""
    # S144-Q-354: COMMAND has its comments removed; S144-Q-353 is the
    # layer inside it.
    if _PS_MULTI_ASSIGN.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_ps_multi, extra=extra, expand=expand, late=late),
            command)
    return _has_bypass_ps_multi_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_ps_multi(command: str, *, extra: bool, expand: bool,
                         late: bool) -> bool:
    """Return the walk without the list and chain reading, or with it."""
    # S144-Q-353: the top-level walk with _PS_MULTI_ASSIGN False (the
    # answer before S144-Q-353 exactly) OR, for a COMMAND _ps_multi_hint
    # names, the walk with it. Inside a memo scope.
    token = _PS_MULTI_ASSIGN.set(False)
    try:
        found = _has_bypass_ps_multi_walk(command, extra=extra,
                                          expand=expand, late=late)
    finally:
        _PS_MULTI_ASSIGN.reset(token)
    if found or not _ps_multi_hint(command):
        return found
    return _has_bypass_ps_multi_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_ps_multi_walk(command: str, *, extra: bool, expand: bool,
                              late: bool) -> bool:
    """Return the top-level walk under the _PS_MULTI_ASSIGN mode in force."""
    # S144-Q-353: COMMAND has its comments removed; S144-Q-352 is the
    # layer inside it.
    if _FUNC_PS_BRACE.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_ps_brace, extra=extra, expand=expand, late=late),
            command)
    return _has_bypass_ps_brace_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_ps_brace(command: str, *, extra: bool, expand: bool,
                         late: bool) -> bool:
    """Return the walk without the brace-head reading, or with it."""
    # S144-Q-352: the top-level walk with _FUNC_PS_BRACE False (the answer
    # before S144-Q-352 exactly) OR, for a COMMAND _func_ps_brace_hint
    # names, the walk with it. Inside a memo scope.
    token = _FUNC_PS_BRACE.set(False)
    try:
        found = _has_bypass_ps_brace_walk(command, extra=extra,
                                          expand=expand, late=late)
    finally:
        _FUNC_PS_BRACE.reset(token)
    if found or not _func_ps_brace_hint(command):
        return found
    return _has_bypass_ps_brace_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_ps_brace_walk(command: str, *, extra: bool, expand: bool,
                              late: bool) -> bool:
    """Return the top-level walk under the _FUNC_PS_BRACE mode in force."""
    # S144-Q-352: COMMAND has its comments removed; S144-Q-351 is the
    # layer inside it.
    if _FUNC_PS_CLOSE.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_ps_close, extra=extra, expand=expand, late=late),
            command)
    return _has_bypass_ps_close_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_ps_close(command: str, *, extra: bool, expand: bool,
                         late: bool) -> bool:
    """Return the walk without the trailing-close reading, or with it."""
    # S144-Q-351: the top-level walk with _FUNC_PS_CLOSE False (the answer
    # before S144-Q-351 exactly) OR, for a COMMAND _func_ps_close_hint
    # names, the walk with it. Inside a memo scope.
    token = _FUNC_PS_CLOSE.set(False)
    try:
        found = _has_bypass_ps_close_walk(command, extra=extra,
                                          expand=expand, late=late)
    finally:
        _FUNC_PS_CLOSE.reset(token)
    if found or not _func_ps_close_hint(command):
        return found
    return _has_bypass_ps_close_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_ps_close_walk(command: str, *, extra: bool, expand: bool,
                              late: bool) -> bool:
    """Return the top-level walk under the _FUNC_PS_CLOSE mode in force."""
    # S144-Q-351: COMMAND has its comments removed; S144-Q-340 is the
    # layer inside it.
    if _FUNC_SUBSHELL.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_func_sub, extra=extra, expand=expand, late=late),
            command)
    return _has_bypass_func_sub_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_func_sub(command: str, *, extra: bool, expand: bool,
                         late: bool) -> bool:
    """Return the walk without the subshell body reading, or with it."""
    # S144-Q-340: the top-level walk with _FUNC_SUBSHELL False (the answer
    # before S144-Q-340 exactly) OR, for a COMMAND _func_subshell_hint
    # names, the walk with it. Inside a memo scope.
    token = _FUNC_SUBSHELL.set(False)
    try:
        found = _has_bypass_func_sub_walk(command, extra=extra, expand=expand,
                                          late=late)
    finally:
        _FUNC_SUBSHELL.reset(token)
    if found or not _func_subshell_hint(command):
        return found
    return _has_bypass_func_sub_walk(command, extra=extra, expand=expand,
                                     late=late)


def _has_bypass_func_sub_walk(command: str, *, extra: bool, expand: bool,
                              late: bool) -> bool:
    """Return the top-level walk under the _FUNC_SUBSHELL mode in force."""
    # S144-Q-340: COMMAND has its comments removed; S144-Q-339 is the
    # layer inside it.
    if _FUNC_PS_SCOPED.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_ps_func, extra=extra, expand=expand, late=late),
            command)
    return _has_bypass_ps_func_walk(command, extra=extra, expand=expand,
                                    late=late)


def _has_bypass_ps_func(command: str, *, extra: bool, expand: bool,
                        late: bool) -> bool:
    """Return the walk without the scoped body reading, or with it."""
    # S144-Q-339: the top-level walk with _FUNC_PS_SCOPED False (the
    # answer before S144-Q-339 exactly) OR, for a COMMAND
    # _func_ps_scoped_hint names, the walk with it. Inside a memo scope.
    token = _FUNC_PS_SCOPED.set(False)
    try:
        found = _has_bypass_ps_func_walk(command, extra=extra, expand=expand,
                                         late=late)
    finally:
        _FUNC_PS_SCOPED.reset(token)
    if found or not _func_ps_scoped_hint(command):
        return found
    return _has_bypass_ps_func_walk(command, extra=extra, expand=expand,
                                    late=late)


def _has_bypass_ps_func_walk(command: str, *, extra: bool, expand: bool,
                             late: bool) -> bool:
    """Return the top-level walk under the _FUNC_PS_SCOPED mode in force."""
    # S144-Q-339: COMMAND has its comments removed; S144-Q-338 is the
    # layer inside it.
    if _DECLARE_CAPCASE.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_capcase, extra=extra, expand=expand, late=late),
            command)
    return _has_bypass_capcase_walk(command, extra=extra, expand=expand,
                                    late=late)


def _has_bypass_capcase(command: str, *, extra: bool, expand: bool,
                        late: bool) -> bool:
    """Return the walk refusing the `c` letter, or taking it."""
    # S144-Q-338: the top-level walk with _DECLARE_CAPCASE False (the
    # answer before S144-Q-338 exactly) OR, for a COMMAND
    # _declare_capcase_hint names, the walk with it. Inside a memo scope.
    token = _DECLARE_CAPCASE.set(False)
    try:
        found = _has_bypass_capcase_walk(command, extra=extra, expand=expand,
                                         late=late)
    finally:
        _DECLARE_CAPCASE.reset(token)
    if found or not _declare_capcase_hint(command):
        return found
    return _has_bypass_capcase_walk(command, extra=extra, expand=expand,
                                    late=late)


def _has_bypass_capcase_walk(command: str, *, extra: bool, expand: bool,
                             late: bool) -> bool:
    """Return the top-level walk under the _DECLARE_CAPCASE mode in force."""
    # S144-Q-338: COMMAND has its comments removed; S144-Q-334 is the
    # layer inside it.
    if _HEREDOC_LINE.get() is True:
        return _memo_scope(functools.partial(
            _has_bypass_heredoc, extra=extra, expand=expand, late=late),
            command)
    return _has_bypass_heredoc_walk(command, extra=extra, expand=expand,
                                    late=late)


def _has_bypass_heredoc(command: str, *, extra: bool, expand: bool,
                        late: bool) -> bool:
    """Return the walk without the here-document reading, or with it."""
    # S144-Q-334: the top-level walk with _HEREDOC_LINE False (the answer
    # before S144-Q-334 exactly) OR, for a COMMAND _HEREDOC_LINE_HINT
    # names, the walk with it. Inside a memo scope.
    token = _HEREDOC_LINE.set(False)
    try:
        found = _has_bypass_heredoc_walk(command, extra=extra, expand=expand,
                                         late=late)
    finally:
        _HEREDOC_LINE.reset(token)
    if found or not _HEREDOC_LINE_HINT.search(command):
        return found
    return _has_bypass_heredoc_walk(command, extra=extra, expand=expand,
                                    late=late)


def _has_bypass_heredoc_walk(command: str, *, extra: bool, expand: bool,
                             late: bool) -> bool:
    """Return the top-level walk under the _HEREDOC_LINE mode in force."""
    # S144-Q-334: COMMAND has its comments removed; S144-Q-332 is the
    # layer inside it.
    if _SUB_VALUE.get() is True:
        return _memo_scope(_has_bypass_sub_value, command, extra, expand,
                           late)
    return _has_bypass_sub_value_walk(command, extra, expand, late)


def _has_bypass_sub_value(command, extra, expand, late):
    """S144-Q-332: the top-level walk with a substituted value held as
    written OR, for a COMMAND _sub_value_hint names, the walk with it held
    unknown. Inside a memo scope."""
    token = _SUB_VALUE.set(False)
    try:
        found = _has_bypass_sub_value_walk(command, extra, expand, late)
    finally:
        _SUB_VALUE.reset(token)
    if found or not _sub_value_hint(command):
        return found
    return _has_bypass_sub_value_walk(command, extra, expand, late)


def _has_bypass_sub_value_walk(command, extra, expand, late):
    """The top-level _has_bypass walk of COMMAND (comments removed) under
    the _SUB_VALUE mode in force (S144-Q-330 inside it)."""
    if _FUNC_CALL.get() is True:
        return _memo_scope(_has_bypass_func_call, command, extra, expand,
                           late)
    return _has_bypass_func_call_walk(command, extra, expand, late)


def _has_bypass_func_call(command, extra, expand, late):
    """S144-Q-330: the top-level walk without the function-call replay
    OR, for a COMMAND _func_call_hint names, the walk with it. Inside a
    memo scope."""
    token = _FUNC_CALL.set(False)
    try:
        found = _has_bypass_func_call_walk(command, extra, expand, late)
    finally:
        _FUNC_CALL.reset(token)
    if found or not _func_call_hint(command):
        return found
    return _has_bypass_func_call_walk(command, extra, expand, late)


def _has_bypass_func_call_walk(command, extra, expand, late):
    """The top-level _has_bypass walk of COMMAND (comments removed) under
    the _FUNC_CALL mode in force (S144-Q-331 inside it)."""
    if _LOCAL_ASSIGN.get() is True:
        return _memo_scope(_has_bypass_local, command, extra, expand, late)
    return _has_bypass_local_walk(command, extra, expand, late)


def _has_bypass_local(command, extra, expand, late):
    """S144-Q-331: the top-level walk without the function-body `local`
    reading OR, for a COMMAND _local_hint names, the walk with it. Inside
    a memo scope."""
    token = _LOCAL_ASSIGN.set(False)
    try:
        found = _has_bypass_local_walk(command, extra, expand, late)
    finally:
        _LOCAL_ASSIGN.reset(token)
    if found or not _local_hint(command):
        return found
    return _has_bypass_local_walk(command, extra, expand, late)


def _has_bypass_local_walk(command, extra, expand, late):
    """The top-level _has_bypass walk of COMMAND (comments removed) under
    the _LOCAL_ASSIGN mode in force (S144-Q-329 inside it)."""
    if _PS_SCOPED_ASSIGN.get() is True:
        return _memo_scope(_has_bypass_ps_scoped, command, extra, expand,
                           late)
    return _has_bypass_ps_scoped_walk(command, extra, expand, late)


def _has_bypass_ps_scoped(command, extra, expand, late):
    """S144-Q-329: the top-level walk without the scoped PowerShell
    reading OR, for a COMMAND _PS_SCOPED_HINT names, the walk with it.
    Inside a memo scope."""
    token = _PS_SCOPED_ASSIGN.set(False)
    try:
        found = _has_bypass_ps_scoped_walk(command, extra, expand, late)
    finally:
        _PS_SCOPED_ASSIGN.reset(token)
    if found or not _PS_SCOPED_HINT.search(command):
        return found
    return _has_bypass_ps_scoped_walk(command, extra, expand, late)


def _has_bypass_ps_scoped_walk(command, extra, expand, late):
    """The top-level _has_bypass walk of COMMAND (comments removed) under
    the _PS_SCOPED_ASSIGN mode in force (S144-Q-328 inside it)."""
    if _GIT_WORD_ANY_CASE.get() is True:
        return _memo_scope(_has_bypass_git_case, command, extra, expand,
                           late)
    return _has_bypass_cased(command, extra, expand, late)


def _has_bypass_git_case(command, extra, expand, late):
    """S144-Q-328: the top-level walk with the lower-case git-word
    prechecks OR, for a COMMAND _git_case_hint names, the walk with the
    any-case ones. Inside a memo scope."""
    token = _GIT_WORD_ANY_CASE.set(False)
    try:
        found = _has_bypass_cased(command, extra, expand, late)
    finally:
        _GIT_WORD_ANY_CASE.reset(token)
    if found or not _git_case_hint(command):
        return found
    return _has_bypass_cased(command, extra, expand, late)


def _has_bypass_cased(command, extra, expand, late):
    """The top-level _has_bypass walk of COMMAND (comments removed) under
    the _GIT_WORD_ANY_CASE mode in force (S144-Q-312 inside it)."""
    if _CLOBBER_SPLIT.get() is True:
        return _memo_scope(_has_bypass_clobber, command, extra, expand, late)
    return _has_bypass_top(command, extra, expand, late)


def _has_bypass_top(command, extra, expand, late):
    """The top-level _has_bypass walk of COMMAND (comments removed) under
    the _CLOBBER_SPLIT mode in force. S144-Q-311: a COMMAND holding a
    named-fd redirection word is first walked with _NAMED_FD False (the
    answer before S144-Q-311 exactly), and only when that does not count
    it, again with it on, so it only adds."""
    if _NAMED_FD.get() is True and _NAMED_FD_WORD.search(command):
        token = _NAMED_FD.set(False)
        try:
            found = _has_bypass_unnamed(command, extra, expand, late)
        finally:
            _NAMED_FD.reset(token)
        if found:
            return True
    return _has_bypass_unnamed(command, extra, expand, late)


def _has_bypass_unnamed(command, extra, expand, late):
    """_has_bypass_top's walk under the _NAMED_FD mode in force.
    S144-Q-317: a COMMAND that may hold a bash keyword head
    (_KEYWORD_ASSIGN_HINT) and an `=` is first walked with
    _KEYWORD_ASSIGN False (the answer before S144-Q-317 exactly), and
    only when that does not count it, again with it on, so it only
    adds."""
    if (_KEYWORD_ASSIGN.get() is True and "=" in command
            and _KEYWORD_ASSIGN_HINT.search(command)):
        token = _KEYWORD_ASSIGN.set(False)
        try:
            found = _has_bypass_unkeyed(command, extra, expand, late)
        finally:
            _KEYWORD_ASSIGN.reset(token)
        if found:
            return True
        return _has_bypass_branches(command, extra, expand, late)
    return _has_bypass_unkeyed(command, extra, expand, late)


def _has_bypass_branches(command, extra, expand, late):
    """_has_bypass_unnamed's walk with the keyword reading on. S144-Q-326:
    first with _BRANCH_FINAL recording (the answer before S144-Q-326
    exactly), and only when that does not count COMMAND, once more per
    alternative it noted (_branch_final_alternatives) with that one read
    as the branch that ran, so it only adds."""
    if _BRANCH_FINAL.get() is not True:
        return _has_bypass_unkeyed(command, extra, expand, late)
    seen = []
    token = _BRANCH_FINAL.set(seen)
    try:
        found = _has_bypass_unkeyed(command, extra, expand, late)
    finally:
        _BRANCH_FINAL.reset(token)
    if found:
        return True
    for rest in _branch_final_alternatives(seen):
        token = _BRANCH_FINAL.set(rest)
        try:
            if _has_bypass_unkeyed(command, extra, expand, late):
                return True
        finally:
            _BRANCH_FINAL.reset(token)
    return False


def _has_bypass_unkeyed(command, extra, expand, late):
    """_has_bypass_unnamed's walk under the _KEYWORD_ASSIGN mode in
    force. S144-Q-315: a COMMAND that may hold a bash declaration builtin
    (_DECLARE_ASSIGN_HINT) and an `=` is first walked with
    _DECLARE_ASSIGN False (the answer before S144-Q-315 exactly), and
    only when that does not count it, again with it on, so it only
    adds."""
    if (_DECLARE_ASSIGN.get() is True and "=" in command
            and _DECLARE_ASSIGN_HINT.search(command)):
        token = _DECLARE_ASSIGN.set(False)
        try:
            found = _has_bypass_undeclared(command, extra, expand, late)
        finally:
            _DECLARE_ASSIGN.reset(token)
        if found:
            return True
    return _has_bypass_declared(command, extra, expand, late)


def _has_bypass_declared(command, extra, expand, late):
    """_has_bypass_unkeyed's walk with the _DECLARE_ASSIGN reading on.
    S144-Q-327: a COMMAND that may hold a declare / typeset reference
    (_NAMEREF_HINT) and an `=` is first walked with _NAMEREF_LIVE False
    (the answer before S144-Q-327 exactly), and only when that does not
    count it, again with it on, so it only adds."""
    if (_NAMEREF_LIVE.get() is True and _DECLARE_ASSIGN.get() is True
            and "=" in command and _NAMEREF_HINT.search(command)):
        token = _NAMEREF_LIVE.set(False)
        try:
            found = _has_bypass_undeclared(command, extra, expand, late)
        finally:
            _NAMEREF_LIVE.reset(token)
        if found:
            return True
    return _has_bypass_undeclared(command, extra, expand, late)


def _has_bypass_undeclared(command, extra, expand, late):
    """_has_bypass_unkeyed's walk under the _DECLARE_ASSIGN mode in
    force. S144-Q-316: a COMMAND that may hold a one-side-glued PowerShell
    assignment (`$F= '-n'`, `$F ='-n'`, `$F +='n'`:
    _PS_SPACED_ASSIGN_HINT) is first walked with
    _PS_SPACED_ASSIGN False (the answer before S144-Q-316 exactly), and
    only when that does not count it, again with it on, so it only
    adds."""
    if (_PS_SPACED_ASSIGN.get() is True
            and _PS_SPACED_ASSIGN_HINT.search(command)):
        token = _PS_SPACED_ASSIGN.set(False)
        try:
            found = _has_bypass_unspaced(command, extra, expand, late)
        finally:
            _PS_SPACED_ASSIGN.reset(token)
        if found:
            return True
    return _has_bypass_unspaced(command, extra, expand, late)


def _has_bypass_unspaced(command, extra, expand, late):
    """_has_bypass_undeclared's walk under the _PS_SPACED_ASSIGN mode in
    force. S144-Q-318: a COMMAND that may hold a bash function head
    (_FUNC_ASSIGN_HINT) and an `=` is first walked with _FUNC_ASSIGN
    False (the answer before S144-Q-318 exactly), and only when that does
    not count it, again with it on, so it only adds."""
    if (_FUNC_ASSIGN.get() is True and "=" in command
            and _FUNC_ASSIGN_HINT.search(command)):
        token = _FUNC_ASSIGN.set(False)
        try:
            found = _has_bypass_unfunc(command, extra, expand, late)
        finally:
            _FUNC_ASSIGN.reset(token)
        if found:
            return True
    return _has_bypass_unfunc(command, extra, expand, late)


def _has_bypass_unfunc(command, extra, expand, late):
    """_has_bypass_unspaced's walk under the _FUNC_ASSIGN mode in force."""
    if "+=" in command and _APPEND_ASSIGN.get() is True:
        return _memo_scope(_has_bypass_appended, command, extra, expand,
                           late)
    return _memo_scope(_memo_has_bypass, command, 0, extra, expand, late, ())


def _has_bypass_clobber(command, extra, expand, late):
    """S144-Q-312: the top-level walk without the `>|` reading OR, for a
    COMMAND holding `>|`, the walk with it. Inside a memo scope."""
    token = _CLOBBER_SPLIT.set(False)
    try:
        found = _has_bypass_top(command, extra, expand, late)
    finally:
        _CLOBBER_SPLIT.reset(token)
    if found or ">|" not in command:
        return found
    return _has_bypass_top(command, extra, expand, late)


def _has_bypass_appended(command, extra, expand, late):
    """S144-Q-308: a top-level _has_bypass of a COMMAND that may append to
    a variable: the walk without appends (_APPEND_ASSIGN False: the answer
    before S144-Q-308 exactly) OR the walk with them, so an append that
    changes a value (`C='git -C <rc> commit -n'; C+=x; $C`) never drops a
    count. Inside a memo scope."""
    token = _APPEND_ASSIGN.set(False)
    try:
        if _memo_has_bypass(command, 0, extra, expand, late, ()):
            return True
    finally:
        _APPEND_ASSIGN.reset(token)
    return _memo_has_bypass(command, 0, extra, expand, late, ())


# S144-Q-163: the _has_bypass answers of the running top-level call (a
# dict, keyed by its four arguments), or None between calls. A scope opens
# at the outermost _has_bypass or _bypass_targets call and closes when it
# returns or raises, so nothing is carried from one call to the next (a
# test that patches a helper between two calls sees its patch).
_BYPASS_MEMO = contextvars.ContextVar("stop_claim_gate_bypass_memo",
                                      default=None)


def _memo_scope(func, *args):
    """FUNC(*ARGS) inside a _BYPASS_MEMO scope, opening one if none is open."""
    if _BYPASS_MEMO.get() is not None:
        return func(*args)
    token = _BYPASS_MEMO.set({})
    try:
        return func(*args)
    finally:
        _BYPASS_MEMO.reset(token)


def _memo_has_bypass(command, depth, extra, expand, late, seed):
    memo = _BYPASS_MEMO.get()
    mode = _SEED_BODIES.get()
    later = _LATER_ASSIGN.get()
    held = _HELD_WORDS.get()
    wrapped = _WRAPPED_HELD.get()
    assign_head = _ASSIGN_HEAD.get()
    brace = _BRACE_KEEP.get()
    flags = _SEED_FLAGS.get()
    amp = _CALL_AMP.get()
    arg = _ARG_SUBS.get()
    aware = _SUB_AWARE.get()
    split = _SPLIT_SUBS.get()
    resume = _SPLIT_RESUME.get()
    group = _PS_ARG_GROUPS.get()
    ticks = _SPLIT_TICKS.get()
    unescape = _TICK_UNESCAPE.get()
    cap = _NEST_CAP.get()
    escapes = _BASH_ESCAPES.get()
    glue = _GLUE_SPLIT.get()
    prefix = _SUB_PREFIX.get()
    # S144-Q-303: never read by this walk, but an outer layer's second run
    # must not reuse an entry its recording run made (whose inner layers'
    # recordings it would then never see).
    prefix_cd = _PREFIX_CD.get()
    # S144-Q-306: read only inside the layers above, as _ASSIGN_HEAD is.
    quoted_open = _QUOTED_OPEN.get()
    # S144-Q-307: likewise.
    lead_redirect = _LEAD_REDIRECT.get()
    # S144-Q-314: likewise.
    case_arm = _CASE_ARM_HEAD.get()
    # S144-Q-308: a recording run must not reuse an entry a True run made.
    append = _APPEND_ASSIGN.get()
    # S144-Q-313: likewise.
    launcher_redirect = _LAUNCHER_REDIRECT.get()
    # S144-Q-312: the statement split itself differs by it (True / False).
    clobber = _CLOBBER_SPLIT.get()
    # S144-Q-311: _bare's lead strip differs by it.
    named_fd = _NAMED_FD.get()
    # S144-Q-317: a recording run must not reuse an entry a True run made.
    keyword_assign = _KEYWORD_ASSIGN.get()
    # S144-Q-315: likewise.
    declare_assign = _DECLARE_ASSIGN.get()
    # S144-Q-327: likewise.
    nameref_live = _NAMEREF_LIVE.get()
    # S144-Q-316: likewise.
    ps_spaced = _PS_SPACED_ASSIGN.get()
    # S144-Q-318: likewise.
    func_assign = _FUNC_ASSIGN.get()
    # S144-Q-320: likewise.
    unset_drop = _UNSET_DROP.get()
    # S144-Q-321: likewise.
    git_redirect = _GIT_REDIRECT.get()
    # S144-Q-323: likewise.
    case_launcher = _CASE_ARM_LAUNCHER.get()
    # S144-Q-333: likewise.
    git_unset = _GIT_UNSET.get()
    # S144-Q-326: a str names the walk's final alternative; a recording
    # run must not reuse an entry another run made.
    branch_final = _BRANCH_FINAL.get()
    # S144-Q-328: the walk's git-word prechecks differ by it.
    git_case = _GIT_WORD_ANY_CASE.get() is True
    # S144-Q-329: the walk's assignments and references differ by it.
    ps_scoped = _PS_SCOPED_ASSIGN.get() is True
    # S144-Q-331: the walk's assignments differ by it.
    local_assign = _LOCAL_ASSIGN.get() is True
    # S144-Q-330: likewise.
    func_call = _FUNC_CALL.get() is True
    # S144-Q-332: likewise.
    sub_value = _SUB_VALUE.get() is True
    # S144-Q-334: the walk's readings differ by _HEREDOC_LINE (read in the
    # key itself, so this walk keeps its local and statement counts).
    # S144-Q-338: the walk's declarations differ by _DECLARE_CAPCASE
    # (read in the key too, as for S144-Q-334).
    # S144-Q-339: the walk's function bodies differ by _FUNC_PS_SCOPED
    # (read in the key too, as for S144-Q-338).
    # S144-Q-340: likewise by _FUNC_SUBSHELL.
    # S144-Q-341: the walk's held readings differ by _FUNC_HEAD_CMD.
    # S144-Q-342: its call-time body walks by _FUNC_CALL_BODY.
    # S144-Q-343: its substitution body walks by _FUNC_SUB_DEFS.
    # S144-Q-344: its call replays and body walks by _FUNC_RETURN.
    # S144-Q-350: its entry precheck by _GIT_JOINED.
    # S144-Q-351: its function frames by _FUNC_PS_CLOSE.
    # S144-Q-352: its brace-head frames by _FUNC_PS_BRACE.
    # S144-Q-353: its assignments by _PS_MULTI_ASSIGN.
    # S144-Q-354: its head-glued assignments by _FUNC_PAREN.
    # S144-Q-357: its call-time body walks by _FUNC_CALL_PREFIX, and
    # (part (a)) its function frames by _FUNC_CALL_SUB, and (part (c))
    # its call-time body walks by _FUNC_PAREN_CALL.
    # S144-Q-360: its function bodies by _FUNC_SPLIT_BODY.
    # S144-Q-361: its call replays and body walks by _FUNC_CALL_ARGS.
    # S144-Q-362: its readings by _EVAL_TEXT.
    # S144-Q-363: its held words by _PS_EMPTY_ARG.
    # S144-Q-367: its words and assignments by _PS_SUB_REF.
    # S144-Q-368: its call bindings and words by _FUNC_CALL_ALL.
    # S144-Q-369: its call lookups by _FUNC_PS_CASE.
    # S144-Q-370: its function bodies by _FUNC_PS_BODY_BRACE.
    # S144-Q-371: its assignments and words by _PS_ARRAY_VALUE.
    # S144-Q-372: its keyword-headed assignments by _KEYWORD_PAREN.
    # S144-Q-373: its split bodies by _SUB_LOCAL, and under it its
    # assignments by _LOCAL_SCOPE (both False whenever _SUB_LOCAL is off,
    # so entries split there as before S144-Q-373).
    # S144-Q-376: its substitution body walks by _FUNC_SUB_SDEFS.
    # S144-Q-377: its paren-call heads by _PAREN_CASE_ARM.
    # S144-Q-381: its call replays by _SPLIT_SUBSHELL.
    # S144-Q-382: its function bodies by _FUNC_CALL_SHIFT.
    # S144-Q-383: its called body texts by _FUNC_CALL_LOCAL, and under it
    # (or _SUB_LOCAL) its assignments by _LOCAL_SCOPE.
    # S144-Q-384: its call words by _FUNC_CALL_WORDS.
    # S144-Q-385: its expansions and variable-use prechecks by
    # _INDIRECT_EXPAND.
    # S144-Q-424: its `$'...'` spans by _ANSI_C_CTRL.
    # S144-Q-425: its call words by _CALL_ARGS_SPLIT.
    # S144-Q-426: its body calls by _FUNC_CALL_NESTED.
    # S144-Q-429: its expansions, variable-use prechecks and position
    # references by _DEFAULT_EXPAND.
    # S144-Q-428: its body calls by _FUNC_SELF_REDEF.
    # S144-Q-427: its call words by _FUNC_ARGS_PARAM.
    sub_local = _SUB_LOCAL.get() is True
    call_local = _FUNC_CALL_LOCAL.get() is True
    key = (command, depth, extra, expand, late, _CUT_BODIES.get(), seed,
           sub_local, call_local, _FUNC_CALL_WORDS.get() is True,
           _INDIRECT_EXPAND.get() is True, _ANSI_C_CTRL.get() is True,
           _CALL_ARGS_SPLIT.get() is True, _FUNC_CALL_NESTED.get() is True,
           _DEFAULT_EXPAND.get() is True, _FUNC_SELF_REDEF.get() is True,
           _FUNC_ARGS_PARAM.get() is True,
           (sub_local or call_local) and _LOCAL_SCOPE.get() is True,
           _FUNC_SUB_SDEFS.get() is True, _PAREN_CASE_ARM.get() is True,
           _EVAL_TEXT.get() is True, _PS_EMPTY_ARG.get() is True,
           _PS_SUB_REF.get() is True, _FUNC_CALL_ALL.get() is True,
           _FUNC_PS_CASE.get() is True, _FUNC_PS_BODY_BRACE.get() is True,
           _PS_ARRAY_VALUE.get() is True, _KEYWORD_PAREN.get() is True,
           git_case, ps_scoped, local_assign, func_call, sub_value,
           _HEREDOC_LINE.get() is True, _DECLARE_CAPCASE.get() is True,
           _FUNC_PS_SCOPED.get() is True, _FUNC_SUBSHELL.get() is True,
           _FUNC_HEAD_CMD.get() is True, _FUNC_CALL_BODY.get() is True,
           _FUNC_SUB_DEFS.get() is True, _FUNC_RETURN.get() is True,
           _GIT_JOINED.get() is True, _FUNC_PS_CLOSE.get() is True,
           _FUNC_PS_BRACE.get() is True, _PS_MULTI_ASSIGN.get() is True,
           _FUNC_PAREN.get() is True, _FUNC_CALL_PREFIX.get() is True,
           _FUNC_CALL_SUB.get() is True, _FUNC_PAREN_CALL.get() is True,
           _FUNC_SPLIT_BODY.get() is True, _FUNC_CALL_ARGS.get() is True,
           _SPLIT_SUBSHELL.get() is True, _FUNC_CALL_SHIFT.get() is True,
           _PAREN_LOCAL_CLOSED.get() is True,
           branch_final if isinstance(branch_final, (bool, str))
           else "recording",
           clobber is True,
           glue if isinstance(glue, bool) else "recording",
           prefix if isinstance(prefix, bool) else "recording",
           prefix_cd if isinstance(prefix_cd, bool) else "recording",
           escapes if isinstance(escapes, bool) else "recording",
           cap if isinstance(cap, bool) else "recording",
           unescape if isinstance(unescape, bool) else "recording",
           ticks if isinstance(ticks, bool) else "recording",
           group if isinstance(group, bool) else "recording",
           aware if isinstance(aware, bool) else "recording",
           split if isinstance(split, bool) else "recording", _IN_SPLIT.get(),
           resume if isinstance(resume, bool) else "recording",
           arg if isinstance(arg, bool) else "recording",
           amp if isinstance(amp, bool) else "recording",
           mode if isinstance(mode, bool) else "recording",
           later if isinstance(later, bool) else "recording",
           held if isinstance(held, bool) else "recording",
           wrapped if isinstance(wrapped, bool) else "recording",
           assign_head, quoted_open, lead_redirect, case_arm,
           append if isinstance(append, bool) else "recording",
           launcher_redirect if isinstance(launcher_redirect, bool)
           else "recording",
           brace if isinstance(brace, bool) else "recording",
           named_fd if isinstance(named_fd, bool) else "recording",
           keyword_assign if isinstance(keyword_assign, bool)
           else "recording",
           declare_assign if isinstance(declare_assign, bool)
           else "recording",
           nameref_live if isinstance(nameref_live, bool) else "recording",
           ps_spaced if isinstance(ps_spaced, bool) else "recording",
           func_assign if isinstance(func_assign, bool) else "recording",
           unset_drop if isinstance(unset_drop, bool) else "recording",
           git_redirect if isinstance(git_redirect, bool) else "recording",
           case_launcher if isinstance(case_launcher, bool)
           else "recording",
           git_unset if isinstance(git_unset, bool) else "recording",
           flags if isinstance(flags, bool) else "recording",
           _CUT_SEEN.get() is not None)
    # S144-Q-266: a hit skips the walk that recorded a cut body, so the
    # entry keeps whether it did and a hit records it again.
    cut_seen = _CUT_SEEN.get()
    if key not in memo:
        before = len(cut_seen) if cut_seen is not None else 0
        # S144-Q-380: and what it appends to each recording list.
        found = _memo_recorded(memo, key, functools.partial(
            _has_bypass_walk, command, depth, extra, expand, late, seed))
        memo[key] = (found,
                     cut_seen is not None and len(cut_seen) > before)
    found, recorded = _memo_entry(memo, key)
    if recorded and cut_seen is not None:
        # Always, so an enclosing walk's entry measures its own record.
        cut_seen.append("cut")
    return found


def _has_bypass_walk(command, depth, extra, expand, late, seed=()):
    """_has_bypass's walk, unmemoised at this level (see _has_bypass)."""
    if _bypass_in_text(command):
        return True
    # S144-Q-343: COMMAND and the bodies of the functions SEED hands on.
    scan = command + _func_sub_scan(seed)
    if extra and _EVAL_TEXT.get() is True and (
            _IEX_WORD.search(scan) or _eval_ansi_c_hint(scan)):
        # S144-Q-387: an iex string's backtick escape can form the git
        # word or the flag only in its reading (`iex "cd <rc>`ngit commit
        # -n"`), so the prechecks read it too (EXTRA under _EVAL_TEXT).
        # S144-Q-388 (quotes slice): and so can an eval's ANSI-C escape
        # (`eval $'cd <rc>\ngit commit -n'`).
        scan += "\n" + _eval_reading(scan)
    flagged = bool(EV_BYPASS.search(scan))
    hinted = flagged or (extra and bool(_PARSE_HINT.search(scan)))
    git_word = _git_word_in(scan) or (
        extra and _env_split_git_word_in(scan)) or (
        # S144-Q-350: a git word joined from held values.
        extra and expand and _GIT_JOINED.get() is True
        and _git_joined_hint(scan, seed))
    parsed = bool(hinted and git_word)
    held = bool(extra and expand and (git_word or _seed_names_git(seed))
                and (_var_use().search(scan)
                     # S144-Q-368: or a `$@` / `$*` a call bound.
                     or _func_all_use(scan, seed)))
    if len(command) > COMMAND_PARSE_MAX or not (parsed or held):
        return False
    if depth > BYPASS_NEST_MAX:
        # Fail closed: the raw script holds a flag and a git word, or
        # (S144-Q-287, EXTRA only) a flat statement of it is a bypassing
        # git statement.
        return flagged or bool(extra and _capped_bypass(command, late))
    split = []  # S144-Q-283 (a): (body, seed) of each split substitution
    # S144-Q-373: the split bodies a statement inside a function body opens.
    scoped = set()
    # S144-Q-383: the call-time body texts (_func_body_noted).
    called_bodies = set()
    # S144-Q-264: the whole command's echo / printf statements only print.
    plain = (depth == 0 and not seed and extra
             and _print_only_command(command))
    for text in _readings(command, extra, top=depth == 0):
        variables = dict(seed)
        # S144-Q-283 (a) (_split_bodies); S144-Q-381 (_split_scope).
        reach = _split_reach(variables)
        # S144-Q-331: the function-body frames (_func_frames), when read.
        frames = [] if _LOCAL_ASSIGN.get() is True else None
        # S144-Q-330: the bodies a call replays (_func_calls), when read.
        # S144-Q-343: and those SEED hands on, defined first.
        calls = _func_sub_load(_func_call_state()
                               if _FUNC_CALL.get() is True else None,
                               variables)
        called = None
        for begin, stop in _statement_spans(text):
            if called is not None:
                # S144-Q-330: the call ran before this statement
                # (S144-Q-361: with the words it passes).
                _func_replay_bound(calls, (called, calls.get("args")),
                                   variables)
                called = None
            # S144-Q-360: and the separator a split's piece continues by
            # (S144-Q-381: and the variables a split piece reads).
            inside = _inside_split(begin, reach, calls, text, stop)
            # S144-Q-283 (a): a substitution this piece opens and a statement
            # break splits runs whole (in a subshell that sees the walk's
            # variables): `echo $(cd x; git commit -n) y`. Walked after
            # every reading (below): the answer is the same, and a command
            # its pieces already count never walks the body again.
            # S144-Q-283 (c): read before a split walk skips the piece, so a
            # piece inside a deeper split body still yields the bodies it
            # opens after that body's close.
            opened = []  # S144-Q-373
            if extra:
                for body in _split_bodies(text, begin, stop, reach):
                    opened.append(body)
                    if (body, _seed(variables)) not in split:
                        # S144-Q-343: and with the functions defined before
                        # it (_func_sub_queue_one).
                        _split_queue(split, calls, body, variables,
                                     text[begin:stop])
            if inside:
                continue
            statement = text[begin:stop]
            scope = frames is not None and _func_frames(frames, statement)
            if scope:
                # S144-Q-373: its split bodies are walked in local scope.
                scoped.update(opened)
            if calls is not None:
                # S144-Q-342: and its body, walked with these values
                # (S144-Q-343: and these functions; and each body of the
                # statement with the functions defined before it, walked
                # after every reading as a split body is).
                # S144-Q-383: noted, so it is walked in local scope.
                called = _func_call_read(calls, statement, functools.partial(
                    _func_body_noted, called_bodies, functools.partial(
                        _func_body_seed, split, variables, calls=calls)),
                    functools.partial(_func_sub_queue, split, variables,
                                      extra=extra),
                    # S144-Q-344: whether a `return` here is chained.
                    chained=_func_chained(text, begin, stop))
            bare = _bare(statement)
            words = _tokens(bare)
            printed = plain and _prints(words)
            # S144-Q-373: its bodies in local scope inside a function body.
            if parsed and _raw_words_bypass(statement, words, depth, extra, expand,
                                            late and not printed,
                                            scoped=scope):
                return True
            if not held:
                continue
            expanded = _held_words(bare, variables)
            if expanded != words and (
                    # S144-Q-341: or the held command past a function head
                    # (`C='git -C <rc> commit -n'; g(){ $C; }; g`), read
                    # only when the statement's own reading flags none.
                    _held_reading(bare, variables, words, (
                        expanded, functools.partial(
                            _held_git_start, bare, variables, expanded,
                            printed=printed),
                        functools.partial(
                            _wrapped_git_start, expanded,
                            functools.partial(_held_raw, bare, variables),
                            functools.partial(_held_own, bare, variables))),
                        printed=printed)[0]
                    # S144-Q-321: the expanded git command with its own
                    # redirection words removed (`F=-n; git >x -C <rc>
                    # commit $F`).
                    or (extra and _redirected_git_bypass(
                        expanded,
                        functools.partial(_held_own, bare, variables)))
                    or any(_has_bypass(script, depth + 1, extra, late=late)
                           for script in _statement_launcher_scripts(
                               expanded, extra, functools.partial(
                                   _held_own, bare, variables)))):
                return True
            # S144-Q-373: in local scope inside a function body.
            if _sub_local_scope(functools.partial(
                    _seeded_bodies_bypass, statement, variables, depth,
                    extra, late), scoped=scope):
                return True
            # S144-Q-331: a `local` is read inside a function body.
            # S144-Q-317: an assignment behind a bash keyword head;
            # S144-Q-318: or glued to a bash function head (S144-Q-354: or
            # behind a plain `(` there, read from the raw STATEMENT;
            # S144-Q-372: and behind a keyword head the same way).
            # S144-Q-437: not a `local` behind a `(` it closes.
            if (not _assigned_in_scope(bare, variables, statement,
                                       scope=scope)
                    and not _in_local_scope(scope, _keyword_assigned, bare,
                                            variables, statement)):
                _in_local_scope(scope, _func_assigned, bare, variables,
                                statement)
    # S144-Q-373: a body a statement inside a function body opened is
    # walked in local scope (_sub_local_scope); S144-Q-383: so is a
    # called body's text (_call_local_scope).
    return any(_call_local_scope(functools.partial(
        _sub_local_scope, functools.partial(
            _split_walk, _has_bypass, body, depth + 1, extra, expand, late,
            body_seed), scoped=body in scoped), scoped=body in called_bodies)
               for body, body_seed in split)


# S144-Q-269: whether _has_bypass walks a statement's bodies with the
# walk's variables (_seeded_bodies_bypass). True walks them; False never
# (the walk before S144-Q-269); while _bypass_targets computes the answer
# before S144-Q-269 it holds a list instead: no seeded body is walked, and
# "seed" is appended when one would have been, so the walk with them runs
# only for a command that has one.
_SEED_BODIES = contextvars.ContextVar("stop_claim_gate_seed_bodies",
                                      default=True)


def _seed(variables):
    """VARIABLES as a SEED for _has_bypass: a hashable tuple of its items."""
    return tuple(sorted(variables.items(), key=lambda item: item[0]))


def _seed_names_git(seed):
    """True when some variable of SEED holds a git word."""
    return any(isinstance(value, str) and _git_word_in(value)
               for _name, value in seed)


def _seeded_bodies_bypass(statement, variables, depth, extra, late):
    """S144-Q-269: True when a body of STATEMENT (_statement_bodies: the
    command an assignment runs, a substitution, a PowerShell condition)
    that uses a variable is a bypass once walked with VARIABLES, the walk's
    variables before STATEMENT. A substitution runs in the same shell, so
    `G=git; r=$($G -C <rc> commit -n)` runs `git -C <rc> commit -n`; the
    raw walk reads the body with no variables, as it reads a launcher
    script, and misses it. The body is walked under the S144-Q-157 held
    rule (_held_bypass), so a held string handed to another command
    (`m='git commit -n'; r=$(echo $m)`) is still data."""
    mode = _SEED_BODIES.get()
    if mode is False or not extra:
        return False
    seed = _seed(variables)
    if not _seed_names_git(seed):
        found = _flag_seeded_bodies_bypass(statement, seed, depth, extra,
                                           late)
        # S144-Q-350: or, under _GIT_JOINED, a body that may join a git
        # word from the held values (`G=g; r=$(${G}it -C <rc> commit
        # -n)`), walked with them as below.
        if found or not (_GIT_JOINED.get() is True
                         and _git_joined_hint(statement, seed)):
            return found
    bodies = [body for body in _statement_bodies(statement)
              if _var_use().search(body)]
    if not bodies:
        return False
    if isinstance(mode, list):
        mode.append("seed")
        return False
    return any(_has_bypass(body, depth + 1, extra, True, late, seed)
               for body in bodies)


# S144-Q-277: whether _seeded_bodies_bypass also walks, with the walk's
# variables, a body that names a git word itself and reads a variable the
# walk holds, when no variable holds a git word (`F=-n; r=$(git -C <rc>
# commit $F)`: the held FLAG). True walks it; False never (the walk before
# S144-Q-277); while _bypass_targets computes the answer before S144-Q-277
# it holds a list instead: none is walked, and "flag" is appended when one
# would have been, so the walk with them runs only for a command that has
# one.
_SEED_FLAGS = contextvars.ContextVar("stop_claim_gate_seed_flags",
                                     default=True)


def _body_reads_seed(body, seed):
    """True when BODY names a git word and reads (outside single quotes) a
    variable SEED holds a string for."""
    if not _git_word_in(body):
        return False
    held = {name for name, value in seed if isinstance(value, str)}
    if _DEFAULT_EXPAND.get() is True and any(
            name in held for name in _default_names(body)):
        # S144-Q-429: a `${NAME:-WORD}` / `${NAME-WORD}` reads NAME too.
        return True
    pattern = _var_ref()
    if _INDIRECT_EXPAND.get() is True and "${!" in body:
        # S144-Q-385: a bare `${!NAME}` reads NAME too (group 1 of the
        # combined pattern; the _var_ref groups follow, shifted by one).
        pattern = (_VAR_REF_SCOPED_INDIRECT if pattern is _VAR_REF_SCOPED
                   else _VAR_REF_INDIRECT)
        return any((match.group(1) or match.group(2) or match.group(3)
                    or "").lower() in held
                   for match in pattern.finditer(body))
    return any((match.group(1) or match.group(2) or "").lower() in held
               for match in pattern.finditer(body))


def _flag_seeded_bodies_bypass(statement, seed, depth, extra, late):
    """S144-Q-277: _seeded_bodies_bypass for a SEED that holds no git word:
    True when a body of STATEMENT that names a git word itself and reads a
    variable of SEED is a bypass once walked with SEED, as a substitution
    runs in the same shell. The body is walked under the same held rule,
    so a held flag handed to another command (`m=-n; r=$(echo git commit
    $m)`) is read as the literal form is."""
    flags = _SEED_FLAGS.get()
    if flags is False or not (_git_word_in(statement)
                              and _var_use().search(statement)):
        return False
    bodies = [body for body in _statement_bodies(statement)
              if _body_reads_seed(body, seed)]
    if not bodies:
        return False
    if isinstance(flags, list):
        flags.append("flag")
        return False
    mode = _SEED_BODIES.get()
    if isinstance(mode, list):
        mode.append("seed")
        return False
    return any(_has_bypass(body, depth + 1, extra, True, late, seed)
               for body in bodies)


# S144-Q-272: whether _held_bypass also reads a git word a variable holds
# WHOLE (its value one git-named word) behind another word as the
# statement's own (`G=git; sudo $G -C <rc> commit -n`). True reads it;
# False never (the walk before S144-Q-272); while _bypass_targets computes
# the answer before S144-Q-272 it holds a list instead: none is read, and
# "held" is appended when one would have flagged a statement, so the walk
# with them runs only for a command that has one.
_HELD_WORDS = contextvars.ContextVar("stop_claim_gate_held_words",
                                     default=True)
# S144-Q-272: appended to a held whole git word's value so the expanded
# word it becomes can be told apart (not whitespace, not a quote, never in
# a _VAR_REF name, so the statement splits into the same words).
_HELD_MARK = "\x01"


def _holds_git_word(value):
    """True when a variable's VALUE is exactly one git-named word."""
    words = _tokens(value) if isinstance(value, str) else []
    return (len(words) == 1 and not any(ch.isspace() for ch in words[0])
            and _head_name(words[0]) == "git")


def _held_git_starts(statement, variables, expanded):
    """S144-Q-272: the indexes of EXPANDED (STATEMENT's _held_words under
    VARIABLES) that a variable holding one git-named word became, so a git
    word the statement names through a variable, wherever it stands; a
    held whole command (`m='git commit -n'; echo $m`) is not one. The
    first GIT_WORD_CANDIDATES_MAX, as _git_word_starts reads."""
    marked = {name: value + _HELD_MARK
              if name != _PS_HELD and _holds_git_word(value) else value
              for name, value in variables.items()}
    if marked == variables:
        return []
    tagged = _held_words(statement, marked)
    if len(tagged) != len(expanded):
        return []
    starts = [i for i, (word, tag) in enumerate(zip(expanded, tagged))
              if word != tag and _head_name(word) == "git"]
    return starts[:GIT_WORD_CANDIDATES_MAX]


def _held_git_start(statement, variables, expanded, printed=False):
    """S144-Q-272: the index of the first held whole git word of EXPANDED
    (_held_git_starts) that _git_bypass_at reads as a bypass, as
    _HELD_WORDS says: read (True), never (False), or recorded as "held"
    in its list and not read. None for none.
    S144-Q-264: PRINTED (an echo / printf statement of a
    _print_only_command) reads only the statement's first git-named word,
    never a later one the command only prints."""
    mode = _HELD_WORDS.get()
    if mode is False:
        return None
    starts = _held_git_starts(statement, variables, expanded)
    if printed:
        starts = [i for i in starts if i in _git_word_starts(expanded)[:1]]
    start = next((i for i in starts if _git_bypass_at(expanded, i)), None)
    if isinstance(mode, list):
        if start is not None:
            mode.append("held")
        return None
    return start


# S144-Q-275: whether _held_bypass also reads the git command a held
# statement RUNS behind wrappers and prefix commands (`C='git -C <rc>
# commit -n'; sudo $C`). True reads it; False never (the walk before
# S144-Q-275); while _bypass_targets computes the answer before S144-Q-275
# it holds a list instead: none is read, and "wrapped" is appended when
# one would have flagged a statement, so the walk with them runs only for
# a command that has one.
_WRAPPED_HELD = contextvars.ContextVar("stop_claim_gate_wrapped_held",
                                       default=True)
# S144-Q-304: whether _wrapped_git_starts also reads a git word heading a
# held statement behind bash `NAME=VALUE` prefix assignments alone, with
# no wrapper (`C='git -C <rc> commit -n'; a=1 $C`). True reads it; False
# never (the walk before S144-Q-304). It is read only inside the
# S144-Q-275 layer, whose recording keeps the answer before it a prefix.
_ASSIGN_HEAD = contextvars.ContextVar("stop_claim_gate_assign_head",
                                      default=True)
# S144-Q-306: whether _whole_assign_word is also handed a prefix word's RAW
# token (_TOKEN, quotes and backslashes in place), so a quoted or escaped
# substitution opener (`b='$(x' $C`) no longer reads as the split fragment
# `r=$(echo`. True hands it (_assigned_git_head, _prefixed_cd's caller);
# False never (the walk before S144-Q-306). It only turns a word whole, so
# it is read inside the S144-Q-275 and S144-Q-303 layers, whose recordings
# keep the answer before it a prefix.
_QUOTED_OPEN = contextvars.ContextVar("stop_claim_gate_quoted_open",
                                      default=True)
# S144-Q-307: whether a held statement's head (_wrapped_git_starts) and a
# cd behind prefix words (_prefixed_cd's caller) are also read with the
# statement's redirection words removed (_without_redirects): bash drops
# every unquoted redirection from a simple command before it runs it, so
# `C='git -C <rc> commit -n'; a=1 >/dev/null $C` runs git. True reads
# them; False never (the walk before S144-Q-307). It only adds a start or
# a cd, and is read inside the S144-Q-275 and S144-Q-303 layers, whose
# recordings keep the answer before it a prefix.
_LEAD_REDIRECT = contextvars.ContextVar("stop_claim_gate_lead_redirect",
                                        default=True)
# S144-Q-314: whether a held statement's head (_wrapped_git_starts) is also
# read just past a bash case arm's pattern (_case_arm_git_starts): bash
# runs the command after `case W in P)` (or a later arm's `P)`), so
# `C='git -C <rc> commit -n'; case x in x) $C;; esac` runs git. True
# reads it; False never (the walk before S144-Q-314). It only adds a
# start, and is read inside the S144-Q-275 layer, whose recording keeps
# the answer before it a prefix.
_CASE_ARM_HEAD = contextvars.ContextVar("stop_claim_gate_case_arm_head",
                                        default=True)
# S144-Q-307: one bash redirection operator opening a RAW _TOKEN word, with
# its optional fd number or `{name}`; the rest of the word is its target.
# `<<` (a here-document, whose body is later lines) is matched only to be
# refused; `<(` / `>(` (a process substitution) is a word, never matched.
# S144-Q-312: `>|` is one operator (`>| x` takes x as its target).
_REDIRECT_OPEN = re.compile(
    r"(?:[0-9]+|\{[A-Za-z_]\w*\})?(?>(&>>?|<<<|<<|<>|>>|>&|<&|>\||>|<))"
    r"(?!\()")
# S144-Q-307: marks each word a variable's value became (_held_own).
_OWN_MARK = "\x02"
# S144-Q-320: whether a word that is only unquoted unset expansions
# (_unset_word: `$R`, `${R}`, `$R$S`, R never assigned in the command or
# assigned an unknown value) is removed wherever bash redirection words
# are (_without_redirects, _redirect_width): bash removes such a word
# before it runs the statement, so `$R bash -c 'git -C <rc> commit -n'`
# runs the script, `C=<git>; $R $C` runs C and `$R cd x` moves (Git Bash,
# measured). The removal is a SECOND reading beside the one without it
# (removing a word can also take a reading away: `>x sudo -u $R $C` reads
# `-u git`), so it only adds a launcher script, a held head or an unknown
# directory. True reads it; False never (the walk before S144-Q-320);
# while _bypass_targets computes the answer before S144-Q-320 it holds a
# list instead: nothing it finds is used, and "unset" is appended when it
# finds one the reading without it does not, so the walk with it runs
# only for a command that has one.
_UNSET_DROP = contextvars.ContextVar("stop_claim_gate_unset_drop",
                                     default=True)
# S144-Q-320: a raw _TOKEN word that is one or more unset expansions and
# nothing else (no quote, backslash or other character around them).
_UNSET_RUN = re.compile("(?:" + re.escape(_UNSET) + ")+")


def _unset_word(raw):
    """S144-Q-320: True when RAW (a raw _TOKEN word, quotes in place) is
    only unquoted unset expansions, the word bash removes (`$R`, `$R$S`);
    a quoted one (`"$R"`) is an empty word bash keeps (Git Bash: `: command
    not found`), and an escaped or glued one (`\\$R`, `$R{x}`) is text.
    Reads no mode contextvar."""
    return bool(_UNSET_RUN.fullmatch(raw))


def _unset_passes(raw):
    """S144-Q-320: the readings of a statement whose raw _TOKEN words are
    RAW: (False,) - without the removal - plus True when _UNSET_DROP is
    not False and a word of RAW is an _unset_word."""
    if _UNSET_DROP.get() is False or not any(map(_unset_word, raw)):
        return (False,)
    return (False, True)


def _unset_found():
    """S144-Q-320: whether a script, head or cd that only the removal
    reading finds is used, as _UNSET_DROP says: True yes; a list records
    "unset" and says no; False no."""
    mode = _UNSET_DROP.get()
    if isinstance(mode, list):
        mode.append("unset")
        return False
    return mode is True


def _without_redirects(words, raw, own, unset=False):
    """S144-Q-307: WORDS (a statement's _tokens words) without its bash
    redirection words, as (kept words, their raw words, each kept word's
    index in WORDS), or None when they cannot be read. RAW is WORDS' raw
    _TOKEN words and OWN whether each is the statement's own text, both
    index for index.

    A word is a redirection when its raw word OPENS with an unquoted
    operator (_REDIRECT_OPEN) and it is the statement's own: bash parses
    redirections before it expands, so `'>x'`, `\\>x` and a `>x` a
    variable holds are command words (Git Bash: `>x: command not found`).
    An operator alone takes the next word as its target. A here-document
    (`<<EOF`) or an operator with no target left is None. A subshell `(`
    glued on is the caller's to strip (_redirected_git_starts).
    S144-Q-320: with UNSET, an _unset_word (the statement's own or a
    value's) is removed too. Pure."""
    kept, kept_raw, index = [], [], []
    i = 0
    while i < len(words):
        if unset and _unset_word(raw[i]):
            i += 1
            continue
        match = _REDIRECT_OPEN.match(raw[i]) if own[i] else None
        if match is None:
            kept.append(words[i])
            kept_raw.append(raw[i])
            index.append(i)
            i += 1
            continue
        if match.group(1) == "<<":
            return None
        if match.end() == len(raw[i]):
            if i + 1 >= len(words):
                return None
            i += 1
        i += 1
    return kept, kept_raw, index


def _tagged_values(variables):
    """S144-Q-307: VARIABLES with every non-blank run of each value wrapped
    in _OWN_MARK, so each word a value becomes carries it."""
    tagged = {name: _own_tag(value) if isinstance(value, str) else value
              for name, value in variables.items()}
    if variables.get(_PS_ARRAY):
        # S144-Q-371: an array's elements and plain value, tagged alike.
        tagged[_PS_ARRAY] = frozenset(
            (name, (_own_tag(value), tuple(_own_tag(e) for e in elements)))
            for name, (value, elements) in variables[_PS_ARRAY])
    return tagged


def _own_tag(value: str) -> str:
    """Return VALUE with each non-blank run wrapped in _OWN_MARK."""
    return re.sub(r"\S+", lambda m: _OWN_MARK + m.group(0) + _OWN_MARK,
                  value)


def _own_flags(text, words):
    """S144-Q-307: for each _TOKEN word of TEXT (a statement expanded with
    _tagged_values), whether it holds no _OWN_MARK, or None when TEXT
    has not exactly as many words as WORDS (the untagged reading)."""
    flags = [_OWN_MARK not in word for word in _TOKEN.findall(text)]
    return flags if len(flags) == len(words) else None


def _held_own(statement, variables):
    """S144-Q-307: _held_raw(STATEMENT, VARIABLES) with whether each word
    is STATEMENT's own text, not a variable's value: (raw, own) or None."""
    raw = _held_raw(statement, variables)
    own = _own_flags(_held_text(statement, _tagged_values(variables)), raw)
    return None if own is None else (raw, own)


def _expanded_own(statement, variables):
    """S144-Q-307: as _held_own, for _expand's reading of STATEMENT."""
    # S144-Q-363: a word PowerShell 5.1 drops is read unquoted first.
    statement = _ps_empty_text(statement, variables)
    raw = _TOKEN.findall(_expand(statement, variables))
    own = _own_flags(_expand(statement, _tagged_values(variables)), raw)
    return None if own is None else (raw, own)


def _assigned_git_head(words, braces=False, raws=None):
    """S144-Q-304: True (under _ASSIGN_HEAD) when WORDS, after their
    keyword heads, open with at least one bash `NAME=VALUE` prefix
    assignment that _unwrap_lead strips and a git word follows them: bash
    runs that git command with the assignments in its environment. An
    assignment-only statement keeps its last word (_unwrap_lead), so it
    has no git head; `export a=1 $C` opens with export, not an
    assignment. Every stripped word must be WHOLE (_whole_assign_word):
    _tokens splits an unquoted `r=$(echo $C)` at its blanks, and the
    fragment `r=$(echo` is no prefix assignment - its substitution's
    body is not a command the statement runs (the S144-Q-300 reading
    `r=_ ...` is the one that reads such a prefix).
    S144-Q-306: RAWS (a zero-argument callable giving WORDS' raw _TOKEN
    words, index for index) is asked, under _QUOTED_OPEN, only when a
    stripped word is not whole as _tokens left it: `b='$(x'` is whole."""
    if not _ASSIGN_HEAD.get():
        return False
    keyed = _keyword_unwrapped(words, braces)
    lead = _unwrap_lead(words, braces)
    stripped = keyed[:len(keyed) - len(lead)]
    if not (lead and stripped and _head_name(lead[0]) == "git"):
        return False
    if all(_whole_assign_word(word) for word in stripped):
        return True
    raw = raws() if raws is not None and _QUOTED_OPEN.get() else None
    if raw is None or len(raw) != len(words):
        return False
    # keyed and lead are suffixes of WORDS (_keyword_unwrapped), so the
    # stripped words sit just before lead.
    start = len(words) - len(keyed)
    return all(_whole_assign_word(word, raw[start + i])
               for i, word in enumerate(stripped))


def _whole_assign_word(word, raw=None):
    """S144-Q-304: False when WORD (a _tokens word, quotes already
    removed) opens a `$(` or backtick substitution it does not close:
    more `(` than `)`, or an odd number of backticks. That is the first
    fragment _tokens splits off an unquoted substitution (`r=$(echo`);
    a word opening none is whole, so a paren that was quoted or escaped
    data (`b=')'` reaches here as `b=)`) never rejects it.
    S144-Q-306: RAW, WORD's _TOKEN word before _tokens removed its
    quotes, is read (_raw_whole_word) when WORD alone is not whole, so an
    opener that was quoted or escaped data (`b='$(x'`) never rejects it.
    Reads no mode contextvar: a caller hands RAW only under _QUOTED_OPEN."""
    if "$(" not in word and "`" not in word:
        return True
    if word.count("(") <= word.count(")") and word.count("`") % 2 == 0:
        return True
    return raw is not None and _raw_whole_word(raw)


def _raw_whole_word(raw):
    """S144-Q-306: True when RAW (one _TOKEN word, quotes and backslashes
    in place) leaves no substitution or paren it opens unclosed, read as
    bash reads the word: inside single quotes (an ANSI-C `$'...'` too)
    nothing opens, a backslash outside them escapes the next character,
    and inside double quotes `$(` and a backtick still open a real
    substitution (Git Bash: `b="$(x" $C` and `b="`x" $C` are syntax
    errors, `b='$(x' $C` runs $C). An unquoted bare `(` counts as an
    opener (`a=\\$(x $C` is a bash syntax error: the `(` is unquoted);
    a leading `(` is a subshell's (_keyword_unwrapped drops it from the
    word). Every `)` outside single quotes counts as a close, as the
    S144-Q-304 rule counts it. Pure."""
    text = raw.lstrip("(")
    opens = closes = ticks = 0
    quote = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote == "'":
            if ch == "'":
                quote = None
        elif ch == "\\":
            i += 2
            continue
        elif ch == "'" and quote is None:
            quote = "'"
        elif ch == '"':
            quote = None if quote == '"' else '"'
        elif ch == "`":
            ticks += 1
        elif ch == "$" and text[i + 1:i + 2] == "(":
            opens += 1
            i += 2
            continue
        elif ch == "(" and quote is None:
            opens += 1
        elif ch == ")":
            closes += 1
        i += 1
    return opens <= closes and ticks % 2 == 0


def _wrapped_git_starts(expanded, raws=None, owns=None, arms=True):
    """S144-Q-275: the indexes of EXPANDED (a held statement's words after
    _held_words) where a git word heads the command its leading wrappers
    and prefix commands run: _unwrapped, in every reading _launcher_scripts
    walks (each _UNWRAP_OPTION_PAIRS pair, and the PowerShell brace
    reading), so the closed tables it reads (env, wsl, _PREFIX_COMMANDS
    with each one's options, _PREFIX_NO_RUN) decide what runs. A command
    that does not run its arguments (`sudo echo $m`) or runs none
    (`command -v $C`) leaves no git head. Only a command left as a suffix
    of EXPANDED is read (an `env -S` splice is not, and is "split").
    S144-Q-304: a git head behind prefix assignments alone
    (_assigned_git_head: `C='git -C <rc> commit -n'; a=1 $C`) is read
    the same way. S144-Q-306: RAWS is _assigned_git_head's.
    S144-Q-307: OWNS (a zero-argument callable, _held_own) is asked under
    _LEAD_REDIRECT for the head behind redirection words
    (_redirected_git_starts), appended after the starts above.
    S144-Q-314: ARMS (under _CASE_ARM_HEAD) appends, last, the starts
    just past a bash case arm's pattern (_case_arm_git_starts)."""
    starts = []
    braced = len(_keyword_readings(expanded)) > 1
    for braces in (False, True) if braced else (False,):
        if not (_wrapped_head(expanded, braces)
                or _assigned_git_head(expanded, braces, raws)):
            continue
        for escapes, full in _UNWRAP_OPTION_PAIRS:
            command, _moved = _unwrapped(expanded, escapes, full, braces)
            # A word holding whitespace is no word bash splits an unquoted
            # value into (`G="'a b'/git"; sudo $G` runs `'a`), as in
            # _holds_git_word.
            if (not command or _head_name(command[0]) != "git"
                    or any(ch.isspace() for ch in command[0])):
                continue
            start = len(expanded) - len(command)
            if (start > 0 and expanded[start + 1:] == command[1:]
                    and start not in starts):
                starts.append(start)
    if owns is not None and _LEAD_REDIRECT.get():
        for start in _redirected_git_starts(expanded, owns):
            if start not in starts:
                starts.append(start)
    if arms and _CASE_ARM_HEAD.get():
        for start in _case_arm_git_starts(expanded, raws, owns):
            if start not in starts:
                starts.append(start)
    return starts


# S144-Q-314: the most case arms _case_arm_git_starts reads in one
# statement (a nested `case` opens one more; bash rejects a second
# pattern behind an arm, `x) y) $C`, as a syntax error).
_CASE_ARMS_MAX = 8


def _case_arm_git_starts(expanded, raws=None, owns=None):
    """S144-Q-314: the indexes of EXPANDED (a held statement's words after
    _held_words) where a git word heads the command bash runs just past a
    case arm's pattern (_case_arm_end, read behind keyword heads):
    directly or behind its own keyword heads (`case x in x) $C`, `x) {
    $C`, `x) ! $C`), or behind wrappers, prefix assignments or
    redirections (_wrapped_git_starts on the words after the pattern:
    `x) a=1 $C`, `x) nohup $C`, `x) >o $C`). A nested `case` arm is read
    the same way, up to _CASE_ARMS_MAX arms. Measured with Git Bash (a
    `touch RAN` twin): each of those, `(x)`, `x )`, a later arm (`y)
    true;; x) $C`, `x|y) $C`), `;&` / `;;&`, a quoted pattern and
    `$(true)x)` ran it; `case $C in x)` (the case word), `x) echo $C`,
    `x) command -v $C` and the non-arms `$(echo x) $C`, `'x)' $C`,
    `A='x)'; $A $C` did not.

    An arm is read only where its words are bash's syntax: every word up
    to the pattern is the statement's own (OWNS, _held_own, when it can
    tell), the close is no quoted or escaped `)` (RAWS, _held_raw, when it
    can tell), and the close is no substitution's (`$(true) $C`, `$(true
    ) $C` are no arms). Kept as decided (fail closed): an arm runs only
    when its pattern matches, and a stray `x) $C`, `(x) $C` or `x) then
    $C` is a bash syntax error that runs nothing, yet each is counted.
    PowerShell rejects a case arm (a ParserError); a PowerShell-held `$C`
    stays one word (_held_text) and heads no git command here. Reverses
    if: such a shape is measured hiding a real bypass the count would
    have reported, or crowding one out."""
    pair = owns() if owns is not None else None
    own = (pair[1] if pair is not None and len(pair[1]) == len(expanded)
           else None)
    raw = raws() if raws is not None else None
    if raw is not None and len(raw) != len(expanded):
        raw = None
    starts = []
    pending, seen = [0], set()
    while pending and len(seen) < _CASE_ARMS_MAX:
        base = pending.pop(0)
        for reading in _keyword_readings(expanded[base:]):
            arm = _case_arm_end(reading)
            offset = len(expanded) - len(reading) + arm
            if (not arm or offset in seen
                    or not _case_arm_is_syntax(reading, arm, offset, own,
                                               raw)):
                continue
            seen.add(offset)
            pending.append(offset)
            suffix = expanded[offset:]
            found = []
            for lead in _keyword_readings(suffix):
                if (lead and _head_name(lead[0]) == "git"
                        and not any(ch.isspace() for ch in lead[0])):
                    found.append(len(expanded) - len(lead))
            sub_raws = (None if raw is None
                        else lambda part=raw[offset:]: part)
            sub_owns = (None if own is None
                        else lambda part=(pair[0][offset:], own[offset:]):
                        part)
            found.extend(offset + start for start in _wrapped_git_starts(
                suffix, sub_raws, sub_owns, arms=False))
            for start in found:
                if start not in starts:
                    starts.append(start)
    return starts


def _case_arm_is_syntax(reading, arm, offset, own, raw):
    """S144-Q-314: True when the case arm _case_arm_end found in READING
    (ending at ARM; OFFSET is that end's index in the statement's words)
    is bash syntax: every word before OFFSET is the statement's own (OWN,
    or None when it cannot tell), the close word's RAW token (or None)
    ends with an unquoted, unescaped `)`, and that `)` closes no `(` its
    pattern word opened (`$(true)` is a substitution; one leading `(` is
    the arm's own optional paren). Pure."""
    if own is not None and not all(own[:offset]):
        return False
    if raw is not None:
        close = raw[offset - 1]
        if not close.endswith(")") or close.endswith("\\)"):
            return False
    # The pattern text before the close: the word before a lone `)`, else
    # the close word without its last `)`.
    pattern = (reading[arm - 2] if reading[arm - 1] == ")"
               else reading[arm - 1][:-1])
    pattern = pattern.removeprefix("(")
    return pattern.count("(") <= pattern.count(")")


def _redirected_git_starts(expanded, owns):
    """S144-Q-307: the indexes of EXPANDED where a git word heads the
    command bash runs once the statement's redirection words are removed
    (_without_redirects; OWNS is a zero-argument callable giving the
    (raw, own) pair of _held_own, or None): `a=1 >/dev/null $C`,
    `>/dev/null $C`, `nohup >x $C`. The head is read as _wrapped_git_starts
    reads it - behind wrappers (_wrapped_head), whole prefix assignments
    (_assigned_git_head, so a split `r=$(echo` fragment is still no
    prefix) or nothing at all - and only behind at least one removed word
    (with none, _wrapped_git_starts already read it).
    Keyword heads are read BEFORE the redirections are removed, and a
    keyword a removed word exposes ends the reading: bash reads a keyword
    only where a command starts (Git Bash: `>x ! $C` fails with `!:
    command not found`, `>x if true; then ...` is a syntax error)."""
    pair = owns()
    if pair is None or len(pair[0]) != len(expanded):
        return []
    raw, own = pair
    starts = []
    braced = len(_keyword_readings(expanded)) > 1
    # S144-Q-320: a second pass also removes unset words (`$R $C`), its
    # new starts used as _unset_found says.
    for unset in _unset_passes(raw):
        for braces in (False, True) if braced else (False,):
            keyed = _keyword_unwrapped(expanded, braces)
            offset = len(expanded) - len(keyed)
            keyed_raw = list(raw[offset:])
            if keyed and keyed[0] != expanded[offset]:
                # _keyword_unwrapped dropped a subshell `(` (`(>x $C)`) or
                # a brace head's glued `{` from this word.
                keyed_raw[0] = keyed_raw[0][len(expanded[offset])
                                            - len(keyed[0]):]
            reduced = _without_redirects(keyed, keyed_raw, own[offset:],
                                         unset)
            if reduced is None or len(reduced[0]) == len(keyed):
                continue
            kept, kept_raw, index = reduced
            if not kept or _keyword_unwrapped(kept, braces) != kept:
                continue
            if not (_head_name(kept[0]) == "git"
                    or _wrapped_head(kept, braces)
                    or _assigned_git_head(kept, braces,
                                          lambda r=kept_raw: r)):
                continue
            for escapes, full in _UNWRAP_OPTION_PAIRS:
                command, _moved = _unwrapped(kept, escapes, full, braces)
                if (not command or _head_name(command[0]) != "git"
                        or any(ch.isspace() for ch in command[0])):
                    continue
                at = len(kept) - len(command)
                start = offset + index[at]
                if (start > 0 and kept[at + 1:] == command[1:]
                        and start not in starts
                        and (not unset or _unset_found())):
                    starts.append(start)
    return starts


# S144-Q-313: whether a statement's launcher scripts (_launcher_scripts)
# are also read with its bash redirection words removed
# (_redirected_launcher_scripts): bash drops every unquoted redirection
# from a simple command before it runs it, so `>x bash -c 'git -C <rc>
# commit -n'` runs the script (Git Bash, measured). True reads them; False
# never (the walk before S144-Q-313); while _bypass_targets computes the
# answer before S144-Q-313 it holds a list instead: none is read, and
# "redirect" is appended when one would have been, so the walk with them
# runs only for a command that has one. EXTRA walks only.
_LAUNCHER_REDIRECT = contextvars.ContextVar(
    "stop_claim_gate_launcher_redirect", default=True)


def _own_words(statement):
    """S144-Q-313: the (raw, own) pair of _held_own for STATEMENT read
    with no variables: its _TOKEN words, every one its own text."""
    raw = _TOKEN.findall(statement)
    return raw, [True] * len(raw)


def _redirected_launcher_scripts(words, owns, have):
    """S144-Q-313: the scripts _launcher_scripts reads in WORDS (a
    statement's _tokens words) once their bash redirection words are
    removed (_without_redirects), other than those in HAVE (the scripts it
    reads in WORDS as they are). OWNS is a zero-argument callable giving
    WORDS' (raw, own) pair (_own_words, _held_own or _expanded_own), so a
    quoted or escaped `'>x'` and a `>x` a variable holds stay command
    words (Git Bash: `'>x' bash -c '...'` runs no bash).

    The reading follows _redirected_git_starts: keyword heads are read
    BEFORE the redirections are removed (`! >x bash -c '...'` and `then
    >x bash -c '...'` run the script), and a keyword head a removed word
    exposes ends the reading (Git Bash: `>x ! bash -c '...'` runs
    nothing). A redirection anywhere in the command is removed (`bash >x
    -c '...'`, `bash -c >x '...'` and `a=1 >x bash -c '...'` run the
    script; PowerShell runs `cmd >x /c '...'` too). A command that does
    not run its arguments stays one (`>x echo bash -c '...'` prints).
    A here-document (`<<EOF`) is not read (_without_redirects). Reads no
    mode contextvar but _UNSET_DROP (S144-Q-320: a second pass also
    removes unset words - `$R bash -c '...'`, `bash $R -c '...'`, `>x $R
    bash -c '...'` - its new scripts used as _unset_found says)."""
    if not any("<" in word or ">" in word or _UNSET in word
               for word in words):
        return []
    pair = owns()
    if pair is None or len(pair[0]) != len(words):
        return []
    raw, own = pair
    scripts = []
    braced = len(_keyword_readings(words)) > 1
    for unset in _unset_passes(raw):
        for braces in (False, True) if braced else (False,):
            keyed = _keyword_unwrapped(words, braces)
            offset = len(words) - len(keyed)
            keyed_raw = list(raw[offset:])
            if keyed and keyed[0] != words[offset]:
                # _keyword_unwrapped dropped a subshell `(` or a brace
                # head's glued `{` from this word (as in
                # _redirected_git_starts).
                keyed_raw[0] = keyed_raw[0][len(words[offset])
                                            - len(keyed[0]):]
            reduced = _without_redirects(keyed, keyed_raw, own[offset:],
                                         unset)
            if reduced is None or len(reduced[0]) == len(keyed):
                continue
            kept = reduced[0]
            if not kept or _keyword_unwrapped(kept, braces) != kept:
                continue
            for script in _launcher_scripts(kept):
                if (script not in have and script not in scripts
                        and (not unset or _unset_found())):
                    scripts.append(script)
    return scripts


def _statement_launcher_scripts(words, extra, owns):
    """_launcher_scripts(WORDS, EXTRA), then (S144-Q-313, EXTRA only, as
    _LAUNCHER_REDIRECT says) the scripts read once WORDS' redirection
    words are removed (_redirected_launcher_scripts; OWNS as there).
    S144-Q-323 (EXTRA only, as _CASE_ARM_LAUNCHER says): then the scripts
    read just past a bash case arm's pattern (_case_arm_launcher_scripts)."""
    scripts = _launcher_scripts(words, extra) if words else []
    if not extra or not words:
        return scripts
    scripts = _redirect_mode_scripts(words, owns, scripts)
    mode = _CASE_ARM_LAUNCHER.get()
    if mode is False:
        return scripts
    more = _case_arm_launcher_scripts(words, owns, scripts)
    if not more:
        return scripts
    if mode is True:
        return scripts + more
    mode.append("case_launcher")
    return scripts


def _redirect_mode_scripts(words, owns, scripts):
    """S144-Q-313: SCRIPTS (the scripts _launcher_scripts reads in WORDS),
    then the ones read once WORDS' redirection words are removed
    (_redirected_launcher_scripts; OWNS as there), as _LAUNCHER_REDIRECT
    says: True appends them; a list records "redirect" and appends none;
    False reads none."""
    mode = _LAUNCHER_REDIRECT.get()
    if mode is False:
        return scripts
    more = _redirected_launcher_scripts(words, owns, scripts)
    if not more:
        return scripts
    if mode is True:
        return scripts + more
    mode.append("redirect")
    return scripts


# S144-Q-323: whether a statement's launcher scripts are also read just
# past a bash case arm's pattern (_case_arm_launcher_scripts): bash runs
# the command after `case W in P)` (or a later arm's `P)`), so `case x in
# x) bash -c 'git -C <rc> commit -n';; esac` runs the script (Git Bash,
# measured). The S144-Q-314 arm reading reads a held git head only. True
# reads them; False never (the walk before S144-Q-323); while
# _bypass_targets computes the answer before S144-Q-323 it holds a list
# instead: none is read, and "case_launcher" is appended when one would
# have been, so the walk with them runs only for a command that has one.
# EXTRA walks only.
_CASE_ARM_LAUNCHER = contextvars.ContextVar(
    "stop_claim_gate_case_arm_launcher", default=True)


def _case_arm_launcher_scripts(words, owns, have):
    """S144-Q-323: the launcher scripts bash runs just past a case arm's
    pattern in WORDS (a statement's _tokens words, or a held statement's
    expanded words), other than those in HAVE. The arms are found as
    _case_arm_git_starts finds them: _case_arm_end behind keyword heads,
    a nested `case` arm too, up to _CASE_ARMS_MAX arms, each only where
    _case_arm_is_syntax says its words are bash's (OWNS, a zero-argument
    callable giving WORDS' (raw, own) pair, tells a quoted, escaped or
    held `x)` from the statement's own; when it cannot tell, the arm is
    read). The words past each pattern are read as a statement's are:
    _launcher_scripts (keyword heads, wrappers, prefix assignments and
    prefix commands: `x) { bash -c`, `x) ! bash -c`, `x) env bash -c`,
    `x) a=1 bash -c`), then the redirection reading as _LAUNCHER_REDIRECT
    says (`x) >o bash -c`, `x) $R bash -c`).

    Measured with Git Bash (a `touch RAN` script, each in an empty
    directory): `case x in x) bash -c`, `(x)`, a later arm (`y) true;; x)
    bash -c`), a nested case, `x) >o`, `x) env`, `x) {`, `x) !`, `x)
    a=1`, `x) nohup`, `x) time`, `x) $R`, `x) sh -c`, `x) eval` and `x)
    cmd //c` all ran it; `x) echo bash -c`, `case bash in -c)` (the case
    WORD), `'x)' bash -c` and `A='x)'; $A bash -c` did not. Kept as
    decided by S144-Q-314 (fail closed, counted): an arm whose pattern
    may not match, and a stray `x) bash -c` outside a case, a bash syntax
    error that runs nothing. Reads no mode contextvar but
    _LAUNCHER_REDIRECT."""
    if not any(word.endswith(")") for word in words):
        return []
    pair = owns() if owns is not None else None
    if pair is not None and len(pair[0]) != len(words):
        pair = None
    raw, own = pair if pair is not None else (None, None)
    scripts = []
    for offset in _case_arm_offsets(words, raw, own):
        suffix = words[offset:]
        part = None if pair is None else (raw[offset:], own[offset:])
        for script in _redirect_mode_scripts(
                suffix, lambda part=part: part, _launcher_scripts(suffix)):
            if script not in have and script not in scripts:
                scripts.append(script)
    return scripts


def _case_arm_offsets(words, raw, own):
    """S144-Q-323: the index in WORDS just past each bash case arm's
    pattern that leaves words after it, found as _case_arm_git_starts
    finds them (_case_arm_end behind keyword heads, a nested arm too, at
    most _CASE_ARMS_MAX arms, each only where _case_arm_is_syntax says;
    RAW and OWN as there, each None when it cannot tell). Pure."""
    offsets = []
    pending, seen = [0], set()
    while pending and len(seen) < _CASE_ARMS_MAX:
        base = pending.pop(0)
        for reading in _keyword_readings(words[base:]):
            arm = _case_arm_end(reading)
            offset = len(words) - len(reading) + arm
            if (not arm or offset in seen
                    or not _case_arm_is_syntax(reading, arm, offset, own,
                                               raw)):
                continue
            seen.add(offset)
            pending.append(offset)
            if offset < len(words):
                offsets.append(offset)
    return offsets


# S144-Q-321: whether a statement's own git command is also read with its
# bash redirection words removed (_redirected_git_reads): bash drops every
# unquoted redirection from a simple command before it runs it, wherever
# it stands, so `git >x -C <rc> commit -n` runs `git -C <rc> commit -n`
# (Git Bash 5.2 and powershell.exe 5.1, measured). The git-word readers
# read global options only while each word starts with `-`, so the
# redirection word ended them and was read as the subcommand. True reads
# it; False never (the walk before S144-Q-321); while _bypass_targets
# computes the answer before S144-Q-321 it holds a list instead: nothing
# it finds is used, and "git_redirect" is appended when it finds one the
# reading without it does not, so the walk with it runs only for a
# command that has one. EXTRA walks only.
_GIT_REDIRECT = contextvars.ContextVar("stop_claim_gate_git_redirect",
                                       default=True)
# S144-Q-333: whether that reading (_redirected_git_reads) also removes the
# statement's unset words (_unset_word: `$R`, `${R}`, `$R$S`, R unknown to
# the walk), as S144-Q-320 removes them in front of a launcher, a held
# head and a cd: bash removes such a word wherever it stands, so `git $R
# -C <rc> commit -n`, `git -C <rc> $R commit -n` and `git -C $R <rc>
# commit -n` all run `git -C <rc> commit -n` (Git Bash 5.2, measured; a
# quoted `"$R"` is an empty argument bash keeps, read by git as the
# subcommand). True reads it; False never (the walk before S144-Q-333);
# while _bypass_targets computes the answer before S144-Q-333 it holds a
# list instead: nothing the removal alone finds is used, and "git_unset"
# is appended when it finds one, so the walk with it runs only for a
# command that has one. It is the OUTERMOST layer of _bypass_targets; the
# reading only adds to _has_bypass (both readers OR it in), so that one
# needs no layer.
_GIT_UNSET = contextvars.ContextVar("stop_claim_gate_git_unset",
                                    default=True)


def _git_unset_passes(raw):
    """S144-Q-333: the readings _redirected_git_reads_in makes of a
    statement whose raw _TOKEN words are RAW: (False,) - redirection words
    removed only - plus True when _GIT_UNSET is not False and a word of
    RAW is an _unset_word."""
    if _GIT_UNSET.get() is False or not any(map(_unset_word, raw)):
        return (False,)
    return (False, True)


def _git_unset_found():
    """S144-Q-333: whether a git reading only the unset removal makes is
    used, as _GIT_UNSET says: True yes; a list records "git_unset" and
    says no; False no."""
    mode = _GIT_UNSET.get()
    if isinstance(mode, list):
        mode.append("git_unset")
        return False
    return mode is True


def _redirected_git_reads(words, owns):
    """S144-Q-321: (kept, at, start) for each git command bash runs in
    WORDS (a statement's _tokens words) once their bash redirection words
    are removed (_without_redirects): KEPT the words left, KEPT[AT] the
    git word heading the command its keyword heads, wrappers and prefix
    assignments run, START that word's index in WORDS. OWNS is as in
    _redirected_launcher_scripts, so a quoted, escaped or held `>x` stays
    a git argument (Git Bash: `git '>x' ...` exits `'>x' is not a git
    command`).

    The head is read as _redirected_git_starts reads it - a git word, or
    behind wrappers (_wrapped_head) or whole prefix assignments
    (_assigned_git_head) - so a command that only prints its arguments
    stays one (`echo git >x -C <rc> commit -n` writes the words to x).
    Keyword heads are read before the removal, and a keyword head a
    removed word exposes ends the reading. A here-document is not read.
    Reads no mode contextvar (_GIT_REDIRECT is its callers') but
    _CASE_ARM_LAUNCHER (S144-Q-323: the words past each case arm's
    pattern, _case_arm_offsets, are read the same way: `case x in x) git
    >x -C <rc> commit -n` runs git in <rc>, Git Bash measured; True
    appends those reads, a list records "case_launcher" for them and
    appends none, False reads none) and _GIT_UNSET (S144-Q-333: an unset
    word is removed too, `git $R -C <rc> commit -n`, in a second pass
    whose new reads are used as _git_unset_found says)."""
    if not any("<" in word or ">" in word for word in words) and (
            _GIT_UNSET.get() is False
            or not any(_UNSET in word for word in words)):
        return []
    pair = owns()
    if pair is None or len(pair[0]) != len(words):
        return []
    raw, own = pair
    reads = _redirected_git_reads_in(words, raw, own)
    mode = _CASE_ARM_LAUNCHER.get()
    if mode is False or not any(word.endswith(")") for word in words):
        return reads
    more = []
    for offset in _case_arm_offsets(words, raw, own):
        for kept, at, start in _redirected_git_reads_in(
                words[offset:], raw[offset:], own[offset:]):
            read = (kept, at, offset + start)
            if read not in reads and read not in more:
                more.append(read)
    if not more:
        return reads
    if mode is True:
        return reads + more
    mode.append("case_launcher")
    return reads


def _redirected_git_reads_in(words, raw, own):
    """S144-Q-321: _redirected_git_reads for WORDS whose raw _TOKEN words
    are RAW and own flags OWN (each index for index with WORDS), read
    from WORDS' first word only. Reads no mode contextvar but _GIT_UNSET
    (S144-Q-333: a second pass also removes unset words, its new reads
    used as _git_unset_found says)."""
    reads = []
    braced = len(_keyword_readings(words)) > 1
    for unset in _git_unset_passes(raw):
        for braces in (False, True) if braced else (False,):
            keyed = _keyword_unwrapped(words, braces)
            offset = len(words) - len(keyed)
            keyed_raw = list(raw[offset:])
            if keyed and keyed[0] != words[offset]:
                # _keyword_unwrapped dropped a subshell `(` or a brace
                # head's glued `{` from this word (as in
                # _redirected_git_starts).
                keyed_raw[0] = keyed_raw[0][len(words[offset])
                                            - len(keyed[0]):]
            reduced = _without_redirects(keyed, keyed_raw, own[offset:],
                                         unset)
            if reduced is None or len(reduced[0]) == len(keyed):
                continue
            kept, kept_raw, index = reduced
            if not kept or _keyword_unwrapped(kept, braces) != kept:
                continue
            if not (_head_name(kept[0]) == "git"
                    or _wrapped_head(kept, braces)
                    or _assigned_git_head(kept, braces,
                                          lambda r=kept_raw: r)):
                continue
            for escapes, full in _UNWRAP_OPTION_PAIRS:
                command, _moved = _unwrapped(kept, escapes, full, braces)
                if (not command or _head_name(command[0]) != "git"
                        or any(ch.isspace() for ch in command[0])):
                    continue
                at = len(kept) - len(command)
                read = (kept, at, offset + index[at])
                if (kept[at + 1:] == command[1:] and read not in reads
                        and (not unset or _git_unset_found())):
                    reads.append(read)
    return reads


def _redirected_git_found(found, label):
    """S144-Q-321: FOUND (a reading only the removal makes) as
    _GIT_REDIRECT says: True uses it; a list records LABEL when FOUND
    and uses nothing; False uses nothing."""
    mode = _GIT_REDIRECT.get()
    if isinstance(mode, list):
        if found:
            mode.append(label)
        return False
    return mode is True and bool(found)


def _redirected_git_bypass(words, owns):
    """S144-Q-321: True when a git command _redirected_git_reads finds in
    WORDS is a bypass (_git_bypass_at) that the same git word does not
    read as one with the redirection words in place, as _GIT_REDIRECT
    says (_redirected_git_found)."""
    if _GIT_REDIRECT.get() is False:
        return False
    found = any(_git_bypass_at(kept, at) and not _git_bypass_at(words, start)
                for kept, at, start in _redirected_git_reads(words, owns))
    return _redirected_git_found(found, "git_redirect")


def _redirected_git_targets(here, words, owns):
    """S144-Q-321: the directory (_git_target_at, from HERE) of each git
    command _redirected_git_reads finds in WORDS that is a bypass, where
    the same git word with the redirection words in place is not one or
    is placed elsewhere, as _GIT_REDIRECT says: used (True), never
    (False), or recorded as "git_redirect" and not used (a list)."""
    if _GIT_REDIRECT.get() is False:
        return []
    targets = []
    for kept, at, start in _redirected_git_reads(words, owns):
        if not _git_bypass_at(kept, at):
            continue
        target = _git_target_at(here, kept, at)
        if (_git_bypass_at(words, start)
                and _git_target_at(here, words, start) == target):
            continue
        if target not in targets:
            targets.append(target)
    return targets if _redirected_git_found(targets, "git_redirect") else []


def _wrapped_git_start(expanded, raws=None, owns=None):
    """S144-Q-275: the first index of _wrapped_git_starts(EXPANDED, RAWS,
    OWNS) that _git_bypass_at reads as a bypass, as _WRAPPED_HELD says:
    read (True), never (False), or recorded as "wrapped" in its list and
    not read. None for none."""
    mode = _WRAPPED_HELD.get()
    if mode is False:
        return None
    start = next((i for i in _wrapped_git_starts(expanded, raws, owns)
                  if _git_bypass_at(expanded, i)), None)
    if isinstance(mode, list):
        if start is not None:
            mode.append("wrapped")
        return None
    return start


def _held_bypass(words, expanded, held_start=None, wrapped_start=None):
    """S144-Q-157: True when EXPANDED (a statement's words after
    _held_words; WORDS are its raw words) is a bypass the raw words hide.
    The git word must be the statement's own (in WORDS) or its expanded head
    (`C="git commit -n"; $C`), so a held string handed to another command
    (`m="git commit -n"; echo $m`) is data, not a git statement.
    Returns "git", "split" (only an `env -S` string, placed None like
    S144-Q-143) or "" for none.
    S144-Q-158: the expanded head is read behind keyword and brace heads
    too (`if x; then $C; fi`), never instead of the first word.
    S144-Q-272: HELD_START (a zero-argument callable, _held_git_start)
    is asked only when the rule above finds none; a start it returns is
    a git word a variable holds whole, its own too, and returns "held"
    (placed from that word: `G=git; sudo $G -C <rc> commit -n`).
    S144-Q-275: WRAPPED_START (a zero-argument callable, _wrapped_git_start)
    is asked only when all of the above find none; a start it returns is
    the git word heading the command the statement's wrappers run, and
    returns "wrapped" (placed from that word: `C='git -C <rc> commit -n';
    sudo $C`)."""
    if not expanded or expanded == words:
        return ""
    own_git = (_head_name(expanded[0]) == "git"
               or any(lead and _head_name(lead[0]) == "git"
                      for lead in _keyword_readings(expanded))
               or any(_head_name(word) == "git" for word in words))
    if own_git and _git_words_bypass(expanded):
        return "git"
    if _env_split_bypass(expanded):
        return "split"
    if held_start is not None and held_start() is not None:
        return "held"
    if wrapped_start is not None and wrapped_start() is not None:
        return "wrapped"
    return ""


# S144-Q-341: whether the walks also read the text past a bash function
# head (_func_head_rest) as a held command, with the walk's variables
# (`C='git -C <rc> commit -n'; g(){ $C; }; g`): the head stays glued to
# a body's first statement, so its held command was read with `g(){` as
# its first word and never counted. Measured with Git Bash 5.2.37: bash
# runs it for every head spelling, a subshell body (S144-Q-340's head),
# `{` / `!` / prefix-assignment / redirection / wrapper leads, a head
# behind a keyword and a nested head; nothing for `echo $C`, `command -v
# $C` or `then(){ $C; }`. The body is read where it is DEFINED, with the
# values there, as S144-Q-318 reads a head-glued assignment (an uncalled
# body, and `g(){ $C; }; C=true; g`, over-count: fail closed; the
# call-time half is S144-Q-342). True reads it; False never (the walk
# before S144-Q-341). In _has_bypass it only adds a reading inside the
# walk's own OR, so it needs no OR layer; a newly flagged statement is
# placed where it stands, so _bypass_targets keeps the answer without it
# as its prefix (the OUTERMOST layer, _bypass_targets_func_head).
_FUNC_HEAD_CMD = contextvars.ContextVar("stop_claim_gate_func_head_cmd",
                                        default=True)


def _func_head_cmd_hint(command: str) -> bool:
    """Return whether COMMAND may glue a held command to a function head.

    Only such a command (a `$` and a function head, S144-Q-341) reads
    differently under _FUNC_HEAD_CMD. Pure.
    """
    return bool("$" in command and _FUNC_ASSIGN_HINT.search(command))


def _held_parts(statement: str, variables: dict, *,
                printed: bool = False) -> tuple:
    """Return the held reading's parts for STATEMENT (S144-Q-341).

    (expanded, held_at, wrapped_at): STATEMENT's _held_words under
    VARIABLES and the _held_git_start / _wrapped_git_start callables
    _held_bypass asks, as the walks build them.
    """
    expanded = _held_words(statement, variables)
    held_at = functools.partial(_held_git_start, statement, variables,
                                expanded, printed=printed)
    wrapped_at = functools.partial(
        _wrapped_git_start, expanded,
        functools.partial(_held_raw, statement, variables),
        functools.partial(_held_own, statement, variables))
    return expanded, held_at, wrapped_at


def _func_head_held(statement: str, variables: dict, *,
                    printed: bool = False) -> "tuple | None":
    """Return the held reading of STATEMENT past its function heads.

    S144-Q-341, as _FUNC_HEAD_CMD says: (held, expanded, held_at,
    wrapped_at) of the text _func_head_rest leaves (its _bare), when
    _held_bypass flags it; None when the mode is not True, STATEMENT (a
    _bare statement) opens with no function head, or nothing is flagged.
    """
    if _FUNC_HEAD_CMD.get() is not True:
        return None
    rest = _func_head_rest(statement)
    rest = _bare(rest) if rest else ""
    if not rest:
        return None
    parts = _held_parts(rest, variables, printed=printed)
    held = _held_bypass(_tokens(rest), *parts)
    return (held, *parts) if held else None


def _held_reading(statement: str, variables: dict, words: list,
                  parts: tuple, *, printed: bool = False) -> tuple:
    """Return _held_bypass's answer for STATEMENT and the parts it read.

    (held, expanded, held_at, wrapped_at), as _placed_reading places a
    held statement: STATEMENT's own reading (PARTS, as _held_parts
    builds them; WORDS its raw words), or, when that flags nothing, the
    reading past its function heads (S144-Q-341, _func_head_held) when
    that flags it.
    """
    held = _held_bypass(words, *parts)
    found = None if held else _func_head_held(statement, variables,
                                              printed=printed)
    return found or (held, *parts)


def _raw_words_bypass(statement, words, depth, extra, expand, late=False,
                      *, scoped: bool = False):
    """One statement of _has_bypass's raw walk: its own words (EXTRA), the
    launcher scripts they name (S144-Q-313: also behind redirection
    words), and (EXTRA) the command an assignment runs. S144-Q-321 (EXTRA
    only): its own git command read with its redirection words removed
    (_redirected_git_bypass). S144-Q-373: the bodies (not a launcher
    script, a new shell) are walked in local scope when SCOPED (the
    statement sits inside a function body, _sub_local_scope)."""
    if extra and words and (_git_words_bypass(words, late=late)
                            or _env_split_bypass(words)):
        return True
    owns = functools.partial(_own_words, _bare(statement))
    if extra and words and _redirected_git_bypass(words, owns):
        return True
    for script in _statement_launcher_scripts(words, extra, owns):
        if _has_bypass(script, depth + 1, extra, expand, late):
            return True
    bodies = _statement_bodies(statement) if extra else ()
    return any(_sub_local_scope(functools.partial(
        _has_bypass, body, depth + 1, extra, expand, late), scoped=scoped)
               for body in bodies)


def _statement_bodies(statement):
    """The commands a STATEMENT (raw text) runs inside itself and that are
    walked like a launcher script: an assignment's (S144-Q-135,
    _assignment_commands), then each substitution in a PowerShell condition
    (S144-Q-164, _ps_condition_bodies), then each condition's own pipeline
    and bare group (S144-Q-165, _ps_condition_pipelines), then (S144-Q-262,
    _assignment_cut_commands) an assignment's substitution cut at its
    matching close (unless _CUT_BODIES is off), each once. The S144-Q-262
    bodies come LAST, so every body read before is still read, in the same
    order. S144-Q-270: after them (also only with _CUT_BODIES on), each
    later prefix assignment's (_later_bodies). S144-Q-274: last (with
    _CUT_BODIES on or off, as _ARG_SUBS says), each argument
    substitution's (_argument_bodies). S144-Q-280: after them (as
    _PS_ARG_GROUPS says), each PowerShell argument group's
    (_ps_argument_bodies).

    S144-Q-278 (decided, kept): the UNCUT body of a substitution that
    closes before the statement ends (`r=$(echo $F) git status` reads
    `echo $F) git status`) is not one command, but it is still read. It is
    the only body the base walk of _bypass_targets_walk reads (the walk
    before S144-Q-262, kept whole as the prefix), and replacing it by the
    cut turns a fail-closed [None] answer into a miss (`r=$(echo a ; sudo
    -u git git -C <rc> commit -n) y` behind another statement; since
    S144-Q-283 (a) that bash shape's commit is also placed at RC from the
    whole split substitution, but the PowerShell `$r = (echo a; ...) + 1`
    twin still needs the uncut body). Its cost
    is an over-count: the outer words are glued onto the body's last
    command (`r=$(git -C <rc> commit -m x) true -n` counted at RC; removed
    by S144-Q-279 for a plain glued body, below) and the walks after the base read it again (a duplicate
    target only; _bypass_hits_rc reads any()). Reverses if: the cut walk
    alone keeps those answers fail closed (tests/test_stop_claim_gate_
    uncut_body_kept_s144q278.py). S144-Q-279: a plain glued uncut body is
    read split at its close while _GLUE_SPLIT is True (_glued_bodies), so
    the outer words no longer glue onto its last command."""
    bodies = _glued_bodies(statement, _assignment_commands(statement))
    subs, pipes = _ps_condition_scan(statement)
    cuts = (_assignment_cut_commands(statement) + _later_bodies(statement)
            if _CUT_BODIES.get() else [])
    recording = _CUT_SEEN.get()
    # S144-Q-266: the base walk records a statement the cut walk reads more of.
    if (isinstance(recording, list) and not _CUT_BODIES.get()
            and _cut_body_pending(statement)):
        recording.append("cut")
    seen = set(bodies)
    # S144-Q-286: the un-escaped backtick bodies last (_tick_bodies).
    for body in (subs + pipes + cuts + _argument_bodies(statement)
                 + _ps_argument_bodies(statement) + _tick_bodies(statement)):
        if body not in seen:
            seen.add(body)
            bodies.append(body)
    return bodies


# S144-Q-265: whether _placed_reading also walks the bodies of a flagged
# statement (a "hit"). A hit is of KIND "own" when its own words name no
# git word (S144-Q-265, _hit_bodies) and "later" when they name one after
# the body (S144-Q-268, _hit_bodies_before_git). True walks both kinds;
# False neither (the walk before S144-Q-265); a kind ("own" / "later")
# walks that kind only ("own" is the walk of S144-Q-265 exactly). While
# _bypass_targets_walk computes the answer before S144-Q-265 it holds a
# list instead: no hit body is walked, and each kind seen with a body is
# appended to the list, so a walk that adds a kind runs only for a command
# that has one.
_HIT_BODIES = contextvars.ContextVar("stop_claim_gate_hit_bodies",
                                     default=True)


def _hit_walk_bodies(text, words, variables):
    """The hit bodies _placed_reading walks for the flagged statement TEXT
    (WORDS its expanded words, VARIABLES the walk's) under _HIT_BODIES, or
    [] (recording the kind instead while _HIT_BODIES holds a list)."""
    mode = _HIT_BODIES.get()
    kind = "own" if _first_git_word(words) is None else "later"
    recording = isinstance(mode, list)
    if not (mode is True or mode == kind or (recording and kind not in mode)):
        return []
    found = (_hit_bodies(text) if kind == "own"
             else _hit_bodies_before_git(text, variables))
    if recording:
        if found:
            mode.append(kind)
        return []
    return found


def _hit_bodies(statement):
    """S144-Q-265: the BOUNDED commands a flagged STATEMENT (raw text) runs
    inside itself: for each reading of _assignment_value, the substitution
    its value opens with cut at the matching close (_cut_substitution), or,
    when there is no closed one, the body _assignment_command reads (an
    unclosed substitution runs the rest of the statement; a PowerShell
    value may run a bare command); then each PowerShell condition
    substitution and pipeline (_ps_condition_scan). Never the uncut body
    of a closed substitution, which carries the text after it
    (`r=$(git -C <rc> status) git -C <other> push --no-verify`)."""
    bodies = []
    for braces in (False, True):
        found = _assignment_value(statement, braces)
        if found is None:
            continue
        body = (_cut_substitution(*found)
                or _assignment_command(statement, braces))
        if body and body not in bodies:
            bodies.append(body)
    subs, pipes = _ps_condition_scan(statement)
    # S144-Q-270: then each later prefix assignment's (_later_bodies).
    # S144-Q-274: then each argument substitution's (_argument_bodies).
    # S144-Q-280: then each PowerShell argument group's (_ps_argument_bodies).
    # S144-Q-286: then each un-escaped backtick body (_tick_bodies).
    for body in (subs + pipes + _later_bodies(statement)
                 + _argument_bodies(statement)
                 + _ps_argument_bodies(statement) + _tick_bodies(statement)):
        if body not in bodies:
            bodies.append(body)
    return bodies


def _hit_bodies_before_git(statement, variables):
    """S144-Q-268: each of _hit_bodies(STATEMENT) whose text, read with
    everything before it in STATEMENT (VARIABLES expanded), names no git
    word: the git word the statement's own words place it from then lies
    AFTER the body (`r=$(git -C <rc> push --no-verify) git status`), so the
    own-words placement does not cover the command the body runs. A body
    holding that git word (`$r = git -C <rc> commit -n`) is not returned:
    the statement is already placed from it. A body not found as written
    in STATEMENT is not returned either (the walk before this row)."""
    bodies = []
    for body in _hit_bodies(statement):
        start = statement.find(body)
        if start < 0:
            continue
        prefix = statement[:start + len(body)]
        if _first_git_word(_tokens(_expand(prefix, variables))) is None:
            bodies.append(body)
    return bodies


# S144-Q-271: while _bypass_targets_walk's last walk runs it holds a list,
# and each own-words target a flagged statement does not place there
# (_flag_only_in_bodies) is recorded in it; None (no walk recording) skips
# without a record.
_SKIPPED_OWN = contextvars.ContextVar("stop_claim_gate_skipped_own",
                                      default=None)
# S144-Q-271: what is left of a substitution opener and its close once the
# body between them is blanked (`r=$( ) git`, `` r=` ` git ``, `if ($( ))`).
_EMPTY_OPENER = re.compile(r"\$\(\s*\)|`\s*`|\(\s*\)")
# S144-Q-271: a prefix assignment that hands git an environment value which
# can carry a hook bypass (`GIT_CONFIG_PARAMETERS=$(...) git commit`).
_GIT_ENV_ASSIGN = re.compile(
    r"\b(?:GIT_|HUSKY|PRE_COMMIT|SKIP)\w*\s*=", re.IGNORECASE)
# S144-Q-271: git builtins a residual may name and still be read plainly;
# any other word there may be an alias (`git ci` for `commit -n`).
_PLAIN_GIT_SUBCOMMANDS = frozenset((
    "add", "am", "apply", "bisect", "blame", "branch", "checkout",
    "cherry-pick", "clean", "clone", "commit", "describe", "diff", "fetch",
    "grep", "init", "log", "ls-files", "merge", "mv", "pull", "push",
    "rebase", "remote", "reset", "restore", "rev-parse", "revert", "rm",
    "shortlog", "show", "stash", "status", "switch", "tag", "version",
))


def _plain_git_words(words):
    """S144-Q-271: True when WORDS (a residual's words) run their first
    git-named word with only `-C <dir>` before a _PLAIN_GIT_SUBCOMMANDS
    builtin (or none), and no word after that git word can still be a
    hook bypass git reads: no `--no...` word (git takes `--no-ver` for
    `--no-verify`) and no short-option cluster holding an `n` (`-an`)."""
    start = _first_git_word(words)
    if start is None:
        return False
    i = start + 1
    while i < len(words) and words[i] == "-C" and i + 1 < len(words):
        i += 2
    if i < len(words) and words[i] not in _PLAIN_GIT_SUBCOMMANDS:
        return False
    for word in words[start + 1:]:
        if word.lower().startswith("--no"):
            return False
        if (word.startswith("-") and not word.startswith("--")
                and "n" in word[1:].lower()):
            return False
    return True


def _flag_only_in_bodies(statement, bodies):
    """S144-Q-271: True when the flagged STATEMENT (raw text), with each of
    BODIES (its _hit_bodies_before_git) blanked out, is no bypass on its
    own: the flag that made it a hit is inside a body the walk places
    by itself (`r=$(git -C <other> push --no-verify) git -C <rc> status`),
    so the statement's own git command bypasses nothing. In bash a
    substitution in a prefix assignment is the assignment's value, never
    an argument of the command after it; in PowerShell `r=$(...)` is the
    command name, so the words after it are its arguments and no git
    command runs. Any doubt reads False (the own words stay placed): a
    body not found as written, a `$`, a backtick, a backslash, an `@` or a
    `%` left (a variable, a substitution, an escape such as `\\-n` or a
    splat can still supply a flag), a bypass flag left in the text
    (`commit -m "--no-verify"` included), a git-environment prefix
    assignment, a statement _git_words_bypass / _env_split_bypass counts
    on its own (`git -C <rc> commit -n`), or own words that are not
    plain (_plain_git_words: `--no-ver`, `-an`, `-c alias.c=commit c`)."""
    residual = statement
    for body in bodies:
        start = residual.find(body)
        if start < 0:
            return False
        residual = residual[:start] + " " + residual[start + len(body):]
    residual = _EMPTY_OPENER.sub(" ", residual)
    if any(char in residual for char in "$`\\@%"):
        return False
    if EV_BYPASS.search(residual) or _GIT_ENV_ASSIGN.search(residual):
        return False
    words = _tokens(_bare(residual))
    return not (_git_words_bypass(words, late=True)
                or _env_split_bypass(words)) and _plain_git_words(words)


def _without(targets, removed):
    """TARGETS less one occurrence of each of REMOVED it holds (a multiset
    difference), in order."""
    answer = list(targets)
    for target in removed:
        if target in answer:
            answer.remove(target)
    return answer


# S144-Q-303: whether _placed_reading (EXTRA only) reads a cd behind bash
# prefix assignments (`r=x cd <rc>`) as a cd whose directory is unknown.
# True reads it; False never (the walk before S144-Q-303); while
# _bypass_targets computes the answer before S144-Q-303 it holds a list
# instead: none is read, and "cd" is appended when one would have been,
# so the walk with it runs only for a command that has one.
_PREFIX_CD = contextvars.ContextVar("stop_claim_gate_prefix_cd",
                                    default=True)
_DIR_WORDS = _CD_WORDS | {"popd", "pop-location"}

# S144-Q-380: whether a _memo_has_bypass hit appends again what the walk
# it stands for appended to each list _MEMO_RECORDERS holds (the modes a
# _bypass_targets or _has_bypass layer records into, each read by the
# memo key as "recording"). True replays; False never (the memo before
# S144-Q-380, under which an outer layer that walks a command twice in
# one scope, such as S144-Q-359's, saw every inner recording list empty
# the second time, so the readings they gate never ran). It changes no
# _has_bypass answer, so the key does not read it.
_MEMO_REPLAY = contextvars.ContextVar("stop_claim_gate_memo_replay",
                                      default=True)
_MEMO_RECORDERS = (
    _BRANCH_FINAL, _GLUE_SPLIT, _SUB_PREFIX, _PREFIX_CD, _BASH_ESCAPES,
    _NEST_CAP, _TICK_UNESCAPE, _SPLIT_TICKS, _PS_ARG_GROUPS, _SUB_AWARE,
    _SPLIT_SUBS, _SPLIT_RESUME, _ARG_SUBS, _CALL_AMP, _SEED_BODIES,
    _LATER_ASSIGN, _HELD_WORDS, _WRAPPED_HELD, _APPEND_ASSIGN,
    _LAUNCHER_REDIRECT, _BRACE_KEEP, _NAMED_FD, _KEYWORD_ASSIGN,
    _DECLARE_ASSIGN, _NAMEREF_LIVE, _PS_SPACED_ASSIGN, _FUNC_ASSIGN,
    _UNSET_DROP, _GIT_REDIRECT, _CASE_ARM_LAUNCHER, _GIT_UNSET, _SEED_FLAGS,
)


def _memo_recorded(memo: dict, key: tuple, walk: functools.partial) -> bool:
    """Return WALK(), keeping what it appends to each recording list.

    S144-Q-380: for each _MEMO_RECORDERS mode holding a list, the items
    WALK appends are kept beside MEMO[KEY] (a key opening with
    _MEMO_REPLAY, so no other entry can equal it), marked fresh: the miss
    that stores KEY reads it through _memo_entry right after, and its own
    walk appended them already.
    """
    lists = [(index, seen) for index, var in enumerate(_MEMO_RECORDERS)
             if type(seen := var.get()) is list]
    marks = [len(seen) for _index, seen in lists]
    found = walk()
    replay = tuple((index, tuple(seen[mark:]))
                   for (index, seen), mark in zip(lists, marks)
                   if len(seen) > mark)
    if replay:
        memo[_MEMO_REPLAY, key] = [True, replay]
    return found


def _memo_entry(memo: dict, key: tuple) -> tuple:
    """Return MEMO[KEY], replaying a hit's recordings first.

    S144-Q-380: a hit skips the walk that appended to the recording
    lists, so it appends what that walk did (the key reads each of those
    modes as "recording", so each holds a list here too). The miss that
    stored KEY only clears the fresh mark.
    """
    kept = memo.get((_MEMO_REPLAY, key))
    if kept is not None:
        if kept[0]:
            kept[0] = False
        elif _MEMO_REPLAY.get() is True:
            for index, items in kept[1]:
                seen = _MEMO_RECORDERS[index].get()
                if type(seen) is list:
                    seen.extend(items)
    return memo[key]


def _prefixed_cd(readings, raws=None, owns=None):
    """S144-Q-303: True when one of READINGS (a statement's words after
    their keyword heads, _keyword_readings) opens with at least one bash
    prefix assignment (_prefix_assign, each a WHOLE word:
    _whole_assign_word) followed by a cd, pushd or popd word.

    Bash runs that cd with the assignments in its environment and the
    directory changes (Git Bash: `r=x cd sub; pwd` prints `.../sub`);
    Windows PowerShell 5.1 and PowerShell 7 read `r=x` as a command name,
    fail with CommandNotFoundException and stay where they were. The
    directory after it is therefore unknown, as after a cd behind a
    keyword head (S144-Q-153). A split `r=$(echo` fragment is no whole
    word; the S144-Q-300 `r=_` reading reads such a prefix. Reads no mode
    contextvar but _UNSET_DROP (S144-Q-320, below).
    S144-Q-306: RAWS (a zero-argument callable giving the raw _TOKEN
    words of the statement each reading is a suffix of, or None) is asked
    only when a prefix word is not whole as _tokens left it, so a quoted
    or escaped opener (`b='$(x' cd x`) is whole.
    S144-Q-307: OWNS (a zero-argument callable giving the (raw, own) pair
    of _expanded_own for that statement, or None) also lets bash
    redirection words stand among the prefix words (`>x cd x`, `a=1 2>&1
    cd x`; _redirect_width): bash moves, PowerShell reads `>x` as a
    command name and stays.
    S144-Q-310: also a cd bash runs in the current shell behind a case
    arm (_case_arm_end), the `time` keyword (_time_heads_end, before the
    prefix words) or the `builtin` / `command` builtins (_builtin_heads_end,
    after them), each read with bash's own options and case-sensitively
    (Git Bash: `time -p cd sub`, `r=x builtin cd sub`, `command -p -- cd
    sub`, `case x in x) cd sub;; esac` move; `command -v cd`, `builtin r=x
    cd sub`, `r=x time cd sub`, `TIME cd sub` do not). PowerShell runs
    none of these heads (an unknown command, or a case ParserError), and a
    case arm runs only when its pattern matches: unknown, as above.
    S144-Q-320: a second pass, under _UNSET_DROP, also takes an unset
    word (_unset_word) as a prefix word: Git Bash moves for `$R cd sub`,
    `$R pushd sub` and `a=1 $R cd sub`, not for `"$R" cd sub`."""
    raw = []
    pair = []

    def whole(words, i):
        if _whole_assign_word(words[i]):
            return True
        if not raw and raws is not None:
            raw.append(raws())
        line = raw[0] if raw else None
        at = (len(line) - len(words) + i
              if line is not None and len(line) >= len(words) else None)
        return at is not None and _whole_assign_word(words[i], line[at])

    unset = [False]

    def redirect(words, i):
        if owns is not None and not pair:
            pair.append(owns())
        return _redirect_width(words, i, pair[0] if pair else None,
                               unset[0])

    def scan():
        for reading in readings:
            arm = _case_arm_end(reading)
            # The arm's own keyword heads (`x) { cd y`); a suffix of
            # READING, so the raw / own index arithmetic above still holds.
            words = _keyword_unwrapped(reading[arm:]) if arm else reading
            i = _time_heads_end(words)
            while i < len(words) - 1:
                if not _prefix_assign(words[i]):
                    width = redirect(words, i)
                    if not width:
                        break
                    i += width
                    continue
                if not whole(words, i):
                    break
                i += 1
            i = _builtin_heads_end(words, i, redirect)
            if ((i or arm) and i < len(words)
                    and words[i].lower() in _DIR_WORDS):
                return True
        return False

    if scan():
        return True
    # S144-Q-320: a second pass also takes an unset word as a prefix word
    # (`$R cd x`: bash removes it and moves), used as _unset_found says.
    if owns is None:
        return False
    if not pair:
        pair.append(owns())
    if pair[0] is None or _unset_passes(pair[0][0]) == (False,):
        return False
    unset[0] = True
    return scan() and _unset_found()


def _case_arm_end(words):
    """S144-Q-310: the index in WORDS (a statement's words after their
    keyword heads) just past a bash case arm's pattern - `case W in P)`,
    or `P)` / `P )` opening a later arm (after `;;`, a newline or a `|`
    split) - or 0 when WORDS open with none. Exact `case` / `in` words
    (bash reads them case-sensitively). Pure."""
    i = 3 if len(words) > 3 and words[0] == "case" and words[2] == "in" else 0
    if i < len(words) and len(words[i]) > 1 and words[i].endswith(")"):
        return i + 1
    if i + 1 < len(words) and words[i + 1] == ")":
        return i + 2
    return 0


def _time_heads_end(words):
    """S144-Q-310: the index in WORDS just past leading bash `time`
    keywords, each with at most one `-p`, then at most one `--`, then any
    `!` (measured in Git Bash: `time -p -- cd sub` and `time ! cd sub`
    move; `time -p -p cd sub`, `time -- -p cd sub` and `time -v cd sub`
    run a command named by the option word and stay). Pure."""
    i = 0
    while i < len(words) - 1 and words[i] == "time":
        i += 1
        for option in ("-p", "--"):
            if i < len(words) and words[i] == option:
                i += 1
        while i < len(words) and words[i] == "!":
            i += 1
    return i


# S144-Q-310: a bash `command` option word that only sets -p (`-p`, `-pp`).
_COMMAND_P_OPTION = re.compile(r"-p+")


def _builtin_heads_end(words, i, redirect):
    """S144-Q-310: the index in WORDS just past bash `builtin [--]` and
    `command [-p | -pp...]... [--]` heads from index I on, in any order and
    with bash redirections between them (REDIRECT(words, i): their width,
    or 0) once one is read; I when WORDS[I] is none. A `command -v` / `-V`
    (or any other option) prints or fails and runs no cd, so it ends the
    heads at that option word (measured in Git Bash: `command -p -p -- cd
    sub`, `command -pp cd sub`, `builtin >/dev/null cd sub` move; `command
    -pv cd`, `command -p- cd sub`, `builtin -p cd sub`, `builtin -- -- cd
    sub` stay)."""
    start = i
    while i < len(words):
        if words[i] == "builtin":
            i += 1
            if i < len(words) and words[i] == "--":
                i += 1
        elif words[i] == "command":
            i += 1
            while i < len(words) and _COMMAND_P_OPTION.fullmatch(words[i]):
                i += 1
            if i < len(words) and words[i] == "--":
                i += 1
        elif i > start and (width := redirect(words, i)):
            i += width
        else:
            break
    return i


def _redirect_width(words, i, pair, unset=False):
    """S144-Q-307: how many of WORDS (a suffix of the statement's words)
    the bash redirection at index I takes - 1 with its target glued on,
    2 with the target in the next word - or 0 when WORDS[I] is none.
    PAIR is the statement's (raw, own) pair (_expanded_own) or None; the
    word's raw word must open with an unquoted operator and be the
    statement's own text, as in _without_redirects. S144-Q-320: with
    UNSET, an _unset_word takes 1. Pure."""
    if pair is None or len(pair[0]) < len(words):
        return 0
    raw, own = pair
    at = len(raw) - len(words) + i
    if unset and _unset_word(raw[at]):
        return 1
    match = _REDIRECT_OPEN.match(raw[at]) if own[at] else None
    if match is None or match.group(1) == "<<":
        return 0
    return 1 if match.end() < len(raw[at]) else 2


def _placed(command, here, variables, depth, extra=True, expand=True,
            late=False):
    """The directory of each bypass-looking git statement in COMMAND, in
    every reading (_readings), walking a launcher script with its own copy
    of HERE and VARIABLES. EXTRA=False is the RM-698 walk without the
    S144-Q-127 statements (_git_words_bypass); EXPAND=False is the walk
    without the S144-Q-157 expanded-word statements. LATE is the separate
    S144-Q-261 (b) pass (_late_targets)."""
    if depth > BYPASS_NEST_MAX:
        return [None]
    targets = []
    # S144-Q-264: the whole command's echo / printf statements only print.
    plain = depth == 0 and extra and _print_only_command(command)
    for text in _readings(command, extra, top=depth == 0):
        targets.extend(_placed_reading(text, here, dict(variables), depth,
                                       extra=extra, expand=expand, late=late,
                                       plain=plain))
    return targets


def _placed_reading(raw, here, variables, depth, legacy=False, extra=True,
                    expand=True, late=False, plain=False):
    """One reading of _placed. LEGACY is the pre-RM-698 walk exactly: no
    assignment placement, no launcher scripts, no S144-Q-127 statements.

    LATE (S144-Q-261 (b), EXTRA only) is a separate pass: the same walk
    (directory, variables, launcher scripts, every statement's bodies),
    but a statement contributes only the targets of its later git-named
    words (_late_git_targets); it decides no first-word hit, so it never
    changes what the first-word walk places.

    S144-Q-264: PLAIN (the walk's top-level COMMAND is a
    _print_only_command) places no later git-named word of an echo /
    printf statement: the late pass skips the statement, and the held
    reading keeps its first git-named word only."""
    targets = []
    # S144-Q-283 (a) (_split_bodies); S144-Q-381 (_split_scope).
    reach = _split_reach(variables)
    # S144-Q-331: the function-body frames (_func_frames), when read.
    frames = [] if _LOCAL_ASSIGN.get() is True else None
    # S144-Q-378: the frames the body cd reading keeps (_func_body_frames),
    # its own list, so FRAMES' `local` reading is untouched. Read only while a call replays its body's cd (S144-Q-330,
    # S144-Q-359): a walk that replays no move must not drop the one the
    # definition stood in for (an inner layer's base would place
    # `cd <rc>; g(){ cd ../other; }; g; git commit -n` at <rc>).
    body_frames = [] if (_FUNC_BODY_CD.get() is True
                         and _FUNC_CALL.get() is True
                         and _FUNC_CALL_CD.get() is True) else None
    # S144-Q-330: the bodies a call replays (_func_calls), when read.
    # S144-Q-343: and those VARIABLES hand on, defined first.
    calls = _func_sub_load(_func_call_state()
                           if _FUNC_CALL.get() is True else None, variables)
    called = None
    # S144-Q-379: whether a call in the statement a subshell `(` opens is
    # replayed, and for each such subshell still open, the parens its
    # statement left open and HERE before it.
    paren_cd = (calls is not None and _FUNC_PAREN_CD.get() is True
                and _FUNC_CALL_CD.get() is True)
    opens = []
    for begin, stop in _statement_spans(raw):
        if called is not None:
            # S144-Q-330: the call ran before this statement. S144-Q-359:
            # and moved the directory by its body's cd statements.
            here = _func_replay_placed(calls, called, variables, here)
            called = None
        while opens and len(calls.get("parens", ())) < opens[-1][1]:
            # S144-Q-379: the subshell closed; its cd does not leave it.
            here = opens.pop()[2]
        # S144-Q-360: and the separator a split's piece continues by
        # (S144-Q-381: and the variables a split piece reads).
        inside = _inside_split(begin, reach, calls, raw, stop)
        text = raw[begin:stop]
        # S144-Q-373: read before the split bodies (they are placed at
        # once), for a piece the walk reads only, as before.
        scope = (not inside and frames is not None
                 and _func_frames(frames, text))
        # S144-Q-378: a statement inside a function body moves no
        # directory at the definition (the call replays it).
        fixed = (not inside and body_frames is not None
                 and _func_body_frames(body_frames, text))
        if extra and not legacy:
            # S144-Q-283 (a): a substitution this piece opens and a statement
            # break splits is walked whole from HERE (a subshell: its cd
            # never moves the pieces after its close). S144-Q-283 (c): read
            # before a split walk skips the piece (see _has_bypass_walk).
            for body in _split_bodies(raw, begin, stop, reach):
                # S144-Q-343: and with the functions defined before it.
                # S144-Q-373: in local scope inside a function body.
                targets.extend(_sub_local_scope(functools.partial(
                    _split_placed, calls, (body, text), here, variables,
                    depth + 1, extra=extra, expand=expand, late=late),
                    scoped=scope))
        if inside:
            continue
        if calls is not None:
            # S144-Q-342: and its body, placed from here with these values
            # (S144-Q-343: and these functions; and each body of the
            # statement with the functions defined before it, placed from
            # here, its own copy, as a body is).
            called = _func_call_read(calls, text, functools.partial(
                _func_body_placed, targets, (here, variables),
                (depth, extra, expand, late, calls)),
                functools.partial(_func_sub_placed, targets, variables,
                                  (here, depth, extra and not legacy, expand,
                                   late)),
                # S144-Q-344: whether a `return` here is chained
                # (S144-Q-359: and a call made here, recorded in CALLS).
                chained=_func_chained(raw, begin, stop))
            if (paren_cd and called is None
                    and calls.get("parenopen") is not None):
                # S144-Q-379: replayed before the next statement, as a
                # named call is, inside the subshell this one opened.
                called = calls["parenopen"][0]
                opens.append((called, calls["parenopen"][1], here))
        statement = _bare(text)
        if not statement:
            continue
        # S144-Q-363: a word PowerShell 5.1 drops is read unquoted first
        # (_ps_empty_text; _expanded_own reads it too).
        words = _tokens(_expand(_ps_empty_text(statement, variables),
                                variables))
        # S144-Q-313: WORDS' (raw, own) pair, for the launcher scripts
        # behind redirection words (_statement_launcher_scripts).
        owns = functools.partial(_expanded_own, statement, variables)
        git_at = None  # S144-Q-272: (words, index) of a held git word hit
        only = False  # S144-Q-271: its own-words target is dropped
        printed = plain and _prints(_tokens(statement))
        if late:
            hit = split = False
            lates = [] if printed else _late_git_targets(here, words)
            bodies = _statement_bodies(text)
        else:
            lates = []
            stripped = strip_command_noise(statement)
            hit = bool(EV_BYPASS.search(stripped)
                       and _git_word_in(stripped))
            split = False
            raw_words = _tokens(statement)
            if not hit and not legacy and extra:
                hit = _git_words_bypass(raw_words)
                if not hit and _env_split_bypass(raw_words):
                    # S144-Q-143: a git command split out of `env -S "..."`
                    # is placed None (fail closed, the S144-Q-136 decision),
                    # never by a git word _git_target finds elsewhere in the
                    # statement.
                    hit = split = True
            # S144-Q-157: a statement flagged only on its expanded words is
            # a hit too; it never suppresses the assignment-body walk below,
            # so a target the walk without expansion found is still found.
            held = ""
            if not hit and not legacy and extra and expand:
                expanded = _held_words(statement, variables)
                held_at = functools.partial(_held_git_start, statement,
                                            variables, expanded,
                                            printed=printed)
                wrapped_at = functools.partial(
                    _wrapped_git_start, expanded,
                    functools.partial(_held_raw, statement, variables),
                    functools.partial(_held_own, statement, variables))
                # S144-Q-341: or the reading past a function head, with the
                # parts it read (_held_reading).
                held, expanded, held_at, wrapped_at = _held_reading(
                    statement, variables, raw_words,
                    (expanded, held_at, wrapped_at), printed=printed)
                split = held == "split"
                if held == "held":
                    # S144-Q-272: placed from the held whole git word that
                    # is a bypass (`G=git; sudo -u $G $G -C <rc> commit
                    # -n` -> <rc>), not the first git word. "held" is only
                    # returned with _HELD_WORDS True, so this second call
                    # records nothing.
                    git_at = (expanded, held_at())
                elif held == "wrapped":
                    # S144-Q-275: placed from the git word heading the
                    # command the wrappers run (`C='git -C <rc> commit
                    # -n'; sudo -u git $C` -> <rc>); only returned with
                    # _WRAPPED_HELD True, so this call records nothing.
                    git_at = (expanded, wrapped_at())
            bodies = () if legacy or not extra or hit else _statement_bodies(text)
            if hit and not legacy and extra:
                # S144-Q-265: a flagged statement is still placed from its
                # own words below, but when they name no git word
                # (`r=$(git -C <rc> push --no-verify)` glues it to the
                # opener) that places it at HERE, so the command it runs
                # inside itself is walked too (bounded: _hit_bodies).
                # S144-Q-268: when they name a git word AFTER a body
                # (`r=$(git -C <rc> push --no-verify) git status`), that
                # body is walked too (_hit_bodies_before_git). Each kind
                # only in its own walk of _bypass_targets_walk, appended
                # past the answer before it.
                walked = _hit_walk_bodies(text, words, variables)
                # S144-Q-271: a "later" body whose blanking leaves no
                # bypass carries the statement's only flag, so the body
                # walked below places it, not its own words.
                only = bool(walked and not split
                            and _first_git_word(words) is not None
                            and _flag_only_in_bodies(text, walked))
                bodies = walked or bodies
            hit = hit or bool(held)
        placed_before = len(targets)
        for body in bodies:
            # S144-Q-135: the command an assignment runs (S144-Q-164: or a
            # substitution in a PowerShell condition), walked like a
            # launcher script (its own copy of HERE and VARIABLES). A HIT
            # statement is already placed from its own words below.
            # S144-Q-373: in local scope inside a function body.
            targets.extend(_sub_local_scope(functools.partial(
                _placed, body, here, variables, depth + 1, extra=extra,
                expand=expand, late=late), scoped=scope))
        # S144-Q-271: dropped only when its bodies placed something, so a
        # body the walk cannot place (`r=$(echo --no-verify) git commit`)
        # leaves the own-words target in place.
        only = only and len(targets) > placed_before
        # S144-Q-331: a `local` is read inside a function body.
        # S144-Q-437: not one behind a `(` the statement closes.
        if _assigned_in_scope(statement, variables, text, scope=scope):
            # `$out = git push --no-verify` (PowerShell) RUNS what it assigns.
            # S144-Q-261 (b): the late pass reaches the command an
            # assignment runs through its bodies, walked above.
            if hit and not legacy:
                _own_target(targets, only, None if split
                            else _hit_target(here, words, git_at))
            continue
        if not words:
            continue
        head = words[0].lower()
        readings = _keyword_readings(words) if extra and not legacy else [words]
        behind = [bare for bare in readings if bare != words and bare and (
            bare[0].lower() in _CD_WORDS
            or bare[0].lower() in ("popd", "pop-location"))]
        if not behind and extra and not legacy and _prefixed_cd(
                readings, functools.partial(
                    _TOKEN.findall, _expand(_ps_empty_text(
                        statement, variables), variables))
                if _QUOTED_OPEN.get() else None,
                functools.partial(_expanded_own, statement, variables)
                if _LEAD_REDIRECT.get() else None):
            # S144-Q-303: a cd behind prefix assignments (`r=x cd x`) runs
            # in bash, not in PowerShell: the directory after it is
            # unknown, read as a cd behind a keyword head below.
            mode = _PREFIX_CD.get()
            if mode is True:
                behind = [None]
            elif mode is not False:
                mode.append("cd")
        if behind:
            # S144-Q-153: a cd behind a keyword head (`then cd x`) may not
            # run, so the directory after it is unknown (fail closed). A
            # bypass the statement itself runs (`then cd $(git commit -n)`)
            # is placed None too, never dropped.
            if readings[0] not in behind:
                # S144-Q-158: only the brace reading is a cd (`if (bash -c
                # '...') { cd x`); the launchers the plain reading names
                # are still walked from HERE, as before.
                for script in _statement_launcher_scripts(
                        words, extra, owns):
                    targets.extend(_placed(script, here, variables, depth + 1,
                                           extra=extra, expand=expand,
                                           late=late))
            if hit or lates:
                targets.append(None)
            if not fixed:
                here = None
        elif head in _CD_WORDS:
            path = next((w for w in words[1:] if not w.startswith("-")), None)
            if not fixed:
                here = _join(here, path) if path is not None else None
        elif head in ("popd", "pop-location"):
            if not fixed:
                here = None
        else:
            for script in () if legacy else _statement_launcher_scripts(
                    words, extra, owns):
                targets.extend(_placed(script, here, variables, depth + 1,
                                       extra=extra, expand=expand, late=late))
            if hit:
                # An absolute `git -C` places the statement even when HERE
                # is unknown; a relative one from an unknown HERE stays None.
                _own_target(targets, only, None if split
                            else _hit_target(here, words, git_at))
            targets.extend(lates)
            if extra and not legacy and not late:
                # S144-Q-321: the git command bash runs once the
                # statement's own redirection words are removed (`git >x
                # -C <rc> commit -n` -> <rc>), only where it differs.
                targets.extend(_redirected_git_targets(here, words, owns))
        # S144-Q-317: an assignment behind a bash keyword head, recorded
        # after the statement is read (it changes only the statements
        # after it). _assigned has not recorded STATEMENT: it would
        # have continued above. S144-Q-318: or one glued to a bash
        # function head, the same way. S144-Q-331: a `local` is read
        # inside a function body. S144-Q-354: a plain `(` behind a
        # function head is read from the raw TEXT (S144-Q-372: and a plain
        # `(` behind a keyword head).
        if (extra and not legacy
                and not _in_local_scope(scope, _keyword_assigned, statement,
                                        variables, text)):
            _in_local_scope(scope, _func_assigned, statement, variables,
                            text)
    return targets


def _own_target(targets, only, target):
    """Append a flagged statement's own-words TARGET to TARGETS, or, when
    ONLY (S144-Q-271: its bodies placed the flag), record it in
    _SKIPPED_OWN instead (when a walk records)."""
    if not only:
        targets.append(target)
        return
    skipped = _SKIPPED_OWN.get()
    if skipped is not None:
        skipped.append(target)


def _late_git_targets(here, words):
    """S144-Q-261 (b): the directory of each git-named word of WORDS after
    the first (among the first GIT_WORD_CANDIDATES_MAX, as the S144-Q-261
    (a) predicate reads them) that _git_bypass_at reads as a bypass, placed
    from that word (`sudo -u git git -C <rc> commit -n` -> <rc>); None
    behind a wrapper that moves it or a git location assignment, as for
    the first word."""
    return [_git_target_at(here, words, start)
            for start in _git_word_starts(words)[1:]
            if _git_bypass_at(words, start)]


# S144-Q-264: a count REMOVAL under the s144 queue cycle 396 ruling (B),
# only where the shell provably runs nothing. An echo / printf statement
# prints its arguments (measured live in bash, Windows PowerShell 5.1 and
# PowerShell 7: tests/test_stop_claim_gate_printed_git_word_s144q264.py),
# so a later git-named word in them runs nothing - but only while no part
# of the command can run, capture, pipe, redirect or re-read that text.
# _PRINT_UNSAFE refuses every substitution or group opener and closer, a
# pipe, a redirect or heredoc, `&` (background, `&&`, the PowerShell call
# operator), a brace, a backslash before a newline or a quote (bash and
# PowerShell end a quoted string or a statement at different places
# there), a backtick (a PowerShell escape) and any byte outside printable
# ASCII, tab and newline (a CR ends a PowerShell statement).
_PRINT_UNSAFE = re.compile(r"[()`<>|&{}]|\\(?=[\n'\"])|[^\x20-\x7e\t\n]")
_PRINT_HEADS = frozenset(("echo", "printf"))
# The heads every statement of such a command must have (exact words, no
# path, so `./echo` is a script): none of them runs or reads text an echo
# printed.
_PRINT_PLAIN_HEADS = _PRINT_HEADS | {"git", "cd", "pwd", "true", "false",
                                     ":"}


def _prints(words):
    """S144-Q-264: True when WORDS (a statement's raw words) are headed by
    an echo / printf word."""
    return bool(words) and words[0].lower() in _PRINT_HEADS


def _print_only_command(command):
    """S144-Q-264: True when COMMAND (a whole top-level command, comments
    removed) holds nothing _PRINT_UNSAFE names and each statement is bare
    `NAME=VALUE` assignments or headed by a _PRINT_PLAIN_HEADS word, with
    no `printf -v` (it assigns what it formats, for a later `$c` to run).
    Then an echo / printf statement in it only prints: its later git
    words are not read (S144-Q-264), and every other command keeps its
    answer exactly. A `$E` / `./echo` / `command echo` / `then echo` head
    is not plain, so its command stays counted (fail closed)."""
    if _PRINT_UNSAFE.search(command):
        return False
    for begin, stop in _statement_spans(command):
        # No _bare: a command with a group opener or closer is refused
        # above, so a strip reads the same words in every mode.
        words = _tokens(command[begin:stop].strip())
        if not words or all(_BASH_ASSIGN.fullmatch(word) for word in words):
            continue
        head = words[0].lower()
        if head not in _PRINT_PLAIN_HEADS:
            return False
        if head == "printf" and any(word.startswith("-v")
                                    for word in words[1:]):
            return False
    return True


# S144-Q-261 (b): the late pass runs only for a command that names git at
# least twice (a statement needs two git-named words for a later one).
# S144-Q-263: or holds a variable use (_VAR_USE), since a git word held in
# a variable is named once, in its assignment (`G=git; $G -C ../other
# commit -n; sudo -u $G $G -C ../rc commit -n`).
_GIT_TWICE = re.compile(r"git.*git", re.IGNORECASE | re.DOTALL)


def _late_targets(command, here):
    """S144-Q-261 (b): the targets of the later git-named words of every
    statement in COMMAND (_placed with LATE), [] for a command that neither
    names git twice nor holds a variable use (S144-Q-263)."""
    if not (_GIT_TWICE.search(command) or _var_use().search(command)):
        return []
    return _placed(command, here, {}, 0, late=True)


def _bypass_targets(command, cwd):
    """The directory of each hook-bypassing git statement in COMMAND, None
    for one that cannot be placed: [] when _has_bypass says COMMAND has none,
    [None] for a command too long to parse (fail closed), [None] too for a
    command only _has_bypass's later-git-word reading counts (S144-Q-261 (a)).
    S144-Q-261 (b): when that answer holds no None, the targets of the
    later git-named words (_late_targets) are APPENDED, so the answer
    without them is a prefix of this one.

    A SUPERSET of the pre-RM-698 answer, so _bypass_hits_rc never drops a
    count it made: _placed's raw reading walks the same statements with the
    same directory and variables as the legacy walk and only ADDS targets
    (assignments, launcher scripts), and the legacy fail-closed None is kept
    whenever the old rule flags COMMAND but the legacy walk places nothing -
    a new placement landing outside RC must not hide a statement nothing
    could place, such as `F=--no-verify; ...; git push $F`.

    S144-Q-127 keeps the same promise one level up: when the RM-698
    predicate alone counts COMMAND and the RM-698 walk places nothing, its
    fail-closed None stays, so a quoted-flag statement placed outside RC
    cannot hide a launcher-only bypass nothing could place.

    S144-Q-163: its _has_bypass calls share one memo scope.

    S144-Q-269: the answer without the seeded bodies (_SEED_BODIES
    recording: the answer before S144-Q-269 exactly) is computed first;
    when it holds no None and a seeded body was seen, the targets the walk
    with them places beyond it are appended (_appended), so it stays the
    answer's prefix (`G=git; r=$($G -C <rc> commit -n)` from outside RC).

    S144-Q-270: the same one layer out for the later prefix assignments'
    bodies (_LATER_ASSIGN recording: the answer before S144-Q-270 exactly,
    then the walk with them appended beyond it when one was seen and that
    answer holds no None: `a=1 r=$(git -C <rc> commit -n) true`).

    S144-Q-272: the same one layer further out for a git word a variable
    holds whole behind another word (_HELD_WORDS recording: the answer
    before S144-Q-272 exactly, then each target the walk with them places
    that it does not name yet: `G=git; sudo $G -C <rc> commit -n`).

    S144-Q-275: the same one layer further out for a held git command
    run behind wrappers (_WRAPPED_HELD recording: the answer before
    S144-Q-275 exactly, then each target the walk with them places that
    it does not name yet: `C='git -C <rc> commit -n'; sudo $C`).

    S144-Q-276: the same one layer further out for a statement ending in a
    `${NAME}` reference (_BRACE_KEEP recording: the answer before
    S144-Q-276 exactly, then each target the walk with it places that it
    does not name yet: `F=-n; git -C <rc> commit ${F}`).

    S144-Q-277: the same one layer further out for a body that names a git
    word and reads a held variable when none holds a git word (_SEED_FLAGS
    recording: the answer before S144-Q-277 exactly, then each target the
    walk with them places that it does not name yet: `F=-n; r=$(git -C
    <rc> commit $F)`).

    S144-Q-273: the same one layer further out for a PowerShell `&` call
    operator right after a `(` (_CALL_AMP recording: the answer before
    S144-Q-273 exactly, then each target the walk with the call-operator
    reading places that it does not name yet: `if ($(& git -C <rc> commit
    -n)) { x }`).

    S144-Q-274: the same one layer further out for the substitutions in a
    statement's arguments (_ARG_SUBS recording: the answer before
    S144-Q-274 exactly, then each target the walk with them places that it
    does not name yet: `echo $(git -C <rc> commit -n)`).

    S144-Q-283 (b): the same one layer further out for an argument body
    cut where a `#` comment or a heredoc body no longer hides its close
    (_SUB_AWARE recording: the answer before S144-Q-283 (b) exactly, then
    each target the walk with them places that it does not name yet:
    `echo "$(echo a # )<NL>git -C <rc> commit -n)" x`).

    S144-Q-283 (a): the same one layer further out for a substitution split
    at a statement break inside it (_SPLIT_SUBS recording: the answer
    before S144-Q-283 (a) exactly, then each target the walk with the
    whole bodies places that it does not name yet: `r=$(cd <rc>; git
    commit -n)`).

    S144-Q-283 (c): the same one layer further out for a split reading
    resumed in a piece that starts inside a split body (_SPLIT_RESUME
    recording: the answer before S144-Q-283 (c) exactly, then each target
    the split walk with it places that it does not name yet: `echo $(a; b)
    $(cd <rc>; git commit -n)`).

    S144-Q-280: the same one layer further out for a PowerShell argument
    group (_PS_ARG_GROUPS recording: the answer before S144-Q-280 exactly,
    then each target the walk with them places that it does not name yet:
    `echo (git -C <rc> commit -n)`).

    S144-Q-282: the same one layer further out for a backtick substitution
    split at a statement break inside it (_SPLIT_TICKS recording: the
    answer before S144-Q-282 exactly, then each target the split walk with
    the whole backtick bodies places that it does not name yet: `echo `cd
    <rc>; git commit -n` x`).

    S144-Q-286: the same one layer further out for the un-escaped copy of a
    backtick body (_TICK_UNESCAPE recording: the answer before S144-Q-286
    exactly, then each target the walk with them places that it does not
    name yet: `echo `echo \\`git -C <rc> commit -n\\```).

    S144-Q-287: one layer further out, a bypassing git statement past
    BYPASS_NEST_MAX (_capped_bypass; _NEST_CAP recording: the answer before
    S144-Q-287 exactly) cannot be placed, so when one was seen, that answer
    holds no None and _has_bypass with it counts COMMAND, a None is
    appended (fail closed): `r=$(x=$(x=$(x=$(x=$(git -C <rc> commit
    -n)))))`.

    S144-Q-288: one layer further out, the reading of each text with its
    bash quote and blank escapes written as quote pairs (_escape_reading;
    _BASH_ESCAPES recording: the answer before S144-Q-288 exactly), then
    each target the walk with it places that it does not name yet: `bash
    -c 'bash -c '\\''git -C <rc> commit -n'\\'''`.

    S144-Q-284: before every layer, COMMAND is read with its `#` comments
    removed (_comment_free), as _has_bypass reads it, so a git word only a
    comment names is placed nowhere (`echo a # git -C <rc> commit -n` ->
    []); a command without one keeps its answer exactly.

    S144-Q-300: one layer further out (inside the S144-Q-279 glue layer),
    the reading of each text with a statement's split substitution prefix
    values collapsed (_sub_prefix_reading; _SUB_PREFIX recording: the
    answer before S144-Q-300 exactly), then each target the walk with it
    places that it does not name yet: `C='git -C <rc> commit -n'; r=$(echo
    a) sudo $C`, `r=$(echo a) bash -c 'git -C <rc> commit -n'`.

    S144-Q-279 (ruling B, an over-count removal): one layer further out,
    see _bypass_targets_glue.

    S144-Q-303: outermost (outside the S144-Q-279 glue layer, so its
    replaced answer is kept whole too), a cd behind bash prefix
    assignments (_prefixed_cd: `r=x cd <rc>`, which bash runs and
    PowerShell does not) leaves the directory unknown (_PREFIX_CD
    recording: the answer before S144-Q-303 exactly), then each target
    the walk with it places that it does not name yet: `r=x cd <rc>; git
    commit -n` -> [<caller>, None].

    S144-Q-308: outermost, an assignment-only statement that appends to a
    variable (`C+=' -n'`, PowerShell `$C += ' -n'`) updates the value the
    walk holds (_APPEND_ASSIGN recording: the answer before S144-Q-308
    exactly), then each target the walk with it places that it does not
    name yet: `C='git -C <rc> commit'; C+=' -n'; $C` -> [<rc>].

    S144-Q-313: outermost, a statement's launcher scripts are also read
    with its bash redirection words removed (_redirected_launcher_scripts;
    _LAUNCHER_REDIRECT recording: the answer before S144-Q-313 exactly),
    then each target the walk with them places that it does not name yet:
    `>x bash -c 'git -C <rc> commit -n'` -> [<rc>].

    S144-Q-312: outermost, a bash `>|` operator is kept whole by the
    statement split (_CLOBBER_SPLIT False: the answer before S144-Q-312
    exactly, computed first), and for a COMMAND holding `>|` whose answer
    holds no None, each target the walk with it places that it does not
    name yet is appended: `C='git -C <rc> commit -n'; a=1 >|x $C` ->
    [<rc>].

    S144-Q-311: one layer inside it, a statement's leading `{` that opens
    a bash named-fd redirection word is kept by _bare (_NAMED_FD
    recording: the answer before S144-Q-311 exactly), then each target
    the walk with it places that it does not name yet:
    `C='git -C <rc> commit -n'; {fd}>o5 $C` -> [<rc>].

    S144-Q-317: one layer inside that, an assignment-only statement
    behind leading bash heads (`then`, `!`, `time`, a case arm:
    _keyword_assign_rest) updates the value the walk holds
    (_KEYWORD_ASSIGN recording: the answer before S144-Q-317 exactly),
    then each target the walk with it places that it does not name yet:
    `if true; then C='git -C <rc> commit -n'; fi; $C` -> [<rc>].

    S144-Q-326: one layer outside that, each recorded keyword-head
    assignment is also read as the branch that ran, the other conditional
    ones setting its names skipped (_BRANCH_FINAL recording: the answer
    before S144-Q-326 exactly), then each target a walk that counts
    COMMAND with one of them final places that the answer does not name
    yet: `if c; then C='git -C <rc> commit -n'; else C='git -C <other>
    commit -n'; fi; $C` -> [<other>, <rc>].

    S144-Q-315: one layer inside that, the assignments of a bash
    declaration builtin (`declare`, `typeset`, `readonly`, an `export`
    with options: _declare_reads) update the value the walk holds
    (_DECLARE_ASSIGN recording: the answer before S144-Q-315 exactly),
    then each target the walk with it places that it does not name yet:
    `declare C='git -C <rc> commit -n'; $C` -> [<rc>].

    S144-Q-327: one layer inside that, a `declare -n` / `typeset -n`
    reference is read at use, its target set later included, and a bash
    assignment through it sets its target (_NAMEREF_LIVE recording: the
    answer before S144-Q-327 exactly, read at the declaration), then each
    target the walk with it places that it does not name yet: `declare -n
    D=C; C='git -C <rc> commit -n'; $D` -> [<rc>].

    S144-Q-316: one layer inside that, a PowerShell assignment whose
    operator is glued to one side only (`$F= '-n'`, `$F ='-n'`, `$F
    +='n'`) records its value as its spaced twin does (_PS_SPACED_ASSIGN
    recording: the answer before S144-Q-316 exactly), then each target the walk with it
    places that it does not name yet: `$F= '-n'; git -C <rc> commit $F`
    -> [<rc>].

    S144-Q-318: one layer inside that, an assignment-only statement glued
    to a bash function head (`f(){`, `function f {`: _func_assign_rest)
    updates the value the walk holds, the body read where it is defined
    (_FUNC_ASSIGN recording: the answer before S144-Q-318 exactly), then
    each target the walk with it places that it does not name yet:
    `f(){ C='git -C <rc> commit -n'; }; f; $C` -> [<rc>].

    S144-Q-320: one layer inside that, a word that is only unquoted unset
    expansions (_unset_word) is removed where bash redirection words are
    (_without_redirects, _redirect_width), as bash removes it (_UNSET_DROP
    recording: the answer before S144-Q-320 exactly), then each target
    the walk with it places that it does not name yet: `$R bash -c 'git
    -C <rc> commit -n'` -> [<rc>], `$R cd <rc>; git commit -n` ->
    [<caller>, None].

    S144-Q-321: one layer out, around every one above: a git statement is
    also read with its own redirection words removed
    (_redirected_git_reads), as bash removes them (_GIT_REDIRECT
    recording: the answer before S144-Q-321 exactly), then each target
    the walk with it places that it does not name yet: `git >x -C <rc>
    commit -n` -> [<rc>], `git >x -C <rc> push --no-verify` ->
    [<caller>, <rc>].

    S144-Q-323: one layer out, around every one above: a launcher
    script is also read just past a bash case arm's pattern
    (_case_arm_launcher_scripts), as bash runs it (_CASE_ARM_LAUNCHER
    recording: the answer before S144-Q-323 exactly), then each target
    the walk with it places that it does not name yet: `case x in x)
    bash -c 'git -C <rc> commit -n';; esac` -> [<rc>].

    S144-Q-328: the OUTERMOST layer, around every one above: the walk's
    git-word prechecks match a git word in any case (_GIT_WORD_ANY_CASE
    False: the answer before S144-Q-328 exactly), then, for a COMMAND
    _git_case_hint names, each target the walk with them places that it
    does not name yet: `GIT -C <rc> commit -n` -> [<rc>], `declare -l
    G=GIT; $G -C <rc> commit -n` -> [<rc>].

    S144-Q-329: the OUTERMOST layer, around every one above: a scoped,
    braced or typed PowerShell target records its value and a scoped
    reference reads the variable it names (_PS_SCOPED_ASSIGN False: the
    answer before S144-Q-329 exactly), then, for a COMMAND
    _PS_SCOPED_HINT names that the walk with the reading counts, each
    target that walk places that it does not name yet: `$global:F='-n';
    git -C <rc> commit $global:F` -> [<rc>], `[string]$F='-n'; git -C
    <rc> commit $F` -> [<rc>].

    S144-Q-331: the OUTERMOST layer, around every one above: a bash
    `local` inside a function body records its value as `declare` does
    (_LOCAL_ASSIGN False: the answer before S144-Q-331 exactly), then,
    for a COMMAND _local_hint names that the walk with the reading
    counts, each target that walk places that it does not name yet:
    `f(){ local C='git -C <rc> commit -n'; $C; }; f` -> [<rc>].

    S144-Q-330: the OUTERMOST layer, around every one above: a bash
    function call replays the assignments of the body it calls
    (_FUNC_CALL False: the answer before S144-Q-330 exactly), then, for a
    COMMAND _func_call_hint names that the walk with the replay counts,
    each target that walk places that it does not name yet: `f(){ C='git
    -C <rc> commit -n'; }; C=x; f; $C` -> [<rc>].

    S144-Q-333: the OUTERMOST layer, around every one above: a git
    statement is also read with its own unset words removed
    (_redirected_git_reads under _GIT_UNSET recording: the answer before
    S144-Q-333 exactly), then each target the walk with it places that
    it does not name yet: `git $R -C <rc> commit -n` -> [<rc>], `git $R
    -C <rc> commit --no-verify` -> [<caller>, <rc>].

    S144-Q-332: the OUTERMOST layer, around every one above: a bash
    assignment value holding a command substitution is held unknown
    (_SUB_VALUE False: the answer before S144-Q-332 exactly), then, for a
    COMMAND _sub_value_hint names that the walk with the reading counts,
    each target that walk places that it does not name yet: `R=$(true);
    $R bash -c 'git -C <rc> commit -n'` -> [<rc>].

    S144-Q-334: the OUTERMOST layer, around every one above: a bash
    here-document's operator and body are removed but the rest of its
    head line is read (_heredoc_line_reading; _HEREDOC_LINE False: the
    answer before S144-Q-334 exactly), then, for a COMMAND
    _HEREDOC_LINE_HINT names that the walk with the reading counts, each
    target that walk places that it does not name yet: `git <<EOF -C
    <rc> commit -n` -> [<rc>], `cat <<EOF | git -C <rc> commit -n -F
    -<NL>msg<NL>EOF` -> [<rc>].

    S144-Q-338: the OUTERMOST layer, around every one above: a
    declaration's `c` (capitalize) letter is refused (_DECLARE_CAPCASE
    False: the answer before S144-Q-338 exactly), then, for a COMMAND
    _declare_capcase_hint names that the walk taking it counts, each
    target that walk places that it does not name yet: `declare -c
    G=gIT; $G -C <rc> commit -n` -> [<rc>].

    S144-Q-339: the OUTERMOST layer, around every one above: a scoped
    PowerShell function-body assignment is not read (_FUNC_PS_SCOPED
    False: the answer before S144-Q-339 exactly), then, for a COMMAND
    _func_ps_scoped_hint names that the walk with the reading counts,
    each target that walk places that it does not name yet: `function f
    { $global:F = '-n' }; f; git -C <rc> commit $F` -> [<rc>].

    S144-Q-340: the OUTERMOST layer, around every one above: a bash
    function whose body is a `( ... )` subshell is read as a function
    body (_FUNC_SUBSHELL False: the answer before S144-Q-340 exactly),
    then, for a COMMAND _func_subshell_hint names that the walk with the
    reading counts, each target that walk places that it does not name
    yet: `f() ( local C='git -C <rc> commit -n'; $C ); f` -> [<rc>].

    S144-Q-341: the OUTERMOST layer, around every one above: a held
    command glued to a bash function head is not read (_FUNC_HEAD_CMD
    False: the answer before S144-Q-341 exactly), then, for a COMMAND
    _func_head_cmd_hint names that the walk with the reading counts, each
    target that walk places that it does not name yet: `C='git -C <rc>
    commit -n'; g(){ $C; }; g` -> [<rc>].

    S144-Q-342: around every one above: a bash function call's body is
    not walked with the values at the call (_FUNC_CALL_BODY False: the
    answer before S144-Q-342 exactly), then, for a COMMAND
    _func_call_body_hint names that the walk with the reading counts,
    each target that walk places that it does not name yet: `g(){ $C; };
    C='git -C <rc> commit -n'; g` -> [<rc>].

    S144-Q-343: the OUTERMOST layer, around every one above: a
    substitution body is not read with the functions defined before it
    (_FUNC_SUB_DEFS False: the answer before S144-Q-343 exactly), then,
    for a COMMAND _func_sub_defs_hint names that the walk with the
    reading counts, each target that walk places that it does not name
    yet: `g(){ $C; }; C='git -C <rc> commit -n'; x=$(g)` -> [<rc>].

    S144-Q-350: the OUTERMOST layer, around every one above: a text
    naming no git word is not walked (_GIT_JOINED False: the answer
    before S144-Q-350 exactly), then, for a COMMAND _git_joined_hint
    names that the walk admitting it counts, each target that walk
    places that it does not name yet: `G=g; ${G}it -C <rc> commit -n`
    -> [<rc>].

    S144-Q-351: the OUTERMOST layer, around every one above: a function
    body is closed only at a statement-leading `}` (_FUNC_PS_CLOSE False:
    the answer before S144-Q-351 exactly), then, for a COMMAND
    _func_ps_close_hint names that the walk with the reading counts, each
    target that walk places that it does not name yet: `function f {
    $global:F='-n' }; $F='x'; f; git -C <rc> commit $F` -> [<rc>].

    S144-Q-352: the OUTERMOST layer, around every one above: a function
    head behind a PowerShell brace head is not read (_FUNC_PS_BRACE
    False: the answer before S144-Q-352 exactly), then, for a COMMAND
    _func_ps_brace_hint names that the walk with the reading counts, each
    target that walk places that it does not name yet: `if ($x) {
    function f { $global:F='-n' } }; $F='x'; f; git -C <rc> commit $F`
    -> [<rc>].

    S144-Q-353: the OUTERMOST layer, around every one above: a PowerShell
    list or chain assignment is not recorded (_PS_MULTI_ASSIGN False: the
    answer before S144-Q-353 exactly), then, for a COMMAND _ps_multi_hint
    names that the walk with the reading counts, each target that walk
    places that it does not name yet: `$F, $G = '-n', 'x'; git -C <rc>
    commit $F` -> [<rc>].

    S144-Q-354: the OUTERMOST layer, around every one above: a statement
    past a plain `(` behind a function head is not read (_FUNC_PAREN
    False: the answer before S144-Q-354 exactly), then, for a COMMAND
    _func_paren_hint names that the walk with the reading counts, each
    target that walk places that it does not name yet: `f(){ ( local
    C='git -C <rc> commit -n'; $C ); }; f` -> [<rc>].

    S144-Q-357 (b): the OUTERMOST layer, around every one above: a prefix
    assignment on a function call is not read in the body walked at the
    call (_FUNC_CALL_PREFIX False: the answer before S144-Q-357
    exactly), then, for a COMMAND _func_call_prefix_hint names that the
    walk with the reading counts, each target that walk places that it
    does not name yet: `g(){ $C; }; C='git -C <rc> commit -n' g` ->
    [<rc>].

    S144-Q-357 (a): the OUTERMOST layer, around every one above: a
    subshell-bodied function is not defined for its call (_FUNC_CALL_SUB
    False: the answer before S144-Q-357 (a) exactly), then, for a COMMAND
    _func_call_sub_hint names that the walk with the reading counts, each
    target that walk places that it does not name yet: `g() ( $C );
    C='git -C <rc> commit -n'; g` -> [<rc>].

    S144-Q-357 (c): the OUTERMOST layer, around every one above: a call
    inside `( ... )` is not read (_FUNC_PAREN_CALL False: the answer
    before S144-Q-357 (c) exactly), then, for a COMMAND
    _func_paren_call_hint names that the walk with the reading counts,
    each target that walk places that it does not name yet: `g(){ $C; };
    C='git -C <rc> commit -n'; (g)` -> [<rc>].

    S144-Q-359: the OUTERMOST layer, around every one above: a called
    body's cd does not move the walk (_FUNC_CALL_CD False: the answer
    before S144-Q-359 exactly), then, for a COMMAND _func_call_cd_hint
    names, each target the walk with the move places that it does not
    name yet: `g(){ cd <rc>; }; C='git commit -n'; g; $C` from <caller>
    -> [<caller>, <rc>].

    S144-Q-360: the OUTERMOST layer, around every one above: a function
    body keeps no continuation of a split substitution (_FUNC_SPLIT_BODY
    False: the answer before S144-Q-360 exactly), then, for a COMMAND
    _func_split_hint names that the walk with the reading counts, each
    target that walk places that it does not name yet: `g(){ $C; };
    C='git -C <rc> commit -n'; h(){ r=$(true; g); }; h` -> [<rc>].

    S144-Q-361: the OUTERMOST layer, around every one above: a call binds
    no word to a position (_FUNC_CALL_ARGS False: the answer before
    S144-Q-361 exactly), then, for a COMMAND _func_args_hint names that
    the walk binding them counts, each target that walk places that it
    does not name yet: `f(){ C=$1; }; f 'git -C <rc> commit -n'; $C` ->
    [<rc>].

    S144-Q-362: the OUTERMOST layer, around every one above: no eval is
    read as its text (_EVAL_TEXT False: the answer before S144-Q-362
    exactly), then, for a COMMAND _eval_text_hint names that the walk
    with the reading counts, each target that walk places that it does
    not name yet: `eval 'cd <rc>'; git commit -n` from <caller> ->
    [<caller>, <rc>].

    S144-Q-363: the OUTERMOST layer, around every one above: every
    double-quoted empty reference is kept (_PS_EMPTY_ARG False: the
    answer before S144-Q-363 exactly), then, for a COMMAND
    _ps_empty_arg_hint names that the walk dropping the ones PowerShell
    5.1 drops counts, each target that walk places that it does not name
    yet: `$R=''; bash "$R" -c 'git -C <rc> commit -n'` -> [<rc>].

    S144-Q-367: the OUTERMOST layer, around every one above: every
    `$(REF)` is held unknown (_PS_SUB_REF False: the answer before
    S144-Q-367 exactly), then, for a COMMAND _ps_sub_ref_hint names that
    the walk reading each as its reference counts, each target that walk
    places that it does not name yet: `$G='gi'; & "$($G)t" -C <rc> commit
    -n` -> [<rc>].

    S144-Q-368: the OUTERMOST layer, around every one above: no `$@` /
    `$*` is read as a call's words (_FUNC_CALL_ALL False: the answer
    before S144-Q-368 exactly), then, for a COMMAND _func_all_hint names
    that the walk reading them counts, each target that walk places that
    it does not name yet: `f(){ git -C <rc> commit "$@"; }; f -n` ->
    [<rc>].

    S144-Q-369: the OUTERMOST layer, around every one above: every call
    is looked up by its exact spelling (_FUNC_PS_CASE False: the answer
    before S144-Q-369 exactly), then, for a COMMAND _func_ps_case_hint
    names that the walk looking a call up in any case among the
    keyword-headed functions counts, each target that walk places that it
    does not name yet: `function f { $global:F='-n' }; $F='x'; F; git -C
    <rc> commit $F` -> [<rc>].

    S144-Q-370: the OUTERMOST layer, around every one above: no scoped
    target behind a brace head inside a PowerShell function body is read
    (_FUNC_PS_BODY_BRACE False: the answer before S144-Q-370 exactly),
    then, for a COMMAND _func_ps_body_brace_hint names that the walk
    reading them counts, each target that walk places that it does not
    name yet: `function f { if ($true) { $global:F='-n' } }; $F='x'; f;
    git -C <rc> commit $F` -> [<rc>].

    S144-Q-371: the OUTERMOST layer, around every one above: no
    PowerShell array is held (_PS_ARRAY_VALUE False: the answer before
    S144-Q-371 exactly), then, for a COMMAND _ps_array_hint names that the
    walk holding them counts, each target that walk places that it does
    not name yet: `$F = '-n', 'x'; git -C <rc> commit $F` -> [<rc>].

    S144-Q-372: the OUTERMOST layer, around every one above: nothing past
    a plain `(` behind a keyword head is read (_KEYWORD_PAREN False: the
    answer before S144-Q-372 exactly), then, for a COMMAND
    _keyword_paren_hint names that the walk reading it counts, each
    target that walk places that it does not name yet: `if true; then (
    C='git -C <rc> commit -n'; $C ); fi` -> [<rc>].

    S144-Q-373: the OUTERMOST layer, around every one above: no `local`
    in a split substitution body inside a function body is read
    (_SUB_LOCAL False: the answer before S144-Q-373 exactly), then, for a
    COMMAND _sub_local_hint names that the walk reading it counts, each
    target that walk places that it does not name yet: `f(){ $(local
    C='git -C <rc> commit -n'; $C); }; f` -> [<rc>].

    S144-Q-376: the OUTERMOST layer, around every one above: a
    substitution body is handed no subshell body (_FUNC_SUB_SDEFS False:
    the answer before S144-Q-376 exactly), then, for a COMMAND
    _func_sub_sdefs_hint names that the walk handing them on counts, each
    target that walk places that it does not name yet: `g() ( $C );
    C='git -C <rc> commit -n'; x=$(g)` -> [<rc>].

    S144-Q-377: the OUTERMOST layer, around every one above: no case arm
    in front of a `(` is dropped (_PAREN_CASE_ARM False: the answer before
    S144-Q-377 exactly), then, for a COMMAND _paren_case_arm_hint names
    that the walk dropping them counts, each target that walk places that
    it does not name yet: `g(){ $C; }; C='git -C <rc> commit -n'; case x
    in x) (g);; esac` -> [<rc>].

    S144-Q-378: the OUTERMOST layer, around every one above: a statement
    inside a function body moves the walk's directory where it stands
    (_FUNC_BODY_CD False: the answer before S144-Q-378 exactly), then,
    for a COMMAND _func_body_cd_hint names, each target the walk that
    moves nothing at the definition places that it does not name yet:
    `cd <rc>; g(){ true; cd ../other; }; git commit -n` -> [other,
    <rc>].

    S144-Q-379: the OUTERMOST layer, around every one above: a call in the
    statement a subshell `(` opens moves no directory (_FUNC_PAREN_CD
    False: the answer before S144-Q-379 exactly), then, for a COMMAND
    _func_paren_cd_hint names, each target the walk that replays that
    call places that it does not name yet: `g(){ cd <rc>; }; C='git
    commit -n'; (g; $C)` -> [caller, <rc>].

    S144-Q-381: the OUTERMOST layer, around every one above: a split
    substitution's pieces are read as the caller's (_SPLIT_SUBSHELL
    False: the answer before S144-Q-381 exactly), then, for a COMMAND
    _split_subshell_hint names that the walk keeping them in its subshell
    counts, each target that walk places that it does not name yet:
    `C='git -C <rc> commit -n'; r=$(true; C=x); $C` -> [<rc>].

    S144-Q-382: the OUTERMOST layer, around every one above: no `shift`
    in a function body is read (_FUNC_CALL_SHIFT False: the answer
    before S144-Q-382 exactly), then, for a COMMAND _func_shift_hint
    names that the walk reading them counts, each target that walk
    places that it does not name yet: `f(){ shift; C=$1; }; f x 'git -C
    <rc> commit -n'; $C` -> [<rc>].

    S144-Q-383: the OUTERMOST layer, around every one above: no `local`
    in a called body's text is read (_FUNC_CALL_LOCAL False: the answer
    before S144-Q-383 exactly), then, for a COMMAND _func_call_local_hint
    names that the walk reading them counts, each target that walk places
    that it does not name yet: `f(){ local C=$1; $C; }; f 'git -C <rc>
    commit -n'` -> [<rc>].

    S144-Q-384: the OUTERMOST layer, around every one above: a call's
    words are read as before (_FUNC_CALL_WORDS False: the answer before
    S144-Q-384 exactly), then, for a COMMAND _func_call_words_hint names
    that the walk reading them as bash does counts, each target that walk
    places that it does not name yet: `f(){ git -C <rc> commit $1; }; f
    $'-n'` -> [<rc>].

    S144-Q-385: the OUTERMOST layer, around every one above: no
    `${!NAME}` is read (_INDIRECT_EXPAND False: the answer before
    S144-Q-385 exactly), then, for a COMMAND _indirect_hint names that the
    walk reading them counts, each target that walk places that it does
    not name yet: `D=C; C='git -C <rc> commit -n'; ${!D}` -> [<rc>].

    S144-Q-386: the OUTERMOST layer, around every one above: the
    call-time body walk is kept only for a command reading a held value
    (_FUNC_BODY_PLACE False: the answer before S144-Q-386 exactly), then,
    for a COMMAND _func_body_place_hint names, each target other than
    None the walk keeping it places that it does not name yet: `f(){ cd
    <rc>; git commit -n; }; f` from <caller> -> [<caller>, <rc>].

    S144-Q-424: the OUTERMOST layer, around every one above: a `$'...'`
    span's control escape is read as before (_ANSI_C_CTRL False: the
    answer before S144-Q-424 exactly), then, for a COMMAND
    _ansi_c_ctrl_hint names that the walk reading it as bash does counts,
    each target that walk places that it does not name yet: an eval of a
    `$'...'` git command ending in a control escape -> [<rc>].

    S144-Q-425: the OUTERMOST layer, around every one above: a call's
    words are split with _TOKEN (_CALL_ARGS_SPLIT False: the answer before
    S144-Q-425 exactly), then, for a COMMAND _call_args_split_hint names
    that the walk splitting them as bash does counts, each target that
    walk places that it does not name yet: `f(){ $1; }; f $'git -C <rc>
    commit -n \\'x'` -> [<rc>].

    S144-Q-426: the OUTERMOST layer, around every one above: a body's call
    is replaced by its callee's text (_FUNC_CALL_NESTED False: the answer
    before S144-Q-426 exactly), then, for a COMMAND _func_call_nested_hint
    names that the walk keeping such a call counts, each target that walk
    places that it does not name yet: `g(){ git -C <rc> commit $1; }; f(){
    g $2; }; f a -n` -> [<rc>].

    S144-Q-429: the OUTERMOST layer, around every one above: no
    `${NAME:-WORD}` / `${NAME-WORD}` is read (_DEFAULT_EXPAND False: the
    answer before S144-Q-429 exactly), then, for a COMMAND _default_hint
    names that the walk reading them counts, each target that walk places
    that it does not name yet: `f(){ git -C <rc> commit ${1:-}; }; f -n`
    -> [<rc>].

    S144-Q-428: the OUTERMOST layer, around every one above: no body's
    redefinition of its own name is recorded (_FUNC_SELF_REDEF False: the
    answer before S144-Q-428 exactly), then, for a COMMAND
    _func_self_redef_hint names that the walk recording them counts, each
    target that walk places that it does not name yet: `f(){ f(){ git -C
    <rc> commit $1; }; f $2; }; f a -n` -> [<rc>].

    S144-Q-427: the OUTERMOST layer, around every one above: a call
    word's `${NAME}` is read as a brace (_FUNC_ARGS_PARAM False: the
    answer before S144-Q-427 exactly), then, for a COMMAND
    _func_args_param_hint names that the walk reading it as the expansion
    counts, each target that walk places that it does not name yet:
    `f(){ git -C <rc> commit $1; }; X=-n; f ${X}` -> [<rc>]."""
    return _memo_scope(_bypass_targets_func_args_param,
                       _comment_free(command), cwd)


def _bypass_targets_func_args_param(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-427)."""
    if _FUNC_ARGS_PARAM.get() is not True:
        return _bypass_targets_self_redef(command, cwd)
    token = _FUNC_ARGS_PARAM.set(False)
    try:
        base = _bypass_targets_self_redef(command, cwd)
    finally:
        _FUNC_ARGS_PARAM.reset(token)
    if None in base or not _func_args_param_hint(command):
        return base
    # The walk reading it must count COMMAND by itself, not ORed with the
    # walk without it (as for S144-Q-428).
    if not _memo_scope(functools.partial(
            _has_bypass_func_args_param_walk, extra=True, expand=True,
            late=True), command):
        return base
    answer = list(base)
    for target in _bypass_targets_self_redef(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-428):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_self_redef(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-428)."""
    if _FUNC_SELF_REDEF.get() is not True:
        return _bypass_targets_default(command, cwd)
    token = _FUNC_SELF_REDEF.set(False)
    try:
        base = _bypass_targets_default(command, cwd)
    finally:
        _FUNC_SELF_REDEF.reset(token)
    if None in base or not _func_self_redef_hint(command):
        return base
    # The walk recording them must count COMMAND by itself, not ORed with
    # the walk without it (as for S144-Q-429).
    if not _memo_scope(functools.partial(
            _has_bypass_self_redef_walk, extra=True, expand=True,
            late=True), command):
        return base
    answer = list(base)
    for target in _bypass_targets_default(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-429):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_default(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-429)."""
    if _DEFAULT_EXPAND.get() is not True:
        return _bypass_targets_func_call_nested(command, cwd)
    token = _DEFAULT_EXPAND.set(False)
    try:
        base = _bypass_targets_func_call_nested(command, cwd)
    finally:
        _DEFAULT_EXPAND.reset(token)
    if None in base or not _default_hint(command):
        return base
    # The walk with the reading must count COMMAND by itself, not ORed
    # with the walk without it (as for S144-Q-426).
    if not _memo_scope(functools.partial(
            _has_bypass_default_walk, extra=True, expand=True,
            late=True), command):
        return base
    answer = list(base)
    for target in _bypass_targets_func_call_nested(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-426):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_func_call_nested(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-426)."""
    if _FUNC_CALL_NESTED.get() is not True:
        return _bypass_targets_call_args_split(command, cwd)
    token = _FUNC_CALL_NESTED.set(False)
    try:
        base = _bypass_targets_call_args_split(command, cwd)
    finally:
        _FUNC_CALL_NESTED.reset(token)
    if None in base or not _func_call_nested_hint(command):
        return base
    # The walk keeping the call must count COMMAND by itself, not ORed
    # with the walk without it (as for S144-Q-425).
    if not _memo_scope(functools.partial(
            _has_bypass_func_call_nested_walk, extra=True, expand=True,
            late=True), command):
        return base
    answer = list(base)
    for target in _bypass_targets_call_args_split(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-425):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_call_args_split(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-425)."""
    if _CALL_ARGS_SPLIT.get() is not True:
        return _bypass_targets_ansi_c_ctrl(command, cwd)
    token = _CALL_ARGS_SPLIT.set(False)
    try:
        base = _bypass_targets_ansi_c_ctrl(command, cwd)
    finally:
        _CALL_ARGS_SPLIT.reset(token)
    if None in base or not _call_args_split_hint(command):
        return base
    # The walk with the split must count COMMAND by itself, not ORed with
    # the walk without it (as for S144-Q-424).
    if not _memo_scope(functools.partial(
            _has_bypass_call_args_split_walk, extra=True, expand=True,
            late=True), command):
        return base
    answer = list(base)
    for target in _bypass_targets_ansi_c_ctrl(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-424):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_ansi_c_ctrl(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-424)."""
    if _ANSI_C_CTRL.get() is not True:
        return _bypass_targets_func_body_place(command, cwd)
    token = _ANSI_C_CTRL.set(False)
    try:
        base = _bypass_targets_func_body_place(command, cwd)
    finally:
        _ANSI_C_CTRL.reset(token)
    if None in base or not _ansi_c_ctrl_hint(command):
        return base
    # The walk with the reading must count COMMAND by itself, not ORed
    # with the walk without it (as for S144-Q-385).
    if not _memo_scope(functools.partial(
            _has_bypass_ansi_c_ctrl_walk, extra=True, expand=True,
            late=True), command):
        return base
    answer = list(base)
    for target in _bypass_targets_func_body_place(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-385):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_func_body_place(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-386)."""
    base = _bypass_targets_indirect(command, cwd)
    # With no call-time body walk there is nothing to add; an empty BASE
    # is a command _has_bypass does not count.
    modes = (_FUNC_BODY_PLACE.get(), _FUNC_CALL.get(), _FUNC_CALL_BODY.get())
    if (any(mode is not True for mode in modes)
            or not base or None in base
            or not _func_body_place_hint(command)):
        return base
    answer = list(base)
    for target in _func_body_call_targets(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-385):
        # _bypass_hits_rc reads the targets as a set. And never a None: a
        # body cd the call-time walk cannot follow (`f(){ cd "$1"; git
        # commit -n; }; f ../other`: the S144-Q-361 layer inside this one
        # reads its base with no position bound and keeps a base holding
        # a None whole) would over-count; such a body commit keeps the
        # placement the answer before this row gave it (S144-Q-414).
        if target is not None and target not in answer:
            answer.append(target)
    return answer


def _func_body_call_targets(command: str, cwd: str) -> list:
    """Return the targets the call-time body walks of COMMAND place.

    S144-Q-386: one _placed walk of COMMAND from CWD with every reading
    as the caller has it (no layer's base), recording only what
    _func_body_placed adds (_FUNC_BODY_SEEN).
    """
    seen = []
    # A placement-walk recorder (as _HIT_BODIES): only _placed reads it,
    # and no memo stores a _placed walk, so the S144-Q-380 replay needs
    # no entry for it.
    seen_token = _FUNC_BODY_SEEN.set(seen)
    try:
        _placed(command, _host_path(cwd) if cwd else None, {}, 0)
    finally:
        _FUNC_BODY_SEEN.reset(seen_token)
    return seen


def _bypass_targets_indirect(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-385)."""
    if _INDIRECT_EXPAND.get() is not True:
        return _bypass_targets_call_words(command, cwd)
    token = _INDIRECT_EXPAND.set(False)
    try:
        base = _bypass_targets_call_words(command, cwd)
    finally:
        _INDIRECT_EXPAND.reset(token)
    if None in base or not _indirect_hint(command):
        return base
    # The walk with the reading must count COMMAND by itself, not ORed
    # with the walk without it (as for S144-Q-384).
    if not _memo_scope(functools.partial(
            _has_bypass_indirect_walk, extra=True, expand=True,
            late=True), command):
        return base
    answer = list(base)
    for target in _bypass_targets_call_words(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-384):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_call_words(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-384)."""
    if _FUNC_CALL_WORDS.get() is not True:
        return _bypass_targets_call_local(command, cwd)
    token = _FUNC_CALL_WORDS.set(False)
    try:
        base = _bypass_targets_call_local(command, cwd)
    finally:
        _FUNC_CALL_WORDS.reset(token)
    if None in base or not _func_call_words_hint(command):
        return base
    # The walk with the reading must count COMMAND by itself, not ORed
    # with the walk without it (as for S144-Q-383).
    if not _memo_scope(functools.partial(
            _has_bypass_call_words_walk, extra=True, expand=True,
            late=True), command):
        return base
    answer = list(base)
    for target in _bypass_targets_call_local(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-383):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_call_local(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-383)."""
    if _FUNC_CALL_LOCAL.get() is not True:
        return _bypass_targets_call_shift(command, cwd)
    token = _FUNC_CALL_LOCAL.set(False)
    try:
        base = _bypass_targets_call_shift(command, cwd)
    finally:
        _FUNC_CALL_LOCAL.reset(token)
    if None in base or not _func_call_local_hint(command):
        return base
    # The walk with the reading must count COMMAND by itself, not ORed
    # with the walk without it (as for S144-Q-382): a reading that only
    # drops a count must not read as a counted command placed nowhere.
    if not _memo_scope(functools.partial(
            _has_bypass_call_local_walk, extra=True, expand=True,
            late=True), command):
        return base
    answer = list(base)
    for target in _bypass_targets_call_shift(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-382):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_call_shift(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-382)."""
    if _FUNC_CALL_SHIFT.get() is not True:
        return _bypass_targets_split_subshell(command, cwd)
    token = _FUNC_CALL_SHIFT.set(False)
    try:
        base = _bypass_targets_split_subshell(command, cwd)
    finally:
        _FUNC_CALL_SHIFT.reset(token)
    if None in base or not _func_shift_hint(command):
        return base
    # The walk with the reading must count COMMAND by itself, not ORed
    # with the walk without it (as for S144-Q-381): a reading that only
    # drops a count must not read as a counted command placed nowhere.
    if not _memo_scope(functools.partial(
            _has_bypass_call_shift_walk, extra=True, expand=True,
            late=True), command):
        return base
    answer = list(base)
    for target in _bypass_targets_split_subshell(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-381):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_split_subshell(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-381)."""
    if _SPLIT_SUBSHELL.get() is not True:
        return _bypass_targets_func_paren_cd(command, cwd)
    token = _SPLIT_SUBSHELL.set(False)
    try:
        base = _bypass_targets_func_paren_cd(command, cwd)
    finally:
        _SPLIT_SUBSHELL.reset(token)
    if None in base or not _split_subshell_hint(command):
        return base
    # The walk with the reading must count COMMAND by itself, not ORed
    # with the walk without it (_has_bypass_outer would): a reading that
    # only drops a count (`C=x; r=$(true; C=<git>); $C`) must not read as
    # a counted command placed nowhere (the S144-Q-390 [None]).
    if not _memo_scope(functools.partial(
            _has_bypass_split_subshell_walk, extra=True, expand=True,
            late=True), command):
        return base
    answer = list(base)
    for target in _bypass_targets_func_paren_cd(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-379):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_func_paren_cd(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-379)."""
    # With no call cd replay the reading is off in _placed_reading too, so
    # the second walk could add nothing (and the hint is not read).
    if (_FUNC_PAREN_CD.get() is not True or _FUNC_CALL.get() is not True
            or _FUNC_CALL_CD.get() is not True):
        return _bypass_targets_func_body_cd(command, cwd)
    token = _FUNC_PAREN_CD.set(False)
    try:
        base = _bypass_targets_func_body_cd(command, cwd)
    finally:
        _FUNC_PAREN_CD.reset(token)
    # _has_bypass reads no _FUNC_PAREN_CD, so an empty BASE stays empty
    # (as for S144-Q-359).
    if not base or None in base or not _func_paren_cd_hint(command):
        return base
    answer = list(base)
    for target in _bypass_targets_func_body_cd(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-378):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_func_body_cd(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-378)."""
    # With no call cd replay the reading is off in _placed_reading too, so
    # the second walk could add nothing.
    if (_FUNC_BODY_CD.get() is not True or _FUNC_CALL.get() is not True
            or _FUNC_CALL_CD.get() is not True):
        return _bypass_targets_paren_case_arm(command, cwd)
    token = _FUNC_BODY_CD.set(False)
    try:
        base = _bypass_targets_paren_case_arm(command, cwd)
    finally:
        _FUNC_BODY_CD.reset(token)
    # _has_bypass reads no _FUNC_BODY_CD, so an empty BASE stays empty
    # (as for S144-Q-359).
    if not base or None in base or not _func_body_cd_hint(command):
        return base
    answer = list(base)
    for target in _bypass_targets_paren_case_arm(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-359):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_paren_case_arm(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-377)."""
    if _PAREN_CASE_ARM.get() is not True:
        return _bypass_targets_func_sub_sdefs(command, cwd)
    token = _PAREN_CASE_ARM.set(False)
    try:
        base = _bypass_targets_func_sub_sdefs(command, cwd)
    finally:
        _PAREN_CASE_ARM.reset(token)
    if None in base or not _paren_case_arm_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-373): a
    # reading that only drops a count must not read as a counted command
    # placed nowhere.
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_func_sub_sdefs(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-373).
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_func_sub_sdefs(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-376)."""
    if _FUNC_SUB_SDEFS.get() is not True:
        return _bypass_targets_sub_local(command, cwd)
    token = _FUNC_SUB_SDEFS.set(False)
    try:
        base = _bypass_targets_sub_local(command, cwd)
    finally:
        _FUNC_SUB_SDEFS.reset(token)
    # S144-Q-426: or a call kept in a body to a subshell body.
    if None in base or not (_func_sub_sdefs_hint(command)
                            or _func_nested_sdefs_hint(command)):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-373): a
    # reading that only drops a count must not read as a counted command
    # placed nowhere.
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_sub_local(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-373).
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_sub_local(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-373)."""
    if _SUB_LOCAL.get() is not True:
        return _bypass_targets_keyword_paren(command, cwd)
    token = _SUB_LOCAL.set(False)
    try:
        base = _bypass_targets_keyword_paren(command, cwd)
    finally:
        _SUB_LOCAL.reset(token)
    if None in base or not _sub_local_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-372): a
    # reading that only drops a count must not read as a counted command
    # placed nowhere.
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_keyword_paren(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-372).
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_keyword_paren(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-372)."""
    if _KEYWORD_PAREN.get() is not True:
        return _bypass_targets_ps_array(command, cwd)
    token = _KEYWORD_PAREN.set(False)
    try:
        base = _bypass_targets_ps_array(command, cwd)
    finally:
        _KEYWORD_PAREN.reset(token)
    if None in base or not _keyword_paren_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-371): a
    # reading that only drops a count must not read as a counted command
    # placed nowhere.
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_ps_array(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-371).
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_ps_array(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-371)."""
    if _PS_ARRAY_VALUE.get() is not True:
        return _bypass_targets_ps_body_brace(command, cwd)
    token = _PS_ARRAY_VALUE.set(False)
    try:
        base = _bypass_targets_ps_body_brace(command, cwd)
    finally:
        _PS_ARRAY_VALUE.reset(token)
    if None in base or not _ps_array_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-370): a
    # reading that only drops a count must not read as a counted command
    # placed nowhere.
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_ps_body_brace(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-370).
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_ps_body_brace(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-370)."""
    if _FUNC_PS_BODY_BRACE.get() is not True:
        return _bypass_targets_ps_case(command, cwd)
    token = _FUNC_PS_BODY_BRACE.set(False)
    try:
        base = _bypass_targets_ps_case(command, cwd)
    finally:
        _FUNC_PS_BODY_BRACE.reset(token)
    if None in base or not _func_ps_body_brace_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-369): a
    # reading that only drops a count must not read as a counted command
    # placed nowhere.
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_ps_case(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-369).
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_ps_case(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-369)."""
    if _FUNC_PS_CASE.get() is not True:
        return _bypass_targets_call_all(command, cwd)
    token = _FUNC_PS_CASE.set(False)
    try:
        base = _bypass_targets_call_all(command, cwd)
    finally:
        _FUNC_PS_CASE.reset(token)
    if None in base or not _func_ps_case_hint(command):
        return base
    # The walk with the reading must count COMMAND (the top-level
    # _has_bypass walk under the modes in force, as for S144-Q-368): a
    # reading that only drops a count must not read as a counted command
    # placed nowhere.
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_call_all(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-368):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_call_all(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-368)."""
    if _FUNC_CALL_ALL.get() is not True:
        return _bypass_targets_ps_sub_ref(command, cwd)
    token = _FUNC_CALL_ALL.set(False)
    try:
        base = _bypass_targets_ps_sub_ref(command, cwd)
    finally:
        _FUNC_CALL_ALL.reset(token)
    if None in base or not _func_all_hint(command):
        return base
    # The walk reading them must count COMMAND (the top-level _has_bypass
    # walk under the modes in force, as for S144-Q-367): a reading that
    # only drops a count must not read as a counted command placed
    # nowhere.
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_ps_sub_ref(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-367):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_ps_sub_ref(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-367)."""
    if _PS_SUB_REF.get() is not True:
        return _bypass_targets_ps_empty(command, cwd)
    token = _PS_SUB_REF.set(False)
    try:
        base = _bypass_targets_ps_empty(command, cwd)
    finally:
        _PS_SUB_REF.reset(token)
    if None in base or not _ps_sub_ref_hint(command):
        return base
    # The walk reading them must count COMMAND (the top-level _has_bypass
    # walk under the modes in force, as for S144-Q-363): a reading that
    # only drops a count must not read as a counted command placed
    # nowhere.
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_ps_empty(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-363):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_ps_empty(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-363)."""
    if _PS_EMPTY_ARG.get() is not True:
        return _bypass_targets_eval_text(command, cwd)
    token = _PS_EMPTY_ARG.set(False)
    try:
        base = _bypass_targets_eval_text(command, cwd)
    finally:
        _PS_EMPTY_ARG.reset(token)
    if None in base or not _ps_empty_arg_hint(command):
        return base
    # The walk dropping them must count COMMAND (the top-level _has_bypass
    # walk under the modes in force, as for S144-Q-362): a reading that
    # only drops a count must not read as a counted command placed
    # nowhere.
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_eval_text(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-362):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_eval_text(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-362)."""
    if _EVAL_TEXT.get() is not True:
        return _bypass_targets_func_args(command, cwd)
    token = _EVAL_TEXT.set(False)
    try:
        base = _bypass_targets_func_args(command, cwd)
    finally:
        _EVAL_TEXT.reset(token)
    if None in base or not _eval_text_hint(command):
        return base
    # The walk with the reading must count COMMAND (the top-level
    # _has_bypass walk under the modes in force, as for S144-Q-361): a
    # reading that only drops a count must not read as a counted command
    # placed nowhere.
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_func_args(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-361):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_func_args(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-361)."""
    if _FUNC_CALL_ARGS.get() is not True:
        return _bypass_targets_func_split(command, cwd)
    token = _FUNC_CALL_ARGS.set(False)
    try:
        base = _bypass_targets_func_split(command, cwd)
    finally:
        _FUNC_CALL_ARGS.reset(token)
    if None in base or not _func_args_hint(command):
        return base
    # The walk binding them must count COMMAND (the top-level _has_bypass
    # walk under the modes in force, as for S144-Q-360): a bound value
    # that only drops a count must not read as a counted command placed
    # nowhere.
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_func_split(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-360):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _func_split_hint(command: str) -> bool:
    """Return whether COMMAND may keep a continuation in a body.

    S144-Q-360: only such a command (a function head and a substitution
    opener, as _func_sub_defs_hint reads them) reads differently under
    _FUNC_SPLIT_BODY. Pure.
    """
    return _func_sub_defs_hint(command)


def _bypass_targets_func_split(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-360)."""
    if _FUNC_SPLIT_BODY.get() is not True:
        return _bypass_targets_func_cd(command, cwd)
    token = _FUNC_SPLIT_BODY.set(False)
    try:
        base = _bypass_targets_func_cd(command, cwd)
    finally:
        _FUNC_SPLIT_BODY.reset(token)
    if None in base or not _func_split_hint(command):
        return base
    # The walk with the reading must count COMMAND (the top-level
    # _has_bypass walk under the modes in force, as for S144-Q-357 (c));
    # _has_bypass needs no layer of its own (the memo key reads the mode).
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_func_cd(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-359):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_func_cd(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-359)."""
    if _FUNC_CALL_CD.get() is not True:
        return _bypass_targets_paren_call(command, cwd)
    token = _FUNC_CALL_CD.set(False)
    try:
        base = _bypass_targets_paren_call(command, cwd)
    finally:
        _FUNC_CALL_CD.reset(token)
    # _has_bypass reads no _FUNC_CALL_CD, so an empty BASE stays empty.
    if not base or None in base or not _func_call_cd_hint(command):
        return base
    answer = list(base)
    for target in _bypass_targets_paren_call(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-357
        # (c)): _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_paren_call(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-357 (c))."""
    if _FUNC_PAREN_CALL.get() is not True:
        return _bypass_targets_call_sub(command, cwd)
    token = _FUNC_PAREN_CALL.set(False)
    try:
        base = _bypass_targets_call_sub(command, cwd)
    finally:
        _FUNC_PAREN_CALL.reset(token)
    if None in base or not _func_paren_call_hint(command):
        return base
    # The walk with the reading must count COMMAND (the top-level
    # _has_bypass walk under the modes in force, as for S144-Q-357 (b));
    # _has_bypass needs no layer of its own (see _FUNC_PAREN_CALL).
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_call_sub(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-357
        # (a)): _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_call_sub(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-357 (a))."""
    if _FUNC_CALL_SUB.get() is not True:
        return _bypass_targets_call_prefix(command, cwd)
    token = _FUNC_CALL_SUB.set(False)
    try:
        base = _bypass_targets_call_prefix(command, cwd)
    finally:
        _FUNC_CALL_SUB.reset(token)
    if None in base or not _func_call_sub_hint(command):
        return base
    # The walk with the reading must count COMMAND (the top-level
    # _has_bypass walk under the modes in force, as for S144-Q-357 (b)).
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_call_prefix(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-357
        # (b)): _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_call_prefix(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-357 there)."""
    if _FUNC_CALL_PREFIX.get() is not True:
        return _bypass_targets_func_paren(command, cwd)
    token = _FUNC_CALL_PREFIX.set(False)
    try:
        base = _bypass_targets_func_paren(command, cwd)
    finally:
        _FUNC_CALL_PREFIX.reset(token)
    if None in base or not _func_call_prefix_hint(command):
        return base
    # The walk with the reading must count COMMAND (the top-level
    # _has_bypass walk under the modes in force, as for S144-Q-354);
    # _has_bypass needs no layer of its own (see _FUNC_CALL_PREFIX).
    if not _has_bypass_outer(command):
        return base
    answer = list(base)
    for target in _bypass_targets_func_paren(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-354):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_func_paren(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-354 there)."""
    if _FUNC_PAREN.get() is not True:
        return _bypass_targets_ps_multi(command, cwd)
    token = _FUNC_PAREN.set(False)
    try:
        base = _bypass_targets_ps_multi(command, cwd)
    finally:
        _FUNC_PAREN.reset(token)
    if None in base or not _func_paren_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-353).
    if not _has_bypass_func_paren_walk(command, extra=True, expand=True,
                                       late=True):
        return base
    answer = list(base)
    for target in _bypass_targets_ps_multi(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-353):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_ps_multi(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-353 there)."""
    if _PS_MULTI_ASSIGN.get() is not True:
        return _bypass_targets_ps_brace(command, cwd)
    token = _PS_MULTI_ASSIGN.set(False)
    try:
        base = _bypass_targets_ps_brace(command, cwd)
    finally:
        _PS_MULTI_ASSIGN.reset(token)
    if None in base or not _ps_multi_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-352).
    if not _has_bypass_ps_multi_walk(command, extra=True, expand=True,
                                     late=True):
        return base
    answer = list(base)
    for target in _bypass_targets_ps_brace(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-352):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_ps_brace(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-352 there)."""
    if _FUNC_PS_BRACE.get() is not True:
        return _bypass_targets_ps_close(command, cwd)
    token = _FUNC_PS_BRACE.set(False)
    try:
        base = _bypass_targets_ps_close(command, cwd)
    finally:
        _FUNC_PS_BRACE.reset(token)
    if None in base or not _func_ps_brace_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-351).
    if not _has_bypass_ps_brace_walk(command, extra=True, expand=True,
                                     late=True):
        return base
    answer = list(base)
    for target in _bypass_targets_ps_close(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-351):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_ps_close(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-351 there)."""
    if _FUNC_PS_CLOSE.get() is not True:
        return _bypass_targets_git_joined(command, cwd)
    token = _FUNC_PS_CLOSE.set(False)
    try:
        base = _bypass_targets_git_joined(command, cwd)
    finally:
        _FUNC_PS_CLOSE.reset(token)
    if None in base or not _func_ps_close_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-339).
    if not _has_bypass_func_sub_top(command):
        return base
    answer = list(base)
    for target in _bypass_targets_git_joined(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-350):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_git_joined(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-350 there)."""
    if _GIT_JOINED.get() is not True:
        return _bypass_targets_func_sub_defs(command, cwd)
    token = _GIT_JOINED.set(False)
    try:
        base = _bypass_targets_func_sub_defs(command, cwd)
    finally:
        _GIT_JOINED.reset(token)
    if None in base or not _git_joined_hint(command):
        return base
    # The walk admitting it must count COMMAND (as for S144-Q-343);
    # _has_bypass needs no layer of its own (see _GIT_JOINED).
    if not _has_bypass_func_sub_top(command):
        return base
    answer = list(base)
    for target in _bypass_targets_func_sub_defs(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-343):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_func_sub_defs(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-343 there)."""
    if _FUNC_SUB_DEFS.get() is not True:
        return _bypass_targets_func_body(command, cwd)
    token = _FUNC_SUB_DEFS.set(False)
    try:
        base = _bypass_targets_func_body(command, cwd)
    finally:
        _FUNC_SUB_DEFS.reset(token)
    # S144-Q-426: a call kept in a body (_func_nested_kept) is made by the
    # body's walk, which needs the functions handed on too.
    if None in base or not (_func_sub_defs_hint(command)
                            or _func_call_nested_hint(command)):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-342);
    # _has_bypass needs no layer of its own (see _FUNC_SUB_DEFS).
    if not _has_bypass_func_sub_top(command):
        return base
    answer = list(base)
    for target in _bypass_targets_func_body(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-342):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_func_body(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-342 there)."""
    if _FUNC_CALL_BODY.get() is not True:
        return _bypass_targets_func_head(command, cwd)
    token = _FUNC_CALL_BODY.set(False)
    try:
        base = _bypass_targets_func_head(command, cwd)
    finally:
        _FUNC_CALL_BODY.reset(token)
    if None in base or not _func_call_body_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-341);
    # _has_bypass needs no layer of its own (see _FUNC_CALL_BODY).
    if not _has_bypass_func_sub_top(command):
        return base
    answer = list(base)
    for target in _bypass_targets_func_head(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_func_head(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-341 there)."""
    if _FUNC_HEAD_CMD.get() is not True:
        return _bypass_targets_func_sub(command, cwd)
    token = _FUNC_HEAD_CMD.set(False)
    try:
        base = _bypass_targets_func_sub(command, cwd)
    finally:
        _FUNC_HEAD_CMD.reset(token)
    if None in base or not _func_head_cmd_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-340);
    # _has_bypass needs no layer of its own (see _FUNC_HEAD_CMD).
    if not _has_bypass_func_sub_top(command):
        return base
    answer = list(base)
    for target in _bypass_targets_func_sub(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _has_bypass_func_sub_top(command: str) -> bool:
    """Return the top-level _has_bypass walk of COMMAND (S144-Q-341).

    COMMAND has its comments removed; the walk runs under the modes in
    force, inside the caller's memo scope.
    """
    if _FUNC_SUBSHELL.get() is True:
        return _has_bypass_func_sub(command, extra=True, expand=True,
                                    late=True)
    return _has_bypass_func_sub_walk(command, extra=True, expand=True,
                                     late=True)


def _bypass_targets_func_sub(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-340 there)."""
    if _FUNC_SUBSHELL.get() is not True:
        return _bypass_targets_ps_func(command, cwd)
    token = _FUNC_SUBSHELL.set(False)
    try:
        base = _bypass_targets_ps_func(command, cwd)
    finally:
        _FUNC_SUBSHELL.reset(token)
    if None in base or not _func_subshell_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-339).
    if not _has_bypass_func_sub_walk(command, extra=True, expand=True,
                                     late=True):
        return base
    answer = list(base)
    for target in _bypass_targets_ps_func(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_ps_func(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-339 there)."""
    if _FUNC_PS_SCOPED.get() is not True:
        return _bypass_targets_capcase(command, cwd)
    token = _FUNC_PS_SCOPED.set(False)
    try:
        base = _bypass_targets_capcase(command, cwd)
    finally:
        _FUNC_PS_SCOPED.reset(token)
    if None in base or not _func_ps_scoped_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-338).
    if not _has_bypass_ps_func_walk(command, extra=True, expand=True,
                                    late=True):
        return base
    answer = list(base)
    for target in _bypass_targets_capcase(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_capcase(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-338 there)."""
    if _DECLARE_CAPCASE.get() is not True:
        return _bypass_targets_heredoc(command, cwd)
    token = _DECLARE_CAPCASE.set(False)
    try:
        base = _bypass_targets_heredoc(command, cwd)
    finally:
        _DECLARE_CAPCASE.reset(token)
    if None in base or not _declare_capcase_hint(command):
        return base
    # The walk taking the letter must count COMMAND (as for S144-Q-334).
    if not _has_bypass_capcase_walk(command, extra=True, expand=True,
                                    late=True):
        return base
    answer = list(base)
    for target in _bypass_targets_heredoc(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_heredoc(command: str, cwd: str) -> list:
    """Return _bypass_targets inside its memo scope (S144-Q-334 there)."""
    if _HEREDOC_LINE.get() is not True:
        return _bypass_targets_sub_value(command, cwd)
    token = _HEREDOC_LINE.set(False)
    try:
        base = _bypass_targets_sub_value(command, cwd)
    finally:
        _HEREDOC_LINE.reset(token)
    if None in base or not _HEREDOC_LINE_HINT.search(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-331).
    if not _has_bypass_heredoc_walk(command, extra=True, expand=True,
                                    late=True):
        return base
    answer = list(base)
    for target in _bypass_targets_sub_value(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_sub_value(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-332 there)."""
    if _SUB_VALUE.get() is not True:
        return _bypass_targets_git_unset(command, cwd)
    token = _SUB_VALUE.set(False)
    try:
        base = _bypass_targets_git_unset(command, cwd)
    finally:
        _SUB_VALUE.reset(token)
    if None in base or not _sub_value_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-331): a
    # value that only drops a count would otherwise read as a counted
    # command the walk places nowhere.
    if not _has_bypass_sub_value_walk(command, True, True, True):
        return base
    answer = list(base)
    for target in _bypass_targets_git_unset(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_git_unset(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-333 there)."""
    if _GIT_UNSET.get() is not True or "$" not in command:
        return _bypass_targets_func_call(command, cwd)
    seen = []
    token = _GIT_UNSET.set(seen)
    try:
        base = _bypass_targets_func_call(command, cwd)
    finally:
        _GIT_UNSET.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_func_call(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_func_call(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-330 there)."""
    if _FUNC_CALL.get() is not True:
        return _bypass_targets_local(command, cwd)
    token = _FUNC_CALL.set(False)
    try:
        base = _bypass_targets_local(command, cwd)
    finally:
        _FUNC_CALL.reset(token)
    if None in base:
        return base
    if _func_call_hint(command):
        # The walk with the replay must count COMMAND (as for
        # S144-Q-331): a value that only drops a count (`f(){ D=1;
        # C=true; }; C=<git>; f; $C`) would otherwise read as a counted
        # command the walk places nowhere.
        if not _has_bypass_func_call_walk(command, True, True, True):
            return base
    elif not (_FUNC_CALL_CD.get() is True and _func_call_cd_hint(command)):
        return base
    # S144-Q-359: else a call whose body may move the directory replays
    # too, in the walk with the move only (_FUNC_CALL_CD is False in the
    # walk before it, so that answer is unchanged). COMMAND holds no `=`,
    # so the replay records no value that could drop a count.
    answer = list(base)
    for target in _bypass_targets_local(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_local(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-331 there)."""
    if _LOCAL_ASSIGN.get() is not True:
        return _bypass_targets_ps_scoped(command, cwd)
    token = _LOCAL_ASSIGN.set(False)
    try:
        base = _bypass_targets_ps_scoped(command, cwd)
    finally:
        _LOCAL_ASSIGN.reset(token)
    if None in base or not _local_hint(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-329): a
    # value that only drops a count (`C=<git>; f(){ local C=true; }; f;
    # $C`) would otherwise read as a counted command the walk places
    # nowhere.
    if not _has_bypass_local_walk(command, True, True, True):
        return base
    answer = list(base)
    for target in _bypass_targets_ps_scoped(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_ps_scoped(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-329 there)."""
    if _PS_SCOPED_ASSIGN.get() is not True:
        return _bypass_targets_git_case(command, cwd)
    token = _PS_SCOPED_ASSIGN.set(False)
    try:
        base = _bypass_targets_git_case(command, cwd)
    finally:
        _PS_SCOPED_ASSIGN.reset(token)
    if None in base or not _PS_SCOPED_HINT.search(command):
        return base
    # The walk with the reading must count COMMAND (as for S144-Q-315): a
    # value that only drops a count (`$F='-n'; $global:F='x'; git -C <rc>
    # commit $F`) would otherwise read as a counted command the walk
    # places nowhere.
    if not _has_bypass_ps_scoped_walk(command, True, True, True):
        return base
    answer = list(base)
    for target in _bypass_targets_git_case(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_git_case(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-328 there)."""
    if _GIT_WORD_ANY_CASE.get() is not True:
        return _bypass_targets_case_launcher(command, cwd)
    token = _GIT_WORD_ANY_CASE.set(False)
    try:
        base = _bypass_targets_case_launcher(command, cwd)
    finally:
        _GIT_WORD_ANY_CASE.reset(token)
    if None in base or not _git_case_hint(command):
        return base
    answer = list(base)
    for target in _bypass_targets_case_launcher(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_case_launcher(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-323 there)."""
    if _CASE_ARM_LAUNCHER.get() is not True or ")" not in command:
        return _bypass_targets_git_redirect(command, cwd)
    seen = []
    token = _CASE_ARM_LAUNCHER.set(seen)
    try:
        base = _bypass_targets_git_redirect(command, cwd)
    finally:
        _CASE_ARM_LAUNCHER.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_git_redirect(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_git_redirect(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-321 there)."""
    if (_GIT_REDIRECT.get() is not True
            or ("<" not in command and ">" not in command)):
        return _bypass_targets_clobber(command, cwd)
    seen = []
    token = _GIT_REDIRECT.set(seen)
    try:
        base = _bypass_targets_clobber(command, cwd)
    finally:
        _GIT_REDIRECT.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_clobber(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_clobber(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-312 there)."""
    if _CLOBBER_SPLIT.get() is not True:
        return _bypass_targets_named_fd(command, cwd)
    token = _CLOBBER_SPLIT.set(False)
    try:
        base = _bypass_targets_named_fd(command, cwd)
    finally:
        _CLOBBER_SPLIT.reset(token)
    if ">|" not in command or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_named_fd(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_named_fd(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-311 there)."""
    if _NAMED_FD.get() is not True or not _NAMED_FD_WORD.search(command):
        return _bypass_targets_branches(command, cwd)
    seen = []
    token = _NAMED_FD.set(seen)
    try:
        base = _bypass_targets_branches(command, cwd)
    finally:
        _NAMED_FD.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_branches(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_branches(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-326 there)."""
    if (_BRANCH_FINAL.get() is not True or _KEYWORD_ASSIGN.get() is not True
            or "=" not in command
            or not _KEYWORD_ASSIGN_HINT.search(command)):
        return _bypass_targets_keyword_assign(command, cwd)
    seen = []
    token = _BRANCH_FINAL.set(seen)
    try:
        # Its _KEYWORD_ASSIGN recording walk records into SEEN too.
        base = _bypass_targets_keyword_assign(command, cwd)
    finally:
        _BRANCH_FINAL.reset(token)
    if None in base:
        return base
    answer = list(base)
    for rest in _branch_final_alternatives(seen):
        token = _BRANCH_FINAL.set(rest)
        try:
            # The walk with this alternative ALONE must count COMMAND, as
            # for S144-Q-317: one that only drops a count would otherwise
            # add a fail-closed None the walk places nowhere.
            if not _has_bypass_unkeyed(command, True, True, True):
                continue
            for target in _bypass_targets_declare_assign(command, cwd):
                # Only a target the answer does not name yet (as for
                # S144-Q-272): _bypass_hits_rc reads the targets as a set.
                if target not in answer:
                    answer.append(target)
        finally:
            _BRANCH_FINAL.reset(token)
    return answer


def _bypass_targets_keyword_assign(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-317 there)."""
    if (_KEYWORD_ASSIGN.get() is not True or "=" not in command
            or not _KEYWORD_ASSIGN_HINT.search(command)):
        return _bypass_targets_declare_assign(command, cwd)
    seen = []
    token = _KEYWORD_ASSIGN.set(seen)
    try:
        base = _bypass_targets_declare_assign(command, cwd)
    finally:
        _KEYWORD_ASSIGN.reset(token)
    if not seen or None in base:
        return base
    # The walk with the reading ALONE must count COMMAND: _has_bypass is
    # the walk without it OR with it, so a branch value that only drops a
    # count (`C=<git>; if false; then C=true; fi; $C`) would otherwise
    # read as a counted command the walk places nowhere ([None]).
    if not _has_bypass_unkeyed(command, True, True, True):
        return base
    answer = list(base)
    for target in _bypass_targets_declare_assign(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_declare_assign(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-315 there)."""
    if (_DECLARE_ASSIGN.get() is not True or "=" not in command
            or not _DECLARE_ASSIGN_HINT.search(command)):
        return _bypass_targets_ps_spaced(command, cwd)
    seen = []
    token = _DECLARE_ASSIGN.set(seen)
    try:
        base = _bypass_targets_ps_spaced(command, cwd)
    finally:
        _DECLARE_ASSIGN.reset(token)
    if not seen or None in base:
        return base
    # The walk with the reading ALONE must count COMMAND (as for
    # S144-Q-317): a declared value that only drops a count (`C=<git>;
    # declare C=true; $C`) would otherwise read as a counted command the
    # walk places nowhere ([None]). S144-Q-327: each reading of a
    # reference gated on its own walk: the declaration-time one (the
    # answer before S144-Q-327 exactly) gives the answer of
    # _bypass_targets_nameref, which keeps it as its prefix; when only
    # the live one counts COMMAND, that walk's targets alone (the
    # declaration-time walk's own fail-closed None would otherwise be
    # appended for a command it never counted).
    live = (_NAMEREF_LIVE.get() is True
            and _NAMEREF_HINT.search(command) is not None)
    token = _NAMEREF_LIVE.set(False) if live else None
    try:
        counted = _has_bypass_undeclared(command, True, True, True)
    finally:
        if token is not None:
            _NAMEREF_LIVE.reset(token)
    if counted:
        targets = _bypass_targets_nameref(command, cwd)
    elif live and _has_bypass_undeclared(command, True, True, True):
        targets = _bypass_targets_ps_spaced(command, cwd)
    else:
        return base
    answer = list(base)
    for target in targets:
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_nameref(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-327 there)."""
    if (_NAMEREF_LIVE.get() is not True or _DECLARE_ASSIGN.get() is not True
            or "=" not in command or not _NAMEREF_HINT.search(command)):
        return _bypass_targets_ps_spaced(command, cwd)
    seen = []
    token = _NAMEREF_LIVE.set(seen)
    try:
        base = _bypass_targets_ps_spaced(command, cwd)
    finally:
        _NAMEREF_LIVE.reset(token)
    if not seen or None in base:
        return base
    # The walk with the live reading ALONE must count COMMAND (as for
    # S144-Q-315): a live value that only drops a count (`C=<git>;
    # declare -n D=C; C=true; $D`) would otherwise read as a counted
    # command the walk places nowhere ([None]).
    if not _has_bypass_undeclared(command, True, True, True):
        return base
    answer = list(base)
    for target in _bypass_targets_ps_spaced(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_ps_spaced(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-316 there)."""
    if (_PS_SPACED_ASSIGN.get() is not True
            or not _PS_SPACED_ASSIGN_HINT.search(command)):
        return _bypass_targets_func_assign(command, cwd)
    seen = []
    token = _PS_SPACED_ASSIGN.set(seen)
    try:
        base = _bypass_targets_func_assign(command, cwd)
    finally:
        _PS_SPACED_ASSIGN.reset(token)
    if not seen or None in base:
        return base
    # The walk with the reading ALONE must count COMMAND (as for
    # S144-Q-315): a value that only drops a count would otherwise read
    # as a counted command the walk places nowhere ([None]).
    if not _has_bypass_unspaced(command, True, True, True):
        return base
    answer = list(base)
    for target in _bypass_targets_func_assign(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_func_assign(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-318 there)."""
    if (_FUNC_ASSIGN.get() is not True or "=" not in command
            or not _FUNC_ASSIGN_HINT.search(command)):
        return _bypass_targets_unset(command, cwd)
    seen = []
    token = _FUNC_ASSIGN.set(seen)
    try:
        base = _bypass_targets_unset(command, cwd)
    finally:
        _FUNC_ASSIGN.reset(token)
    if not seen or None in base:
        return base
    # The walk with the reading ALONE must count COMMAND (as for
    # S144-Q-315): a body value that only drops a count (`C=<git>;
    # f(){ C=true; }; f; $C`) would otherwise read as a counted command
    # the walk places nowhere ([None]).
    if not _has_bypass_unfunc(command, True, True, True):
        return base
    answer = list(base)
    for target in _bypass_targets_unset(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_unset(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-320 there)."""
    if _UNSET_DROP.get() is not True or "$" not in command:
        return _bypass_targets_launcher_redirect(command, cwd)
    seen = []
    token = _UNSET_DROP.set(seen)
    try:
        base = _bypass_targets_launcher_redirect(command, cwd)
    finally:
        _UNSET_DROP.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_launcher_redirect(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_launcher_redirect(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-313 there)."""
    if _LAUNCHER_REDIRECT.get() is not True:
        return _bypass_targets_append(command, cwd)
    seen = []
    token = _LAUNCHER_REDIRECT.set(seen)
    try:
        base = _bypass_targets_append(command, cwd)
    finally:
        _LAUNCHER_REDIRECT.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_append(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_append(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-308 there)."""
    if _APPEND_ASSIGN.get() is not True:
        return _bypass_targets_cd_prefix(command, cwd)
    seen = []
    token = _APPEND_ASSIGN.set(seen)
    try:
        base = _bypass_targets_cd_prefix(command, cwd)
    finally:
        _APPEND_ASSIGN.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_cd_prefix(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_glue(command, cwd):
    """_bypass_targets inside its memo scope. S144-Q-279: the answer
    without the glue split (_GLUE_SPLIT recording: the answer before
    S144-Q-279 exactly) is computed first and returned as it is when it
    holds None (fail closed first: both S144-Q-278 FAIL_CLOSED answers)
    or no plain glued body was seen (_glued_bodies). Otherwise the answer
    is the walk with every plain glued body split at its close
    (_glue_split), which REPLACES it: the only count it can drop is an
    outer word glued as an argument onto a body's last command, which no
    shell gives it (`r=$(git -C <rc> commit -m x) -n` -> []). A nested
    call (a split already on or recording) is the walk as it is."""
    if _GLUE_SPLIT.get() is not False:
        return _bypass_targets_prefix(command, cwd)
    seen = []
    token = _GLUE_SPLIT.set(seen)
    try:
        base = _bypass_targets_prefix(command, cwd)
    finally:
        _GLUE_SPLIT.reset(token)
    if not seen or None in base:
        return base
    token = _GLUE_SPLIT.set(True)
    try:
        return _bypass_targets_prefix(command, cwd)
    finally:
        _GLUE_SPLIT.reset(token)


def _bypass_targets_cd_prefix(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-303 there)."""
    if _PREFIX_CD.get() is not True:
        return _bypass_targets_glue(command, cwd)
    seen = []
    token = _PREFIX_CD.set(seen)
    try:
        base = _bypass_targets_glue(command, cwd)
    finally:
        _PREFIX_CD.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_glue(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_prefix(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-300 there)."""
    if _SUB_PREFIX.get() is not True:
        return _bypass_targets_escapes(command, cwd)
    seen = []
    token = _SUB_PREFIX.set(seen)
    try:
        base = _bypass_targets_escapes(command, cwd)
    finally:
        _SUB_PREFIX.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_escapes(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_escapes(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-288 there)."""
    if _BASH_ESCAPES.get() is not True:
        return _bypass_targets_capped(command, cwd)
    seen = []
    token = _BASH_ESCAPES.set(seen)
    try:
        base = _bypass_targets_capped(command, cwd)
    finally:
        _BASH_ESCAPES.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_capped(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_capped(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-287 there)."""
    if _NEST_CAP.get() is not True:
        return _bypass_targets_unescape(command, cwd)
    seen = []
    token = _NEST_CAP.set(seen)
    try:
        base = _bypass_targets_unescape(command, cwd)
    finally:
        _NEST_CAP.reset(token)
    if not seen or None in base or not _has_bypass(command):
        return base
    return [*base, None]


def _bypass_targets_unescape(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-286 there)."""
    if _TICK_UNESCAPE.get() is not True:
        return _bypass_targets_ticks(command, cwd)
    seen = []
    token = _TICK_UNESCAPE.set(seen)
    try:
        base = _bypass_targets_ticks(command, cwd)
    finally:
        _TICK_UNESCAPE.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_ticks(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_ticks(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-282 there)."""
    if _SPLIT_TICKS.get() is not True:
        return _bypass_targets_groups(command, cwd)
    seen = []
    token = _SPLIT_TICKS.set(seen)
    try:
        base = _bypass_targets_groups(command, cwd)
    finally:
        _SPLIT_TICKS.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    # The split walk with every reading on (as _bypass_targets_split): the
    # base holds every other target already, and the pieces inside a split
    # body are read only in that body (_IN_SPLIT).
    for target in _split_walk(_bypass_targets_once, command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_groups(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-280 there)."""
    if _PS_ARG_GROUPS.get() is not True:
        return _bypass_targets_resume(command, cwd)
    seen = []
    token = _PS_ARG_GROUPS.set(seen)
    try:
        base = _bypass_targets_resume(command, cwd)
    finally:
        _PS_ARG_GROUPS.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_resume(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_resume(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-283 (c) there)."""
    if _SPLIT_RESUME.get() is not True:
        return _bypass_targets_split(command, cwd)
    seen = []
    token = _SPLIT_RESUME.set(seen)
    try:
        base = _bypass_targets_split(command, cwd)
    finally:
        _SPLIT_RESUME.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    # The split walk with the reading resumed (as in _bypass_targets_split):
    # the base holds every other target already. A split walk the base ran
    # without it may have placed nothing and kept a fail-closed None; that
    # None stays, since the base is kept whole.
    for target in _split_walk(_bypass_targets_once, command, cwd):
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_split(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-283 (a) there)."""
    if _SPLIT_SUBS.get() is not True:
        return _bypass_targets_aware(command, cwd)
    seen = []
    token = _SPLIT_SUBS.set(seen)
    try:
        base = _bypass_targets_aware(command, cwd)
    finally:
        _SPLIT_SUBS.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    # One walk with every reading on (as the caller set them), not the
    # layered walk again: the base already holds the layered answer whole,
    # so this walk only has to add what the whole bodies place, and the
    # layered one would cost every layer's passes twice (measured 2.3 s
    # against 0.9 s for a counted 20000-character `echo $(a; ...)`). It is
    # a split walk (_IN_SPLIT): the pieces inside a split body are read
    # only in that body, so they are walked once, and their glued pieces
    # (`git commit -m x) -n`), which the base already read, add nothing.
    for target in _split_walk(_bypass_targets_once, command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_aware(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-283 (b) there)."""
    if _SUB_AWARE.get() is not True:
        return _bypass_targets_args(command, cwd)
    seen = []
    token = _SUB_AWARE.set(seen)
    try:
        base = _bypass_targets_args(command, cwd)
    finally:
        _SUB_AWARE.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_args(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_args(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-274 there)."""
    if _ARG_SUBS.get() is not True:
        return _bypass_targets_amp(command, cwd)
    seen = []
    token = _ARG_SUBS.set(seen)
    try:
        base = _bypass_targets_amp(command, cwd)
    finally:
        _ARG_SUBS.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_amp(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_amp(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-273 there)."""
    if _CALL_AMP.get() is not True:
        return _bypass_targets_flagged(command, cwd)
    seen = []
    token = _CALL_AMP.set(seen)
    try:
        base = _bypass_targets_flagged(command, cwd)
    finally:
        _CALL_AMP.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_flagged(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_flagged(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-277 there)."""
    if _SEED_FLAGS.get() is not True:
        return _bypass_targets_braced(command, cwd)
    seen = []
    token = _SEED_FLAGS.set(seen)
    try:
        base = _bypass_targets_braced(command, cwd)
    finally:
        _SEED_FLAGS.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_braced(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_braced(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-276 there)."""
    if _BRACE_KEEP.get() is not True:
        return _bypass_targets_wrapped(command, cwd)
    seen = []
    token = _BRACE_KEEP.set(seen)
    try:
        base = _bypass_targets_wrapped(command, cwd)
    finally:
        _BRACE_KEEP.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_wrapped(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_wrapped(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-275 there)."""
    if _WRAPPED_HELD.get() is not True:
        return _bypass_targets_held(command, cwd)
    seen = []
    token = _WRAPPED_HELD.set(seen)
    try:
        base = _bypass_targets_held(command, cwd)
    finally:
        _WRAPPED_HELD.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_held(command, cwd):
        # Only a target the answer does not name yet (as for S144-Q-272):
        # _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_held(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-272 there)."""
    if _HELD_WORDS.get() is not True:
        return _bypass_targets_later(command, cwd)
    seen = []
    token = _HELD_WORDS.set(seen)
    try:
        base = _bypass_targets_later(command, cwd)
    finally:
        _HELD_WORDS.reset(token)
    if not seen or None in base:
        return base
    answer = list(base)
    for target in _bypass_targets_later(command, cwd):
        # Only a target the answer does not name yet: the held hit and the
        # S144-Q-263 late pass (or a body walk) can place one git word
        # twice, and _bypass_hits_rc reads the targets as a set.
        if target not in answer:
            answer.append(target)
    return answer


def _bypass_targets_later(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-270 there)."""
    if _LATER_ASSIGN.get() is not True:
        return _bypass_targets_seeded(command, cwd)
    seen = []
    token = _LATER_ASSIGN.set(seen)
    try:
        base = _bypass_targets_seeded(command, cwd)
    finally:
        _LATER_ASSIGN.reset(token)
    if not seen or None in base:
        return base
    return _appended(base, _bypass_targets_seeded(command, cwd))


def _bypass_targets_seeded(command, cwd):
    """_bypass_targets inside its memo scope (see S144-Q-269 there)."""
    if _SEED_BODIES.get() is not True:
        return _bypass_targets_walk(command, cwd)
    seen = []
    token = _SEED_BODIES.set(seen)
    try:
        base = _bypass_targets_walk(command, cwd)
    finally:
        _SEED_BODIES.reset(token)
    if not seen or None in base:
        return base
    return _appended(base, _bypass_targets_walk(command, cwd))


def _bypass_targets_walk(command, cwd):
    """_bypass_targets inside its memo scope.

    S144-Q-262: the answer without the cut bodies (_CUT_BODIES off: the
    walk before S144-Q-262, its base) is computed first and kept WHOLE as
    the answer's prefix; when it holds no None and COMMAND may hold a cut
    body (_CUT_CANDIDATE), the targets the walk with them places beyond
    the base (a multiset difference) are appended. So _bypass_hits_rc can
    only gain a count, and a fail-closed base `[None]` (S144-Q-261 (a)) is
    never replaced by a placement a cut body allowed.

    S144-Q-265: both walks above run without the hit bodies (_HIT_BODIES
    holds a list, which records whether a flagged statement has one), so
    their answer is the answer before S144-Q-265 exactly. When it holds no
    None and a hit body was seen, the targets a third walk with the hit
    bodies (and the cut bodies) places beyond it are appended the same way
    (`r=$(git -C <rc> push --no-verify)` from outside RC).

    S144-Q-268: that third walk reads the "own" kind only (the S144-Q-265
    answer exactly). When it holds no None and a "later" hit body was seen,
    a fourth walk with both kinds (_HIT_BODIES as the caller set it) is
    appended the same way (`r=$(git -C <rc> push --no-verify) git status`),
    so the S144-Q-265 answer stays a prefix.

    S144-Q-271 (ruling B, an over-count removal): in that fourth walk a
    flagged statement whose flag lies only in a "later" body it walks
    (_flag_only_in_bodies) is placed by the body alone, and its own-words
    target is recorded (_SKIPPED_OWN) instead. One occurrence of each
    recorded target is removed from the answer before the fourth walk, and
    the fourth walk's targets are appended past what is left, so every
    target the fourth walk places stays in the answer (the body's own
    count at RC is never lost) and only the own-words target of such a
    statement leaves it (`r=$(git -C <other> push --no-verify) git -C <rc>
    status` -> [<other>]). A None before it still returns first.

    S144-Q-266: the base walk records (_CUT_SEEN) each statement it reads
    whose cut walk would read more (_cut_body_pending), and the cut walk
    runs only when one was: with none it reads the same bodies with no
    other side effect, so it is the base walk again and _appended adds
    nothing. Every answer is unchanged; a command whose substitutions all
    close at their statement's end pays for one walk, not two."""
    outer = _HIT_BODIES.get()
    seen = []
    hit_token = _HIT_BODIES.set(seen)
    try:
        cut_seen = []
        token = _CUT_BODIES.set(False)
        seen_token = _CUT_SEEN.set(cut_seen)
        try:
            base = _bypass_targets_once(command, cwd)
        finally:
            _CUT_SEEN.reset(seen_token)
            _CUT_BODIES.reset(token)
        if None in base:
            return base
        targets = base
        if cut_seen and _CUT_CANDIDATE.search(command):
            targets = _appended(targets, _bypass_targets_once(command, cwd))
        if "own" in seen and None not in targets:
            mode = _HIT_BODIES.set(
                "own" if outer is True or outer == "own" else False)
            try:
                targets = _appended(targets,
                                    _bypass_targets_once(command, cwd))
            finally:
                _HIT_BODIES.reset(mode)
    finally:
        _HIT_BODIES.reset(hit_token)
    if "later" not in seen or None in targets:
        return targets
    skipped = []
    skip_token = _SKIPPED_OWN.set(skipped)
    try:
        walked = _bypass_targets_once(command, cwd)
    finally:
        _SKIPPED_OWN.reset(skip_token)
    return _appended(_without(targets, skipped), walked)


def _appended(targets, walked):
    """TARGETS, then each target of WALKED beyond them (a multiset
    difference), so TARGETS stays the answer's prefix."""
    unmatched = list(targets)
    answer = list(targets)
    for target in walked:
        if target in unmatched:
            unmatched.remove(target)
        else:
            answer.append(target)
    return answer


def _bypass_targets_once(command, cwd):
    """One _bypass_targets walk, with or without the S144-Q-262 cut
    bodies as _CUT_BODIES says."""
    if len(command) > COMMAND_PARSE_MAX:
        return [None]
    if not _has_bypass(command):
        return []
    if not _has_bypass(command, late=False):
        # S144-Q-261 (a): a command only the later-git-word reading counts
        # is placed None (fail closed): placement keeps the first word, so
        # every command the first-word walk counts keeps its old targets
        # below as a prefix ((b) only appends), and a later git word never
        # moves or drops one.
        # The LATE walk runs first: a command with no bypass costs one walk.
        return [None]
    here = _host_path(cwd) if cwd else None
    # S144-Q-157: the expanded-word statements are placed only for a command
    # that the walk without them does not count, so every command counted
    # before keeps exactly the targets it had.
    expand = not _has_bypass(command, expand=False, late=False)
    targets = _placed(command, here, {}, 0, expand=expand)
    if _bypass_in_text(command) and not _placed_reading(
            _HEREDOC.sub(" ", command), here, {}, 0, legacy=True):
        targets.append(None)
    if (targets and None not in targets
            and _has_bypass(command, extra=False, late=False)
            and not _placed(command, here, {}, 0, extra=False)):
        targets.append(None)
    if not expand and targets and None not in targets:
        # S144-Q-158 (verifier round 2): a command the walk without
        # expansion counts may still hold a bypass only expansion places
        # (`F=-n; git commit $F; bash -c 'git -C <other> commit -n'`): its
        # targets are added, never swapped in, so this only adds targets.
        # A None already counts every statement (_bypass_hits_rc), so a
        # fail-closed answer is kept exactly as it was.
        unmatched = list(targets)
        for target in _placed(command, here, {}, 0):
            if target in unmatched:
                unmatched.remove(target)
            else:
                targets.append(target)
    targets = targets or [None]
    if None not in targets:
        # S144-Q-261 (b): a bypass at a later git-named word is placed
        # there too (`git -C ../other commit -n; sudo -u git git -C <rc>
        # commit -n` from outside RC). A separate pass, APPENDED: the
        # targets above are a prefix of the answer, so _bypass_hits_rc can
        # only gain a count. A None already counts every statement.
        targets.extend(_late_targets(command, here))
    return targets


def _norm_dir(path):
    try:
        return os.path.normcase(str(Path(path).resolve()))
    except (OSError, ValueError, RuntimeError):
        return os.path.normcase(os.path.abspath(str(path)))


def _linked_common_dir(base, dotgit):
    """The common dir a linked worktree's `.git` FILE points at, or None."""
    line = dotgit.read_text(encoding="utf-8").strip()
    if not line.startswith("gitdir:"):
        return None
    gitdir = Path(line[len("gitdir:"):].strip())
    if not gitdir.is_absolute():
        gitdir = base / gitdir
    pointer = gitdir / "commondir"
    if pointer.is_file():
        common = Path(pointer.read_text(encoding="utf-8").strip())
        return _norm_dir(common if common.is_absolute() else gitdir / common)
    return _norm_dir(gitdir)


def _git_common_dir(start):
    """The git common dir of the repo holding START (which need not exist
    yet), normalised for comparison, or None when START is in no repo or
    cannot be read. Never raises."""
    try:
        # normpath first: Path keeps "..", and walking the PARENTS of an
        # un-normalised `<rc>/tools/../../x` would wrongly pass through RC.
        here = Path(os.path.normpath(_host_path(str(start))))
        if not here.is_absolute():
            return None
        for candidate in (here, *here.parents):
            dotgit = candidate / ".git"
            if dotgit.is_dir():
                return _norm_dir(dotgit)
            if dotgit.is_file():
                return _linked_common_dir(candidate, dotgit)
    except _SCAN_ERRORS:
        return None
    return None


def _bypass_hits_rc(command, cwd, rc_common):
    """True when some bypassing git statement in COMMAND targets RC, or
    cannot be placed (fail closed), or RC's own common dir is unknown."""
    if rc_common is None:
        return True
    return any(
        target is None or _git_common_dir(target) == rc_common
        for target in _bypass_targets(command, cwd)
    )


def _absorb_result(found, runs, deferred, use, text, errored, session_start):
    """Fold one tool_result (and its paired tool_use, if any) into FOUND."""
    _tid, name, data = use or (None, "", {})
    command = data.get("command") if name in ("bash", "powershell") else None
    stripped = strip_command_noise(command) if isinstance(command, str) else ""
    is_run = bool(stripped) and bool(EV_PYTEST.search(stripped) or EV_NODE_TEST.search(stripped))
    is_ci_log = bool(stripped) and not is_run and bool(EV_CI_LOG.search(stripped))
    background = bool(data.get("run_in_background")) or bool(EV_BACKGROUND.search(text))
    if is_run or is_ci_log:
        # Same deferred mechanism as collect_evidence: a backgrounded launch
        # stays open for its summary lines, read later by any other call.
        run = {"cmd": command, "output": text, "ci": is_ci_log}
        runs.append(run)
        if background:
            run["_room"] = DEFERRED_SUMMARY_CAP
            deferred.append(run)
    elif deferred and EV_SUMMARY_LINE.search(text):
        target = deferred[0]
        target["output"] += "\n" + "\n".join(
            line for line in text.splitlines() if EV_SUMMARY_LINE.search(line))
        target["_room"] -= 1
        if target["_room"] <= 0:
            deferred.pop(0)
    if use is None or background:
        return
    if name in EDIT_TOOLS:
        target = data.get("file_path") or data.get("path") or data.get("notebook_path")
        if isinstance(target, str) and target and not errored:
            found["edited"].append(target)
        return
    if not stripped:
        return
    if EV_CI.search(stripped) or EV_CI_VAR.search(_HEREDOC.sub(" ", command)):
        found["ci"] = True
    if (EV_COMMIT.search(stripped) or _creates_commit(stripped)) and _commit_output_ok(stripped, text):
        found["commit"] = True
    if _did_merge(stripped) and _merge_output_ok(stripped, text, errored):
        found["merge"] = True
    _staged_merge_step(found, command, text)
    if found["push"] is None:
        found["push"] = _pair_credit(command, text, errored, session_start)


def subagent_evidence(transcript_path, session_start=None):
    """Evidence from THIS session's sub-agent transcripts, merged across files
    read newest first within SUBAGENT_TOTAL_MAX bytes, or None when there is no
    file to read. "push" is {"kind", "agent"} for the first push credit found.
    A file that fails is no evidence; this never raises out of the hook.
    SESSION_START None disables the reflog push kind."""
    try:
        files = _subagent_files(subagent_dir(transcript_path))
    except _SCAN_ERRORS:
        return None
    if not files:
        return None
    total, budget = _new_subagent_evidence(), SUBAGENT_TOTAL_MAX
    for path, size in files:
        if size > budget:
            break
        budget -= size
        try:
            part = _scan_subagent_file(path, session_start)
            label = _agent_label(path)
        except _SCAN_ERRORS:
            continue
        for key in ("runs", "ci_runs", "edited"):
            total[key].extend(part[key])
        for key in ("ci", "commit", "merge"):
            total[key] = total[key] or part[key]
        total["bypass"].extend((label, command, cwd, tid)
                               for command, cwd, tid in part["bypass"])
        if total["push"] is None and part["push"]:
            total["push"] = {"kind": part["push"], "agent": label}
    return total


def subagent_push_evidence(transcript_path, session_start=None):
    """The first push credit in THIS session's sub-agent transcripts, as
    {"kind": "push"|"ancestry"|"reflog", "agent": "<agentId or ''>"}, else None."""
    found = subagent_evidence(transcript_path, session_start)
    return found["push"] if found else None


def _merge_evidence(ev, sub):
    """EV plus sub-agent evidence. Sub-agent commands never enter "bash"."""
    merged = dict(ev)
    merged["runs"] = list(ev.get("runs", [])) + sub["runs"]
    merged["ci_runs"] = list(ev.get("ci_runs", [])) + sub["ci_runs"]
    merged["edited"] = list(ev.get("edited", [])) + sub["edited"]
    merged["subagent_ci"] = sub["ci"]
    merged["subagent_commit"] = sub["commit"]
    merged["subagent_merge"] = sub["merge"]
    merged["subagent_push"] = bool(sub["push"])
    return merged


def _finding_key(finding):
    return finding["check"], finding["quote"], finding["claimed"]


def credit_only(main_findings, merged_findings):
    """(kept, cleared). A CLEARABLE main finding survives only when the merged
    audit still raises it. A merged finding is added ONLY on a sentence whose
    main finding was cleared: sub-agent evidence may REPLACE a flag on an
    already-flagged sentence with a narrower one (tests_pass_without_run ->
    full_suite_claim_over_filtered_run after a `-k` sub-agent run, or ->
    count_mismatch), but never flags a sentence main did not flag (round-4
    verifier, 2026-10-08)."""
    still = {_finding_key(f) for f in merged_findings}
    kept, removed = [], []
    for finding in main_findings:
        if finding["check"] not in CLEARABLE or _finding_key(finding) in still:
            kept.append(finding)
        else:
            removed.append(finding)
    cleared_quotes = {f["quote"] for f in removed}
    have = {_finding_key(f) for f in kept}
    for finding in merged_findings:
        key = _finding_key(finding)
        if finding["quote"] in cleared_quotes and key not in have:
            kept.append(finding)
            have.add(key)
    return kept, sorted({f["check"] for f in removed})


_RC_COMMON = []


def _rc_common_dir():
    """RC's own git common dir (from ROOT), computed once per process."""
    if not _RC_COMMON:
        _RC_COMMON.append(_git_common_dir(ROOT))
    return _RC_COMMON[0]


def _bypass_findings(sub, session_cwd=None, rc_common=None):
    """ADVISORY subagent_hook_bypass findings, one per distinct command that
    EXECUTED and targets RC (see _REFUSAL / _bypass_hits_rc). A call's own
    row cwd wins; SESSION_CWD (the Stop payload's) stands in when absent."""
    if rc_common is None:
        rc_common = _rc_common_dir()
    findings, seen = [], set()
    for label, command, cwd, tid in sub["bypass"]:
        if command in seen:
            continue
        try:
            hits = _bypass_hits_rc(command, cwd or session_cwd, rc_common)
        except _SCAN_ERRORS:
            hits = True
        if not hits:
            continue
        seen.add(command)
        findings.append({"check": "subagent_hook_bypass", "quote": command[:300],
                         "claimed": "", "observed": "agent " + (label or "?"),
                         "turn": str(tid or "")})
    return findings


def _parse_aware(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    return stamp if stamp.utcoffset() is not None else None


def _session_start(rows):
    """Earliest parseable, timezone-aware top-level `timestamp` in the MAIN
    transcript rows, or None (which disables the reflog kind)."""
    earliest = None
    try:
        for row in rows or ():
            if isinstance(row, dict):
                stamp = _parse_aware(row.get("timestamp"))
                if stamp is not None and (earliest is None or stamp < earliest):
                    earliest = stamp
    except _SCAN_ERRORS:
        return None
    return earliest


def history_row(report):
    """One flat line per audit.

    The report is overwritten on every Stop, so it can only ever answer "was the
    last session clean". The arm/disarm decision needs "has the armed gate been
    quiet across sessions", which is an n greater than 1 - that is what this is.
    """
    findings = report.get("findings", [])
    row = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "session_id": report.get("session_id", ""),
        "mode": report.get("mode", ""),
        "armed": bool(report.get("armed", False)),
        "findings": len(findings),
        "checks": sorted({f["check"] for f in findings}),
        "blocked": bool(report.get("blocked", False)),
        "reason": report.get("reason", report.get("error", "")),
    }
    # RM-796: its own field, only when set - `reason` already carries
    # stop_hook_active / the error, and a clean row keeps its old shape.
    if report.get("report_error"):
        row["report_error"] = report["report_error"]
    return row


def append_history(report, target, cap=HISTORY_MAX):
    """Append then roll to the last `cap` lines.

    Bookkeeping must never break the gate: a Stop hook that raises on a full
    disk or a locked file is worse than one that keeps no history, so every
    failure here is swallowed deliberately.
    """
    try:
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(history_row(report)) + "\n")
        if cap > 0:
            lines = [ln for ln in target.read_text(encoding="utf-8").splitlines() if ln]
            if len(lines) > cap:
                _atomic_write(target, "\n".join(lines[-cap:]) + "\n")
    except (OSError, ValueError):
        pass


# RM-258 / RM-261: os.replace raises PermissionError (WinError 5) on Windows
# while a reader holds the target open, and parallel sub-agents of one session
# can Stop in the same instant, so a scratch named after the destination alone
# could be shared by two writers. The backoff is copied from core/polled_json.py
# rather than imported: this hook is portable and stdlib-only (MAIN 1254 #9), a
# copy runs in another tree with no RC package above it.
_REPLACE_RETRY_DELAYS_S = (0.025, 0.05, 0.2)


def _replace_with_retry(src, dst):
    """os.replace with bounded backoff (~275 ms worst case, then re-raise)."""
    for i in range(len(_REPLACE_RETRY_DELAYS_S) + 1):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i >= len(_REPLACE_RETRY_DELAYS_S):
                raise
            time.sleep(_REPLACE_RETRY_DELAYS_S[i])


def _atomic_write(target, text):
    """Per-writer `<name>.<pid>.<hex>.tmp` scratch, fsync, then a bounded-retry
    replace; the bytes are written as-is (LF held on Windows), and the scratch
    is removed if any step fails, so a refused rename leaves no orphan."""
    target = Path(target)
    tmp = target.with_name(f"{target.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "wb") as handle:
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        _replace_with_retry(tmp, target)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def write_report(report, target):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(target, json.dumps(report, indent=2))


# RM-796: the report is bookkeeping like the history and the seen set, so an
# unwritable one must not take the verdict with it. Until 2026-10-23 an OSError
# here escaped to main()'s outer guard, which recorded a findings-free
# internal-error row and emitted nothing: an armed finding reached neither the
# model nor any file. Adjudicated (option A): _run records the failure in
# report_error, keeps going, and the fired line says "report unwritable".
REPORT_UNWRITABLE = "report-unwritable"


def _write_report_quietly(report, target):
    """write_report, returning False instead of raising on a bad path."""
    try:
        write_report(report, target)
        return True
    except (OSError, ValueError):
        return False


# ---------------------------------------------------------------- SEEN SET
# See SEEN_DIRNAME. Like the history, this is bookkeeping: every failure is
# swallowed, and a seen set that cannot be read is an EMPTY one (the gate then
# surfaces again - noisier, never silent about something new).

def finding_key(finding):
    """Stable identity of a finding across Stops: check + claimed value +
    source turn + the claim text normalised for case and whitespace."""
    quote = " ".join(str(finding.get("quote", "")).split()).lower()
    raw = "\x1f".join((str(finding.get("check", "")), str(finding.get("claimed", "")),
                       str(finding.get("turn", "")), quote))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def seen_path(seen_dir, session_id):
    """SESSION_ID's seen-set file, always directly inside SEEN_DIR."""
    session_id = str(session_id or "")
    name = session_id if _SUBAGENT_LABEL.fullmatch(session_id) else (
        "h-" + hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:32])
    return Path(seen_dir) / (name + ".json")


def load_seen(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        keys = data.get("keys") if isinstance(data, dict) else None
        return {k for k in keys if isinstance(k, str)} if isinstance(keys, list) else set()
    except (OSError, ValueError, TypeError, AttributeError):
        return set()


def save_seen(path, session_id, keys):
    """Atomic write through _atomic_write (a per-writer tmp name, so two Stops
    cannot share one)."""
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(path, json.dumps({
            "session_id": str(session_id or ""),
            "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "keys": sorted(keys)}, indent=1) + "\n")
    except (OSError, ValueError):
        pass


def prune_seen(seen_dir, keep=SEEN_MAX_SESSIONS):
    """Keep only the newest KEEP seen-set files in SEEN_DIR itself.

    MAIN 1254 #9 / fleet rule 9: the stale ones are MOVED into PRUNED_DIRNAME
    beside them, never unlinked, under a name stamped with their mtime so a
    later prune never overwrites an earlier move; a name that is still taken
    leaves the file where it is. The pruned/ folder is not capped here: measured
    2026-10-22, the live seen set grew 7 files in 12.7 days (~0.6/day, 151-417
    bytes each), so the first prune is about a year out and pruned/ then gains
    under one small file a day. Clearing it is a hand / hygiene act through the
    Recycle Bin. Every failure is swallowed (bookkeeping, see SEEN SET)."""
    try:
        seen_dir = Path(seen_dir)
        files = sorted(seen_dir.glob("*.json"),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        stale = files[keep:]
        if not stale:
            return
        pruned = seen_dir / PRUNED_DIRNAME
        pruned.mkdir(exist_ok=True)
        for path in stale:
            try:
                stamp = path.stat().st_mtime_ns
                target = pruned / f"{path.stem}.{stamp}.json"
                if not target.exists():
                    _replace_with_retry(path, target)
            except OSError:
                continue
    except OSError:
        pass


class _ArgumentError(Exception):
    """A bad hook argument, raised in place of argparse's print-and-exit-2."""


class _SilentParser(argparse.ArgumentParser):
    """argparse's error() writes the usage and the message to stderr and only
    THEN exits 2, so a guard catching the SystemExit is too late to keep the
    hook silent (verifier refutation of W2-A, 2026-10-22: about 324 stderr
    bytes for an unknown flag). Here it raises; main() returns 0 with nothing
    printed. --help is untouched: it prints to stdout and exits 0 on purpose."""

    def error(self, message):
        raise _ArgumentError(message)


def _parse_args(argv):
    parser = _SilentParser(description=__doc__)
    parser.add_argument("--state-dir", default=None,
                        help="directory for the default report and history "
                             "(default: <root>/ops/runtime); the seen set sits "
                             "beside the report")
    parser.add_argument("--report", default=None,
                        help=f"report path (default: <state-dir>/{REPORT_NAME})")
    parser.add_argument("--history", default=None,
                        help="rolling JSONL of every audit; the report is "
                             "overwritten per Stop and cannot answer 'quiet "
                             f"across sessions' on its own (default: <state-dir>/{HISTORY_NAME})")
    parser.add_argument("--history-max", type=int, default=HISTORY_MAX,
                        help="keep only the newest N lines; 0 disables rolling")
    parser.add_argument("--arm", action="store_true",
                        help="emit one Stop-feedback JSON line on findings; OFF by default and stays off "
                             "until the report is observed quiet on clean sessions")
    parser.add_argument("--seen-dir", default=None,
                        help="per-session seen-set directory (default: "
                             f"'{SEEN_DIRNAME}' beside --report)")
    parser.add_argument("--own-codes", default=None,
                        help="comma-separated channel codes of THIS tree, never read "
                             "as a third party (default: " + ",".join(DEFAULT_OWN_CODES) + ")")
    args = parser.parse_args(argv)
    state = Path(args.state_dir) if args.state_dir else DEFAULT_STATE_DIR
    if args.report is None:
        args.report = str(state / REPORT_NAME)
    if args.history is None:
        args.history = str(state / HISTORY_NAME)
    return args


def _record_internal_error(args, exc):
    """Best effort: name the failure in the report and history. Never raises."""
    try:
        report = {"mode": "armed" if args.arm else "report-only",
                  "armed": bool(args.arm), "findings": [],
                  "error": "internal-error", "exception": type(exc).__name__}
        try:
            write_report(report, args.report)
        except (OSError, ValueError):
            pass
        append_history(report, args.history, args.history_max)
    except Exception:  # noqa: BLE001 - the fail-open path itself must not raise
        pass


def main(argv=None):
    """Stop-hook entry under the MAIN 1254 #9 outer guard: exit 0, silent, on
    any failure. A bad argument raises _ArgumentError before argparse prints
    anything (see _SilentParser), because exit 2 from a Stop hook blocks the
    session from ending. `--help` (SystemExit 0) still exits normally; any
    other SystemExit becomes 0."""
    try:
        args = _parse_args(argv)
    except SystemExit as exc:
        if exc.code in (0, None):
            raise
        return 0
    except Exception:  # noqa: BLE001 - fail open; _ArgumentError lands here, silent
        return 0
    try:
        return _run(args)
    except Exception as exc:  # noqa: BLE001 - fail open, recorded
        _record_internal_error(args, exc)
        return 0


def _run(args):
    if args.own_codes is not None:
        set_own_codes(args.own_codes.split(","))

    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        payload = {}

    report = {
        "mode": "armed" if args.arm else "report-only",
        "armed": bool(args.arm),
        "session_id": payload.get("session_id", ""),
        "cwd": payload.get("cwd", ""),
        "transcript": payload.get("transcript_path", ""),
        "findings": [],
    }

    transcript = payload.get("transcript_path")
    if not transcript or not Path(transcript).exists():
        report["error"] = "transcript-unreadable"
        if not _write_report_quietly(report, args.report):
            report["report_error"] = REPORT_UNWRITABLE
        append_history(report, args.history, args.history_max)
        return 0

    rows = read_transcript(transcript)
    ev = collect_evidence(rows)
    findings = audit(ev)
    # RM-687: LAZY - sub-agent transcripts are read only when a CLEARABLE
    # finding would otherwise stand, so the common Stop reads nothing extra.
    # CREDIT-ONLY - see credit_only. Any failure keeps the main-only findings.
    if any(f["check"] in CLEARABLE for f in findings):
        sub = subagent_evidence(transcript, _session_start(rows))
        if sub is not None:
            try:
                kept, cleared = credit_only(findings, audit(_merge_evidence(ev, sub)))
                findings = kept + _bypass_findings(sub, payload.get("cwd") or None)
                report["subagent_cleared"] = cleared
                if sub["push"]:
                    report["subagent_push"] = sub["push"]
            except _SCAN_ERRORS:
                pass
    report["findings"] = findings

    # A firing gate keeps the session from ending and hands its feedback line to
    # the model (it was exit 2 + stderr until 2026-10-07). So re-entry is the hazard: if the model restates the claim, a second
    # block loops forever. `stop_hook_active` is true once we have already
    # blocked, and it is the only thing standing between armed mode and a spin.
    reentry = bool(payload.get("stop_hook_active"))
    # RM-421: advisory checks are reported and recorded, never blocking - and
    # never shown: until 2026-10-09 the feedback line was built from ALL
    # findings, so an advisory one reached chat as an "unbacked claim".
    blocking = [f for f in findings if f["check"] not in ADVISORY_CHECKS]
    # SEEN SET: only a blocking finding not yet surfaced in THIS session may
    # reach the feedback line; the report keeps listing all of them.
    session_key = str(payload.get("session_id") or Path(str(transcript)).stem)
    seen_file = seen_path(args.seen_dir or Path(args.report).parent / SEEN_DIRNAME,
                          session_key)
    seen = load_seen(seen_file) if blocking else set()
    fresh = [f for f in blocking if finding_key(f) not in seen]
    report["already_surfaced"] = len(blocking) - len(fresh)
    should_block = bool(args.arm and fresh and not reentry)
    report["blocked"] = should_block
    if args.arm and fresh and reentry:
        report["reason"] = "stop_hook_active"
    report_written = _write_report_quietly(report, args.report)
    if not report_written:
        report["report_error"] = REPORT_UNWRITABLE
    append_history(report, args.history, args.history_max)

    if should_block:
        # Marked only once surfaced: a re-entry Stop's new finding is not
        # shown (that would loop), so it must stay new for the next Stop.
        save_seen(seen_file, session_key, seen | {finding_key(f) for f in fresh})
        prune_seen(seen_file.parent)
        # The remedy named here must be one this file IMPLEMENTS. It used to
        # read "Fix or retract, then finish", and there is no retraction path in
        # `audit` - RM-217 asked for one, RM-396 refused it by name as a
        # self-serve silencer, and RM-398 recorded the decision to keep the
        # strict behaviour and ACCEPT that retractions flag. Half the sentence
        # was therefore false, and it was not inert - it told sessions to keep
        # retracting, which cannot work, because the scan re-reads the WHOLE
        # transcript every Stop and an earlier turn cannot be edited. The
        # re-flagging that follows is structural and large: measured 2026-09-12
        # over `ops/runtime/stop_claim_history.jsonl` (500 rows, the rolling
        # cap), one session carries 49 Stops with findings, 48 of them
        # count_mismatch, and five more sessions carry 14 or more. Prescribing
        # the remedy that works is the fix; the gate's behaviour is unchanged.
        # (2026-10-09: the SEEN SET now shows each finding once per session,
        # so the re-flagging no longer reaches chat; the report keeps them.)
        lines = [f"stop_claim_gate: {len(fresh)} new claim(s) not backed by this "
                 f"session's own evidence. Back them with a real run, or "
                 f"backtick a figure you are quoting rather than asserting "
                 f"(a backticked count is stripped before any check). A later "
                 f"withdrawal does NOT clear a finding - the scan re-reads the "
                 f"whole transcript every Stop; each one is surfaced once per "
                 f"session and the report keeps them all."]
        for finding in fresh:
            detail = ""
            if finding["claimed"] or finding["observed"]:
                detail = f" (claimed {finding['claimed']!r} / observed {finding['observed']!r})"
            lines.append(f"  - {finding['check']}{detail}: {finding['quote']}")
        lines.append(f"  full report: {args.report}")
        # MAIN ORDER 2026-10-07 2237 (operator Console review): the full reason
        # lives in the report file ONLY; the model gets one feedback line via
        # hookSpecificOutput.additionalContext on exit 0, which the transcript
        # shows as "Stop hook feedback", not a "Stop hook error" dump (exit 2 +
        # stderr, or decision:block). It keeps the conversation going under the
        # same loop protections, so the stop_hook_active handling above stands.
        report["message"] = "\n".join(lines)
        # RM-796: a failure here leaves the first write (this Stop's findings)
        # on disk, so the line may still point at it; no retry on a path that
        # already failed once.
        if report_written:
            _write_report_quietly(report, args.report)
        out = {"hookSpecificOutput": {
            "hookEventName": "Stop",
            "additionalContext": feedback_line(fresh, args.report,
                                               unwritable=not report_written)}}
        # Under pythonw.exe sys.stdout can be None. Never let the emit raise.
        try:
            if sys.stdout is not None:
                sys.stdout.write(json.dumps(out) + "\n")
                sys.stdout.flush()
        except (OSError, ValueError):
            pass
    return 0


FEEDBACK_MAX = 160


def feedback_line(findings, report_path, limit=FEEDBACK_MAX, unwritable=False):
    """One line, at most `limit` chars: gate, count, finding codes, report path.

    The path is shown ROOT-relative when the report sits under ROOT (the live
    case: ops/runtime/stop_claim_report.json). The code list is cut first, with
    a `+N more` tail, down to one code; only then is an overlong path shortened,
    by eliding its middle so the drive and the file name both survive.

    UNWRITABLE (RM-796): this Stop's report was not written, so the line ends
    `; report unwritable` in place of `; see <path>` - the path may still hold
    an EARLIER Stop's report. The codes are cut the same way."""
    codes = []
    for finding in findings:
        if finding["check"] not in codes:
            codes.append(finding["check"])
    n = len(findings)
    noun = "unbacked claim" if n == 1 else "unbacked claims"
    head = f"stop_claim_gate: {n} {noun}"

    def build(shown, rest, shown_path):
        listed = ",".join(shown) + (f",+{rest} more" if rest else "")
        where = "report unwritable" if unwritable else f"see {shown_path}"
        return f"{head} ({listed}); {where}"

    if unwritable:
        for keep in range(len(codes), 0, -1):
            line = build(codes[:keep], len(codes) - keep, "")
            if len(line) <= limit:
                return line
        return f"{head}; report unwritable"[:limit]
    path = _display_path(report_path)
    if not codes:
        return f"{head}; see {path}"[:limit]
    for keep in range(len(codes), 0, -1):
        line = build(codes[:keep], len(codes) - keep, path)
        if len(line) <= limit:
            return line
    rest = len(codes) - 1
    budget = limit - len(build(codes[:1], rest, ""))
    if budget >= 12:
        tail = budget - 3 - 3
        return build(codes[:1], rest, path[:3] + "..." + path[-tail:])
    return build(codes[:1], rest, path)[:limit]


def _display_path(report_path):
    raw = " ".join(str(report_path).split())
    try:
        return Path(raw).resolve().relative_to(ROOT).as_posix()
    except (ValueError, OSError):
        return raw


if __name__ == "__main__":
    sys.exit(main())
