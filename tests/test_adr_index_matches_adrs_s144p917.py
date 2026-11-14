"""S144-P-917 - docs/adr/README.md, the index of the decision records, is pinned against the records it indexes.

``CLAUDE.md`` routes every session to ``docs/adr/`` before it re-litigates a past choice, and the index is the only path
in (its own opening says the ADRs were once cited 29 times by name and linked zero times). A link-target guard
(``test_md_relative_link_targets_s144p294``) proves each link resolves, but nothing proved the index is COMPLETE or that
it TELLS THE TRUTH about each record: an ADR added without its row, a status that moved in the record but not in the
table, or a record the reading-order paragraph never mentions all leave a reader on stale guidance.

What this pins:

- every ``docs/adr/ADR-NNN-*.md`` file has exactly one index row whose link target is that file, and every linked row
  points at a file on disk; the numbers on disk run 002..N with no gap and the rows run 001..N (001 is the retired
  row, whose archive record is tracked);
- each record's own ``# ADR-NNN:`` title carries its file's number;
- each row's status begins with the same word as the record's own ``**Status:**`` line (Accepted / Superseded), and a
  record superseded in its own words is superseded by the same ADR in the row;
- a record that says it supersedes ADR-N (whole) is the one ADR-N's own status names as its successor;
- the "Reading order for a new session" paragraph names every ADR on disk at least once (bold three-digit number), so a
  reader following it is never routed past a live record;
- ``TEMPLATE.md``, which the index tells a contributor to copy, exists and is linked.

Not pinned (named so a gap is not read as covered): that a row's one-line decision text paraphrases its record
faithfully, and that the reading order groups each record under the right topic. ``test_probes_are_live`` shows each
reader reports a bad input, since an empty parse would pass for any reason.
"""
from __future__ import annotations

import re

from tests._repo_walk import REPO_ROOT

_ADR_DIR = "docs/adr"
_INDEX = f"{_ADR_DIR}/README.md"
_ROW = re.compile(r"^\| (?:\[(\d{3})\]\(([^)]+)\)|~~(\d{3})~~) \| (.*?) \| (.*) \|$")
_FILE_NAME = re.compile(r"^ADR-(\d{3})-.+\.md$")
_SUPERSEDED_BY = re.compile(r"superseded by ADR-(\d{3})", re.I)
_SUPERSEDES = re.compile(r"supersedes ADR-(\d{3})", re.I)


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _first_word(status: str) -> str:
    """Return the leading word of a status text, markup and punctuation stripped ('' when none)."""
    words = re.findall(r"[A-Za-z]+", status.replace("*", " "))
    return words[0].lower() if words else ""


def parse_rows(text: str) -> list[dict]:
    """Return one dict per table row of the index: number, link target (None when retired), decision, status."""
    rows: list[dict] = []
    for line in text.splitlines():
        m = _ROW.match(line)
        if not m:
            continue
        rows.append(
            {
                "num": m.group(1) or m.group(3),
                "target": m.group(2),
                "decision": m.group(4),
                "status": m.group(5),
            }
        )
    return rows


def parse_record(text: str) -> dict:
    """Return the title number and the Status text of one ADR record (None / '' when absent)."""
    title = re.search(r"^# ADR-(\d{3}):", text, re.M)
    status = re.search(r"^\*\*Status:\*\*(.*(?:\n(?!\s*$|#|\*\*).*)*)", text, re.M)
    return {
        "title_num": title.group(1) if title else None,
        "status": re.sub(r"\s+", " ", status.group(1)).strip() if status else "",
    }


def reading_order_numbers(text: str) -> set[str]:
    """Return the bold three-digit ADR numbers named in the 'Reading order' section of the index."""
    at = text.find("## Reading order")
    if at < 0:
        return set()
    rest = text[at:]
    end = re.search(r"\n## ", rest[3:])
    section = rest[: end.start() + 3] if end else rest
    return set(re.findall(r"\*\*(\d{3})\*\*", section))


def _records_on_disk() -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted((REPO_ROOT / _ADR_DIR).iterdir()):
        m = _FILE_NAME.match(p.name)
        if m:
            out[m.group(1)] = f"{_ADR_DIR}/{p.name}"
    return out


def test_probes_are_live():
    assert parse_rows("no table here") == []
    assert parse_rows("| [002](ADR-002-x.md) | d | Accepted |")[0]["target"] == "ADR-002-x.md"
    assert parse_rows("| ~~001~~ | d | **RETIRED** x |")[0]["target"] is None
    assert parse_record("nothing") == {"title_num": None, "status": ""}
    rec = parse_record("# ADR-005: t\n\n**Status:** Accepted (a\nb)\n\n## Context\n")
    assert rec == {"title_num": "005", "status": "Accepted (a b)"}
    assert reading_order_numbers("## Other\n**001**") == set()
    assert reading_order_numbers("## Reading order\n**002** and **010**.\n\n## Next\n**099**") == {"002", "010"}
    assert _first_word("**Superseded by ADR-012** x") == "superseded"
    assert _first_word("") == ""


def test_index_rows_and_records_are_one_to_one():
    on_disk = _records_on_disk()
    rows = parse_rows(_read(_INDEX))
    assert len(on_disk) >= 10, "ADR enumeration is empty or near-empty, the guard would pass for the wrong reason"
    assert len(rows) >= 10, "index table parsed empty"
    nums = [r["num"] for r in rows]
    assert len(set(nums)) == len(nums), f"an ADR number has two index rows: {nums}"
    disk_nums = sorted(on_disk)
    assert disk_nums == [f"{n:03d}" for n in range(2, int(disk_nums[-1]) + 1)], (
        f"the ADR numbers on disk are not 002..N with no gap: {disk_nums}"
    )
    assert nums == [f"{n:03d}" for n in range(1, int(disk_nums[-1]) + 1)], (
        f"the index rows are not 001..N in order (a new ADR needs its row in the same commit): {nums}"
    )
    for row in rows:
        if row["num"] == "001":
            assert row["target"] is None, "ADR-001 is the retired row and must not link a live record"
            continue
        assert row["target"] == on_disk[row["num"]].rsplit("/", 1)[1], (
            f"row {row['num']} links {row['target']!r}, the record on disk is {on_disk[row['num']]!r}"
        )


def test_retired_row_names_a_tracked_archive_record():
    row = next(r for r in parse_rows(_read(_INDEX)) if r["num"] == "001")
    archive = re.findall(r"`(docs/_archive/[^`]+)`", row["status"])
    assert archive, "the retired ADR-001 row names no archive record"
    for rel in archive:
        assert (REPO_ROOT / rel).is_file(), f"ADR-001 archive record {rel} is gone"


def test_each_record_title_carries_its_file_number():
    for num, rel in _records_on_disk().items():
        assert parse_record(_read(rel))["title_num"] == num, f"{rel} has a title number that is not {num}"


def test_row_status_agrees_with_the_record_status():
    on_disk = _records_on_disk()
    for row in parse_rows(_read(_INDEX)):
        if row["num"] == "001":
            continue
        rec = parse_record(_read(on_disk[row["num"]]))
        assert rec["status"], f"{on_disk[row['num']]} has no **Status:** line"
        assert _first_word(row["status"]) == _first_word(rec["status"]), (
            f"ADR-{row['num']}: index status {row['status']!r} vs record status {rec['status']!r}"
        )
        in_rec = _SUPERSEDED_BY.search(rec["status"])
        in_row = _SUPERSEDED_BY.search(row["status"])
        assert (in_rec.group(1) if in_rec else None) == (in_row.group(1) if in_row else None), (
            f"ADR-{row['num']} is superseded by a different ADR in the index than in its record"
        )


def test_a_whole_supersede_is_the_successor_named_by_the_old_record():
    on_disk = _records_on_disk()
    seen = 0
    for num, rel in on_disk.items():
        for old in _SUPERSEDES.findall(parse_record(_read(rel))["status"]):
            seen += 1
            old_status = parse_record(_read(on_disk[old]))["status"]
            m = _SUPERSEDED_BY.search(old_status)
            assert m and m.group(1) == num, (
                f"ADR-{num} says it supersedes ADR-{old}, whose own status does not name ADR-{num}: {old_status!r}"
            )
    assert seen >= 1, "no whole-supersede pair was found, the check is vacuous (ADR-012 supersedes ADR-004)"


def test_reading_order_names_every_record_on_disk():
    named = reading_order_numbers(_read(_INDEX))
    assert len(named) >= 10, "reading-order section parsed empty"
    missing = sorted(set(_records_on_disk()) - named)
    assert not missing, f"the reading-order paragraph never names ADR {missing}: a new session is routed past them"


def test_template_the_index_tells_you_to_copy_exists_and_is_linked():
    assert "(TEMPLATE.md)" in _read(_INDEX)
    assert (REPO_ROOT / _ADR_DIR / "TEMPLATE.md").is_file()
