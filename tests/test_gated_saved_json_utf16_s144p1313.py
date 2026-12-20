"""S144-P-1313: the last gated tools that refused a PowerShell 5.1 redirect.

The recipes save ``/api/state`` or the relay capture with ``>``, which Windows
PowerShell 5.1 writes as UTF-16 LE with a BOM. The G2-36, G2-39 and G2-42
graders refused such a file. The G5-11 and G5-05 read-backs were worse: they
read it as no capture at all and never said so.

Contract: a BOM-marked file reads exactly as its plain UTF-8 twin, and a file
that cannot be read is named, never graded.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_gated_g5_focus_layout import CHAMPS, DUO_GROUPS, DUO_LC, _cs, _fb, _lc, _row
from tools import (
    gated_g5_focus_layout as g511,
    gated_g236_loadout_push as g236,
    gated_g239_wave_clock as g239,
    gated_g242_zoi_check as g242,
    gated_g505_mode_mods as g505,
)

# The name is not ASCII, so a wrong decode cannot pass for the right one.
STATE = {"mode_key": "sr", "lcu": {"phase": "InProgress", "note": "caf\u00e9"},
         "liveclient": {"game_time_s": 120.0, "minion_events": [{"at_s": 65.0}]}}
VISION = {"game_mode": "CLASSIC", "enemies": {
    "Ahri": {"is_dead": False, "missing_for_s": 12.0}}}
PUSH = ("2026-01-02 18:00:00,000 INFO   [cmd] apply_item_set -> "
        "{'ok': True, 'set_uid': 'RC-ahri-1', 'title': 't'}\n")

ENCODINGS = {
    "utf16-le": lambda t: b"\xff\xfe" + t.encode("utf-16-le"),
    "utf16-be": lambda t: b"\xfe\xff" + t.encode("utf-16-be"),
    "utf8-bom": lambda t: b"\xef\xbb\xbf" + t.encode("utf-8"),
}
DAMAGED = {
    "bad-byte": (b'{"a": "\xff"}', "UnicodeDecodeError"),
    "utf16-cut-mid-unit": (b"\xff\xfe" + "{}".encode("utf-16-le")[:-1], "UnicodeDecodeError"),
    "not-json": (b"not json", "JSONDecodeError"),
    "too-deep": (b"[" * 200_000, "RecursionError"),
    "missing": (None, "FileNotFoundError"),
}


@pytest.fixture(autouse=True)
def _synthetic_champions(monkeypatch):
    for tool in (g511, g505):
        monkeypatch.setattr(tool, "load_champions", lambda _root: CHAMPS)


def _plain(text: str) -> bytes:
    return text.encode("utf-8")


def _text(doc: object) -> str:
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\r\n"


def _write(path: Path, body: bytes | None) -> str:
    path.unlink(missing_ok=True)
    if body is not None:
        path.write_bytes(body)
    return str(path)


def _g511(tmp_path: Path, cs: bytes | None, lc: bytes | None, *extra: str) -> int:
    shadow = tmp_path / g511.SHADOW_REL
    shadow.parent.mkdir(parents=True, exist_ok=True)
    shadow.write_text(json.dumps(_row(fb=_fb())) + "\n", encoding="utf-8")
    return g511.main(["--data-root", str(tmp_path), "--since", "2026-10-27T08:00:00-05:00",
                      "--cs", _write(tmp_path / "cs.json", cs),
                      "--lc", _write(tmp_path / "lc.json", lc), *extra])


def _g236_log(tmp_path: Path, before: bytes | None, after: bytes | None) -> int:
    log = tmp_path / "agent.log"
    log.write_text(PUSH, encoding="utf-8")
    return g236.main(["log", str(log), "--before-state", _write(tmp_path / "s1.json", before),
                      "--after-state", _write(tmp_path / "s2.json", after), "--json"])


# tool -> (run it on the encoded text, the exit code of the plain UTF-8 twin)
def _run_g511(tmp_path, enc):
    return _g511(tmp_path, enc(_text(_cs(DUO_GROUPS))), enc(_text(_lc(DUO_LC))), "--json")


def _run_g505(tmp_path, enc):
    doc = _lc(DUO_LC)
    for row in (doc["data"]["activePlayer"], doc["data"]["allPlayers"][0]):
        row["riotId"] = "Synthetic"
    return g505.main(["stat", "--lc", _write(tmp_path / "lc.json", enc(_text(doc))), "--json"])


def _run_state(tool):
    return lambda tmp_path, enc: tool.main(
        ["state", _write(tmp_path / "st.json", enc(_text(STATE))), "--json"])


def _run_fog(tmp_path, enc):
    return g242.main(["fog", _write(tmp_path / "vs.json", enc(_text(VISION))), "--json"])


TOOLS = {
    "g511": (_run_g511, 0),
    "g505": (_run_g505, 1),  # level 3 is under MIN_LEVEL: graded, not refused
    "g236": (_run_state(g236), 0),
    "g239": (_run_state(g239), 0),
    "g242-state": (_run_state(g242), 3),  # an SR game with no zoi key
    "g242-fog": (_run_fog, 0),
}


@pytest.mark.parametrize("enc", sorted(ENCODINGS))
@pytest.mark.parametrize("tool", sorted(TOOLS))
def test_a_bom_file_reads_as_its_utf8_twin(tool, enc, tmp_path, capsys):
    run, want = TOOLS[tool]

    def result(encode) -> tuple[int, str, str]:
        code = run(tmp_path, encode)
        out = capsys.readouterr()
        return code, out.out, out.err

    twin = result(_plain)
    assert twin[0] == want and not twin[2], "the UTF-8 twin must be graded, or equality proves nothing"
    if tool == "g505":
        assert json.loads(twin[1])["why"] == "level under 6"
    if tool == "g242-state":
        assert json.loads(twin[1])["in_game_sr"] == 1
    assert result(ENCODINGS[enc]) == twin


def test_g236_log_reads_both_utf16_state_files(tmp_path, capsys):
    enc = ENCODINGS["utf16-le"]
    # The window is now, so the synthetic 2026-01-02 push line is outside it:
    # NO_PUSH proves both states graded IN_GAME (else NOT_MID_GAME or exit 2).
    assert _g236_log(tmp_path, enc(_text(STATE)), enc(_text(STATE))) == 3
    got = json.loads(capsys.readouterr().out)
    assert (got["verdict"], got["before"], got["after"]) == ("NO_PUSH", "IN_GAME", "IN_GAME")


@pytest.mark.parametrize("damage", sorted(DAMAGED))
@pytest.mark.parametrize("side", ["cs", "lc"])
def test_g511_names_an_unreadable_capture(side, damage, tmp_path, capsys):
    body, name = DAMAGED[damage]
    good = {"cs": _plain(_text(_cs(DUO_GROUPS))), "lc": _plain(_text(_lc(DUO_LC)))}
    good[side] = body
    assert _g511(tmp_path, good["cs"], good["lc"]) == 1
    out = capsys.readouterr().out
    assert "G5-11 focus-board layout: INCOMPLETE" in out
    assert f"- unreadable: --{side} {name}\n" in out
    assert _g511(tmp_path, good["cs"], good["lc"], "--json") == 1
    assert json.loads(capsys.readouterr().out)["unreadable"] == {side: name}


def test_g511_says_nothing_about_a_capture_that_was_not_given(tmp_path, capsys):
    assert g511.main(["--data-root", str(tmp_path), "--since", "2026-10-27T08:00:00-05:00"]) == 1
    assert "unreadable" not in capsys.readouterr().out
    assert g511.load_json(None) is None


@pytest.mark.parametrize("damage", sorted(DAMAGED))
def test_g505_names_an_unreadable_capture(damage, tmp_path, capsys):
    body, name = DAMAGED[damage]
    assert g505.main(["stat", "--lc", _write(tmp_path / "lc.json", body)]) == 1
    assert capsys.readouterr().out.startswith(
        f"G5-05 stat: INCOMPLETE (NO_RESULT) --lc unreadable: {name}\n")


@pytest.mark.parametrize("damage", sorted(DAMAGED))
@pytest.mark.parametrize("side", ["s1.json", "s2.json"])
def test_g236_names_the_unreadable_state_file(side, damage, tmp_path, capsys):
    body, name = DAMAGED[damage]
    good = _plain(_text(STATE))
    pair = (body, good) if side == "s1.json" else (good, body)
    assert _g236_log(tmp_path, *pair) == 2
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", f"unreadable input: {side}: {name}\n")


@pytest.mark.parametrize("damage", sorted(DAMAGED))
@pytest.mark.parametrize("cmd", ["state", "fog"])
def test_g242_names_the_unreadable_file_of_several(cmd, damage, tmp_path, capsys):
    body, name = DAMAGED[damage]
    good = _write(tmp_path / "one.json", _plain(_text(STATE)))
    assert g242.main([cmd, good, _write(tmp_path / "two.json", body)]) == 2
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", f"unreadable input: {name} (file 2 of 2)\n")


@pytest.mark.parametrize("damage", sorted(DAMAGED))
def test_g239_names_the_failure_of_its_one_file(damage, tmp_path, capsys):
    body, name = DAMAGED[damage]
    assert g239.main(["state", _write(tmp_path / "st.json", body)]) == 2
    assert capsys.readouterr().err == f"unreadable input: {name}\n"
