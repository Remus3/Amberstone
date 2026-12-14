"""S144-P-1125 - the session-start RC line reads its version from the payload that carries it.

``tools/rc_facts.py`` printed ``version=`` from ``health.get("rc_version")`` on the raw
``ops/runtime/health.json``. That file never carries the key: its producer (``ops/rc_dev_runtime.py``
``DevRuntime._build_health_payload`` plus ``app/_health_monitor.py`` ``HealthMonitor.get_health_state``,
both frozen) writes no ``rc_version``, and the live file measured 2026-12-14 has none. The version is stamped
only on the HTTP side: ``dashboard/routes_state.py`` ``_serve_health`` and ``_serve_health_all`` set
``rc_version`` from ``core.version.version_string()``. So every session-start block printed ``version=?``.

rc_facts already fetches ``/api/health/all`` (the ``health_all`` probe, for the DS line), so the RC line now
takes the running process's version from that probe: the value when present, ``unmeasured`` when the probe
did not finish inside the budget, ``?`` when the payload has none. The line keeps its place at the top of the
Legion section.
"""
from __future__ import annotations

import io
import json
import sys
import threading
from datetime import datetime, timezone

import pytest

from tools import rc_facts


def _world(tmp_path, monkeypatch, health_all, *, health_extra=None):
    health = tmp_path / "health.json"
    doc = {"pid": 4242, "alive": True, "last_reload_ok": True, "mode": "client",
           "updated_at": datetime.now(timezone.utc).isoformat()}
    doc.update(health_extra or {})
    health.write_bytes(json.dumps(doc).encode("utf-8"))
    monkeypatch.setattr(rc_facts, "_HEALTH", health)
    monkeypatch.setattr(rc_facts, "_APP", tmp_path)
    monkeypatch.setattr(rc_facts, "_pid_alive", lambda pid: True)
    monkeypatch.setattr(rc_facts, "_port_listening", lambda *a, **k: True)
    monkeypatch.setattr(rc_facts, "_health_all", health_all)
    monkeypatch.setattr(rc_facts, "_http_get_json", lambda *a, **k: None)
    monkeypatch.setattr(rc_facts, "_legion_tasks", list)
    monkeypatch.setattr(rc_facts, "_last_boot_iso", lambda: None)
    monkeypatch.setattr(rc_facts, "_inbox_section", lambda *a, **k: ([], [], set()))
    from tools import slot_bucket_audit, upstream_drift_check
    monkeypatch.setattr(slot_bucket_audit, "anomaly_lines", lambda *a, **k: [])
    monkeypatch.setattr(upstream_drift_check, "unacked_alert_lines", lambda *a, **k: [])
    buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", buf)
    return buf


def _rc_line(text: str) -> str:
    lines = [ln for ln in text.splitlines() if ln.startswith("- RC: ")]
    assert len(lines) == 1, lines
    return lines[0]


@pytest.fixture
def release():
    ev = threading.Event()
    yield ev
    ev.set()


def test_the_version_comes_from_the_health_all_probe(tmp_path, monkeypatch):
    buf = _world(tmp_path, monkeypatch, lambda: {"rc_version": "9.8.7-beta.6"})
    assert rc_facts.main(session=None) == 0
    text = buf.getvalue()
    line = _rc_line(text)
    assert "version=9.8.7-beta.6 " in line, line
    assert "pid=4242 alive=True mode=client" in line, line
    # The RC line keeps its place: it leads the Legion section, above the listener line.
    lines = text.splitlines()
    head = lines.index("## Legion (this box; names in ops/local_hosts.json)")
    first_item = next(i for i, ln in enumerate(lines) if i > head and ln.startswith("- "))
    assert lines[first_item] == line, lines[head:first_item + 1]
    assert first_item < next(i for i, ln in enumerate(lines) if ln.startswith("- Listeners:"))


def test_a_payload_without_a_version_reads_unknown(tmp_path, monkeypatch):
    buf = _world(tmp_path, monkeypatch, dict)
    assert rc_facts.main(session=None) == 0
    assert "version=? " in _rc_line(buf.getvalue())


def test_health_json_is_not_read_for_the_version(tmp_path, monkeypatch):
    """The raw file is not the version's carrier, so a key planted there is not what prints."""
    buf = _world(tmp_path, monkeypatch, lambda: {"rc_version": "1.2.3"},
                 health_extra={"rc_version": "0.0.0-planted"})
    assert rc_facts.main(session=None) == 0
    line = _rc_line(buf.getvalue())
    assert "version=1.2.3 " in line, line
    assert "planted" not in line


def test_an_unfinished_probe_reads_unmeasured_not_unknown(tmp_path, monkeypatch, release):
    def hang():
        release.wait(30)
        return {"rc_version": "late"}

    buf = _world(tmp_path, monkeypatch, hang)
    monkeypatch.setattr(rc_facts, "PROBE_BUDGET_S", 0.5)
    assert rc_facts.main(session=None) == 0
    line = _rc_line(buf.getvalue())
    assert "version=unmeasured " in line, line


def test_a_hostile_version_value_prints_as_bounded_ascii(tmp_path, monkeypatch):
    buf = _world(tmp_path, monkeypatch, lambda: {"rc_version": "1.0\u2014x\n" + "9" * 200})
    assert rc_facts.main(session=None) == 0
    line = _rc_line(buf.getvalue())
    assert line.isascii(), line
    assert "\u2014" not in line
    version = line.split("version=", 1)[1].split(" ", 1)[0]
    assert len(version) <= 40, version
