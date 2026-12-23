"""Stage, level, starting gold and verdict of a recorded TFT round (TFT-2, s205).

A game recorded from the client's files had only `hp_start` per round, so the
review page showed "-" for the gold of every round. The files do not carry the
rest; the screen reader does, and the verdict needs the HP of two rounds in a row
and the client's own victory cue. A field that nothing measured has to stay null.
"""
from __future__ import annotations

import csv
import json

import pytest

from tests._tft_round_replay import LOCAL_ID, LOCAL_ROW, T0, Game, Step, _doc, _log_line
from tests.test_tft_ocr_read_memory_rm2244 import QA_ROOT
from tests.test_tft_round_recorder_rm2241 import Rig
from tft.hud import publish as hud_mod
from tft.rounds import store as st
from tft.sources import round_facts as rf

IDS = [LOCAL_ID if i == LOCAL_ROW else 800_000 + i for i in range(8)]
FULL = [100] * 8
# The HP of all eight as each combat starts; row 2 is the local player. 2-4 is a
# carousel and has no rewrite; 2-7 is a PvE round, so nobody falls in it.
GAME = [
    ("2-2", 100, FULL),
    ("2-3", 180, [95, 100, 94, 100, 93, 100, 92, 100]),  # lost 2-2
    ("2-5", 295, [90, 100, 94, 95, 93, 95, 87, 100]),  # won 2-3
    ("2-6", 375, [90, 92, 94, 90, 93, 90, 80, 100]),  # won 2-5
    ("2-7", 455, [90, 92, 85, 90, 85, 85, 80, 90]),  # lost 2-6
    ("3-1", 515, [90, 92, 85, 90, 85, 85, 80, 90]),
]
WANT = ["loss", "win", "win", "loss", "pve_win", None]
FACTS = ("label", "stage", "round", "level", "gold_start", "hp_end", "verdict")
CUE = ("TFT: [Client] TFTAudioEventSubsystem: Trigger[Audio.Event.VO.Army.Round.UnitCombatVictory] "
       "Actor[TFTCharacter_7 {DA_18_Yorick}] Plays Event[A_VO_Yorick] with Interrupt Channel [AC_VO_Unit]")


def _game(rows=GAME, core="TFTSet18") -> Game:
    game = Game(T0)
    for seq, (_label, length, hp) in enumerate(rows, 1):
        doc = _doc(5_000_000_801, length, hp, [], IDS)
        doc["statsBlock"]["setCoreName"] = core
        game.steps.append(Step(length, doc, seq))
        game.log.append((length + 40, "CombatDeparture"))
    return game


def _log(game, until, won):
    """The client's log at game clock ``until``: every combat's end, and a cue before it if won."""
    lines = []
    for step, (at, phase) in zip(game.steps, game.log, strict=True):
        end = _log_line(game.zero + at, phase)
        cue = _log_line(game.zero + at - 10, phase).split("TFT: ")[0] + CUE + "\r\n"
        lines += [(at - 10, cue)] * (step.round_seq in won) + [(at, end)]
    return "".join(line for at, line in lines if at <= until).encode("ascii")


def _screen(rows=GAME, every=2.5):
    """What the reader saw: (game clock, values), the label turning 45 s after a combat start."""
    out, t, end = [], 40.0, rows[-1][1] + 20
    while t < end:
        n = next((i for i, row in enumerate(rows) if t < row[1] + 45), len(rows) - 1)
        turned = 0 if n == 0 else rows[n - 1][1] + 45
        if n and t < turned:
            n -= 1
        label = rows[n][0]
        if n == 0 and t < 60:
            label = "2-1"
        spent = t - max(turned, 60) > 10
        out.append((t, {"stage": label, "level": 4 + n // 2, "gold": 10 * (n + 1) - 7 * spent,
                        "hp": rows[n][2][LOCAL_ROW]}))
        t += every
    return out


@pytest.fixture
def rig(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    r.hud = hud_mod.HudPublisher(lambda: r.now, lambda: r.now)
    monkeypatch.setattr(hud_mod, "HUD", r.hud)
    monkeypatch.setattr(rf, "HUD", r.hud)
    r.token = r.hud.open_session()
    r.start()
    yield r
    if r.rec is not None:
        r.stop()


def _play(rig, game, screen, src="ocr", after_step=lambda: None, won=(2, 3, 5)):
    """Play the reads and the rewrites in time order; the recorder looks as it does live."""
    todo = [(t, None, values) for t, values in screen]
    todo += [(step.length, step, None) for step in game.steps]
    for t, step, values in sorted(todo, key=lambda x: x[0]):
        rig.now = game.zero + t
        if step is not None:
            rig.show(game, step, _log(game, step.length + 4, won))
            after_step()
        else:
            rig.hud.publish(rig.token, src, values,
                            hud_mod.ReadInfo(rig.now, conf=dict.fromkeys(values, 0.97)))
            rig.rec._pass()


def _stored(rig):
    (doc,) = rig.matches()
    return doc["rounds"]


def _column(rounds, name):
    return [r[name] for r in rounds]


def test_a_recorded_game_has_its_stage_level_gold_and_verdict(rig):
    _play(rig, _game(), _screen())
    rig.stop()
    rounds = _stored(rig)
    assert _column(rounds, "label") == [row[0] for row in GAME]
    assert [(r["stage"], r["round"]) for r in rounds] == [(2, 2), (2, 3), (2, 5), (2, 6), (2, 7), (3, 1)]
    assert _column(rounds, "level") == [4, 4, 5, 5, 6, 6]
    assert _column(rounds, "gold_start") == [10, 20, 30, 40, 50, 60]
    assert _column(rounds, "hp_end") == [94, 94, 94, 85, 85, None]
    assert _column(rounds, "verdict") == WANT


def test_every_value_says_where_it_came_from(rig):
    _play(rig, _game(), _screen())
    rig.stop()
    for r in _stored(rig):
        for name in ("stage", "round", "level", "gold_start"):
            assert (r[name + "_src"], r[name + "_conf"]) == ("ocr", 0.97)
        assert r["hp_end_src"] == ("absent" if r["hp_end"] is None else "ocr")
        assert r["verdict_src"] == ("derived" if r["verdict"] else "absent")


def test_without_a_screen_reader_nothing_is_made_up(rig):
    _play(rig, _game(), [])
    rig.stop()
    rounds = _stored(rig)
    assert [r["hp_start"] for r in rounds] == [row[2][LOCAL_ROW] for row in GAME]
    for name in FACTS[:-1]:
        assert _column(rounds, name) == [None] * len(GAME)
    # the round's kind is not known, so neither is the kind of its win
    assert _column(rounds, "verdict") == [None] * len(GAME)


def test_an_event_feed_value_is_not_stored_as_a_screen_read(rig):
    _play(rig, _game(), _screen(), src="gep")
    rig.stop()
    assert _column(_stored(rig), "gold_start") == [None] * len(GAME)


def test_a_restart_in_every_round_keeps_what_was_stored(rig):
    def restart():
        rig.stop()
        rig.start()

    _play(rig, _game(), _screen(), after_step=restart)
    rig.stop()
    rounds = _stored(rig)
    assert _column(rounds, "gold_start") == [10, 20, 30, 40, 50, 60]
    assert _column(rounds, "verdict") == WANT


def test_a_stored_value_is_never_replaced(rig):
    game = _game()
    rig.show(game, game.steps[0])
    mid = rig.rec._ingest.match_id
    assert rig.rec._store.upsert_round(mid, 1, gold_start=st.Env(33, 1.0, "manual_label"))
    _play(rig, Game(T0, game.steps[1:], game.log[1:]), _screen())
    rig.stop()
    first = _stored(rig)[0]
    assert (first["gold_start"], first["gold_start_src"], first["level"]) == (33, "manual_label", 4)


def test_a_missed_rewrite_leaves_the_verdict_open(rig):
    game = _game([GAME[0], ("2-6", 375, GAME[3][2]), *GAME[4:]])
    _play(rig, game, _screen())
    rig.stop()
    assert _column(_stored(rig), "verdict") == [None, None, "pve_win", None]


def test_without_the_victory_cue_four_of_eight_who_fell_still_tell_a_win(rig):
    """Four fell in 2-3 and in 2-5. A fight with monsters has no such count, so 2-7 stays open."""
    _play(rig, _game(), _screen(), won=())
    rig.stop()
    assert _column(_stored(rig), "verdict") == ["loss", "win", "win", "loss", None, None]


def test_a_set_without_a_known_schedule_gets_no_verdict(rig):
    _play(rig, _game(core="TFTSet99"), _screen())
    rig.stop()
    rounds = _stored(rig)
    assert _column(rounds, "label") == [row[0] for row in GAME]
    assert _column(rounds, "verdict") == [None] * len(GAME)


# ---------------------------------------------------------------- what the screen says


def _reads(*rows):
    return [hud_mod.ScreenRead(T0 + t, values, {}) for t, values in rows]


def _facts(reads, combat=60):
    return {k: v if isinstance(v, str) else v.value
            for k, v in rf.screen_fields(T0 + combat, reads).items()}


def _steady(label, start, stop, **more):
    return [(t, {"stage": label, **more}) for t in range(start, stop, 3)]


def test_one_misread_stage_among_many_changes_nothing():
    rows = [*_steady("3-1", 10, 30, gold=50, level=5), *_steady("3-2", 30, 66, gold=60, level=5)]
    rows[12] = (rows[12][0], {"stage": "5-2", "gold": 9, "level": 5})
    assert _facts(_reads(*rows)) == {"label": "3-2", "stage": 3, "round": 2, "level": 5,
                                     "gold_start": 60}


@pytest.mark.parametrize("rows", [
    [], [(58, {"stage": "3-2", "gold": 60, "level": 5})],
    [(55, {"stage": "3-2"}), (58, {"stage": "5-2"})],
    [*_steady("3-2", 20, 38, gold=60)],
], ids=["no read", "a single read", "two that differ", "the screen left before the combat"])
def test_a_stage_nobody_can_vouch_for_is_not_stored(rows):
    assert _facts(_reads(*rows)) == {}


def test_gold_hidden_behind_the_augment_choice_is_not_the_starting_gold():
    rows = [*_steady("3-1", 10, 30, gold=50), *_steady("3-2", 30, 39),
            *_steady("3-2", 39, 66, gold=68)]
    assert "gold_start" not in _facts(_reads(*rows))


def test_gold_first_seen_when_the_reader_came_late_is_not_the_starting_gold():
    assert "gold_start" not in _facts(_reads(*_steady("3-2", 40, 66, gold=41)))
    late = [*_steady("3-1", 1, 14, gold=50), *_steady("3-2", 40, 66, gold=41)]
    assert "gold_start" not in _facts(_reads(*late))


def test_the_level_is_the_one_the_combat_was_fought_at():
    rows = [*_steady("3-1", 10, 30, level=5), *_steady("3-2", 30, 45, level=5),
            *_steady("3-2", 45, 60, level=6), *_steady("3-2", 63, 69, level=7)]
    assert _facts(_reads(*rows))["level"] == 6


def test_a_level_read_once_is_not_believed():
    rows = [*_steady("3-1", 10, 30, level=5), *_steady("3-2", 30, 57, level=5),
            (59, {"stage": "3-2", "level": 8}), *_steady("3-2", 62, 69, level=5)]
    assert "level" not in _facts(_reads(*rows))


def _round(seq, hp, label=None, **more):
    rows = [{"player_key": f"p{i}", "hp": h, "alive": None if h is None else int(h > 0)}
            for i, h in enumerate(hp)]
    return {"round_seq": seq, "players": rows, "hp_start": hp[0], "label": label, "capture": "complete",
            "combat_ts": None, "verdict": None, "stage": None, "round": None, "level": None,
            "gold_start": None, **more}


def _verdict(label, before, after, *, cue=None, ended=30, out=(), **more):
    """The verdict of round 7, begun at T0; ``cue`` and ``ended`` are seconds into it."""
    doc = {"match": {"set_id": 18},
           "players": [{"player_key": f"p{i}", "is_local": int(i == 0),
                        "eliminated_round_seq": 7 if i in out else None} for i in range(len(before))]}
    following = None if after is None else _round(8, after)
    events = [{"kind": "victory_vo", "ts": T0 + cue, "payload": {}}] if cue is not None else []
    if ended is not None:
        events.append({"kind": "phase", "ts": T0 + ended, "payload": {"phase": "CombatDeparture"}})
    return rf.verdict(_round(7, before, label, events=events, combat_ts=T0, **more), following, doc)


EVEN, ODD = [50] * 8, [50] * 7 + [0]


def _hit(lobby, *who, unknown=()):
    """``lobby`` with 10 HP less for each of ``who``."""
    return [None if i in unknown else hp - 10 * (i in who) for i, hp in enumerate(lobby)]


@pytest.mark.parametrize(("before", "after", "cue", "want"), [
    (EVEN, _hit(EVEN, 1, 2, 3, 4), None, "win"),
    (EVEN, _hit(EVEN, 1, 2, 3), None, None),  # somebody lost for free: we may have
    (EVEN, _hit(EVEN, 1, 2, 3, 4, 5), None, None),  # a draw somewhere
    (EVEN, _hit(EVEN, 1, 2, 3), 25, "win"),
    (EVEN, _hit(EVEN, 1, 2, 3, 4, 5), 25, "win"),
    (EVEN, EVEN, None, None),
    (EVEN, _hit(EVEN, 0, 1, 2, 3), None, "loss"),
    (EVEN, _hit(EVEN, 0, 1, 2), None, "loss"),
    (EVEN, _hit(EVEN, 0, 1, 2, 3, 4), None, None),  # a draw somewhere, perhaps ours
    # seven left: three pairs, and one player against a ghost who may lose too
    (ODD, _hit(ODD, 1, 2, 3, 4), None, "win"),
    (ODD, _hit(ODD, 1, 2, 3), None, None),
    (ODD, _hit(ODD, 0, 1, 2), None, "loss"),
    (ODD, _hit(ODD, 0, 1, 2, 3), None, None),
    # the cue and our lost HP contradict each other
    (EVEN, _hit(EVEN, 0, 1, 2, 3), 25, None),
    (ODD, _hit(ODD, 0, 1, 2), 25, None),
    # two left
    ([50, 50, 0], [40, 50, 0], None, "loss"),
    ([50, 50, 0], [50, 40, 0], None, "win"),
    ([50, 50, 0], [40, 40, 0], None, None),
    ([50, 50, 0], [50, 50, 0], None, None),
    # an HP that could not be read is not a kept one, before or after the combat
    (EVEN, _hit(EVEN, 0, 1, 2, 3, unknown=[7]), None, None),
    (EVEN, _hit(EVEN, 1, 2, 3, 4, unknown=[7]), None, None),
    (_hit(EVEN, unknown=[7]), _hit(EVEN, 0, 1, 2, 3), None, None),
    (_hit(EVEN, unknown=[7]), _hit(EVEN, 1, 2, 3, 4), None, None),
    (EVEN, _hit(EVEN, 1, 2, 3, unknown=[7]), 25, "win"),  # the cue needs no count
    (_hit(EVEN, unknown=[0]), EVEN, 25, None),  # but our own HP has to be known
    (EVEN, _hit(EVEN, unknown=[0]), 25, None),
    ([50, *EVEN[1:]], [55, *EVEN[1:]], 25, None),  # healed: the HP says nothing
])
def test_the_verdict_of_a_fight_between_players(before, after, cue, want):
    assert _verdict("3-1", before, after, cue=cue) == want


def test_a_draw_beside_a_loss_that_costs_nothing_is_accepted_as_a_wrong_answer():
    """Both in one round look like four normal fights. round_facts.py says what reverses this."""
    # we draw with p1, p2 loses to p3 and keeps his HP: "loss"
    assert _verdict("3-1", EVEN, _hit(EVEN, 0, 1, 5, 7)) == "loss"
    # we lose to p1 and keep our HP, p2 draws with p3: "win"
    assert _verdict("3-1", EVEN, _hit(EVEN, 2, 3, 5, 7)) == "win"


def test_a_player_who_went_out_in_the_round_fought_and_fell():
    """The file marks him as out in the very round he lost."""
    before = [50, 0, 50, 50, 50, 50, 50, 50]
    assert _verdict("5-1", before, _hit(before, 2, 3, 4), out=[1]) == "win"
    assert _verdict("5-1", before, _hit(before, 0, 3, 4), out=[1]) == "loss"
    assert _verdict("5-1", before, _hit(before, 2, 3, 4)) is None, "out before: 3 of 7 fell"


@pytest.mark.parametrize(("label", "after", "cue", "want"), [
    ("3-7", _hit(EVEN, 0), None, "pve_loss"),  # monsters: a draw is a loss
    ("3-7", EVEN, 12, "pve_win"),
    ("3-7", EVEN, None, None),
    (None, EVEN, 12, None),  # a win, of a round whose kind is not known
    ("2-4", EVEN, 12, None),  # a carousel
])
def test_the_verdict_of_a_round_that_is_no_fight_between_players(label, after, cue, want):
    assert _verdict(label, EVEN, after, cue=cue) == want


@pytest.mark.parametrize(("cue", "ended", "want"), [
    (25, 30, "win"), (63, 30, None), (25, None, None), (-5, 30, None)],
    ids=["in the combat", "in the next, unrecorded one", "no end in the log", "before it"])
def test_the_cue_has_to_be_of_this_combat(cue, ended, want):
    assert _verdict("3-1", EVEN, EVEN, cue=cue, ended=ended) == want


def test_the_round_that_ends_the_game():
    assert _verdict("6-1", [0, 20, 30], None) is None  # a loss or a draw
    assert _verdict("6-7", [0, 20, 30], None) == "pve_loss"
    assert _verdict("6-1", [12, 0, 0], None, cue=20) == "win"
    assert _verdict("6-1", [12, 0, 0], None) is None
    assert _verdict("6-1", [12, 0, 30], None, cue=20) is None
    assert _verdict(None, [0, 20, 30], None) is None
    assert _verdict("6-1", [12, 0, 0], None, cue=20, capture="partial") is None


# -- the HP a round left the player with


def _hp_end(*rows, label="3-1", after=81, until=100, capture="complete"):
    """The hp_end of a round begun at T0, with the next recorded combat ``until`` s later."""
    more = {"events": [], "hp_end": None}
    rounds = [_round(7, [87, 50], label, combat_ts=T0, capture=capture, **more),
              _round(8, [after, 50], combat_ts=T0 + until, **more)]
    doc = {"match": {"set_id": 18}, "rounds": rounds,
           "players": [{"player_key": f"p{i}", "is_local": int(i == 0),
                        "eliminated_round_seq": None} for i in range(2)]}
    got = rf.missing_fields(doc, _reads(*rows), T0 + 500).get(7, {}).get("hp_end")
    return got and (got.value, got.src)


COMBAT = [(t, {"stage": "3-1", "hp": 87}) for t in range(2, 40, 3)]
AFTER = [(t, {"stage": "3-2", "hp": 81}) for t in range(41, 100, 3)]


def test_the_hp_after_a_round_is_what_the_next_planning_shows():
    assert _hp_end(*COMBAT, *AFTER) == (81, "ocr")
    assert _hp_end(*COMBAT) is None, "the combat still runs"
    assert _hp_end(*COMBAT, AFTER[0]) is None, "one read can be a misread"
    assert _hp_end(*COMBAT, (41, {"stage": "3-2", "hp": 31}), *AFTER[1:]) == (81, "ocr")
    assert _hp_end(*COMBAT, *[(t, {"stage": "3-2"}) for t in range(41, 100, 3)]) is None
    assert _hp_end(*COMBAT, *[(t + 70, v) for t, v in AFTER]) is None, "after the next combat began"
    assert _hp_end(*COMBAT, *[(t, {"stage": "3-2", "hp": 0}) for t in (41, 44)], after=0) is None


def test_old_hp_under_the_new_label_is_not_the_hp_after_the_round():
    old = [(t, {"stage": "3-2", "hp": 87}) for t in (41, 44)]
    assert _hp_end(*COMBAT, *old) is None
    assert _hp_end(*COMBAT, *old, AFTER[2]) is None
    assert _hp_end(*COMBAT, *old, *AFTER[2:]) == (81, "ocr")


def test_a_missed_combat_start_leaves_the_hp_after_the_round_open():
    """3-2 was fought unseen, so the next HP on record is the one 3-3 began with."""
    late = [(t, {"stage": "3-3", "hp": 70}) for t in range(95, 130, 3)]
    assert _hp_end(*COMBAT, *late, after=70, until=135) == (70, "ocr"), "the control: nothing missed"
    assert _hp_end(*COMBAT, *late, after=70, until=135, capture="partial") is None


# ---------------------------------------------------------------- recorded games


@pytest.mark.parametrize("run", ["20261025-153652", "20261025-162857"])
def test_the_reads_of_a_recorded_game_agree_with_its_labelled_frames(run):
    """The reader's own log of a real game, against labels read off its frames by hand."""
    folder = QA_ROOT / run
    if not (folder / "ocr_reads.jsonl").is_file():
        pytest.skip("local s136 recording absent (gitignored)")
    names = {"stage_round": "stage", "level": "level", "gold": "gold"}
    rows = [json.loads(line) for line in (folder / "ocr_reads.jsonl").read_text("utf-8").splitlines()[1:]]
    reads = [hud_mod.ScreenRead(r["ts"], {names[k]: v for k, v in r["read"].items() if k in names}, {})
             for r in rows]
    writes, lobby = {}, []  # game clock of a rewrite -> (seen, written); (seen, players alive)
    for line in (folder / "events.jsonl").read_text("utf-8").splitlines():
        event = json.loads(line)
        if event.get("field") == "tft_as_of":
            as_of = json.loads(event["new"])
            writes.setdefault(as_of["game_s"], (event["t"], event["t"] - as_of["age_s"]))
        elif event.get("field") == "tft_players":
            lobby.append((event["t"], sum((p["health"] or 0) > 0 for p in json.loads(event["new"]))))
    starts, seen = [], sorted(writes.values())
    left = 8
    for (_, ts), until in zip(seen, [t for t, _ in seen[1:]] + [float("inf")], strict=True):
        alive = next((n for t, n in reversed(lobby) if t < until - 1), left)
        if alive == left:  # an elimination has a rewrite of its own, late in the combat
            starts.append(ts)
        left = alive
    text = (folder / "hud_labels_s136_t16.csv").read_text("utf-8").splitlines()
    frames = list(csv.DictReader(line for line in text if line[:1] != "#"))
    found = {ts: rf.screen_fields(ts, reads) for ts in starts}
    checked = 0
    for ts, got in found.items():
        for frame in frames:
            late = float(frame["frame_ts"]) - ts
            if got and frame["stage"] and 0 <= late < 18:
                checked += 1
                assert frame["stage"] == got["label"], frame["file"]
                if frame["level"] and late < 3:  # XP can be bought in the combat
                    assert int(frame["level"]) == got["level"].value, frame["file"]
    assert checked >= 20
    assert sum("gold_start" in got for got in found.values()) >= 20
