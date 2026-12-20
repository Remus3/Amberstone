"""True-audit of scripts/audit_api_surface.py (s144 cycle 832).

Measured on the real tree before the fix: 738 of 3018 rows were a second row
for a callsite already listed (``/lol-x/v1`` beside ``/lol-x/v1/foo``), no TFT
web endpoint was listed at all, an ``/api`` call with a query string or inside
a template literal was invisible, ``{urllib.parse.quote(puuid, safe='')}`` cut
the path short, and the documented no-argument command died with a
UnicodeEncodeError on a cp1252 stdout.
"""

from __future__ import annotations

import csv
import io
import re
import sys
from pathlib import Path

import pytest

import scripts.audit_api_surface as aas
from core import polled_json


@pytest.fixture
def root(tmp_path, monkeypatch):
    base = tmp_path.resolve() / "tree"
    base.mkdir()
    monkeypatch.setattr(aas, "ROOT", base)
    monkeypatch.setattr(aas, "_git_ignored", lambda: (frozenset(), frozenset()))
    return base


def _scan(root: Path, text: str, surface: str, name: str = "a.py") -> list[str]:
    path = root / name
    path.write_bytes(text.encode("utf-8"))
    return [r["endpoint"] for r in aas.scan_file(path, [surface])]


def _run(monkeypatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["audit_api_surface.py", *args])
    return aas.main()


# -- one row per callsite ---------------------------------------------------------


@pytest.mark.parametrize(("line", "want"), [
    ('x = "/lol-summoner/v1/current-summoner"', ["/lol-summoner/v1/current-summoner"]),
    ('x = "/lol-summoner/v1"', ["/lol-summoner/v1"]),
    ('x = "/lol-summoner/v1/"', ["/lol-summoner/v1"]),
    ('x = "/riotclient/region-locale"', ["/riotclient/region-locale"]),
])
def test_lcu_path_is_listed_once(root, line, want):
    assert _scan(root, line, "lcu") == want


def test_same_endpoint_twice_on_a_line_is_one_callsite(root):
    line = 'a("/lol-x/v1/foo"); b("/lol-x/v1/foo"); c("/lol-x/v1/bar")'
    assert _scan(root, line, "lcu") == ["/lol-x/v1/foo", "/lol-x/v1/bar"]


def test_repeated_surface_flag_does_not_double_the_rows(root, tmp_path, monkeypatch):
    (root / "a.py").write_bytes(b'x = "/lol-x/v1/foo"\n')
    out = tmp_path / "o.csv"
    assert _run(monkeypatch, "--surface", "lcu", "--surface", "lcu",
                "--csv", str(out), "--md", str(tmp_path / "o.md")) == 0
    assert len(list(csv.DictReader(io.StringIO(out.read_text("utf-8"))))) == 1


# -- endpoints the old patterns missed --------------------------------------------


@pytest.mark.parametrize("path", [
    "/tft/match/v1/matches/by-puuid/{puuid}/ids",
    "/tft/league/v1/by-puuid",
    "/lol/league-exp/v4/entries",
    "/lol/match/v5/matches/{mid}/timeline",
    "/lol/champion-mastery/v4/champion-masteries/by-puuid/",
    "/riot/account/v1/accounts/by-riot-id/{name}/{tag}",
])
def test_every_web_api_family_is_listed(root, path):
    want = re.sub(r"\{\w+\}", "{...}", path)
    assert _scan(root, f'u = f"{path}"', "web") == [want]


@pytest.mark.parametrize("path", [
    "/entitlements/v1/token",
    "/lol-game-data/assets/v1/tftsets.json",
])
def test_lcu_paths_outside_the_plain_plugin_shape(root, path):
    assert _scan(root, f'u = "{path}"', "lcu") == [path]


def test_asset_image_paths_are_not_endpoints(root):
    line = '"icon": "/lol-game-data/assets/ASSETS/Maps/TFT/Icons/x.png"'
    assert _scan(root, line, "lcu") == []


@pytest.mark.parametrize(("line", "want"), [
    ('fetch("/api/state")', ["/api/state"]),
    ("fetch('/api/trending?mode=sr')", ["/api/trending"]),
    ("fetch(`/api/trending?mode=${mode}&n=3`)", ["/api/trending"]),
    ("fetch(`/api/last-match${qs}`)", ["/api/last-match"]),
    ("fetch(`/api/branch-review${_runQuery(runId)}`)", ["/api/branch-review"]),
    ("fetch(`/api/task/${encodeURIComponent(id)}/ack`)", ["/api/task/{...}/ack"]),
    ("fetch(`/api/task/${id}`)", ["/api/task/{...}"]),
    ('get("https://127.0.0.1:8888/api/health")', ["/api/health"]),
    ('get("http://localhost:8888/api/health")', ["/api/health"]),
])
def test_internal_route_references(root, line, want):
    assert _scan(root, line, "internal", "a.js") == want


@pytest.mark.parametrize("line", [
    'get("https://ddragon.leagueoflegends.com/api/versions.json")',
    'get("http://127.0.0.1:8890/api/file-task")',
    'get("http://127.0.0.1:88881/api/file-task")',
    "plain prose about /api/state",
])
def test_other_hosts_and_prose_are_not_the_dashboard(root, line):
    assert _scan(root, line, "internal", "a.js") == []


def test_backtick_opens_a_string_only_in_javascript(root):
    line = "see `/api/state` for more"
    assert _scan(root, line, "internal", "a.md") == []
    assert _scan(root, line, "internal", "a.py") == []
    assert _scan(root, line, "internal", "a.mjs") == ["/api/state"]
    assert _scan(root, line, "internal", "B.JS") == ["/api/state"]


# -- whole paths ------------------------------------------------------------------


def test_an_expression_placeholder_does_not_cut_the_path(root):
    line = "f\"/lol/match/v5/matches/{urllib.parse.quote(mid, safe='')}/timeline\""
    want = ["/lol/match/v5/matches/{...}/timeline"]
    assert _scan(root, line, "web") == want
    # The same endpoint under another spelling keeps the same key.
    assert _scan(root, 'f"/lol/match/v5/matches/{mid}/timeline"', "web") == want


def test_sgp_is_its_own_surface(root):
    line = 'f"{host}/match-history-query/v1/products/lol/player/{segment}/SUMMARY"'
    want = ["/match-history-query/v1/products/lol/player/{...}/SUMMARY"]
    assert _scan(root, line, "sgp") == want
    assert _scan(root, line, "lcu") == []
    assert set(aas.SURFACE_TITLES) == set(aas.PATTERNS)


@pytest.mark.parametrize(("line", "want"), [
    ("the call (/lol-x/v1/phase).", ["/lol-x/v1/phase"]),
    ('r"^/lol-x/v1/phase(?![-a])"', ["/lol-x/v1/phase"]),
    ("ends a sentence: /lol-x/v1/phase.", ["/lol-x/v1/phase"]),
    ('f"/lol-x/v1/pages/{page_id}"', ["/lol-x/v1/pages/{...}"]),
    ('"/lol-x/v1/ids/$id"', ["/lol-x/v1/ids/$id"]),
])
def test_path_ends_where_the_path_ends(root, line, want):
    assert _scan(root, line, "lcu") == want


def test_line_numbers_count_newlines_only(root):
    # A form feed or U+2028 is not a line to an editor or to grep.
    path = root / "a.py"
    path.write_bytes('a = 1\x0c\nb = "\u2028"\nx = "/lol-x/v1/foo"\n'.encode())
    assert [r["line"] for r in aas.scan_file(path, ["lcu"])] == [3]


@pytest.mark.parametrize("name", [
    "a.mjs", "a.cjs", "a.html", "A.PY", "a.js", "a.ps1",
])
def test_source_suffixes_are_walked(root, name):
    (root / name).write_bytes(b"x\n")
    assert [p.name for p in aas.iter_source_files()] == [name]


# -- a report that is not whole is never written ----------------------------------


def test_default_command_survives_a_cp1252_stdout(root, monkeypatch):
    (root / "a.py").write_bytes('x = "/lol-x/v1/foo"  # \u2705\n'.encode())
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    assert _run(monkeypatch) == 0
    sys.stdout.flush()
    assert b"### `/lol-x/v1/foo`" in raw.getvalue()
    assert b"\\u2705" in raw.getvalue()


def test_nothing_to_scan_is_an_error_and_keeps_the_old_report(
    root, tmp_path, monkeypatch, capsys,
):
    out = tmp_path / "o.csv"
    out.write_bytes(b"old")
    assert _run(monkeypatch, "--csv", str(out)) == 2
    assert out.read_bytes() == b"old"
    got = capsys.readouterr()
    assert got.out == ""
    assert "no source files" in got.err


def test_an_unreadable_file_is_named_and_nothing_is_written(
    root, tmp_path, monkeypatch, capsys,
):
    (root / "a.py").write_bytes(b'x = "/lol-x/v1/foo"\n')
    (root / "b.py").write_bytes(b'x = "/lol-x/v1/bar"\n')
    real = Path.read_text

    def _deny(self, *args, **kwargs):
        if self.name == "b.py":
            raise PermissionError(13, "denied")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _deny)
    out = tmp_path / "o.csv"
    out.write_bytes(b"old")
    assert _run(monkeypatch, "--csv", str(out)) == 2
    assert out.read_bytes() == b"old"
    got = capsys.readouterr()
    assert got.out == ""
    assert "b.py" in got.err


def test_a_file_deleted_during_the_scan_is_not_a_failure(root, monkeypatch, capsys):
    (root / "a.py").write_bytes(b'x = "/lol-x/v1/foo"\n')
    monkeypatch.setattr(aas, "iter_source_files",
                        lambda: [root / "a.py", root / "gone.py"])
    assert _run(monkeypatch) == 0
    assert "/lol-x/v1/foo" in capsys.readouterr().out


def test_a_failed_write_leaves_the_old_csv_whole(tmp_path, monkeypatch):
    out = tmp_path / "o.csv"
    out.write_bytes(b"old")
    row = {"surface": "lcu", "endpoint": "/lol-x/v1", "file": "a.py",
           "line": 1, "snippet": "s"}
    with pytest.raises(ValueError, match="extra"):
        aas.write_csv([row, dict(row, extra=1)], out)
    assert out.read_bytes() == b"old"


def test_reports_replace_the_target_and_leave_no_temp_file(root, tmp_path, monkeypatch):
    (root / "a.py").write_bytes(b'x = "/lol-x/v1/foo"\n')
    out = tmp_path / "out"
    seen = []
    real = polled_json._replace_with_retry

    def _spy(src, dst):
        seen.append(Path(dst).name)
        real(src, dst)

    monkeypatch.setattr(polled_json, "_replace_with_retry", _spy)
    assert _run(monkeypatch, "--csv", str(out / "o.csv"), "--md", str(out / "o.md")) == 0
    assert sorted(seen) == ["o.csv", "o.md"]
    assert sorted(p.name for p in out.iterdir()) == ["o.csv", "o.md"]


def test_a_refused_replace_keeps_the_old_report_and_no_temp_file(tmp_path, monkeypatch):
    out = tmp_path / "o.csv"
    out.write_bytes(b"old")

    def _deny(_src, _dst):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(polled_json, "_replace_with_retry", _deny)
    with pytest.raises(PermissionError):
        aas.write_csv([], out)
    assert out.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["o.csv"]


def test_git_failure_is_said_on_stderr(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(aas, "ROOT", tmp_path.resolve())
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.resolve().parent))
    for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(var, raising=False)
    assert aas._git_ignored() == (frozenset(), frozenset())
    assert "gitignored files may be counted" in capsys.readouterr().err


# -- markdown ---------------------------------------------------------------------


@pytest.mark.parametrize(("snippet", "cell"), [
    ("plain", "`plain`"),
    ("a | b", r"`a \| b`"),
    ("fetch(`/api/x`)", "``fetch(`/api/x`)``"),
    ("`/api/x`", "`` `/api/x` ``"),
    ("a ``b`` c", "```a ``b`` c```"),
])
def test_snippet_cell_is_one_code_span(snippet, cell):
    rows = [{"surface": "lcu", "endpoint": "/lol-x/v1", "file": "a.py",
             "line": 7, "snippet": snippet}]
    md = aas.render_markdown(aas.aggregate(rows))
    assert f"| `a.py` | 7 | {cell} |" in md.split("\n")


def test_omitted_callsites_are_counted():
    rows = [{"surface": "lcu", "endpoint": "/lol-x/v1", "file": "a.py",
             "line": i, "snippet": "s"} for i in range(11)]
    md = aas.render_markdown(aas.aggregate(rows))
    assert "_1 distinct endpoints across 11 callsites_" in md
    assert "_3 more callsites omitted_" in md
    assert md.count("| `a.py` |") == 8


def test_real_tree_lists_the_tft_calls_once():
    """Anchor on the live caller: core/riot_api.py calls the TFT web API."""
    path = aas.ROOT / "core" / "riot_api.py"
    rows = aas.scan_file(path, ["web"])
    got = {r["endpoint"] for r in rows}
    assert any(e.startswith("/tft/match/v1/matches/") for e in got)
    assert any(e.startswith("/tft/league/v1/by-puuid/") for e in got)
    assert all(e.count("{") == e.count("}") for e in got)
    keys = [(r["endpoint"], r["line"]) for r in rows]
    assert len(keys) == len(set(keys))
