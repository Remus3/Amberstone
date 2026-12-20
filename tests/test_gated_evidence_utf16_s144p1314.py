"""S144-P-1314: five gated graders refused an evidence file PowerShell 5.1 redirected.

The LX-11 recipe saves its match and plan files with ``>``, which Windows
PowerShell 5.1 writes as UTF-16 LE with a BOM. The G1-01, G1-03 and G3-11
bundles and the G2-40 ``--snapshot`` file are saved by hand too, so an editor
can add a BOM. All five tools refused such a file.

Contract: a BOM-marked file reads exactly as its plain UTF-8 twin, and a file
that cannot be read is still refused by name with exit 2.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests import (
    test_gated_g101_cs_cards as t101,
    test_gated_g103_cc_pressure as t103,
    test_gated_g240_ratio_spot as t240,
    test_gated_g311_cc_blended_chip as t311,
    test_gated_lx11_minimap_check as tlx,
)
from tools import (
    gated_g101_cs_cards as g101,
    gated_g103_cc_pressure as g103,
    gated_g240_ratio_spot as g240,
    gated_g311_cc_blended_chip as g311,
    gated_lx11_minimap_check as lx11,
)

ROOT = Path(__file__).resolve().parent.parent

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
EVIDENCE_TOOLS = {
    "g101": (g101, t101._bundle, "G1-01"),
    "g103": (g103, t103._bundle, "G1-03"),
    "g311": (g311, t311._bundle, "G3-11"),
}


def _plain(text: str) -> bytes:
    return text.encode("utf-8")


def _text(doc: dict) -> str:
    # The extra key is not ASCII, so a wrong decode cannot pass for the right one.
    return json.dumps({**doc, "hand_note": "caf\u00e9"}, indent=2, ensure_ascii=False) + "\r\n"


def _write(path: Path, body: bytes | None) -> str:
    path.unlink(missing_ok=True)
    if body is not None:
        path.write_bytes(body)
    return str(path)


def _lx_docs() -> tuple[str, str]:
    plan = tlx._plan()
    return _text(plan), _text(tlx._evidence(tlx._canvas(plan)))


@pytest.fixture
def offline(monkeypatch):
    """G2-40 on the synthetic champion; LX-11 plan echoes the match it was given."""
    abilities, sidecar = t240._fixture()
    monkeypatch.setattr(g240, "load_data", lambda: (abilities, t240._Data(), sidecar))
    monkeypatch.setattr(g240, "_fetch_live", lambda: pytest.fail("no live read expected"))
    monkeypatch.setattr(lx11, "build_plan", lambda match, index, node: {"echo": match})


def _evidence_run(tool, bundle):
    return lambda tmp_path, enc: tool.main(
        ["grade", "--evidence", _write(tmp_path / "ev.json", enc(_text(bundle()))), "--json"])


def _run_lx_plan(tmp_path, enc):
    match = _write(tmp_path / "match.json", enc(_text(tlx._match())))
    return lx11.main(["plan", "--match-json", match, "--json"])


def _run_lx_grade(tmp_path, enc):
    plan, evidence = _lx_docs()
    return lx11.main(["grade", "--plan", _write(tmp_path / "plan.json", enc(plan)),
                      "--evidence", _write(tmp_path / "ev.json", enc(evidence)), "--json"])


def _run_g240_plan(tmp_path, enc):
    return g240.main(["plan", "--snapshot", _write(tmp_path / "snap.json", enc(_text(t240._snap())))])


def _run_g240_grade(tmp_path, enc):
    control = _write(tmp_path / "control.json", enc(_text(t240._control())))
    sample = _write(tmp_path / "sample.json", enc(_text(t240._fallback())))
    return g240.main(["grade", f"{control}=210", f"{sample}=60"])


RUNS = {
    **{name: _evidence_run(tool, bundle) for name, (tool, bundle, _row) in EVIDENCE_TOOLS.items()},
    "lx11-plan": _run_lx_plan,
    "lx11-grade": _run_lx_grade,
    "g240-plan": _run_g240_plan,
    "g240-grade": _run_g240_grade,
}


@pytest.mark.usefixtures("offline")
@pytest.mark.parametrize("enc", sorted(ENCODINGS))
@pytest.mark.parametrize("name", sorted(RUNS))
def test_a_bom_file_reads_as_its_utf8_twin(name, enc, tmp_path, capsys):
    def result(encode) -> tuple[int, str, str]:
        code = RUNS[name](tmp_path, encode)
        out = capsys.readouterr()
        return code, out.out, out.err

    twin = result(_plain)
    assert twin[0] == 0 and twin[1] and not twin[2], "the UTF-8 twin must pass, or equality proves nothing"
    if name == "lx11-plan":
        assert json.loads(twin[1])["echo"]["hand_note"] == "caf\u00e9"
    assert result(ENCODINGS[enc]) == twin


@pytest.mark.parametrize("damage", sorted(DAMAGED))
@pytest.mark.parametrize("name", sorted(EVIDENCE_TOOLS))
def test_an_unreadable_bundle_is_refused_by_name(name, damage, tmp_path, capsys):
    tool, _bundle, row = EVIDENCE_TOOLS[name]
    body, why = DAMAGED[damage]
    assert tool.main(["grade", "--evidence", _write(tmp_path / "ev.json", body)]) == 2
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", f"{row}: ev.json: {why}\n")


@pytest.mark.parametrize("damage", sorted(DAMAGED))
@pytest.mark.parametrize("side", ["plan.json", "ev.json"])
def test_lx11_names_the_unreadable_one_of_two_files(side, damage, tmp_path, capsys):
    body, why = DAMAGED[damage]
    files = dict(zip(("plan.json", "ev.json"), map(_plain, _lx_docs()), strict=True))
    files[side] = body
    plan, evidence = (_write(tmp_path / name, files[name]) for name in ("plan.json", "ev.json"))
    assert lx11.main(["grade", "--plan", plan, "--evidence", evidence]) == 2
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", f"LX-11: {side}: {why}\n")


@pytest.mark.usefixtures("offline")
@pytest.mark.parametrize("damage", sorted(DAMAGED))
def test_g240_refuses_an_unreadable_snapshot(damage, tmp_path, capsys):
    body, why = DAMAGED[damage]
    path = _write(tmp_path / "snap.json", body)
    assert g240.main(["plan", "--snapshot", path]) == 2
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", f"REFUSED: cannot read {path}: {why}\n")


@pytest.mark.parametrize("name", sorted(EVIDENCE_TOOLS))
def test_the_script_form_reads_a_utf16_bundle_from_any_directory(name, tmp_path):
    tool, bundle, _row = EVIDENCE_TOOLS[name]
    _write(tmp_path / "ev.json", ENCODINGS["utf16-le"](_text(bundle())))
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / Path(tool.__file__).name),
                           "grade", "--evidence", "ev.json"],
                          capture_output=True, timeout=60, cwd=tmp_path, check=False)
    assert (proc.returncode, proc.stderr) == (0, b"")


def test_the_lx11_script_form_reads_utf16_files_from_any_directory(tmp_path):
    plan, evidence = _lx_docs()
    _write(tmp_path / "plan.json", ENCODINGS["utf16-le"](plan))
    _write(tmp_path / "ev.json", ENCODINGS["utf16-le"](evidence))
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / Path(lx11.__file__).name),
                           "grade", "--plan", "plan.json", "--evidence", "ev.json"],
                          capture_output=True, timeout=60, cwd=tmp_path, check=False)
    assert (proc.returncode, proc.stderr) == (0, b"")
