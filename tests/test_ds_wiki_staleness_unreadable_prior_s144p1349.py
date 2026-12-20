"""S144-P-1349: a partial staleness run never replaces a report it cannot read.

tools/ds_wiki_staleness_check.py `write_report` merges a `--recent` run into the
full sweep already on disk. When that earlier report could not be read (cut
short, a bad byte, the wrong shape) the merge was skipped and the partial
findings replaced the whole report, so every champion the run had not checked
read as current. The daily drift task runs this path unattended
(tools/upstream_drift_check.py --staleness-recent) and reported success.

Now an unreadable earlier report is left byte for byte as it is and named.
A full sweep still replaces it, which is the repair.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_TOOLS = _ROOT / "tools"
for _p in (str(_ROOT), str(_TOOLS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ds_wiki_staleness_check as M  # noqa: E402
import upstream_drift_check as drift  # noqa: E402

_PATCH = "16.14.1"


def _report(*champs: str) -> dict:
    return {
        "_patch": _PATCH,
        "_meraki_content_patch": "25.15",
        "_checked_champions": len(champs),
        "_pages_fetched": len(champs),
        "stale_champions": sorted(champs),
        "skipped_pages": [],
        "skipped_labels": [],
        "findings": [
            {"champion": c, "ability": "Q", "field": "cooldown", "meraki": [1.0, 1.0], "wiki": [2.0, 2.0]}
            for c in sorted(champs)
        ],
    }


_FULL = json.dumps(_report("Ahri", "Maokai", "Mel")).encode("utf-8")

_DAMAGED = {
    "cut short": _FULL[: len(_FULL) // 2],
    "empty": b"",
    "nul bytes": b"\x00" * 64,
    "bad byte": _FULL.replace(b"Maokai", b"Mao\xffai"),
    "too deep": b"[" * 200_000,
    "a list": b"[]",
    "null": b"null",
    "findings is an object": b'{"findings": {"champion": "Ahri"}}',
    "a finding is a string": b'{"findings": ["Ahri"]}',
    "a finding names no champion": b'{"findings": [{"ability": "Q"}]}',
    "skipped pages is a string": b'{"findings": [], "skipped_pages": "Ahri"}',
    "a skipped label is null": b'{"findings": [], "skipped_labels": [null]}',
}


@pytest.fixture
def prior(tmp_path, monkeypatch) -> Path:
    """Return the report path inside an empty tmp data dir."""
    monkeypatch.setattr(M, "DATA_DIR", tmp_path)
    (tmp_path / _PATCH).mkdir()
    return tmp_path / _PATCH / M.REPORT_NAME


@pytest.mark.parametrize("raw", _DAMAGED.values(), ids=_DAMAGED.keys())
def test_partial_run_leaves_an_unreadable_report_alone(prior, raw):
    prior.write_bytes(raw)

    with pytest.raises(M.PriorReportError) as err:
        M.write_report(_report("Zyra"), _PATCH, checked={"Zyra"})

    assert prior.read_bytes() == raw
    assert str(prior) in str(err.value)
    assert "--full --write" in str(err.value)


def test_partial_run_leaves_a_locked_report_alone(prior, monkeypatch):
    prior.write_bytes(_FULL)
    real = Path.read_bytes

    def locked(self):
        if self == prior:
            raise PermissionError(13, "in use")
        return real(self)

    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", locked)
        with pytest.raises(M.PriorReportError):
            M.write_report(_report("Zyra"), _PATCH, checked={"Zyra"})

    assert prior.read_bytes() == _FULL


@pytest.mark.parametrize("raw", [_FULL, b"\xef\xbb\xbf" + _FULL], ids=["plain", "byte order mark"])
def test_partial_run_still_merges_a_good_report(prior, raw):
    prior.write_bytes(raw)

    M.write_report(_report("Zyra"), _PATCH, checked={"Zyra"})

    got = json.loads(prior.read_bytes())
    assert got["stale_champions"] == ["Ahri", "Maokai", "Mel", "Zyra"]
    assert got["_mode"] == "recent+merged"


def test_partial_run_still_writes_where_there_is_no_report(prior):
    M.write_report(_report("Zyra"), _PATCH, checked={"Zyra"})

    assert json.loads(prior.read_bytes())["stale_champions"] == ["Zyra"]


def test_full_run_repairs_an_unreadable_report(prior):
    prior.write_bytes(_DAMAGED["cut short"])

    M.write_report(_report("Mel"), _PATCH)

    assert json.loads(prior.read_bytes())["stale_champions"] == ["Mel"]


def _stub_sweep(monkeypatch) -> None:
    monkeypatch.setattr(M, "fetch_recent_titles", lambda **_kw: ["Template:Data Zyra/Q"])
    monkeypatch.setattr(M, "champions_from_titles", lambda _titles: {"Zyra"})
    monkeypatch.setattr(M, "_current_patch", lambda: _PATCH)
    monkeypatch.setattr(M, "run", lambda _patch, _champs: _report("Zyra"))


def test_cli_names_the_report_and_exits_2_but_still_prints_the_findings(prior, monkeypatch, capsys):
    prior.write_bytes(_DAMAGED["cut short"])
    _stub_sweep(monkeypatch)

    rc = M.main(["--recent", "--write"])

    out = capsys.readouterr()
    assert rc == 2
    assert str(prior) in out.err
    assert "STALE Zyra" in out.out
    assert "wrote" not in out.out
    assert prior.read_bytes() == _DAMAGED["cut short"]


def test_cli_exits_0_on_a_good_report(prior, monkeypatch):
    prior.write_bytes(_FULL)
    _stub_sweep(monkeypatch)

    assert M.main(["--recent", "--write"]) == 0


def test_the_daily_drift_run_reports_the_refusal(prior, monkeypatch):
    prior.write_bytes(_DAMAGED["cut short"])
    _stub_sweep(monkeypatch)

    ok, detail = drift.run_staleness_recent(days=1)

    assert ok is False
    assert "PriorReportError" in detail
    assert prior.read_bytes() == _DAMAGED["cut short"]
