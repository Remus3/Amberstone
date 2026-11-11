"""True-audit of the consent RECORD reader in ``lib/wiki_consent.py``
(s144 lane 8, slice (d) of the split row S144-T-789: S144-T-787 + S144-T-788).

The record's documented format is ``YYYY-MM-DD`` for ``granted`` and
``expires`` (module docstring), and "an unparsable date ... refuses". Two
gaps at HEAD:

- S144-T-787: ``_iso_date`` checked only ``len(value) == 10`` before
  ``date.fromisoformat``, which (Python 3.11+) also takes the 10-char ISO
  WEEK date ``2026-W45-1``. So a record outside the documented format was
  read as a valid grant (``2026-W45-1`` is 2026-11-02) or expiry.
- S144-T-788: a deeply nested record made ``json.loads`` raise
  ``RecursionError``, which is not a ``ValueError``, so it escaped
  ``consent_problem``, ``require_consent`` and ``refuse_unless_consented``
  as a crash instead of the fail-closed refusal every other bad record gets.

No test here opens a socket: only ``consent_problem``, ``require_consent``
and ``refuse_unless_consented`` run, and each record lives under tmp_path.
"""
from __future__ import annotations

import datetime as _dt
import json

import pytest

from lib import wiki_consent

TODAY = _dt.date(2026, 11, 10)
WIKI_URL = "https://wiki.leagueoflegends.com/en-us/Module:ChampionData/data"
BAD_GRANTED = "consent record has no valid 'granted' date (YYYY-MM-DD)"
BAD_EXPIRES = "consent record 'expires' is not a valid date (YYYY-MM-DD)"
NOT_JSON = "consent record is not JSON"


def _write(path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def _record(path, **over) -> None:
    rec = {"ruling": wiki_consent.RULING_ID, "granted": "2026-01-01",
           "scope": "identified low-rate reads (test)"}
    rec.update(over)
    _write(path, json.dumps(rec))


def _assert_refused(path, expected: str) -> None:
    assert wiki_consent.consent_problem(path, today=TODAY) == expected
    with pytest.raises(wiki_consent.WikiFetchRefused) as info:
        wiki_consent.require_consent(path=path)
    assert expected in str(info.value)
    with pytest.raises(wiki_consent.WikiFetchRefused):
        wiki_consent.refuse_unless_consented(WIKI_URL, path=path)


# ------------------------------------------------ S144-T-787 strict dates

# Each value is one ``date.fromisoformat`` ACCEPTS on 3.11+ (an ISO week
# date, 10 chars), so only the YYYY-MM-DD shape check can refuse it.
WEEK_DATES = ["2026-W45-1", "2026-W01-1", "2025-W52-7"]


@pytest.mark.parametrize("value", WEEK_DATES)
def test_week_date_granted_is_refused(tmp_path, value):
    # Precondition: the stdlib really does read it as a date in the past,
    # so a HEAD-shaped reader would have granted consent.
    parsed = _dt.date.fromisoformat(value)
    assert parsed <= TODAY
    p = tmp_path / "c.json"
    _record(p, granted=value)
    _assert_refused(p, BAD_GRANTED)


@pytest.mark.parametrize("value", ["2999-W01-1", "2027-W10-3"])
def test_week_date_expires_is_refused(tmp_path, value):
    assert _dt.date.fromisoformat(value) >= TODAY
    p = tmp_path / "c.json"
    _record(p, expires=value)
    _assert_refused(p, BAD_EXPIRES)


# Already refused at HEAD (fromisoformat or the length check rejects them);
# pinned so the shape check never widens past ASCII YYYY-MM-DD.
@pytest.mark.parametrize("value", [
    "".join(map(chr, (0xFF12, 0xFF10, 0xFF12, 0xFF16))) + "-01-01",  # full-width digits
    "".join(map(chr, (0x0662, 0x0660, 0x0662, 0x0666))) + "-01-01",  # Arabic-Indic digits
    "2026" + chr(0x2011) + "01" + chr(0x2011) + "01",  # non-breaking hyphens
    "2026/01/01",
    "20260101",
    "2026-1-01 ",
    " 2026-01-01",
    "2026-01-01\n",
    "2026-13-01",
    "2026-02-30",
    "",
    None,
    20260101,
    ["2026-01-01"],
])
def test_non_yyyy_mm_dd_granted_is_refused(tmp_path, value):
    p = tmp_path / "c.json"
    _record(p, granted=value)
    _assert_refused(p, BAD_GRANTED)


def test_valid_record_still_grants(tmp_path):
    p = tmp_path / "c.json"
    _record(p, granted="2026-01-01", expires="2999-12-31")
    assert wiki_consent.consent_problem(p, today=TODAY) is None
    wiki_consent.require_consent(path=p)
    wiki_consent.refuse_unless_consented(WIKI_URL, path=p)


def test_expiry_and_future_grant_boundaries(tmp_path):
    p = tmp_path / "c.json"
    _record(p, granted="2026-11-10", expires="2026-11-10")
    assert wiki_consent.consent_problem(p, today=TODAY) is None
    assert wiki_consent.consent_problem(p, today=TODAY + _dt.timedelta(days=1)) == (
        "consent record has expired")
    assert wiki_consent.consent_problem(p, today=TODAY - _dt.timedelta(days=1)) == (
        "consent record 'granted' date is in the future")


# ------------------------------------------ S144-T-788 deep JSON record

@pytest.mark.parametrize("text", [
    "[" * 100000 + "]" * 100000,
    '{"a":' * 100000 + "1" + "}" * 100000,
    # Nesting inside an otherwise valid record still never parses.
    '{"ruling": "RM962-S146-R51", "granted": "2026-01-01", "scope": "x", "n": '
    + "[" * 100000 + "]" * 100000 + "}",
])
def test_deeply_nested_record_is_a_refusal_not_a_crash(tmp_path, text):
    p = tmp_path / "c.json"
    _write(p, text)
    # Precondition: the stdlib raises RecursionError (not ValueError) on it.
    with pytest.raises(RecursionError):
        json.loads(text)
    _assert_refused(p, NOT_JSON)


def test_deep_record_never_blocks_a_non_wiki_url(tmp_path):
    p = tmp_path / "c.json"
    _write(p, "[" * 100000 + "]" * 100000)
    wiki_consent.refuse_unless_consented("https://ddragon.leagueoflegends.com/api/versions.json",
                                         path=p)


def test_shallow_bad_json_message_is_unchanged(tmp_path):
    p = tmp_path / "c.json"
    _write(p, "{not json")
    _assert_refused(p, NOT_JSON)
