"""S144-T-2873..2877: tools/build_icons.py first true-audit pass.

Every test here runs WITHOUT the rasteriser (resvg-py + Pillow): the render
and ICO steps are stubbed, so the error paths are exercised on CI too.

- 2873: a re-exec child that times out or cannot be launched returned a
  traceback (exit 1); it is now EXIT_BUILD_FAILED with one stderr line.
- 2874: a render failure part-way left a MIXED icon set (a new icon.ico next
  to stale PNGs); every byte is now rendered before the first write.
- 2875: an unreadable / non-ASCII / absent source SVG was a traceback; it is
  now EXIT_BUILD_FAILED with nothing written.
- 2876: main() crashed with AttributeError under `python -OO` (no __doc__).
- 2877: build_ico accepted an empty frame set or a size outside 1..256 and
  wrote a malformed ICONDIRENTRY (a 300 px frame encoded as 256).
"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

from tests._module_view import bind_subprocess

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("build_icons_s144t2873", ROOT / "tools" / "build_icons.py")
assert SPEC is not None
assert SPEC.loader is not None
bi = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bi)

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"></svg>\n'


@pytest.fixture
def fake_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    repo = tmp_path / "repo"
    for rel in (bi.MASTER_SVG, bi.SMALL_SVG):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_bytes(SVG.encode("ascii"))
    monkeypatch.setattr(bi, "REPO", repo)
    return repo


@pytest.fixture
def writes(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    seen: list[Path] = []
    monkeypatch.setattr(bi, "atomic_write", lambda path, _data: seen.append(path))
    return seen


@pytest.fixture
def rasteriser(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Stub resvg/Pillow: render_png returns fake bytes, build_ico concatenates."""
    state = {"fail_at": 0}

    def render(_svg: str, size: int) -> bytes:
        if size == state["fail_at"]:
            msg = f"rasteriser returned (1, 1) for {size}px"
            raise ValueError(msg)
        return f"png{size}".encode("ascii")

    monkeypatch.setattr(bi, "_have_rasteriser", lambda: True)
    monkeypatch.setattr(bi, "render_png", render)
    monkeypatch.setattr(bi, "build_ico", lambda frames: b"ico" + b"".join(frames[s] for s in sorted(frames)))
    return state


# --- 2873: re-exec child failure -------------------------------------------------


@pytest.mark.parametrize(
    "exc",
    [subprocess.TimeoutExpired(cmd="py", timeout=1), FileNotFoundError(2, "gone"), PermissionError(13, "denied")],
    ids=["timeout", "missing", "denied"],
)
def test_reexec_child_failure_is_exit_build_failed(
    exc: BaseException, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    py = tmp_path / "python.exe"
    py.write_bytes(b"")
    monkeypatch.setattr(bi, "_have_rasteriser", lambda: False)
    monkeypatch.setattr(bi, "venv_python", lambda: py)
    monkeypatch.delenv(bi.REEXEC_ENV, raising=False)

    def boom(*_a: object, **_k: object) -> None:
        raise exc

    bind_subprocess(monkeypatch, bi, run=boom)
    assert bi.main(["--out-root", str(tmp_path)]) == bi.EXIT_BUILD_FAILED
    err = capsys.readouterr().err
    assert err.startswith("build_icons: ")
    assert err.count("\n") == 1


def test_reexec_child_exit_code_passes_through(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    py = tmp_path / "python.exe"
    py.write_bytes(b"")
    monkeypatch.setattr(bi, "_have_rasteriser", lambda: False)
    monkeypatch.setattr(bi, "venv_python", lambda: py)
    monkeypatch.delenv(bi.REEXEC_ENV, raising=False)
    bind_subprocess(monkeypatch, bi, run=lambda *_a, **_k: subprocess.CompletedProcess([], 0))
    assert bi.main([]) == 0


# --- 2874: no mixed icon set ------------------------------------------------------


@pytest.mark.parametrize("fail_at", [16, 256, 512, 1024])
def test_render_failure_writes_nothing(
    fail_at: int, fake_repo: Path, writes: list[Path], rasteriser: dict[str, int], tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rasteriser["fail_at"] = fail_at
    assert bi.main(["--out-root", str(tmp_path / "out")]) == bi.EXIT_BUILD_FAILED
    assert writes == [], "a failed render must leave the previous icon set whole"
    assert f"{fail_at}px" in capsys.readouterr().err


def test_build_raises_before_any_write(fake_repo: Path, writes: list[Path], rasteriser: dict[str, int],
                                       tmp_path: Path) -> None:
    rasteriser["fail_at"] = 1024
    with pytest.raises(ValueError, match="1024px"):
        bi.build(tmp_path)
    assert writes == []


def test_clean_build_writes_the_full_set(fake_repo: Path, writes: list[Path], rasteriser: dict[str, int],
                                         tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert bi.main(["--out-root", str(out)]) == 0
    rels = [p.relative_to(out.resolve()) for p in writes]
    assert rels[0] == bi.ICO_PATH
    assert rels[1:1 + len(bi.PNG_SIZES)] == [bi.PNG_DIR / f"amberstone-{n}.png" for n in bi.PNG_SIZES]
    assert rels[1 + len(bi.PNG_SIZES):] == list(bi.FAVICONS)


# --- 2875: unreadable sources -----------------------------------------------------


@pytest.mark.parametrize("which", ["master", "small"])
@pytest.mark.parametrize("damage", ["absent", "non_ascii"])
def test_unreadable_source_is_exit_build_failed(
    which: str, damage: str, fake_repo: Path, writes: list[Path], rasteriser: dict[str, int], tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    src = fake_repo / (bi.MASTER_SVG if which == "master" else bi.SMALL_SVG)
    if damage == "absent":
        src.unlink()
    else:
        src.write_bytes(SVG.replace("64 64", "64\xe9").encode("latin-1"))
    assert bi.main(["--out-root", str(tmp_path / "out")]) == bi.EXIT_BUILD_FAILED
    assert writes == []
    err = capsys.readouterr().err
    assert err.startswith("build_icons: ")
    assert src.name in err


# --- 2876: python -OO -------------------------------------------------------------


def test_main_survives_missing_docstring(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bi, "__doc__", None)
    monkeypatch.setattr(bi, "_have_rasteriser", lambda: False)
    monkeypatch.setattr(bi, "venv_python", lambda: tmp_path / "absent.exe")
    assert bi.main([]) == bi.EXIT_NO_RASTERISER


# --- 2877: ICO frame-set validation -----------------------------------------------


@pytest.mark.parametrize("frames", [{}, {0: b"x"}, {257: b"x"}, {300: b"x"}, {-1: b"x"}],
                         ids=["empty", "zero", "257", "300", "negative"])
def test_build_ico_refuses_unencodable_frame_sets(frames: dict[int, bytes]) -> None:
    with pytest.raises(ValueError, match="ICO"):
        bi.build_ico(frames)


def test_build_ico_256_only_needs_no_pillow() -> None:
    png = b"\x89PNG\r\n\x1a\nfake"
    ico = bi.build_ico({256: png})
    assert ico[:6] == b"\x00\x00\x01\x00\x01\x00"
    assert ico[6:8] == b"\x00\x00"  # 256 encodes as 0 x 0
    assert ico.endswith(png)
