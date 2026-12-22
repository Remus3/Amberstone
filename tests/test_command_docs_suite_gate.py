"""Whole suites in the slash-command docs run ONLY through the kit's suite gate,
in parallel, and the docs carry ONE tier table (MAIN kit-v13 ORDER section 2,
PERF-AUDIT items 3 and 4, 2026-10-09).

Measured by MAIN 2026-10-08: the local dual suite is 27m22s serial against
2m24s at `-n 8 --dist loadfile`, so a serial whole suite held the machine-wide
suite slot (FLEET-COMMON 16c) for ~45 minutes instead of ~3-4. tools/done.md
still called xdist "NOT yet adopted" although its six blocking failures were
fixed on 2026-07-27 (the ci.yml `check` job comment records it), and several
lane docs ran serial or ungated whole suites. Pinned here:

  * every LOCAL whole-suite command in a command doc - written `-m pytest`
    naming no test file and not a `--collect-only` count - sits inside a
    `fleet_suite_gate.py run` call on the same line;
  * every gated pytest call runs `-n 4 --dist loadfile` (operator 2026-11-10,
    "-n 4 standing": overrides MAIN ORDER 2026-10-25 2045's `-n 8` for RC
    until the operator or MAIN changes it; an `-n 8` landing VOIDed drawing
    >= 23.1 of 24.0 GB free, `-n 4` peaked ~20 GB and passed; never
    `-n auto`), and caps xdist
    worker restarts with `--max-worker-restart=0` (RM-754: after a
    `--timeout` kill, `--dist loadfile` hands the crashed test to every
    replacement worker, 1 + 4 x n times by default, so one hung test can hold
    a worker for hours while the rest sit idle; the CI half and the
    "not in pytest.ini" half live in tests/test_xdist_worker_restart_cap_rm754.py);
  * the stale "NOT yet adopted" xdist block is gone from tools/done.md;
  * exactly one TIER TABLE exists across tools/*.md, in tools/done.md, and it
    says what each tier runs, that Tier-2 runs once by the merger at -n 4 and
    that the verifier re-runs only cited tests plus collect-only counts.

Scope note: a bare `pytest ...` span (no `-m`) in these docs is a citation of
CI's own command (`.github/workflows/ci.yml`), not a local run, and is not
matched. Local commands in every command doc use the `python -m pytest` form.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"

# The 23 slash-command docs (same anchored set as tests/test_skill_dispatch_v10.py).
COMMANDS = (
    "RC2-Continue.md", "directed-headless-upgrade.md", "done.md",
    "game-monitor.md", "headless-ds.md", "headless-gated.md",
    "headless-queue.md", "headless-repo.md", "headless-research.md",
    "headless-true-audit.md", "headless-uiux.md", "headless-upgrade.md",
    "live-gated-drain.md", "orchestrated-run.md", "overlay-build-continue.md",
    "repo-insights.md", "root-cause-fix.md", "section-j-dispatch.md",
    "ship-batch.md", "sync-all-md.md", "test-driven-development.md",
    "test-first-autopilot.md", "weekly-hygiene.md",
)

TIER_TABLE_HEAD = "**TIER TABLE"
GATE = "fleet_suite_gate.py"
RESTART_CAP = "--max-worker-restart=0"
_PYTEST = re.compile(r"-m pytest\b")
_GATED = re.compile(r'fleet_suite_gate\.py"? run --owner <id> -- (?P<cmd>[^`]*)')
# Shell chain operators: a gate covers its own command only (RM-1103). A
# single `&` between two commands chains too (cmd.exe, RM-1104 (a)). One that
# opens a span or follows another operator (PowerShell's call operator, `; &`)
# has no whitespace of its own before it, and one inside a token (`2>&1`) none
# around it, so neither splits. Bash's `|&` is ONE operator (RM-1106): split
# as `|` alone it left `&` glued to the next command's first token.
_CHAIN = re.compile(r"\s*(?:&&|\|\||\|&|;|\|)\s*|\s+&\s+")
# Options whose value names a file the run SKIPS (RM-1103); the
# `--opt=value` form is one token, `--opt value` two.
_SKIP_OPTS = ("--ignore", "--ignore-glob", "--deselect")
# The TIER TABLE worker count: one literal number, never `auto` (operator
# 2026-11-10, "-n 4 standing"; was 8 under MAIN ORDER 2026-10-25 2045).
TIER_WORKERS = "4"
# The flags the run must carry, each with its one allowed value. `-n` also ends a
# cluster of pytest's valueless short flags (`-qn 8`), and its value may be
# glued on (`-n8`).
_TIER_FLAGS = (
    (re.compile(r"(?:-[qvsxl]*n|--numprocesses)(?P<glued>\d+|auto|logical)?"),
     TIER_WORKERS),
    (re.compile(r"--dist(?P<glued>)"), "loadfile"),
    (re.compile(r"--max-worker-restart(?P<glued>)"), "0"),
)


def _text(name: str) -> str:
    return (TOOLS / name).read_bytes().decode("utf-8")


def _args_after(line: str, end: int) -> str:
    """The rest of the command: up to the closing backtick, else end of line."""
    rest = line[end:]
    tick = rest.find("`")
    return rest if tick == -1 else rest[:tick]


def _cited_tokens(args: str):
    """The tokens minus every --ignore / --deselect option and its value: those
    name a file the run SKIPS, not one it cites (RM-1103)."""
    skip_next = False
    for tok in args.split():
        if skip_next:
            skip_next = False
        elif tok in _SKIP_OPTS:
            skip_next = True
        elif not tok.startswith(tuple(f"{opt}=" for opt in _SKIP_OPTS)):
            yield tok


def _names_a_test_file(args: str) -> bool:
    return any(tok.endswith(".py") or "::" in tok for tok in _cited_tokens(args))


def _flag_values(toks: list[str], flag: re.Pattern[str]) -> list[str]:
    """The value of EVERY occurrence of `flag`, in order: `-n 4`, `-n=4`, `-n4`.
    A flag with no value yields "", which equals no pinned value."""
    values = []
    for i, tok in enumerate(toks):
        name, eq, value = tok.partition("=")
        m = flag.fullmatch(name)
        if m:
            following = toks[i + 1] if i + 1 < len(toks) else ""
            values.append(value.strip("\"'") if eq else m["glued"] or following)
    return values


def _has_tier_table_flags(cmd: str) -> bool:
    """`-n 4 --dist loadfile --max-worker-restart=0` as whole tokens, so `-n 40`
    or `--dist loadfilex` is not read as the TIER TABLE flags (RM-1103).
    Every spelling pytest parses the same way (`-n4`, `-n=4`, `--dist=loadfile`)
    is accepted: the guard pins what the run does, not its spelling (RM-1104
    (d)). pytest keeps the LAST value of a repeated flag, so every occurrence
    must carry the pinned value (RM-2086). The restart cap stays the one literal
    token the RM-754 guards name."""
    toks = [tok.strip("\"'") for tok in cmd.split()]
    return (RESTART_CAP in toks
            and all(set(_flag_values(toks, flag)) == {pinned}
                    for flag, pinned in _TIER_FLAGS))


def _gate_covers(prefix: str) -> bool:
    """The gate prefixes THIS command: it sits in the last chain segment before
    the pytest word, so `gate ... ; python -m pytest ...` is not gated."""
    seg = _CHAIN.split(prefix)[-1]
    return f"{GATE} run" in seg or f'{GATE}" run' in seg


def _is_collect_only(args: str) -> bool:
    toks = args.split()
    return "--collect-only" in toks or "--co" in toks


def _ungated_whole_suites(name: str) -> list[str]:
    bad = []
    for n, line in enumerate(_text(name).split("\n"), start=1):
        for m in _PYTEST.finditer(line):
            args = _args_after(line, m.end())
            if _names_a_test_file(args) or _is_collect_only(args):
                continue
            if not _gate_covers(line[:m.start()]):
                bad.append(f"tools/{name}:{n}: {line.strip()[:140]}")
    return bad


def test_the_command_set_is_anchored():
    missing = [f for f in COMMANDS if not (TOOLS / f).is_file()]
    assert not missing, missing


def test_no_command_doc_runs_a_whole_suite_outside_the_gate():
    bad = [hit for name in COMMANDS for hit in _ungated_whole_suites(name)]
    assert not bad, (
        "whole-suite pytest commands outside the kit suite gate "
        "(FLEET-COMMON 16c) - wrap each in `python ops/fleet_kit/fleet_suite_gate.py "
        "run --owner <id> -- ...`:\n" + "\n".join(bad))


def test_every_gated_pytest_call_runs_in_parallel():
    seen, bad = 0, []
    for name in COMMANDS:
        for n, line in enumerate(_text(name).split("\n"), start=1):
            for m in _GATED.finditer(line):
                cmd = m.group("cmd")
                if "pytest" not in cmd:
                    continue  # the RACE GUARDS block's `<suite cmd>` placeholder
                seen += 1
                if not _has_tier_table_flags(cmd):
                    bad.append(f"tools/{name}:{n}: {cmd.strip()[:140]}")
    assert seen >= 8, f"only {seen} gated pytest calls found - the sweep went blind"
    assert not bad, (f"gated suite without -n {TIER_WORKERS} --dist loadfile "
                     f"{RESTART_CAP}:\n" + "\n".join(bad))


def test_the_tier_table_flags_refuse_auto_and_the_retired_8():
    # Operator 2026-11-10 "-n 4 standing": the retired `-n 8` and an `-n auto`
    # (in any spelling) are not the TIER TABLE flags.
    for bad in ("-n 8 --dist loadfile --max-worker-restart=0",
                "-n auto --dist loadfile --max-worker-restart=0",
                "-n=auto --dist loadfile --max-worker-restart=0",
                "-nauto --dist loadfile --max-worker-restart=0",
                "--numprocesses auto --dist loadfile --max-worker-restart=0"):
        assert not _has_tier_table_flags(bad), bad
    assert _has_tier_table_flags("-n 4 --dist loadfile --max-worker-restart=0")


@pytest.mark.parametrize("extra", [
    "-n 8", "-n8", "-n=8", "-n auto", "-nauto", "-n=logical",
    "--numprocesses 8", "--numprocesses=8", "--numprocesses auto",
    "-qn 8", "-qn8", "'-n' '8'", '--numprocesses="8"', "-n", "--numprocesses=",
])
def test_a_second_worker_count_fails_the_tier_table_flags(extra):
    # RM-2086: pytest keeps the LAST value, so `-n 4 -n 8` runs 8 workers. The
    # extra count fails on either side: a contradictory line is not the command.
    ok = "-q -n 4 --dist loadfile --max-worker-restart=0"
    assert _has_tier_table_flags(ok)
    assert not _has_tier_table_flags(f"{ok} {extra}"), extra
    assert not _has_tier_table_flags(f"{extra} {ok}"), extra


@pytest.mark.parametrize("extra", [
    "--dist load", "--dist=load", "--dist no",
    "--max-worker-restart=9", "--max-worker-restart 9",
])
def test_a_second_dist_or_restart_cap_fails_the_tier_table_flags(extra):
    # RM-2086 siblings: the same last-value-wins rule undoes `--dist loadfile`
    # and the RM-754 restart cap.
    ok = "-q -n 4 --dist loadfile --max-worker-restart=0"
    assert not _has_tier_table_flags(f"{ok} {extra}"), extra
    assert not _has_tier_table_flags(f"{extra} {ok}"), extra


@pytest.mark.parametrize("cmd", [
    "-n 4 -n 4 --dist loadfile --max-worker-restart=0",
    "-n 4 --numprocesses=4 --dist loadfile --dist=loadfile --max-worker-restart=0",
    "--numprocesses 4 --dist loadfile --max-worker-restart=0",
    "-qn 4 --dist loadfile --max-worker-restart=0",
    '--numprocesses="4" --dist="loadfile" --max-worker-restart=0',
    "-n 4 --dist loadfile --max-worker-restart=0 --no-header --maxfail=8",
])
def test_a_repeated_equal_flag_is_still_the_tier_table_command(cmd):
    # Every occurrence has the pinned value, so the run is the pinned run.
    assert _has_tier_table_flags(cmd), cmd


@pytest.mark.parametrize("cmd", [
    "-q --dist loadfile --max-worker-restart=0",
    "-n 4 --max-worker-restart=0",
    "-n 4 --dist loadfile",
    "-n 4 --dist loadfile --max-worker-restart 0",
])
def test_a_missing_flag_fails_the_tier_table_flags(cmd):
    # "Every occurrence is right" must not pass on zero occurrences, and the
    # restart cap stays the one literal token (RM-754).
    assert not _has_tier_table_flags(cmd), cmd


def test_the_detector_catches_a_serial_whole_suite():
    # Positive control on the predicate itself, so an always-green sweep fails.
    line = 'run `"py.exe" -m pytest tests/ -q -n 8` from the root'
    m = _PYTEST.search(line)
    args = _args_after(line, m.end())
    assert not _names_a_test_file(args) and not _is_collect_only(args)
    assert _names_a_test_file(" tests/test_x.py -q")
    assert _is_collect_only(" tests --collect-only -q")


def test_the_detector_closes_the_s144q34_holes(tmp_path, monkeypatch):
    # RM-1103 siblings: an --ignore / --deselect value is not a cited test
    # file, a gate covers only its own chained command, and the TIER TABLE
    # flags match as whole tokens.
    assert not _names_a_test_file(" tests -q -n 8 --ignore=tests/test_x.py")
    assert not _names_a_test_file(" tests -n 8 --deselect tests/test_x.py::t")
    assert _names_a_test_file(" tests/test_a.py -n 8 --ignore=tests/test_b.py")
    assert _has_tier_table_flags("-n 4 --dist loadfile --max-worker-restart=0")
    assert not _has_tier_table_flags("-n 40 --dist loadfile --max-worker-restart=0")
    assert not _has_tier_table_flags("-n 4 --dist loadfilex --max-worker-restart=0")
    gated = ("`python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- "
             "python -m pytest tests -q -n 8 --dist loadfile "
             "--max-worker-restart=0")
    (tmp_path / "x.md").write_bytes(
        (gated + "; python -m pytest tests -q -n 8`\n" + gated + "`\n").encode())
    monkeypatch.setattr(sys.modules[__name__], "TOOLS", tmp_path)
    assert [hit.split(":")[1] for hit in _ungated_whole_suites("x.md")] == ["1"]


def test_done_md_drops_the_stale_xdist_block():
    done = _text("done.md")
    assert "NOT yet adopted" not in done
    assert "is not trustworthy as a gate" not in done


def test_exactly_one_tier_table_and_it_lives_in_done_md():
    holders = [p.name for p in sorted(TOOLS.glob("*.md"))
               if TIER_TABLE_HEAD in p.read_bytes().decode("utf-8", "replace")]
    assert holders == ["done.md"], holders


def test_the_tier_table_says_who_runs_what():
    done = _text("done.md")
    start = done.index(TIER_TABLE_HEAD)
    table = done[start:done.index("\n\n", start)]
    for needle in ("Tier-0", "Tier-1", "Tier-2", "Verifier",
                   "ONCE", "merger", "--collect-only",
                   f"-n {TIER_WORKERS} --dist loadfile",
                   f"{GATE} run --owner <id> --"):
        assert needle in table, needle
    # The table comes before section 0, so the executor reads it first.
    assert start < done.index("### 0. Local check gate")


def test_command_docs_point_at_the_one_table():
    # Each doc that had its own whole-suite command now points at the table
    # rather than restating a suite policy of its own.
    for name in ("headless-queue.md", "headless-true-audit.md", "headless-repo.md",
                 "headless-uiux.md", "headless-upgrade.md", "headless-ds.md",
                 "directed-headless-upgrade.md", "ship-batch.md",
                 "test-first-autopilot.md", "test-driven-development.md"):
        assert "TIER TABLE" in _text(name), name


# C25 ruling (h), session 203: slices that chose guards by file name missed four reds
# that then reached local main; the selector names every one of them. The rule stands
# where an agent reads its tier. docs/OPERATIONS.md repeats the CLAUDE.md line.
_SELECTOR = "`python tools/census_pins_for.py --base HEAD`"


def _the_line(text: str, start: str) -> str:
    found = [line for line in text.split("\n") if line.startswith(start)]
    assert len(found) == 1, (start, len(found))
    return found[0]


@pytest.mark.parametrize(("doc", "start"), [
    ("tools/done.md", "> | Tier-1 |"),
    ("CLAUDE.md", "- **Guard choice:**"),
    ("docs/OPERATIONS.md", "- **Tiers:**"),
])
def test_the_guard_choice_rule_is_where_a_tier_is_read(doc, start):
    assert (ROOT / "tools" / "census_pins_for.py").is_file()
    line = _the_line((ROOT / doc).read_bytes().decode("utf-8"), start)
    for needle in (_SELECTOR, "BEFORE the commit", "`--base <merge-base>`", "new files",
                   "the minimum: add any guard", "by file name alone", "whole ratchet family in a slice",
                   "merged tree with `--base origin/main`"):
        assert needle in line, f"{doc}: {needle}"
    # The Tier line of CLAUDE.md sends the reader to the rule.
    assert "the guards the selector names" in _the_line(
        (ROOT / "CLAUDE.md").read_bytes().decode("utf-8"), "- **Tiers:**")


def test_a_single_ampersand_ends_the_gated_command(tmp_path, monkeypatch):
    # RM-1104 (a): cmd.exe's `a & b` chains, so the gate before `&` does not
    # cover the pytest after it; PowerShell's leading `&` call operator does
    # not split, so `& "py.exe" ...gate... -- "py.exe" -m pytest` stays gated.
    gated = ("`python ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- "
             "python -m pytest tests -q -n 8 --dist loadfile "
             "--max-worker-restart=0")
    call = ('`& "py.exe" ops/fleet_kit/fleet_suite_gate.py run --owner <id> -- '
            '"py.exe" -m pytest tests -q -n 8 --dist loadfile --max-worker-restart=0`')
    (tmp_path / "x.md").write_bytes(
        (gated + " & python -m pytest tests -q -n 8`\n" + call + "\n").encode())
    monkeypatch.setattr(sys.modules[__name__], "TOOLS", tmp_path)
    assert [hit.split(":")[1] for hit in _ungated_whole_suites("x.md")] == ["1"]


def test_a_pipe_ampersand_is_one_chain_operator():
    # RM-1106: bash's `a |& b` pipes stdout and stderr into b, one operator.
    # Split as `|` alone it left `& b`, so a suite root glued to it (`&tests/`)
    # was no longer a suite token. PowerShell's `| & cmd` keeps its call operator.
    for sep in (" |& ", "|&", " |&", "|& "):
        assert _CHAIN.split("x" + sep + "tests/ -q -n 8") == ["x", "tests/ -q -n 8"], sep
    assert _CHAIN.split('x | & "py.exe" -V') == ["x", '& "py.exe" -V']
    assert _CHAIN.split("a || b |& c") == ["a", "b", "c"]
    assert _CHAIN.split("a 2>&1 | b") == ["a 2>&1", "b"]


# RM-2087: the living docs outside tools/ that name the gated whole suite's worker
# count. Append-only histories and the filed-row file keep the count each run had;
# dated artifacts live in docs/ subdirectories, which are not read.
_RECORD_DOCS = {"LEDGER.md", "history_notes.md", "claude-md-history.md",
                "ORCHESTRATION_PLAN_HISTORY.md", "ROADMAP_HISTORY.md"}


def _gated_worker_counts(text: str) -> list[tuple[int, list[str]]]:
    """(line number, worker counts) for each command or flag span that carries
    `--dist` on a line naming the gate. A line with no backtick is one command
    (a fenced block); otherwise each backticked span is its own command."""
    out = []
    for n, line in enumerate(text.split("\n"), start=1):
        if "fleet_suite_gate" not in line:
            continue
        for span in line.split("`")[1::2] or [line]:
            toks = [tok.strip("\"'") for tok in span.split()]
            if any(tok.partition("=")[0] == "--dist" for tok in toks):
                out.append((n, _flag_values(toks, _TIER_FLAGS[0][0])))
    return out


def test_living_docs_give_the_gated_suite_the_tier_table_worker_count():
    docs = [ROOT / "CLAUDE.md", *sorted((ROOT / "docs").glob("*.md"))]
    seen, bad = set(), []
    for path in docs:
        if path.name in _RECORD_DOCS:
            continue
        for n, counts in _gated_worker_counts(path.read_bytes().decode("utf-8")):
            seen.add(path.name)
            if set(counts) != {TIER_WORKERS}:
                bad.append(f"{path.name}:{n}: -n {counts}")
    # Anchored, so a sweep that reads nothing cannot pass.
    assert {"CLAUDE.md", "OPERATIONS.md", "RESPONDER_RUNNER_SPEC.md"} <= seen, seen
    assert not bad, f"gated suite not at -n {TIER_WORKERS} (RM-2087):\n" + "\n".join(bad)


@pytest.mark.parametrize(("line", "counts"), [
    ("one run through `fleet_suite_gate` at `-n 8 --dist loadfile`", [["8"]]),
    ("python fleet_suite_gate.py run -- pytest tests -n8 --dist=loadfile", [["8"]]),
    ("`fleet_suite_gate.py run -- pytest tests --dist loadfile`", [[]]),
    ("`fleet_suite_gate` at `-n 4 --dist loadfile` (was `-n 8`)", [["4"]]),
    ("a past run at `-n 8 --dist loadfile` hung", []),
])
def test_the_living_doc_reader_finds_each_worker_count(line, counts):
    assert _gated_worker_counts(line) == [(1, c) for c in counts]
