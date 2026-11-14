"""S144-P-943 - the claims in ``docs/REPLAY_T2_PARSE_CRITERIA.md`` are pinned against the tree.

The page is a dated (2026-07-26, sign corrected 2026-07-28) measurement record for the per-role replay criteria. Its
survivorship test (``tests/test_survivorship_deflates_separation.py``) re-derives the table cells, but nothing pinned
the prose around them. Read against the tree (2026-11-14) it had four ``file:NNN`` cites that had all moved
(``core/event_patterns.py`` 143 and 160, ``tools/mine_event_patterns.py`` 296 and 311), cited the
``objective_participation`` "REFUTED" verdict to LEDGER 1064 (a different item; the verdict is LEDGER 1091), described
a ``Finding`` wider than the dataclass, and never said which of its section 5 criteria are built.

Pinned here, every value read from the code and never from the page:
  * the page carries no ``file:NNN`` cite and no ``reference_*`` memory entry name, and no ``LEDGER 1064`` cite;
  * the Status section exists, names this id and this file;
  * every backticked repo path resolves, and the pipeline symbols section 6 names are defined;
  * the eleven criteria the Status lists equal the keys of ``core.event_patterns.CRITERIA``;
  * the ``Finding`` fields the Status lists equal the dataclass fields, and ``sample_age_s`` / ``confidence`` are absent;
  * the symbols the prose cites in place of lines exist (the ``if not took`` guard, the ``absences`` tally, the train
    ``verdict`` call);
  * the "not the miner's holdout column" claim: the shipped summary carries no REFUTED holdout for
    ``objective_participation`` and reads CONFIRMED for BOT and MID, and LEDGER 1091 names the criterion;
  * the section 4b-4 population claim equals the shipped summary (3005 matches, 2091 / 1813 rows, absent 6 / 422).
"""
from __future__ import annotations

import dataclasses
import json
import re

from core import event_patterns as ep
from tests._repo_walk import REPO_ROOT

_DOC = "docs/REPLAY_T2_PARSE_CRITERIA.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_SELF = "tests/test_replay_t2_parse_criteria_doc_claims_s144p943.py"


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _status() -> str:
    m = re.search(r"^## Status \(.*?\)\n(.*?)^---$", _TEXT, re.S | re.M)
    assert m, "the page has lost its Status section"
    return " ".join(m.group(1).split())


def _ledger_entry(number: int) -> str:
    for line in _read("docs/LEDGER.md").split("\n"):
        if line.startswith(f"{number}. "):
            return line
    raise AssertionError(f"docs/LEDGER.md has no entry {number}")


def _objective_rows() -> dict:
    blob = json.loads(_read("data/event_pattern_rates.json"))
    return {r["role"]: r for r in blob["rows"] if r["criterion"] == "objective_participation"}


def test_the_page_carries_no_file_line_cite_no_memory_entry_and_no_stale_ledger_cite():
    hits = re.findall(r"[\w/]+\.(?:py|md|js|css|mjs):\d+", _TEXT)
    assert not hits, f"the page cites file:line (cite by symbol): {hits}"
    assert not re.findall(r"`reference_\w+`", _TEXT), "the page names a Claude memory entry a repo reader cannot open"
    # Only the Status may mention the old cite, to say it was wrong.
    body = _TEXT.split("\n---\n", 1)[1]
    assert "LEDGER 1064" not in body, "the REFUTED verdict is LEDGER 1091's, not 1064's"
    assert "(LEDGER 1091)" in body


def test_the_status_section_names_this_id_and_its_pin():
    heading = re.search(r"^## Status \(.*?\)$", _TEXT, re.M)
    assert heading and "S144-P-943" in heading.group(0)
    assert _SELF in _status()
    assert (REPO_ROOT / _SELF).is_file()


def test_every_backticked_repo_path_resolves():
    paths = set(re.findall(r"`((?:core|tools|docs|tests|data|lib|modes)/[\w./-]+\.(?:py|md|json))`", _TEXT))
    expected = {
        "docs/REPLAY_FRAME_ANALYSIS_SPEC.md", "core/event_patterns.py", "tools/mine_event_patterns.py",
        "core/replay_analysis.py", "tests/test_survivorship_deflates_separation.py", "data/event_pattern_rates.json",
    }
    assert expected <= paths, sorted(expected - paths)
    missing = sorted(p for p in paths if not (REPO_ROOT / p).is_file())
    assert not missing, f"the page names paths that are not on disk: {missing}"


def test_the_pipeline_symbols_section_six_names_are_defined():
    pipeline = _TEXT.split("## 6. Pipeline shape", 1)[1].split("## 7. Build order", 1)[0]
    assert "`core/riot_api.get_match_timeline`" in pipeline or "core/riot_api.get_match_timeline" in pipeline
    assert re.search(r"^def get_match_timeline\(", _read("core/riot_api.py"), re.M)
    assert "core/replay_analysis.normalize_timeline" in pipeline
    assert re.search(r"^def normalize_timeline\(", _read("core/replay_analysis.py"), re.M)
    for stem in ("core/replay_seek", "core/replay_camera"):
        assert stem in pipeline and (REPO_ROOT / f"{stem}.py").is_file()
    assert "tools/replay_roster_pull.py" in pipeline
    assert "RC_ROFL_ARCHIVE_DIR" in _TEXT and '_ENV_ARCHIVE_DIR = "RC_ROFL_ARCHIVE_DIR"' in _read("core/rofl_archive.py")


def test_the_criteria_the_status_lists_equal_the_code_table():
    m = re.search(r"the eleven\s+in the `CRITERIA` table.*?\((.*?)\), mined", _status())
    assert m, "the Status no longer lists the built criteria"
    listed = re.findall(r"`(\w+)`", m.group(1))
    assert sorted(listed) == sorted(ep.CRITERIA), (sorted(listed), sorted(ep.CRITERIA))
    assert len(ep.CRITERIA) == 11, "the Status says eleven"
    assert "data/event_pattern_rates.json" in _status()
    assert "`tools/mine_event_patterns.py`" in _TEXT


def test_the_finding_fields_the_status_lists_equal_the_dataclass():
    m = re.search(r"The dataclass in `core/event_patterns.py` carries (.*?)\. It has no", _status())
    assert m, "the Status no longer lists the Finding fields"
    listed = re.findall(r"`(\w+)`", m.group(1))
    fields = [f.name for f in dataclasses.fields(ep.Finding)]
    assert sorted(listed) == sorted(fields), (listed, fields)
    for absent in ("sample_age_s", "confidence"):
        assert absent not in fields, f"Finding now carries {absent}; drop it from the Status"
        assert f"`{absent}`" in _status()
    assert "sample_age_s, confidence" in _TEXT, "section 6 no longer names the wider Finding shape"


def test_the_symbols_cited_in_place_of_lines_exist():
    events = _read("core/event_patterns.py")
    body = events.split("def objective_participation(", 1)[1].split("\ndef ", 1)[0]
    assert "    if not took:\n        return []" in body
    mine = _read("tools/mine_event_patterns.py")
    assert re.search(r"^\s+absences = collections\.defaultdict\(", mine, re.M)
    assert 'absences[(row["role"], crit)][side] += 1' in mine
    assert 'verdict(splits["train"]["win"], splits["train"]["loss"],' in mine
    assert '"n_win": stats["n_win"], "n_loss": stats["n_loss"],' in mine
    assert '"absent_win": gap["win"], "absent_loss": gap["loss"]' in mine
    assert "the `absences` tally" in " ".join(_TEXT.split())
    assert '`splits["train"]`' in _TEXT


def test_the_refuted_verdict_is_a_decision_not_the_miners_holdout_column():
    rows = _objective_rows()
    assert set(rows) == {"BOT", "MID", "TOP", "SUPPORT", "JUNGLE"}, sorted(rows)
    assert not [r for r in rows.values() if r["holdout"] == "REFUTED"], "a held-out REFUTED row now exists"
    assert rows["BOT"]["holdout"] == "CONFIRMED" and rows["MID"]["holdout"] == "CONFIRMED"
    assert "the shipped summary reads CONFIRMED for BOT and MID" in _status()
    entry = _ledger_entry(1091)
    assert "objective_participation" in entry and "not-promotable verdict" in entry
    assert "(LEDGER 1091)" in _TEXT


def test_the_four_b_four_population_claims_equal_the_shipped_summary():
    blob = json.loads(_read("data/event_pattern_rates.json"))
    assert blob["matches"] == 3005
    assert "3005 matches" in _TEXT
    for row in _objective_rows().values():
        assert (row["n_win"], row["n_loss"]) == (2091, 1813)
        assert (row["absent_win"], row["absent_loss"]) == (6, 422)
    assert "`absent 6/422`" in _TEXT
    assert "emits 2091 win and 1813 loss" in " ".join(_TEXT.split())
    # Every plate_share row has no absences (the page's "absent 0/0" convention).
    plate = [r for r in json.loads(_read("data/event_pattern_rates.json"))["rows"] if r["criterion"] == "plate_share"]
    assert plate and all(r["absent_win"] == r["absent_loss"] == 0 for r in plate)
    assert "2094 rows" in " ".join(_TEXT.split())


def test_the_page_is_ascii_and_lf_only():
    raw = (REPO_ROOT / _DOC).read_bytes()
    assert b"\r" not in raw
    raw.decode("ascii")
