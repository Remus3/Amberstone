"""core/vod_retention.py - lane 8 true-audit (s144 cycle 778).

The module decides which recordings may be deleted, so every case here asks
one question: can a damaged or odd input turn a file RC must keep into a
deletion candidate, or abort / silently shorten the whole plan. Tmp files and
a fake recycler only - nothing here recycles a real file.
"""
import json
import math
import sqlite3
import sys

import pytest

import core.vod_retention as vr

DAY = 86400.0
NOW = 1_800_000_000.0
NAN = float("nan")
INF = float("inf")


def row(mid, *, age_days=1.0, **kw):
    base = {"match_id": mid, "path": f"vods/{mid}.mp4", "size_bytes": 100,
            "created_at": NOW - age_days * DAY, "deaths": 3,
            "death_reel_ok": True, "marks": 0, "queue_id": 400, "win": True}
    base.update(kw)
    return vr.VodRow(**base)


def decide(rows, now=NOW, **pol):
    return vr.select_for_deletion(rows, vr.Policy(**pol), now)


def doc(**over):
    body = {"status": "final", "match_id": "7001", "queue_id": 400,
            "owner": "rc", "obs_output_path": "vods/7001.mp4",
            "wall": {"record_start": NOW - DAY - 1800, "record_stop": NOW - DAY},
            "death_count": 0}
    body.update(over)
    return body


def rows_of(d, size=100):
    return vr.rows_from_sidecar(d, "s.json", lambda p: size,
                                lambda m, w=None: 0, lambda m: True)


# -- S144-T-3089: policy and clock ---------------------------------------------


@pytest.mark.parametrize("pol", [
    {"keep_days": NAN}, {"keep_days": True}, {"keep_days": "14"},
    {"cap_bytes": NAN}, {"cap_bytes": INF}, {"cap_bytes": True}, {"cap_bytes": None},
    {"pgr_keep_below": NAN}, {"pgr_keep_below": None},
])
def test_unusable_policy_number_is_refused(pol):
    with pytest.raises(ValueError, match="must be"):
        decide([row("a", marks=1)], **pol)


@pytest.mark.parametrize("now", [NAN, INF, True, None])
def test_unusable_clock_is_refused(now):
    with pytest.raises(ValueError, match="now must be a finite epoch"):
        decide([row("a", marks=1)], now=now)


def test_infinite_keep_days_still_means_never_age_out():
    res = decide([row("a", marks=1, age_days=5000)], keep_days=INF)
    assert res.candidates == []


# -- S144-T-3090: one file named by more than one row ------------------------------


@pytest.mark.parametrize(("strict", "action"), [
    ({"pinned": True}, vr.ACTION_PROTECTED),
    ({"owner": "operator"}, vr.ACTION_PROTECTED),
    ({"final": False}, vr.ACTION_HELD),
    ({"created_at": None}, vr.ACTION_UNDATED),
    ({"marks": 2}, vr.ACTION_KEEP),
])
@pytest.mark.parametrize("strict_first", [True, False])
def test_shared_file_takes_the_strictest_verdict(strict, action, strict_first):
    rows = [row("strict", path="vods/Same.mp4", **strict),
            row("loose", path="vods/x/../Same.mp4")]
    res = decide(rows if strict_first else rows[::-1])
    assert [d.action for d in res.decisions] == [action, action]
    loose = next(d for d in res.decisions if d.row.match_id == "loose")
    assert any("same file" in r and "strict" in r for r in loose.reasons)


def test_shared_file_bytes_are_counted_once():
    res = decide([row("a", path="v/s.mp4", marks=1), row("b", path="v/s.mp4")])
    assert (res.total_bytes, res.bytes_after) == (100, 100)


def test_shared_pinned_bytes_are_counted_once():
    res = decide([row("a", path="v/s.mp4", pinned=True), row("b", path="v/s.mp4")])
    assert (res.total_bytes, res.pinned_bytes) == (100, 100)


def test_operator_file_named_by_an_rc_row_is_not_rc_bytes():
    res = decide([row("a", path="v/s.mp4", owner="operator"),
                  row("b", path="v/s.mp4")])
    assert res.total_bytes == 0


def test_cap_eviction_moves_every_row_of_a_shared_file_once():
    rows = [row("a", path="v/s.mp4", marks=1, age_days=5),
            row("b", path="v/s.mp4", marks=1, age_days=4),
            row("c", marks=1, age_days=3)]
    res = decide(rows, cap_bytes=150)
    assert [d.action for d in res.decisions] == [
        vr.ACTION_CANDIDATE, vr.ACTION_CANDIDATE, vr.ACTION_KEEP]
    assert res.bytes_after == 100


def test_shared_file_is_as_young_as_its_newest_row():
    rows = [row("old", path="v/s.mp4", marks=1, age_days=9),
            row("new", path="v/s.mp4", marks=1, age_days=1),
            row("mid", marks=1, age_days=5)]
    res = decide(rows, cap_bytes=150)
    assert [d.row.match_id for d in res.candidates] == ["mid"]


def test_clip_entry_naming_the_operators_recording_is_protected():
    d = doc(owner="operator", clips=[{"path": "vods/7001.mp4"}],
            wall={"record_stop": NOW - 90 * DAY})
    res = decide(rows_of(d))
    assert len(res.decisions) == 2
    assert res.candidates == []


def test_reel_path_equal_to_the_recording_is_not_a_reel():
    d = doc(death_count=4, death_reel={"path": "vods/x/../7001.mp4"})
    rows = rows_of(d)
    assert rows[0].death_reel_ok is False
    assert decide(rows).candidates == []


def test_apply_recycles_a_shared_file_once(tmp_path):
    p = str(tmp_path / "s.mp4")
    calls = []

    def fake(path):
        from core.recycle_bin import RecycleResult
        calls.append(path)
        return RecycleResult(True, path, "recycle_bin", "landed")

    res = decide([row("a", path=p), row("b", path=p)])
    out = vr.apply(res, dry_run=False, confirm=vr.CONFIRM_TOKEN, recycler=fake)
    assert calls == [p]
    assert out["would_recycle"] == [p]
    assert out["failed"] == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows path spellings")
@pytest.mark.parametrize("alias", [
    "\\\\?\\C:\\v\\a.mkv", "C:\\v\\a.mkv.", "C:\\v\\a.mkv ", "c:/V/./a.MKV",
])
def test_a_pin_covers_every_text_spelling_of_the_file(alias):
    res = decide([row("p", path="C:\\v\\a.mkv", pinned=True),
                  row("q", path=alias)])
    assert res.candidates == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows path spellings")
def test_a_unc_long_path_is_the_unc_path():
    assert (vr._file_key("\\\\?\\UNC\\srv\\share\\a.mkv")
            == vr._file_key("\\\\srv\\share\\a.mkv"))


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows-only")
@pytest.mark.parametrize(("pin_dir", "other_dir"), [("real", "link"), ("link", "real")])
def test_apply_refuses_a_pinned_file_reached_through_a_junction(tmp_path, pin_dir, other_dir):
    import _winapi
    real = tmp_path / "real"
    real.mkdir()
    (real / "a.mkv").write_bytes(b"v")
    _winapi.CreateJunction(str(real), str(tmp_path / "link"))
    res = decide([row("p", path=str(tmp_path / pin_dir / "a.mkv"), pinned=True),
                  row("q", path=str(tmp_path / other_dir / "a.mkv"))])
    assert [d.row.match_id for d in res.candidates] == ["q"]
    calls = []
    out = vr.apply(res, dry_run=False, confirm=vr.CONFIRM_TOKEN,
                   recycler=calls.append)
    assert calls == []
    assert out["would_recycle"] == []
    assert [r["why"] for r in out["refused"]] == ["same file as a row that is kept"]


@pytest.mark.parametrize("bad", [NAN, INF, -INF])
def test_a_row_with_an_unusable_time_is_undated(bad):
    res = decide([row("a", marks=1, created_at=bad)])
    assert [d.action for d in res.decisions] == [vr.ACTION_UNDATED]
    forged = vr.RetentionDecisions(decisions=[
        vr.Decision(row("a", created_at=bad), vr.ACTION_CANDIDATE, ())])
    assert vr.apply(forged)["refused"][0]["why"] == "undated"


# -- S144-T-3091: only a regular file, only an absolute path -------------------------


def test_a_folder_is_never_a_recording(tmp_path):
    folder = tmp_path / "obs"
    folder.mkdir()
    (folder / "operator.mp4").write_bytes(b"x")
    assert vr._stat_size(str(folder)) is None
    real = folder / "operator.mp4"
    assert vr._stat_size(str(real)) == 1


def test_a_path_with_a_nul_is_absent_not_a_crash():
    assert vr._stat_size("a\0b.mp4") is None


def test_apply_refuses_a_relative_path():
    calls = []
    out = vr.apply(decide([row("a")]), dry_run=False, confirm=vr.CONFIRM_TOKEN,
                   recycler=calls.append)
    assert calls == []
    assert [r["why"] for r in out["refused"]] == ["path is not absolute"]


# -- S144-T-3092: damaged sidecar values ----------------------------------------------


@pytest.mark.parametrize("bad", [INF, -INF, NAN, 0.4, -0.9])
def test_a_non_integer_death_count_is_unknown_not_zero(bad):
    rows = rows_of(doc(death_count=bad))
    assert rows[0].deaths is None
    assert decide(rows).decisions[0].action == vr.ACTION_HELD


def test_a_whole_float_count_still_reads():
    assert rows_of(doc(death_count=0.0))[0].deaths == 0


def test_a_non_integer_queue_is_unknown():
    assert rows_of(doc(queue_id=420.5))[0].queue_id is None


def test_a_negative_mark_count_is_unknown_and_keeps():
    assert decide([row("a", marks=-1)]).candidates == []


@pytest.mark.parametrize("bad", [5, True, "abc", {"path": "v/c.mp4"}])
def test_a_clips_value_that_is_not_a_list_is_ignored(bad):
    assert len(rows_of(doc(clips=bad))) == 1


def test_an_oversized_number_does_not_abort_the_row():
    rows = rows_of(doc(pgr_score=10**400, wall={"record_stop": 10**400}))
    assert rows[0].created_at is None


@pytest.mark.parametrize("bad", [NAN, INF, 10**400])
def test_an_unusable_pgr_score_keeps_and_prints_as_null(bad):
    res = decide(rows_of(doc(pgr_score=bad)))
    assert res.candidates == []
    text = json.dumps(res.to_dict(), allow_nan=False)
    assert json.loads(text)["decisions"][0]["pgr_score"] is None


def test_a_superscript_digit_is_not_a_game_id():
    assert vr.game_id_from_match_id("\u00b2") is None
    assert vr.game_id_from_match_id("\u0667") is None


# -- S144-T-3093: a sidecar that cannot be read is reported -----------------------------


def test_unreadable_sidecars_are_named_and_do_not_stop_the_plan(tmp_path):
    (tmp_path / "1.json").write_text("{torn", encoding="utf-8")
    (tmp_path / "2.json").write_text("[1]", encoding="utf-8")
    (tmp_path / "3.json").write_text("[" * 200_000, encoding="utf-8")
    (tmp_path / "4.json").write_bytes(b"\xff\xfe")
    (tmp_path / "5.json").write_text(json.dumps(doc()), encoding="utf-8")
    res = vr.plan(tmp_path, now=NOW, marks_for=lambda m, w=None: 0,
                  result_for=lambda m: True)
    assert len(res.decisions) == 1
    assert res.unreadable_sidecars == ["1.json", "2.json", "3.json", "4.json"]
    assert res.to_dict()["unreadable_sidecars"] == res.unreadable_sidecars
    report = vr.render_report(res)
    assert "4 sidecar(s) could not be read" in report
    assert "1.json" in report


def test_a_clean_plan_prints_no_unreadable_warning(tmp_path):
    (tmp_path / "5.json").write_text(json.dumps(doc()), encoding="utf-8")
    res = vr.plan(tmp_path, now=NOW, marks_for=None, result_for=None)
    assert res.unreadable_sidecars == []
    assert "could not be read" not in vr.render_report(res)


# -- S144-T-3094: the history lookup opens the file it was given --------------------------


@pytest.mark.parametrize("name", ["a#b", "a%41b"])
def test_rewind_lookup_survives_uri_characters_in_the_path(tmp_path, name):
    folder = tmp_path / name
    folder.mkdir()
    db = folder / "rewind.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE matches (match_id TEXT, tracked_win INTEGER)")
    conn.execute("INSERT INTO matches VALUES ('NA1_7001', 0)")
    conn.commit()
    conn.close()
    assert vr.RewindResultLookup(db)("7001") is False


def test_finite_helpers_agree_with_math():
    assert vr._epoch(NAN) is None
    assert math.isclose(vr._epoch(5), 5.0)
