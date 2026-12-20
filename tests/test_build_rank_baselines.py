"""Regression tests for the four rank-baseline builder defects.

MASTER went missing from data/rank_baselines.json for weeks because a skipped
cohort is invisible: nothing in the payload records it and the exit code stays
0. And nobody could backfill just MASTER, because a targeted rerun rewrote the
whole file from a one-cohort plan and destroyed the other 30 cohorts.

Every seam that touches the network is monkeypatched; these tests are offline.
"""
from __future__ import annotations

import io
import json
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest  # noqa: E402

from tools import build_rank_baselines as brb  # noqa: E402

ROLES = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")


def _participant(pid: int, position: str) -> dict:
    """A Match-V5 participant that survives cohort_baseline.participant_metrics.

    timePlayed must clear MIN_TIME_PLAYED_S (600) or the metric dict is empty
    and the row is dropped before it reaches cb.build.
    """
    return {
        "participantId": pid,
        "teamPosition": position,
        "timePlayed": 1800,
        "totalMinionsKilled": 150,
        "neutralMinionsKilled": 10,
        "goldEarned": 12000,
        "totalDamageDealtToChampions": 18000,
        "totalDamageTaken": 22000,
        "visionScore": 30,
        "wardsPlaced": 12,
        "wardsKilled": 4,
        "timeCCingOthers": 25,
        "totalHealsOnTeammates": 0,
        "damageDealtToTurrets": 3000,
        "kills": 5,
        "deaths": 4,
        "assists": 9,
        "gameEndedInEarlySurrender": False,
        "win": pid <= 5,
    }


def _match() -> dict:
    """A ten-seat match that the REAL corpus_hygiene.judge() includes.

    gameDuration clears REMAKE_MAX_SECONDS (300) and seat 1 does not carry
    gameEndedInEarlySurrender, which are the only two things judge() checks
    without a sidecar.
    """
    return {
        "metadata": {"matchId": "NA1_FAKE"},
        "info": {
            "gameDuration": 1800,
            "queueId": 420,
            "participants": [_participant(i + 1, ROLES[i % 5])
                             for i in range(10)],
        },
    }


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """Neutralize pacing and every network seam in the module."""
    monkeypatch.setattr(brb, "_pace", lambda: None)
    monkeypatch.setattr(
        brb, "accounts_for_cohort",
        lambda tier, division, want: [f"puuid-{tier}-{division}-0"])
    monkeypatch.setattr(brb, "match_ids", lambda puuid, count: [f"{puuid}-m0"])
    monkeypatch.setattr(brb.riot_api, "get_match", lambda mid: _match())


def _run(tmp_path, *extra) -> tuple:
    """main() over a tmp --out; returns (exit_code, stdout, parsed_payload)."""
    out = tmp_path / "rank_baselines.json"
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = brb.main(["--out", str(out), *extra])
    payload = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
    return code, buf.getvalue(), payload


# ------------------------------------------------------------------ D1 merge

def test_targeted_rerun_preserves_untouched_cohorts(tmp_path):
    """A --tiers MASTER backfill must not destroy the other 30 cohorts."""
    out = tmp_path / "rank_baselines.json"
    seeded = {
        "source": "match_v5", "queue": brb.QUEUE, "tiers": {
            "IRON_I": {"tier": "IRON", "division": "I", "matches": 41,
                       "player_rows": 410, "roles": {"TOP": {"marker": 1}}},
            "GOLD_IV": {"tier": "GOLD", "division": "IV", "matches": 37,
                        "player_rows": 370, "roles": {"BOT": {"marker": 2}}},
        }}
    out.write_text(json.dumps(seeded, indent=2), encoding="utf-8")

    code, _, payload = _run(tmp_path, "--tiers", "MASTER")

    assert code == 0
    assert payload["tiers"]["IRON_I"] == seeded["tiers"]["IRON_I"]
    assert payload["tiers"]["GOLD_IV"] == seeded["tiers"]["GOLD_IV"]
    assert "MASTER" in payload["tiers"]
    assert payload["tiers"]["MASTER"]["tier"] == "MASTER"


def test_sampling_params_recorded_per_cohort(tmp_path):
    """Under merge the top-level params describe THIS run only, so each
    cohort has to carry the params it was actually sampled with."""
    _, _, first = _run(tmp_path, "--tiers", "MASTER",
                       "--accounts-per-cohort", "3", "--matches-per-account", "2")
    assert first["tiers"]["MASTER"]["accounts_per_cohort"] == 3
    assert first["tiers"]["MASTER"]["matches_per_account"] == 2

    _, _, second = _run(tmp_path, "--tiers", "CHALLENGER",
                        "--accounts-per-cohort", "9", "--matches-per-account", "7")
    assert second["tiers"]["MASTER"]["accounts_per_cohort"] == 3
    assert second["tiers"]["MASTER"]["matches_per_account"] == 2
    assert second["tiers"]["CHALLENGER"]["accounts_per_cohort"] == 9
    assert second["tiers"]["CHALLENGER"]["matches_per_account"] == 7


# A whole stored file (S144-P-1327); _STORED further down is one stored cohort (S144-Q-548).
_STORED_FILE = {"tiers": {"IRON_I": {"tier": "IRON", "division": "I", "matches": 41,
                                    "player_rows": 410, "roles": {}}}}

_UNREADABLE = {
    "malformed": b"{ not json",
    "empty": b"",
    "utf16_redirect": json.dumps(_STORED_FILE).encode("utf-16"),
    "too_deep": b"[" * 200_000,
    "top_level_list": b"[]",
    "no_tiers": b'{"roles": {}}',
    "tiers_not_an_object": b'{"tiers": []}',
}


def _forbid_riot_calls(monkeypatch) -> None:
    def _called(*_args, **_kw):
        raise AssertionError("a Riot call was made before the refusal")

    monkeypatch.setattr(brb, "accounts_for_cohort", _called)
    monkeypatch.setattr(brb, "match_ids", _called)
    monkeypatch.setattr(brb.riot_api, "get_match", _called)


@pytest.mark.parametrize("raw", _UNREADABLE.values(), ids=_UNREADABLE.keys())
def test_unreadable_existing_file_is_refused_and_left_alone(
        tmp_path, monkeypatch, raw):
    """S144-P-1327: reading it as "no cohorts" replaced the stored cohorts with
    this run's. The refusal comes before any sampling, so no work is lost."""
    out = tmp_path / "rank_baselines.json"
    out.write_bytes(raw)
    _forbid_riot_calls(monkeypatch)
    buf = io.StringIO()

    with redirect_stdout(buf):
        code = brb.main(["--out", str(out), "--tiers", "MASTER"])

    assert code == 1
    assert out.read_bytes() == raw
    assert [p.name for p in tmp_path.iterdir()] == [out.name]
    lines = buf.getvalue().splitlines()
    assert len(lines) == 1, lines
    assert str(out) in lines[0]


def test_existing_file_that_cannot_be_opened_is_refused(tmp_path, monkeypatch):
    """A locked file is not a missing one."""
    out = tmp_path / "rank_baselines.json"
    raw = json.dumps(_STORED_FILE).encode("utf-8")
    out.write_bytes(raw)
    _forbid_riot_calls(monkeypatch)
    real = Path.read_text

    def _locked(self, *args, **kw):
        if self == out:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *args, **kw)

    monkeypatch.setattr(Path, "read_text", _locked)
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = brb.main(["--out", str(out), "--tiers", "MASTER"])

    assert code == 1
    assert out.read_bytes() == raw
    assert str(out) in buf.getvalue()


def test_existing_file_saved_with_a_bom_keeps_its_cohorts(tmp_path):
    """PowerShell 5.1 and some editors save UTF-8 with a BOM."""
    out = tmp_path / "rank_baselines.json"
    out.write_bytes(json.dumps(_STORED_FILE).encode("utf-8-sig"))

    code, _, payload = _run(tmp_path, "--tiers", "MASTER")

    assert code == 0
    assert sorted(payload["tiers"]) == ["IRON_I", "MASTER"]
    assert payload["tiers"]["IRON_I"] == _STORED_FILE["tiers"]["IRON_I"]


def test_missing_file_starts_empty(tmp_path):
    code, _, payload = _run(tmp_path, "--tiers", "MASTER")

    assert code == 0
    assert list(payload["tiers"]) == ["MASTER"]


# ------------------------------------------------------- D2 + D3 summary rows

def test_summary_lists_every_sampled_cohort_exactly_once(tmp_path):
    """Divisional cohorts are keyed PLATINUM_I, so a summary that looks up
    the bare tier name prints only apex rows - and every row it does print
    is labelled with a leaked loop variable."""
    _, stdout, payload = _run(tmp_path, "--tiers", "PLATINUM,MASTER")

    expected = ["PLATINUM_I", "PLATINUM_II", "PLATINUM_III", "PLATINUM_IV",
                "MASTER"]
    assert sorted(payload["tiers"]) == sorted(expected)

    lines = stdout.splitlines()
    header = next(i for i, ln in enumerate(lines)
                  if ln.startswith("tier") and "rows" in ln)
    labels = [ln.split()[0] for ln in lines[header + 1:]
              if ln.strip() and not ln.startswith("(")]
    for key in expected:
        assert labels.count(key) == 1, f"{key} label count {labels.count(key)}"
    assert len(labels) == len(set(labels)), f"duplicate summary labels: {labels}"


# -------------------------------------------------------------- D4 loud skip

def test_skipped_cohort_is_recorded_and_exits_non_zero(tmp_path, monkeypatch):
    """The MASTER regression itself: a cohort that resolves no accounts must
    leave a machine-detectable trace and fail the run."""
    def _no_master(tier, division, want):
        return [] if tier == "MASTER" else [f"puuid-{tier}-{division}-0"]

    monkeypatch.setattr(brb, "accounts_for_cohort", _no_master)
    code, _, payload = _run(tmp_path, "--tiers", "MASTER,CHALLENGER")
    out = tmp_path / "rank_baselines.json"

    assert code != 0
    assert out.exists()
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert "MASTER" in payload["skipped"]
    assert "CHALLENGER" in payload["tiers"]
    assert "MASTER" not in payload["tiers"]


def test_clean_run_reports_no_skips(tmp_path):
    code, _, payload = _run(tmp_path, "--tiers", "MASTER,GRANDMASTER")

    assert code == 0
    assert payload["skipped"] == []
    assert sorted(payload["tiers"]) == ["GRANDMASTER", "MASTER"]


# --------------------------------------------------------- real judge() path

def test_real_judge_drops_a_remake_and_keeps_a_full_game(tmp_path, monkeypatch):
    """Exercises the unpatched corpus_hygiene.judge over the fixture."""
    remake = _match()
    remake["info"]["gameDuration"] = 120
    served = {"remake": remake, "full": _match()}
    monkeypatch.setattr(brb, "match_ids", lambda puuid, count: list(served))
    monkeypatch.setattr(brb.riot_api, "get_match", served.__getitem__)

    _, _, payload = _run(tmp_path, "--tiers", "MASTER")
    assert payload["tiers"]["MASTER"]["matches"] == 1
    assert payload["tiers"]["MASTER"]["dropped"] == 1
    assert payload["tiers"]["MASTER"]["player_rows"] == 10


# ---------------------------------------------- S144-R-239 when and which patch

_UNDATED = {"tier": "MASTER", "division": None, "matches": 41,
            "player_rows": 410, "roles": {"TOP": {"marker": 1}}}


def _serve_versions(monkeypatch, *versions) -> None:
    """One match per version; None serves a match without a gameVersion."""
    served = {}
    for i, version in enumerate(versions):
        match = _match()
        if version is not None:
            match["info"]["gameVersion"] = version
        served[f"m{i}"] = match
    monkeypatch.setattr(brb, "match_ids", lambda puuid, count: list(served))
    monkeypatch.setattr(brb.riot_api, "get_match", served.__getitem__)


def _seed(tmp_path, **tiers) -> None:
    (tmp_path / "rank_baselines.json").write_text(
        json.dumps({"tiers": tiers}), encoding="utf-8")


def test_sampled_cohort_records_its_date_and_patches(tmp_path, monkeypatch):
    _serve_versions(monkeypatch, "17.1.700.1", "16.24.600.1", "16.24.601.2")
    before = brb.utc_today()
    _, _, payload = _run(tmp_path, "--tiers", "MASTER")
    after = brb.utc_today()

    cohort = payload["tiers"]["MASTER"]
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", cohort["sampled_on"])
    assert before <= cohort["sampled_on"] <= after
    assert cohort["patches"] == ["16.24", "17.1"]


def test_patches_sort_by_number_not_by_text(tmp_path, monkeypatch):
    _serve_versions(monkeypatch, "16.10.1.1", "16.9.1.1", "9.24.1.1")
    _, _, payload = _run(tmp_path, "--tiers", "MASTER")
    assert payload["tiers"]["MASTER"]["patches"] == ["9.24", "16.9", "16.10"]


@pytest.mark.parametrize("version", [None, "", "live", 17.1, {}])
def test_match_without_a_readable_version_is_kept(tmp_path, monkeypatch, version):
    _serve_versions(monkeypatch, version, "16.24.600.1")
    _, _, payload = _run(tmp_path, "--tiers", "MASTER")
    assert payload["tiers"]["MASTER"]["matches"] == 2
    assert payload["tiers"]["MASTER"]["patches"] == ["16.24"]


def test_dropped_match_adds_no_patch(tmp_path, monkeypatch):
    """`patches` describes the games in the table, not the ones judged out."""
    _serve_versions(monkeypatch, "17.1.700.1", "16.24.600.1")
    remake = _match()
    remake["info"].update(gameDuration=120, gameVersion="17.1.700.1")
    full = brb.riot_api.get_match
    monkeypatch.setattr(brb.riot_api, "get_match",
                        lambda mid: remake if mid == "m0" else full(mid))
    _, _, payload = _run(tmp_path, "--tiers", "MASTER")
    assert payload["tiers"]["MASTER"]["dropped"] == 1
    assert payload["tiers"]["MASTER"]["patches"] == ["16.24"]


def test_unsampled_cohorts_gain_no_date(tmp_path):
    """The stored cohorts' real date is unknown, so none is written in."""
    iron = {"tier": "IRON", "division": "I", "matches": 41, "roles": {}}
    _seed(tmp_path, IRON_I=iron)
    _, stdout, payload = _run(tmp_path, "--tiers", "MASTER")
    assert payload["tiers"]["IRON_I"] == iron
    assert "REPLACED" not in stdout


def _replaced_lines(stdout: str) -> list:
    return [ln for ln in stdout.splitlines() if "REPLACED" in ln]


def test_replacing_an_undated_cohort_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(brb, "utc_today", lambda: "2027-01-20")
    _seed(tmp_path, MASTER=_UNDATED)
    _, stdout, _ = _run(tmp_path, "--tiers", "MASTER,CHALLENGER")
    (line,) = _replaced_lines(stdout)
    assert "MASTER" in line
    assert "undated" in line
    assert "2027-01-20" in line
    assert "CHALLENGER" not in line


def test_replacing_a_dated_cohort_names_both_dates(tmp_path, monkeypatch):
    monkeypatch.setattr(brb, "utc_today", lambda: "2027-01-20")
    _seed(tmp_path, MASTER={**_UNDATED, "sampled_on": "2026-12-01"})
    _, stdout, _ = _run(tmp_path, "--tiers", "MASTER")
    (line,) = _replaced_lines(stdout)
    assert "2026-12-01" in line
    assert "2027-01-20" in line
    assert "undated" not in line


@pytest.mark.parametrize("stored", [None, [], "x"])
def test_replacing_a_malformed_stored_cohort_does_not_raise(tmp_path, stored):
    _seed(tmp_path, MASTER=stored)
    code, stdout, payload = _run(tmp_path, "--tiers", "MASTER")
    assert code == 0
    assert "undated" in _replaced_lines(stdout)[0]
    assert payload["tiers"]["MASTER"]["matches"] == 1


def test_skipped_cohort_is_not_reported_as_replaced(tmp_path, monkeypatch):
    monkeypatch.setattr(brb, "accounts_for_cohort", lambda *_a: [])
    _seed(tmp_path, MASTER=_UNDATED)
    _, stdout, payload = _run(tmp_path, "--tiers", "MASTER")
    assert payload["tiers"]["MASTER"] == _UNDATED
    assert not _replaced_lines(stdout)


# ------------------------------------------- S144-Q-547 a cohort with no rows

def _no_seat_has_a_role() -> dict:
    match = _match()
    for participant in match["info"]["participants"]:
        participant["teamPosition"] = ""
    return match


def _remake() -> dict:
    match = _match()
    match["info"]["gameDuration"] = 120
    return match


# (match ids of the account, what every match fetch returns)
_NOTHING_USABLE = {
    "no match ids": ([], None),
    "every fetch failed": (["m0", "m1"], None),
    "every game judged out": (["m0"], _remake()),
    "no player has a role": (["m0"], _no_seat_has_a_role()),
}


@pytest.fixture(params=list(_NOTHING_USABLE))
def _nothing_usable(request, monkeypatch):
    """MASTER yields no player row; every other cohort samples normally."""
    ids, match = _NOTHING_USABLE[request.param]
    monkeypatch.setattr(
        brb, "match_ids",
        lambda puuid, count: ids if "MASTER" in puuid else ["good"])
    monkeypatch.setattr(brb.riot_api, "get_match",
                        lambda mid: _match() if mid == "good" else match)


@pytest.mark.usefixtures("_nothing_usable")
def test_cohort_without_rows_keeps_the_stored_one(tmp_path):
    """Old: the stored table was replaced by `roles: {}` and the run exited 0."""
    _seed(tmp_path, MASTER=_UNDATED)
    code, stdout, payload = _run(tmp_path, "--tiers", "MASTER,CHALLENGER")

    assert code == 1
    assert payload["tiers"]["MASTER"] == _UNDATED
    assert payload["skipped"] == ["MASTER"]
    assert payload["tiers"]["CHALLENGER"]["player_rows"] == 10
    assert not _replaced_lines(stdout)


@pytest.mark.usefixtures("_nothing_usable")
def test_cohort_without_rows_is_not_stored_when_new(tmp_path):
    """An empty table says nothing, so none is written for a new cohort."""
    code, _, payload = _run(tmp_path, "--tiers", "MASTER,CHALLENGER")
    assert code == 1
    assert list(payload["tiers"]) == ["CHALLENGER"]
    assert payload["skipped"] == ["MASTER"]


def test_skip_line_says_why_nothing_was_kept(tmp_path, monkeypatch):
    served = {"gone": None, "lost": None, "short": _remake()}
    monkeypatch.setattr(brb, "match_ids", lambda puuid, count: list(served))
    monkeypatch.setattr(brb.riot_api, "get_match", served.__getitem__)
    _, stdout, _ = _run(tmp_path, "--tiers", "MASTER")
    (line,) = [ln for ln in stdout.splitlines() if ln.startswith("  MASTER:")]
    assert "dropped=1 failed=2 rate_limited=0" in line
    assert "SKIPPED" in line


# ------------------------- S144-Q-548 a sample that mostly failed to arrive

_STORED = {**_UNDATED, "matches": 4}


def _serve(monkeypatch, good: int, lost: int) -> None:
    """Each cohort's account lists `good` usable games and `lost` failed ones."""
    ids = [f"good{i}" for i in range(good)] + [f"lost{i}" for i in range(lost)]
    monkeypatch.setattr(brb, "match_ids", lambda puuid, count: ids)
    monkeypatch.setattr(brb.riot_api, "get_match",
                        lambda mid: _match() if mid.startswith("good") else None)


def test_mostly_failed_sample_keeps_the_larger_stored_cohort(tmp_path, monkeypatch):
    """Old: three games replaced the stored table and the run exited 0."""
    _serve(monkeypatch, good=3, lost=4)
    _seed(tmp_path, MASTER=_STORED)
    code, stdout, payload = _run(tmp_path, "--tiers", "MASTER")

    assert code == 1
    assert payload["tiers"]["MASTER"] == _STORED
    assert payload["skipped"] == ["MASTER"]
    assert not _replaced_lines(stdout)
    (line,) = [ln for ln in stdout.splitlines() if ln.startswith("  MASTER:")]
    assert "matches=3 dropped=0 failed=4 rate_limited=0" in line
    assert "SKIPPED" in line


# (good games, failed games, games in the stored cohort)
@pytest.mark.parametrize(("good", "lost", "stored"), [
    (3, 0, 104),   # small but clean
    (3, 3, 104),   # as many failed as kept
    (3, 4, 3),     # the stored cohort is not larger
    (3, 4, 2),
])
def test_other_small_samples_still_replace(tmp_path, monkeypatch,
                                           good, lost, stored):
    _serve(monkeypatch, good, lost)
    _seed(tmp_path, MASTER={**_UNDATED, "matches": stored})
    code, stdout, payload = _run(tmp_path, "--tiers", "MASTER")
    assert code == 0
    assert payload["skipped"] == []
    assert payload["tiers"]["MASTER"]["matches"] == good
    assert payload["tiers"]["MASTER"]["failed"] == lost
    assert len(_replaced_lines(stdout)) == 1


def test_mostly_failed_sample_is_stored_when_nothing_is(tmp_path, monkeypatch):
    _serve(monkeypatch, good=3, lost=4)
    code, _, payload = _run(tmp_path, "--tiers", "MASTER")
    assert code == 0
    assert payload["tiers"]["MASTER"]["matches"] == 3


@pytest.mark.parametrize("stored", [
    None, [], "x", {}, {"matches": None}, {"matches": "104"}])
def test_mostly_failed_sample_replaces_an_unreadable_cohort(tmp_path, monkeypatch,
                                                            stored):
    _serve(monkeypatch, good=3, lost=4)
    _seed(tmp_path, MASTER=stored)
    code, _, payload = _run(tmp_path, "--tiers", "MASTER")
    assert code == 0
    assert payload["tiers"]["MASTER"]["matches"] == 3


def _serve_lists(monkeypatch, lists: dict) -> None:
    """One account per entry; a None list is a match-list call that failed."""
    monkeypatch.setattr(brb, "accounts_for_cohort", lambda *_a: list(lists))
    monkeypatch.setattr(brb, "match_ids", _REAL_MATCH_IDS)
    monkeypatch.setattr(
        brb.riot_api, "_call",
        lambda label, url, rate_limit_timeout_s: next(
            ids for pu, ids in lists.items() if f"/{pu}/" in url))


_REAL_MATCH_IDS = brb.match_ids


def test_failed_match_lists_count_as_failed_games(tmp_path, monkeypatch):
    """The network can fail before any game id is known; that is a loss too."""
    _serve_lists(monkeypatch, {"P0": ["m0", "m1", "m2"], "P1": None})
    _seed(tmp_path, MASTER=_STORED)
    code, stdout, payload = _run(tmp_path, "--tiers", "MASTER",
                                 "--matches-per-account", "4")
    assert code == 1
    assert payload["tiers"]["MASTER"] == _STORED
    assert "matches=3 dropped=0 failed=4 rate_limited=0" in stdout


def test_account_without_games_is_not_a_failure(tmp_path, monkeypatch):
    """An empty list is Riot's answer, not a failed call."""
    _serve_lists(monkeypatch, {"P0": ["m0", "m1", "m1"], "P1": [], "P2": ["m0"]})
    _seed(tmp_path, MASTER=_STORED)
    code, _, payload = _run(tmp_path, "--tiers", "MASTER")
    assert code == 0
    assert payload["tiers"]["MASTER"]["matches"] == 2
    assert payload["tiers"]["MASTER"]["failed"] == 0
