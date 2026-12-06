# arch: lane-8 true-audit regressions for GET /api/loop-monitor | section=tests | frozen=no
"""Lane 8 deep audit of ``dashboard/routes_loop_monitor.py`` (s144 cycle 304).

Selected by risk criterion 1 (it parses a transcript JSONL RC does not author
and serves it on :8888) and criterion 4 (load-bearing, only behaviour tests).
Recorded expectation before reading: junk-line fragility and a secret reaching
the served ``target`` hint. Both were measured true, plus four more.

Every finding below was red against HEAD before the fix:

* S144-T-790 - one non-dict JSONL line (``[1]``, ``5``, ``"x"``) or one deeply
  nested line made the WHOLE endpoint raise (AttributeError / RecursionError),
  so a module whose docstring says "fail-soft" served a 500 instead of the
  other calls.
* S144-T-791 - an unhashable or non-text tool ``name`` / ``id`` /
  ``tool_use_id`` raised TypeError (set membership / dict key); a text
  ``is_error`` such as ``"false"`` counted as an error.
* S144-T-792 - a naive timestamp out of the platform's local-time range
  (year 1, year 9999) raised OSError out of ``_parse_ts`` on Windows.
* S144-T-793 - a non-finite ``durationMs`` (``1e400`` parses to inf) went out
  as a bare ``Infinity`` token, which a browser's JSON.parse rejects, so the
  page showed "(endpoint down)"; a bool ``durationMs`` counted as 1 ms.
* S144-T-794 - ``ops/loop/config.json`` that is not an object, or a
  ``session_jsonl`` that is not text, raised; a transcript that vanished
  between the glob and its stat made the newest-file pick return None, so the
  page showed no session although others were there.
* S144-T-795 - the ``target`` hint served the first 80 characters of every
  command / prompt verbatim, so an ``x-api-key`` header or an ``sk-ant-`` /
  ``RGAPI-`` key typed into a shell command reached every :8888 client.
  Redaction runs on the untruncated head, so a cut never leaves a key prefix.
* S144-T-796 - ``recent_n=0`` returned EVERY call (``calls[-0:]``).
* S144-T-797 - the "tail cap so a multi-hour session JSONL never blows
  memory" claim was false: the whole file was read on every 4 s poll and the
  8000-line deque bounds lines, not bytes. Reading is now bounded by
  ``MAX_TAIL_BYTES`` (a partial first line is dropped, a whole one is kept).
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from dashboard import routes_loop_monitor as mod

T00 = "2026-06-20T10:00:00.000Z"
T05 = "2026-06-20T10:00:05.000Z"
T10 = "2026-06-20T10:00:10.000Z"
T15 = "2026-06-20T10:00:15.000Z"

# Fake credentials built by concatenation so no key-shaped literal is
# committed (the pre-push credential scan reads every line).
FAKE_ANT = "sk-" + "ant-" + "api03-" + "Q" * 40
FAKE_RIOT = "RGAPI-" + "0" * 8 + "-" + "1" * 4 + "-" + "2" * 12


def _line(ts, blocks, tur=None) -> str:
    ev = {"timestamp": ts, "type": "x", "message": {"content": blocks}}
    if tur is not None:
        ev["toolUseResult"] = tur
    return json.dumps(ev)


def _use(tid, name="Read", inp=None) -> dict:
    return {"type": "tool_use", "id": tid, "name": name,
            "input": inp if inp is not None else {"file_path": "a.py"}}


def _result(tid, is_error=False) -> dict:
    return {"type": "tool_result", "tool_use_id": tid, "is_error": is_error}


def _good_pair() -> list[str]:
    return [_line(T00, [_use("ok1")]), _line(T05, [_result("ok1")])]


def _write(tmp_path, lines, name="sess.jsonl") -> Path:
    p = tmp_path / name
    p.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    return p


def _strict_json(raw: bytes):
    """Parse like a browser: a bare NaN / Infinity token is an error."""
    def _reject(tok):
        raise ValueError(f"non-JSON constant {tok}")
    return json.loads(raw.decode("utf-8"), parse_constant=_reject)


class _FakeHandler:
    def __init__(self):
        self.sent = None

    def _send(self, status, body, ctype):
        self.sent = (status, body, ctype)


def _serve(monkeypatch, sp):
    monkeypatch.setattr(mod, "_active_session_path", lambda: sp)
    h = _FakeHandler()
    mod._serve_loop_monitor(h)
    assert h.sent is not None
    return h.sent


# --------------------------------------------------------------- S144-T-790
@pytest.mark.parametrize("junk", ["[1, 2]", "5", '"text"', "null", "true",
                                  "[" * 50000 + "]" * 50000])
def test_a_non_object_or_deep_line_is_skipped_not_fatal(tmp_path, junk):
    sp = _write(tmp_path, [junk, *_good_pair()])
    out = mod.build_loop_timeline(sp, now_ts=0.0)
    assert out["tool_count"] == 1
    assert out["recent"][0]["target"] == "a.py"


def test_a_junk_line_does_not_500_the_route(tmp_path, monkeypatch):
    sp = _write(tmp_path, ["[1]", *_good_pair()])
    status, raw, _ = _serve(monkeypatch, sp)
    assert status == 200
    assert _strict_json(raw)["tool_count"] == 1


@pytest.mark.parametrize("message", [[1], "m", 5, None])
def test_a_non_object_message_is_skipped(tmp_path, message):
    bad = json.dumps({"timestamp": T00, "message": message})
    out = mod.build_loop_timeline(_write(tmp_path, [bad, *_good_pair()]))
    assert out["tool_count"] == 1


# --------------------------------------------------------------- S144-T-791
@pytest.mark.parametrize("name", [["Bash"], {"n": 1}, 7, True])
def test_a_non_text_tool_name_buckets_as_unknown(tmp_path, name):
    sp = _write(tmp_path, [
        _line(T00, [{"type": "tool_use", "id": "x1", "name": name,
                     "input": {"command": "pytest"}}]),
        _line(T05, [_result("x1")]),
        *_good_pair(),
    ])
    out = mod.build_loop_timeline(sp)
    assert out["tool_count"] == 2
    names = sorted(c["name"] for c in out["recent"])
    assert names == ["?", "Read"]
    json.dumps(out, allow_nan=False)


@pytest.mark.parametrize("tid", [{"x": 1}, [1], 5, True, ""])
def test_a_non_text_tool_use_id_is_skipped(tmp_path, tid):
    sp = _write(tmp_path, [
        _line(T00, [{"type": "tool_use", "id": tid, "name": "Read",
                     "input": {}}]),
        *_good_pair(),
    ])
    out = mod.build_loop_timeline(sp)
    assert out["tool_count"] == 1


@pytest.mark.parametrize("tid", [{"x": 1}, [1], 5, True])
def test_a_non_text_tool_result_id_is_skipped(tmp_path, tid):
    sp = _write(tmp_path, [
        _line(T00, [_use("u1")]),
        _line(T05, [{"type": "tool_result", "tool_use_id": tid}]),
    ])
    out = mod.build_loop_timeline(sp, now_ts=0.0)
    assert out["tool_count"] == 1
    assert out["inflight"] and out["inflight"][0]["sig"] == "Read"


@pytest.mark.parametrize("flag,expected", [
    (True, True), (False, False), ("false", False), ("true", False),
    (1, False), (None, False)])
def test_only_the_bool_true_marks_an_error(tmp_path, flag, expected):
    sp = _write(tmp_path, [
        _line(T00, [_use("u1")]),
        _line(T05, [{"type": "tool_result", "tool_use_id": "u1",
                     "is_error": flag}]),
    ])
    out = mod.build_loop_timeline(sp)
    assert out["recent"][0]["is_error"] is expected
    assert out["summary"][0]["errors"] == (1 if expected else 0)


@pytest.mark.parametrize("inp", [["a"], "cmd", 5, None])
def test_a_non_object_input_is_an_empty_input(tmp_path, inp):
    sp = _write(tmp_path, [
        _line(T00, [{"type": "tool_use", "id": "u1", "name": "Bash",
                     "input": inp}]),
        _line(T05, [_result("u1")]),
    ])
    out = mod.build_loop_timeline(sp)
    assert out["recent"][0]["sig"] == "Bash"
    assert out["recent"][0]["target"] == ""


# --------------------------------------------------------------- S144-T-792
@pytest.mark.parametrize("ts", ["0001-01-01T00:00:00", "9999-12-31T23:59:59",
                                "0001-01-01", 5, 1.5, ["x"], {"a": 1}, ""])
def test_parse_ts_never_raises(ts):
    out = mod._parse_ts(ts)
    assert out is None or math.isfinite(out)


def test_parse_ts_keeps_the_real_schema():
    assert mod._parse_ts(T05) - mod._parse_ts(T00) == pytest.approx(5.0)


# The aware rows convert on every platform, so they keep this red on Windows
# too; the naive 9999 row converts on Linux only (CI 2026-12-04).
@pytest.mark.parametrize("ts", ["0001-01-01T00:00:00", "9999-12-31T23:59:59",
                                "9999-12-31T23:59:59Z", "0001-01-01T00:00:00Z"])
def test_an_out_of_range_timestamp_line_is_skipped(tmp_path, ts):
    sp = _write(tmp_path, [_line(ts, [_use("bad")]), *_good_pair()])
    out = mod.build_loop_timeline(sp)
    assert [c["target"] for c in out["recent"]] == ["a.py"]


# --------------------------------------------------------------- S144-T-793
@pytest.mark.parametrize("tur", [
    '{"durationMs": 1e400}', '{"durationMs": -1e400}', '{"durationMs": NaN}',
    '{"totalDurationMs": Infinity}', '{"durationMs": true}',
    '{"durationMs": false}', '{"durationMs": "6317"}', '{"durationMs": -5}'])
def test_a_bad_embedded_duration_falls_back_to_wall_time(tmp_path, monkeypatch, tur):
    raw_result = ('{"timestamp": "' + T05 + '", "toolUseResult": ' + tur
                  + ', "message": {"content": [{"type": "tool_result", '
                  '"tool_use_id": "w1"}]}}')
    sp = _write(tmp_path, [_line(T00, [_use("w1", "WebFetch",
                                              {"url": "http://x"})]),
                           raw_result])
    out = mod.build_loop_timeline(sp)
    call = out["recent"][0]
    assert call["duration_s"] == pytest.approx(5.0)
    assert call["approx"] is True
    status, body, _ = _serve(monkeypatch, sp)
    assert status == 200
    _strict_json(body)


def test_a_good_embedded_duration_still_wins(tmp_path):
    sp = _write(tmp_path, [
        _line(T00, [_use("w1", "WebFetch", {"url": "http://x"})]),
        _line(T15, [_result("w1")], tur={"durationMs": 2500}),
    ])
    call = mod.build_loop_timeline(sp)["recent"][0]
    assert call["duration_s"] == pytest.approx(2.5) and call["approx"] is False


def test_embedded_exec_ms_rejects_bool_and_non_finite():
    assert mod._embedded_exec_ms({"durationMs": True}) is None
    assert mod._embedded_exec_ms({"durationMs": float("inf")}) is None
    assert mod._embedded_exec_ms({"durationMs": float("nan")}) is None
    assert mod._embedded_exec_ms({"durationMs": 0}) == 0
    assert mod._embedded_exec_ms({"totalDurationMs": 12.5}) == 12.5


# --------------------------------------------------------------- S144-T-794
@pytest.mark.parametrize("raw", ['[1, 2]', '"str"', '5', 'null',
                                 '{"session_jsonl": 5}',
                                 '{"session_jsonl": ["a"]}',
                                 '{"session_jsonl": {"p": 1}}'])
def test_a_bad_config_shape_falls_back_to_the_newest(tmp_path, monkeypatch, raw):
    cfg = tmp_path / "config.json"
    cfg.write_text(raw, encoding="utf-8")
    tdir = tmp_path / "tx"
    tdir.mkdir()
    newest = _write(tdir, _good_pair(), name="only.jsonl")
    monkeypatch.setattr(mod, "CONFIG_PATH", cfg)
    monkeypatch.setattr(mod, "DEFAULT_TRANSCRIPT_DIR", tdir)
    assert mod._active_session_path() == newest


def test_a_pinned_session_still_wins(tmp_path, monkeypatch):
    pinned = _write(tmp_path, _good_pair(), name="pinned.jsonl")
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"session_jsonl": str(pinned)}), encoding="utf-8")
    monkeypatch.setattr(mod, "CONFIG_PATH", cfg)
    monkeypatch.setattr(mod, "DEFAULT_TRANSCRIPT_DIR", tmp_path / "absent")
    assert mod._active_session_path() == pinned


def test_a_vanished_transcript_does_not_hide_the_others(tmp_path, monkeypatch):
    real = _write(tmp_path, _good_pair(), name="real.jsonl")
    gone = tmp_path / "gone.jsonl"

    class _Dir:
        def glob(self, pattern):
            assert pattern == "*.jsonl"
            return [gone, real]

    monkeypatch.setattr(mod, "CONFIG_PATH", tmp_path / "no-config.json")
    monkeypatch.setattr(mod, "_transcript_dir", lambda: _Dir())
    assert mod._active_session_path() == real


def test_an_unreadable_transcript_dir_is_none(tmp_path, monkeypatch):
    class _Dir:
        def glob(self, pattern):
            raise OSError("denied")

    monkeypatch.setattr(mod, "CONFIG_PATH", tmp_path / "no-config.json")
    monkeypatch.setattr(mod, "_transcript_dir", lambda: _Dir())
    assert mod._active_session_path() is None


# --------------------------------------------------------------- S144-T-795
@pytest.mark.parametrize("command", [
    "curl -H 'x-api-key: " + FAKE_ANT + "' https://api.example",
    "echo " + FAKE_ANT,
    "python t.py --key " + FAKE_RIOT,
    "curl -H 'Authorization: Bearer abcdefgh12345678' x",
    "set ANTHROPIC_API_KEY=" + FAKE_ANT,
])
def test_a_secret_in_a_command_never_reaches_the_target(tmp_path, monkeypatch, command):
    sp = _write(tmp_path, [_line(T00, [_use("b1", "Bash", {"command": command})]),
                           _line(T05, [_result("b1")])])
    out = mod.build_loop_timeline(sp)
    tgt = out["recent"][0]["target"]
    assert "[redacted]" in tgt
    assert "Q" * 8 not in tgt
    assert "0" * 8 not in tgt
    assert "abcdefgh" not in tgt
    assert len(tgt) <= 80
    _, body, _ = _serve(monkeypatch, sp)
    text = body.decode("utf-8")
    assert "Q" * 8 not in text and "0" * 8 not in text


def test_a_key_cut_by_the_80_char_cap_leaves_no_prefix(tmp_path):
    # The key starts at column 70: truncating first would keep "sk-ant-api"
    # plus a few key characters that the 8-char pattern floor cannot match.
    command = "x" * 70 + FAKE_ANT
    tgt = mod._target("Bash", {"command": command})
    assert "QQ" not in tgt and "sk-ant-api" not in tgt
    assert len(tgt) <= 80


@pytest.mark.parametrize("key", ["prompt", "description", "query", "url",
                                 "file_path", "pattern"])
def test_every_target_field_is_redacted(key):
    tgt = mod._target("Agent", {key: "use " + FAKE_ANT})
    assert "Q" * 8 not in tgt and "[redacted]" in tgt


def test_a_plain_target_is_unchanged():
    assert mod._target("Read", {"file_path": "core/x.py"}) == "core/x.py"
    assert mod._target("Bash", {"command": "git status"}) == "git status"
    assert mod._target("Bash", {"command": "y" * 200}) == "y" * 80
    assert mod._target("Read", {}) == ""


# --------------------------------------------------------------- S144-T-796
@pytest.mark.parametrize("n", [0, -1, -5])
def test_a_non_positive_recent_n_is_empty(tmp_path, n):
    out = mod.build_loop_timeline(_write(tmp_path, _good_pair()), recent_n=n)
    assert out["recent"] == []
    assert out["tool_count"] == 1


def test_recent_n_still_caps(tmp_path):
    lines = []
    for i in range(5):
        lines += [_line(T00, [_use(f"u{i}")]), _line(T05, [_result(f"u{i}")])]
    out = mod.build_loop_timeline(_write(tmp_path, lines), recent_n=2)
    assert len(out["recent"]) == 2


# --------------------------------------------------------------- S144-T-797
def test_reading_is_bounded_by_bytes(tmp_path):
    early = [_line(T00, [_use("early", "Read", {"file_path": "early.py"})]),
             _line(T05, [_result("early")])]
    pad = [json.dumps({"timestamp": T05, "pad": "p" * 4000})] * 20
    late = [_line(T10, [_use("late", "Read", {"file_path": "late.py"})]),
            _line(T15, [_result("late")])]
    sp = _write(tmp_path, early + pad + late)
    full = mod.build_loop_timeline(sp)
    assert full["tool_count"] == 2
    tail = mod.build_loop_timeline(sp, max_bytes=20000)
    assert [c["target"] for c in tail["recent"]] == ["late.py"]


def test_a_partial_first_line_is_dropped_and_a_whole_one_kept(tmp_path):
    a = _line(T00, [_use("a1", "Read", {"file_path": "a.py"})])
    b = _line(T05, [_result("a1"), _use("b1", "Read", {"file_path": "b.py"})])
    c = _line(T10, [_result("b1")])
    sp = _write(tmp_path, [a, b, c])
    size = sp.stat().st_size
    # Window starts exactly at line b: b is whole and must be kept.
    exact = mod.build_loop_timeline(sp, max_bytes=size - len(a) - 1)
    assert [x["target"] for x in exact["recent"]] == ["b.py"]
    # Window starts one byte into line b: b is partial and must be dropped,
    # so b1's result in line c pairs with nothing.
    cut = mod.build_loop_timeline(sp, max_bytes=size - len(a) - 2)
    assert cut["tool_count"] == 0


def test_a_cut_through_a_multibyte_char_does_not_raise(tmp_path):
    first = json.dumps({"timestamp": T00, "pad": chr(0xE9) * 300},
                       ensure_ascii=False)
    sp = _write(tmp_path, [first, *_good_pair()])
    for mb in range(len(_good_pair()[0]) + 5, sp.stat().st_size, 37):
        mod.build_loop_timeline(sp, max_bytes=mb)


def test_the_default_byte_cap_is_bounded():
    assert 1 << 20 <= mod.MAX_TAIL_BYTES <= 64 << 20


def test_crlf_lines_still_parse(tmp_path):
    p = tmp_path / "crlf.jsonl"
    p.write_bytes(("\r\n".join(_good_pair()) + "\r\n").encode("utf-8"))
    assert mod.build_loop_timeline(p)["tool_count"] == 1


def test_a_raw_line_separator_inside_a_string_does_not_split_the_line(tmp_path):
    # JSON.stringify leaves U+2028 / U+2029 raw inside a string; only LF ends
    # a transcript line (characterization: HEAD split on LF too).
    raw = json.dumps({"timestamp": T00, "message": {"content": [
        _use("u1", "Bash", {"command": "echo a" + chr(0x2028) + "b"
                            + chr(0x2029) + "c"})]}}, ensure_ascii=False)
    sp = _write(tmp_path, [raw, _line(T05, [_result("u1")])])
    out = mod.build_loop_timeline(sp)
    assert out["tool_count"] == 1
    assert out["recent"][0]["inflight"] is False


# ------------------------------------------- verifier round 1 reproducers
def test_many_near_max_durations_never_sum_to_infinity(tmp_path, monkeypatch):
    # Each value is finite, but 1100 of them summed overflowed total_s to inf
    # and the body carried a bare Infinity token again.
    big = "1.7976931348623157e308"
    lines = []
    for i in range(1100):
        lines.append(_line(T00, [_use(f"w{i}", "WebFetch", {"url": "http://x"})]))
        lines.append('{"timestamp": "' + T05 + '", "toolUseResult": '
                     '{"durationMs": ' + big + '}, "message": {"content": '
                     '[{"type": "tool_result", "tool_use_id": "w' + str(i)
                     + '"}]}}')
    sp = _write(tmp_path, lines)
    out = mod.build_loop_timeline(sp)
    assert out["tool_count"] == 1100
    assert math.isfinite(out["summary"][0]["total_s"])
    assert out["summary"][0]["total_s"] == pytest.approx(5.0 * 1100)
    status, body, _ = _serve(monkeypatch, sp)
    assert status == 200
    _strict_json(body)


@pytest.mark.parametrize("ms,kept", [(30 * 24 * 3600 * 1000, True),
                                     (30 * 24 * 3600 * 1000 + 1, False),
                                     (10 ** 400, False)])
def test_an_embedded_duration_is_capped_at_thirty_days(ms, kept):
    got = mod._embedded_exec_ms({"durationMs": ms})
    assert (got == ms) if kept else (got is None)


@pytest.mark.parametrize("pad", [480, 470, 500, 505, 510, 520, 1000])
def test_a_redaction_earlier_in_the_field_cannot_pull_in_a_key_fragment(pad):
    # A long header value redacted earlier in the text shrinks it; a key cut
    # at any pre-redaction scan window could then slide into the 80 kept chars.
    head = "curl -H x-api-key:" + "A" * pad + " "
    for col in range(len(head), len(head) + 40):
        command = head.ljust(col, "z") + " " + FAKE_ANT
        tgt = mod._target("Bash", {"command": command})
        # "sk-ant-" may survive only as the head of "sk-ant-[redacted]"
        # (possibly cut); never followed by a key character.
        assert re.search(r"sk-ant-[A-Za-z0-9_\-]", tgt) is None, (pad, col, tgt)
        assert "QQ" not in tgt, (pad, col, tgt)
        assert len(tgt) <= 80


# ------------------------------------------- verifier round 2 reproducers
_KEY_FRAGMENT = re.compile(r"(?i)(sk-ant-|rgapi-)[A-Za-z0-9_\-]")


def _assert_no_key_in_body(body: bytes) -> None:
    text = body.decode("utf-8")
    assert _KEY_FRAGMENT.search(text) is None, text[:400]
    assert "Q" * 6 not in text and "q" * 6 not in text
    assert "a9_q" not in text.lower()


@pytest.mark.parametrize("shell", ["Bash", "PowerShell"])
@pytest.mark.parametrize("command", [
    FAKE_ANT,
    "sk-" + "ant-" + "api03-" + "Qa9_" * 10,
    FAKE_RIOT + " --check",
    "ANTHROPIC_API_KEY=" + FAKE_ANT + " claude -p hi",
    "$env:ANTHROPIC_API_KEY='" + FAKE_ANT + "'; claude",
    "x-api-key:" + FAKE_ANT,
])
def test_a_key_as_the_first_word_never_reaches_the_sig(tmp_path, monkeypatch,
                                                        shell, command):
    sp = _write(tmp_path, [
        _line(T00, [_use("k1", shell, {"command": command})]),
        _line("2026-06-20T10:10:00.000Z", [_result("k1")]),
        _line(T15, [_use("k2", shell, {"command": command})]),  # in flight
    ])
    out = mod.build_loop_timeline(sp, now_ts=0.0)
    for c in out["recent"]:
        assert _KEY_FRAGMENT.search(c["sig"]) is None, c["sig"]
        assert len(c["sig"]) <= len(shell) + 1 + 40
    status, body, _ = _serve(monkeypatch, sp)
    assert status == 200
    _assert_no_key_in_body(body)


def test_a_key_shaped_tool_name_never_reaches_the_body(tmp_path, monkeypatch):
    sp = _write(tmp_path, [
        _line(T00, [{"type": "tool_use", "id": "n1", "name": FAKE_ANT,
                     "input": {"file_path": FAKE_RIOT}}]),
        _line(T05, [_result("n1")]),
        _line(T05, [{"type": "tool_use", "id": "n2", "name": "N" * 500,
                     "input": {}}]),
    ])
    out = mod.build_loop_timeline(sp, now_ts=0.0)
    assert all(len(c["name"]) <= 128 for c in out["recent"])
    _, body, _ = _serve(monkeypatch, sp)
    _assert_no_key_in_body(body)


def test_a_plain_first_word_sig_is_unchanged():
    assert mod._sig("Bash", {"command": "ls -la"}) == "Bash:ls"
    assert mod._sig("PowerShell", {"command": "Get-ChildItem x"}) == \
        "PowerShell:get-childitem"
    assert mod._sig("Bash", {"command": "cd x && pytest"}) == "Bash:pytest"
    assert mod._sig("Bash", {"command": ""}) == "Bash"
    assert mod._sig("Read", {"command": FAKE_ANT}) == "Read"


def test_a_long_first_word_sig_is_capped():
    assert mod._sig("Bash", {"command": "z" * 100 + " arg"}) == "Bash:" + "z" * 40
