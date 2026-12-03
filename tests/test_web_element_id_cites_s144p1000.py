"""S144-P-1000: tests/test_web_element_id_resolution_rm339.py names its code by symbol.

That file once cited web/js, web/index.html and web/legacy_index.html by line in its
docstring, scanner comments, the four ALLOWLIST reasons, the INLINE_PAGE_RESIDUE
reason and one assert message (``champ_select.js:2055``, ``ds_combo.js:309``,
``main.js:201-207``, ``last_match.js:1360``, ``dev.js:128``, ``legacy_index.html:2323``
and so on), and its own ``test_allowlist_entries_are_live`` demanded a
``file:line`` in each reason. Every cite had drifted, and a reason that must carry a
line number goes stale on the next edit above it.

Now each reason names a file and a symbol, and ``ALLOWLIST_EVIDENCE`` /
``INLINE_PAGE_RESIDUE_EVIDENCE`` prove the symbol is still in the file. This guard
pins the repair so it does not slide back:

  1. no ``name.ext:NNN`` position cite in the file, except the one scanner OUTPUT
     literal the planted-id test asserts (a probe's reported site is file:line by
     design); a regex positive control proves the pattern still matches old shapes;
  2. the replacement prose is present and the old file:line demand is gone;
  3. every evidence row resolves against the real tree, and each reason names the
     file of each of its rows;
  4. the file is ASCII and LF, and its source still parses.

Tier-1, read-only. Part of the S144-P-998 slice series.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_web_element_id_resolution_rm339.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json):\d+")

# The scanner's own report format, asserted by the planted-id test: a synthetic
# probe module, not a cite into the tree.
_SCANNER_OUTPUT_LITERAL = "web/js/rm339_probe.js:2"

_REPLACEMENT_PROSE = (
    "read by the capability-gap\n     renderer of web/js/panels/champ_select.js",
    "panel template string in that\n     same file.",
    "(in web/mc/mc.js, since deleted)",
    "read by renderItemBuildStrip in\nthat page's inline script",
    "the combo-input builder of web/js/panels/ds_combo.js emits",
    "read by web/js/panels/active_match.js.",
    "the reason must name the file AND the\n# symbol",
    "_lvQueueChangeError in web/js/main.js documents itself",
    "`if (pending)` guard in _setTimeline of web/js/panels/last_match.js",
    "the `if (fsBtn)` binder in",
    "the fsStatus line of the same binder",
    "renderItemBuildStrip in web/legacy_index.html reads #gl-bld",
    "ALLOWLIST_EVIDENCE",
    "INLINE_PAGE_RESIDUE_EVIDENCE",
    "_assert_reason_names_live_evidence",
)


def _text() -> str:
    return TARGET.read_bytes().decode("ascii")


def _namespace() -> dict:
    """Evidence tables of the target, read from its AST so the target is not run."""
    tree = ast.parse(_text())
    out: dict = {}
    for node in tree.body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id in {
                "ALLOWLIST", "ALLOWLIST_EVIDENCE",
                "INLINE_PAGE_RESIDUE", "INLINE_PAGE_RESIDUE_EVIDENCE",
            }
        ):
            out[node.target.id] = ast.literal_eval(node.value)
    return out


def test_target_carries_no_position_cite():
    found = [c for c in _POSITION_CITE.findall(_text()) if c != _SCANNER_OUTPUT_LITERAL]
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_the_one_allowed_literal_is_the_scanner_output_assert():
    text = _text()
    assert text.count(_SCANNER_OUTPUT_LITERAL) == 1
    assert f'== ["{_SCANNER_OUTPUT_LITERAL}"]' in text


def test_position_cite_pattern_matches_the_old_shapes():
    """Positive control: the pattern must have caught every shape that was there."""
    for old in (
        "web/js/panels/champ_select.js:2055",
        "(web/mc/mc.js:248, since deleted)",
        "web/js/main.js:201-207",
        "web/legacy_index.html:2323 reads",
        "tests/test_settings_force_scan_dom.py:42-43,56",
        "ds_combo.js:309",
        "(web/index.html:2323)",
    ):
        assert _POSITION_CITE.search(old), old
    for fine in ("web/js/main.js and", "applyView of web/js/main.js", "index.html:", "x.py::test"):
        assert not _POSITION_CITE.search(fine), fine


def test_replacement_prose_present():
    text = _text()
    missing = [p for p in _REPLACEMENT_PROSE if p not in text]
    assert not missing, f"replacement prose lost from {TARGET.name}: {missing}"


def test_the_reason_check_no_longer_demands_a_line_number():
    text = _text()
    assert r'r"\.(?:js|mjs|html):\d+"' not in text, "a reason check demands file:line again"
    assert "cites no file:line" not in text


def test_every_reason_has_evidence_naming_its_files():
    ns = _namespace()
    for table, evidence in (
        ("ALLOWLIST", "ALLOWLIST_EVIDENCE"),
        ("INLINE_PAGE_RESIDUE", "INLINE_PAGE_RESIDUE_EVIDENCE"),
    ):
        reasons, rows = ns[table], ns[evidence]
        assert reasons, table
        assert set(reasons) == set(rows), f"{table} and {evidence} keys differ"
        for name, reason in reasons.items():
            assert not _POSITION_CITE.search(reason), name
            for rel, _needle in rows[name]:
                assert rel in reason, f"{table}[{name!r}] reason does not name {rel}"


def test_evidence_rows_resolve_in_the_real_tree():
    """Each evidence needle is really in the real source (not only in the target)."""
    ns = _namespace()
    seen = 0
    for evidence in ("ALLOWLIST_EVIDENCE", "INLINE_PAGE_RESIDUE_EVIDENCE"):
        for name, rows in ns[evidence].items():
            for rel, needle in rows:
                src = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
                assert needle in src, f"{evidence}[{name!r}]: {needle!r} not in {rel}"
                seen += 1
    assert seen >= 10


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
