"""RM-2132: the landing sampler names the grower.

s180's gated whole suite drained free RAM ~240 MB/min and was reaped, but
`tools/landing_sampler.py` logged machine-wide figures only (physical /
commit MB), so nothing in samples.jsonl could say WHICH process grew. Each
`run` row now carries `tree`: the launched child's process tree RSS - total
plus the top processes by RSS (pid, name, rss_mb) - so a pytest-xdist worker,
a Chromium renderer or a stray server can be named from the log. A failing
tree read is an `errors` entry, never a stop.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import psutil

from tools import landing_sampler as ls


class _Child:
    def __init__(self, read_tree=None, exits_after=2, rc=0):
        self.pid = 4242
        self.waits = 0
        self._exits_after = exits_after
        self._rc = rc
        if read_tree is not None:
            self.read_tree = read_tree

    def wait(self, timeout):
        self.waits += 1
        return self._rc if self.waits > self._exits_after else None

    def stop(self, reap_s=None):  # pragma: no cover - never stopped here
        raise AssertionError("no stop expected")


def _run(tmp_path, child):
    rc = ls.run_sampler(
        ["python", "-c", "pass"],
        tmp_path / "sampler",
        launch=lambda cmd: child,
        physical=lambda: 25000.0,
        commit=lambda: 30000.0,
        names=list,
        head=None,
        interval=0.0,
        clock=lambda: "T",
    )
    rows = [json.loads(x) for x in
            (tmp_path / "sampler" / "samples.jsonl").read_text(encoding="ascii").splitlines()]
    return rc, rows


def test_run_rows_carry_the_child_tree_read(tmp_path):
    calls = []

    def read_tree():
        calls.append(1)
        return {"total_mb": 512.0, "count": 2,
                "top": [{"pid": 7, "name": "chrome.exe", "rss_mb": 400.0}]}

    rc, rows = _run(tmp_path, _Child(read_tree))
    assert rc == 0
    assert [r["phase"] for r in rows] == ["pre", "run", "run", "exit"]
    assert len(calls) == 2
    for row in rows[1:3]:
        assert row["tree"]["top"][0]["name"] == "chrome.exe"
        assert row["tree"]["total_mb"] == 512.0
    # No child before the launch: the pre row reads no tree.
    assert "tree" not in rows[0]


def test_a_failing_tree_read_is_recorded_and_monitoring_continues(tmp_path):
    def read_tree():
        raise RuntimeError("access denied")

    rc, rows = _run(tmp_path, _Child(read_tree))
    assert rc == 0
    run = [r for r in rows if r["phase"] == "run"]
    assert run and all(r["tree"] is None for r in run)
    assert all("access denied" in r["errors"]["tree"] for r in run)


def test_a_child_with_no_tree_reader_records_none(tmp_path):
    rc, rows = _run(tmp_path, _Child())
    assert rc == 0
    run = [r for r in rows if r["phase"] == "run"]
    assert run and all(r["tree"] is None and "tree" not in r["errors"] for r in run)


class _Proc:
    def __init__(self, pid, name, rss_mb, kids=(), gone=False):
        self.pid = pid
        self._name = name
        self._rss = int(rss_mb * 1024 * 1024)
        self._kids = list(kids)
        self._gone = gone

    def name(self):
        if self._gone:
            raise psutil.NoSuchProcess(self.pid)
        return self._name

    def memory_info(self):
        if self._gone:
            raise psutil.NoSuchProcess(self.pid)
        return SimpleNamespace(rss=self._rss)

    def children(self, recursive=False):
        assert recursive is True
        return list(self._kids)


def test_read_tree_rss_sums_the_tree_and_ranks_the_top_processes():
    kids = [_Proc(11, "python.exe", 300.0), _Proc(12, "chrome.exe", 900.0),
            _Proc(13, "node.exe", 50.0), _Proc(14, "gone.exe", 1.0, gone=True)]
    kids += [_Proc(100 + i, "chrome.exe", 10.0) for i in range(ls.TREE_TOP_N)]
    root = _Proc(4242, "python.exe", 100.0, kids)
    got = ls.read_tree_rss(4242, process=lambda pid: root)
    assert got["count"] == 4 + ls.TREE_TOP_N
    assert got["total_mb"] == round(100 + 300 + 900 + 50 + 10 * ls.TREE_TOP_N, 1)
    top = got["top"]
    assert len(top) == ls.TREE_TOP_N
    assert top[0] == {"pid": 12, "name": "chrome.exe", "rss_mb": 900.0}
    assert [t["rss_mb"] for t in top] == sorted((t["rss_mb"] for t in top), reverse=True)
    assert all(t["pid"] != 14 for t in top)
    json.dumps(got).encode("ascii")


def test_the_real_child_reads_its_own_pid_tree(monkeypatch):
    seen = []
    monkeypatch.setattr(ls, "read_tree_rss", lambda pid: seen.append(pid) or {"count": 1})
    child = ls.PopenChild(SimpleNamespace(pid=9876))
    row = ls._with_tree({"errors": {}}, child)
    assert seen == [9876]
    assert row["tree"] == {"count": 1}


def test_read_tree_rss_reads_this_very_process():
    got = ls.read_tree_rss(psutil.Process().pid)
    assert got["count"] >= 1 and got["total_mb"] > 0
    assert got["top"][0]["rss_mb"] > 0
