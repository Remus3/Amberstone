# arch: guard - /api/moon-sync-status reads a bounded status.md, a bounded row list and scrubs every path shape | section=tests | frozen=no
"""Second s144 true-audit pass over dashboard/routes_moon_sync.py.

Ground truth each test was written against (read before use):
  tools/moon_sync_poller.py  STATUS_MAX_BYTES = 4096 and write_status, which
      re-renders with fewer names until the file fits, so the writer never
      emits a status.md past 4096 bytes (the minimal fault file is smaller)
  tools/moon_sync_poller.py  _render_status  one Fleet row per participant
  dashboard/routes_moon_sync.py  build_moon_sync_status (read_bytes of the
      whole file), parse_status_header (per_code appended without a bound),
      _scrub / _PATHISH (drive-letter and backslash-UNC runs only)

S144-T-2636: the route read the WHOLE status.md on every GET, so a foreign
or runaway file of any size was loaded into the dashboard process per request.
S144-T-2637: every code-shaped line became a wire row, without a bound.
S144-T-2638: the free-text header facts are promised "scrubbed of path-shaped
runs", but a forward-slash UNC path, an MSYS drive path, a POSIX absolute path
and a home-relative path all reached the wire whole.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from dashboard import routes_moon_sync as mod

NOW = datetime(2026, 9, 15, 12, 0, 0, tzinfo=timezone.utc)


class FakeHandler:
    """Capture the one reply the route sends."""

    def __init__(self) -> None:
        """Start with no reply."""
        self.path = "/api/moon-sync-status"
        self.sent: tuple | None = None

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.sent = (status, body, ctype)


def _header(*extra: str) -> str:
    out = [
        "# moon_sync cross-repo poller",
        "",
        f"- checked: {NOW.isoformat(timespec='seconds')}",
        "- next interval: 300s",
        *extra,
        "",
    ]
    return "\n".join(out) + "\n"


@pytest.fixture
def state(tmp_path, monkeypatch):
    """A state dir the route reads, with a pinned clock."""
    d = tmp_path / "moonsync"
    d.mkdir()
    monkeypatch.setenv("RC_MOON_SYNC_STATE", str(d))
    monkeypatch.setattr(mod, "_now", lambda: NOW)
    return d


def _serve(state_dir, data: bytes) -> dict:
    (state_dir / "status.md").write_bytes(data)
    h = FakeHandler()
    mod._serve_moon_sync_status(h)
    assert h.sent is not None
    status, body, ctype = h.sent
    assert (status, ctype) == (200, "application/json")
    return json.loads(body.decode("utf-8"))


# ------------------------------------------------ S144-T-2636: bounded read
def test_read_cap_is_well_above_what_the_writer_emits():
    """The cap may never cut a file the poller writes."""
    from tools import moon_sync_poller as p

    assert mod._READ_CAP >= 4 * p.STATUS_MAX_BYTES


def test_oversize_status_md_is_read_only_up_to_the_cap(state, monkeypatch):
    """A row past the cap is never parsed, and the cut is reported."""
    monkeypatch.setattr(mod, "_READ_CAP", 2048)
    head = _header("", "## Fleet", "- SA: 2 entries, +0 -0, +0 more - findings.json")
    filler = ("x" * 100 + "\n") * 200
    data = (head + filler + "- SZ: 9 entries, +0 -0, +0 more - findings.json\n").encode()
    assert len(data) > 4 * 2048
    payload = _serve(state, data)
    codes = [r["code"] for r in payload["per_code"]]
    assert codes == ["SA"]
    assert payload["status_truncated"] is True
    assert payload["verdict"] == "LIVE"


def test_read_is_bounded_not_whole_file(state, monkeypatch):
    """The route asks the file for at most cap + 1 bytes."""
    monkeypatch.setattr(mod, "_READ_CAP", 1024)
    (state / "status.md").write_bytes(_header().encode() + b"y" * 50_000)
    asked: list = []
    real_open = mod.Path.open

    def spy_open(self, *a, **kw):
        fh = real_open(self, *a, **kw)
        real_read = fh.read

        def read(n=-1):
            asked.append(n)
            return real_read(n)

        fh.read = read
        return fh

    monkeypatch.setattr(mod.Path, "open", spy_open)
    monkeypatch.setattr(mod.Path, "read_bytes", lambda self: pytest.fail("whole-file read"))
    out = mod.build_moon_sync_status()
    assert asked
    assert all(0 <= n <= 1025 for n in asked), asked
    assert out["status_truncated"] is True


def test_cut_line_is_dropped_not_half_parsed(state, monkeypatch):
    """A line split by the cap is never graded: a cut "- checked:" stamp
    must not survive as a shorter, earlier stamp."""
    head = "# moon_sync cross-repo poller\n\n- next interval: 300s\n"
    stamp = f"- checked: {NOW.isoformat(timespec='seconds')}\n"
    cap = len(head.encode()) + len("- checked: 2026-09-15")
    monkeypatch.setattr(mod, "_READ_CAP", cap)
    payload = _serve(state, (head + stamp + "z" * 4000 + "\n").encode())
    assert payload["checked"] is None
    assert payload["status_truncated"] is True
    assert payload["verdict"] == "STALE"


def test_writer_sized_file_is_not_truncated(state):
    payload = _serve(state, _header().encode())
    assert payload["status_truncated"] is False
    assert payload["verdict"] == "LIVE"


def test_absent_file_is_not_truncated_and_still_unmeasured(state):
    out = mod.build_moon_sync_status()
    assert (out["verdict"], out["status_truncated"]) == ("UNMEASURED", False)


def test_directory_at_status_path_still_grades_like_absent(state):
    """Characterization: an unopenable status.md reads as absent, as the
    poller's own --status reads it (any OSError -> ABSENT)."""
    (state / "status.md").mkdir()
    out = mod.build_moon_sync_status()
    assert out["verdict"] == "UNMEASURED"


# -------------------------------------------- S144-T-2637: bounded row list
def test_per_code_rows_are_capped_and_the_drop_is_counted(state):
    n = mod._ROW_CAP + 25
    rows = [f"- C{i}: 1 entries, +0 -0, +0 more - findings.json" for i in range(n)]
    payload = _serve(state, _header("", "## Fleet", *rows).encode())
    assert len(payload["per_code"]) == mod._ROW_CAP
    assert payload["per_code_dropped"] == 25
    assert payload["per_code"][0]["code"] == "C0"


def test_row_cap_covers_any_real_fleet(state):
    """The cap is a junk bound, never a fleet bound."""
    assert mod._ROW_CAP >= 32
    payload = _serve(state, _header("", "## Fleet", "- SA: INBOX ABSENT").encode())
    assert payload["per_code_dropped"] == 0


# ----------------------------------------- S144-T-2638: every path shape scrubbed
@pytest.mark.parametrize(
    "fault",
    [
        "OSError at //fileserver/share/secret-dir/x",
        "OSError at /c/Users/someone/secret-dir/x",
        "OSError at /home/someone/secret-dir/x",
        "OSError at ~/secret-dir/x",
        "OSError at ~\\secret-dir\\x",
        "OSError at file:////fileserver/share/secret-dir",
    ],
)
def test_every_path_shape_is_scrubbed_from_free_text(state, fault):
    payload = _serve(state, _header(f"- fault: {fault}").encode())
    assert payload["verdict"] == "FAULT"
    assert "secret-dir" not in payload["fault"], payload["fault"]
    assert payload["fault"].startswith("OSError at <path>")


@pytest.mark.parametrize(
    "text",
    [
        "last ping 5s via repo-root",
        "last ping never via none",
        "baseline reset at boot; persisted seen was 3.0 days old; "
        "would have reported: 2 NEW per code SA:1, SB:1; not itemised",
        "OSError",
        "ratio 3/4 and w/o slash and +1 -0",
        "kept and/or/not dropped",
    ],
)
def test_writer_free_text_is_not_scrubbed(text):
    """The scrub never eats the writer's own wording."""
    assert mod._scrub(text) == text
