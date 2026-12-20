#!/usr/bin/env python
"""Soak harness for the REL-8 perf gate (ADR-021 D8): sample, fit, judge.

Runs tools/perf/sampler.py against whatever is already running (--pid /
--match / --exe-dir; for now the dev profile, later the installed app) for
--duration seconds, or re-judges an existing samples file (--from-jsonl).
After the warm-up (budgets.json leak_warmup_s unless --warmup) it fits an
ordinary least squares slope per process (private MB/h, handles/h,
threads/h, working-set MB/h), flags monotonic handle and thread growth, and
checks the state budgets (--state dormant | active_idle). It writes
samples.jsonl, summary.json and a self-contained report.html (inline SVG, no
network reference) to <sidecar>/RC/Build/perf/<timestamp>/ or --out-root.

It attaches only. It never launches the app, League, the Riot client,
Vanguard or a game.

Exit codes: 0 pass, 1 budget breach, 2 inconclusive (no process sampled, or
every post-warm-up window shorter than leak_min_window_s), 3 usage error.
"""

from __future__ import annotations

import argparse
import html
import importlib
import json
import math
import shutil
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable
    from types import ModuleType

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# Bound after the sys.path insert above, so a direct `python tools/perf/...` run resolves tools/.
sampler_mod = importlib.import_module("tools.perf.sampler")

BUDGETS_PATH = Path(__file__).resolve().parent / "budgets.json"
MB = 1024 * 1024
HOUR = 3600.0
EXIT_PASS, EXIT_BREACH, EXIT_INCONCLUSIVE, EXIT_USAGE = 0, 1, 2, 3
STATES = ("none", "dormant", "active_idle")
MIN_FIT_POINTS = 2
MIN_LEAK_POINTS = 3
DEFAULT_MONOTONIC_STEPS = 3
_BIG = 100


def load_budgets(path: Path = BUDGETS_PATH) -> dict:
    """Return the "budgets" block of a schema-1 budgets file."""
    data = json.loads(Path(path).read_text(encoding="ascii"))
    if data.get("schema_version") != 1 or not isinstance(data.get("budgets"), dict):
        msg = f"unsupported budgets file: {path}"
        raise ValueError(msg)
    return data["budgets"]


def ols_slope(xs: list, ys: list) -> float | None:
    """Return the least-squares slope of ys on xs (None: too few points / no spread)."""
    pts = [
        (float(x), float(y)) for x, y in zip(xs, ys) if x is not None and y is not None
    ]
    n = len(pts)
    if n < MIN_FIT_POINTS:
        return None
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    sxx = sum((p[0] - mx) ** 2 for p in pts)
    if sxx <= 0:
        return None
    return sum((p[0] - mx) * (p[1] - my) for p in pts) / sxx


def monotonic_growth(values: Iterable, min_steps: int) -> bool:
    """Report a series that never decreases and rises at least min_steps times.

    That is a step that never gives back. One step up then flat is not
    growth; a sawtooth (a GC or a pool) is not either.
    """
    vals = [v for v in values if v is not None]
    ups = 0
    for a, b in zip(vals, vals[1:]):
        if b < a:
            return False
        if b > a:
            ups += 1
    return ups >= max(1, int(min_steps))


def series_by_process(rows: list) -> dict:
    """Return {key: {"pid", "name", "t": [...], <metric>: [...]}}.

    Keyed by pid + create_time, so a reused pid starts a new series.
    """
    out: dict = {}
    for row in rows:
        t = row.get("t")
        for p in row.get("procs", ()):
            key = f"{p.get('pid')}:{p.get('create_time')}"
            s = out.setdefault(
                key,
                {
                    "pid": p.get("pid"),
                    "name": p.get("name") or "?",
                    "t": [],
                    "private_mb": [],
                    "wset_mb": [],
                    "handles": [],
                    "threads": [],
                    "gdi": [],
                    "user": [],
                    "cpu_pct": [],
                    "in_job": p.get("in_job"),
                },
            )
            s["t"].append(t)
            s["private_mb"].append(_mb(p.get("private_bytes")))
            s["wset_mb"].append(_mb(p.get("working_set")))
            for k in ("handles", "threads", "gdi", "user", "cpu_pct"):
                s[k].append(p.get(k))
    return out


def _mb(value: float | None) -> float | None:
    return None if value is None else float(value) / MB


def _per_hour(slope_per_s: float | None) -> float | None:
    return None if slope_per_s is None else round(slope_per_s * HOUR, 4)


def _cut(s: dict, t_cut: float) -> dict:
    idx = [i for i, t in enumerate(s["t"]) if t is not None and t >= t_cut]
    return {
        k: ([v[i] for i in idx] if isinstance(v, list) else v) for k, v in s.items()
    }


def analyze_process(s: dict, t_cut: float, budgets: dict) -> dict:
    """Fit and judge one process series over its samples at or after t_cut."""
    post = _cut(s, t_cut)
    ts = post["t"]
    window = (ts[-1] - ts[0]) if len(ts) >= MIN_FIT_POINTS else 0.0
    res = {
        "pid": s["pid"],
        "name": s["name"],
        "in_job": s.get("in_job"),
        "samples": len(s["t"]),
        "post_warmup_samples": len(ts),
        "window_s": round(window, 1),
        "private_mb_last": _last(s["private_mb"]),
        "wset_mb_last": _last(s["wset_mb"]),
        "handles_last": _last(s["handles"]),
        "threads_last": _last(s["threads"]),
        "private_mb_per_h": _per_hour(ols_slope(ts, post["private_mb"])),
        "wset_mb_per_h": _per_hour(ols_slope(ts, post["wset_mb"])),
        "handles_per_h": _per_hour(ols_slope(ts, post["handles"])),
        "threads_per_h": _per_hour(ols_slope(ts, post["threads"])),
        "monotonic_handles": False,
        "monotonic_threads": False,
        "breaches": [],
    }
    if window < float(budgets.get("leak_min_window_s", 0)) or len(ts) < MIN_LEAK_POINTS:
        res["verdict"] = "insufficient"
        return res
    steps = int(budgets.get("leak_monotonic_min_steps", DEFAULT_MONOTONIC_STEPS))
    res["monotonic_handles"] = monotonic_growth(post["handles"], steps)
    res["monotonic_threads"] = monotonic_growth(post["threads"], steps)
    b = res["breaches"]
    cap = budgets.get("leak_private_mb_per_h_max")
    if (
        cap is not None
        and res["private_mb_per_h"] is not None
        and res["private_mb_per_h"] > cap
    ):
        b.append(f"private bytes slope {res['private_mb_per_h']:.3f} MB/h > {cap}")
    cap = budgets.get("leak_handles_per_h_max")
    if (
        cap is not None
        and res["handles_per_h"] is not None
        and res["handles_per_h"] > cap
    ):
        b.append(f"handle slope {res['handles_per_h']:.3f}/h > {cap}")
    if res["monotonic_handles"] and not budgets.get(
        "leak_allow_monotonic_handle_growth",
    ):
        b.append("monotonic handle growth")
    if res["monotonic_threads"] and not budgets.get(
        "leak_allow_monotonic_thread_growth",
    ):
        b.append("monotonic thread growth")
    res["verdict"] = "breach" if b else "pass"
    return res


def _last(values: list) -> object:
    for v in reversed(values):
        if v is not None:
            return round(v, 3) if isinstance(v, float) else v
    return None


def totals(rows: list) -> list:
    """Return per row {"t", "cpu_pct", "wset_mb", "private_mb", "count"}.

    cpu_pct is None when no process in the row had a CPU reading yet.
    """
    out = []
    for row in rows:
        procs = row.get("procs", ())
        cpus = [p.get("cpu_pct") for p in procs if p.get("cpu_pct") is not None]
        out.append(
            {
                "t": row.get("t"),
                "cpu_pct": round(sum(cpus), 4) if cpus else None,
                "wset_mb": round(
                    sum(_mb(p.get("working_set")) or 0.0 for p in procs),
                    3,
                ),
                "private_mb": round(
                    sum(_mb(p.get("private_bytes")) or 0.0 for p in procs),
                    3,
                ),
                "count": len(procs),
            },
        )
    return out


def _mean(values: Iterable) -> float | None:
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 4) if vals else None


def evaluate_state(post_totals: list, state: str, budgets: dict) -> dict:
    """Judge the CPU / RAM state budgets over the post-warm-up totals.

    Budgets are 'under X', so a value equal to the cap breaches.
    """
    res = {
        "state": state,
        "cpu_pct_avg": _mean(t["cpu_pct"] for t in post_totals),
        "ram_mb_total_avg": _mean(t["wset_mb"] for t in post_totals if t["count"]),
        "breaches": [],
        "verdict": "n/a",
    }
    if state == "none":
        return res
    checks = []
    if state == "dormant":
        checks = [
            ("cpu_pct_avg", "dormant_cpu_percent_avg_max", "CPU avg %"),
            ("ram_mb_total_avg", "dormant_ram_mb_total_max", "RAM total MB"),
        ]
    elif state == "active_idle":
        checks = [("cpu_pct_avg", "active_idle_cpu_percent_avg_max", "CPU avg %")]
    missing = False
    for field, key, label in checks:
        value, cap = res[field], budgets.get(key)
        if cap is None:
            continue
        if value is None:
            missing = True
        elif value >= cap:
            res["breaches"].append(f"{state} {label} {value} >= {cap}")
    res["verdict"] = (
        "breach" if res["breaches"] else ("inconclusive" if missing else "pass")
    )
    return res


def analyze(
    rows: list,
    budgets: dict,
    warmup_s: float | None = None,
    state: str = "none",
) -> dict:
    """Return the soak summary: per-process fits, state budgets, the verdict."""
    warm = float(budgets.get("leak_warmup_s", 600) if warmup_s is None else warmup_s)
    if not rows:
        return {
            "verdict": "inconclusive",
            "reason": "no samples",
            "processes": [],
            "state": None,
            "warmup_s": warm,
            "rows": 0,
        }
    t0 = rows[0]["t"]
    t_cut = t0 + warm
    procs = [
        analyze_process(s, t_cut, budgets) for s in series_by_process(rows).values()
    ]
    procs.sort(key=lambda r: r["private_mb_last"] or 0.0, reverse=True)
    tot = totals(rows)
    post = [t for t in tot if t["t"] is not None and t["t"] >= t_cut]
    st = evaluate_state(post, state, budgets)
    breaches = [
        f"{p['name']}[{p['pid']}]: {b}" for p in procs for b in p["breaches"]
    ] + st["breaches"]
    verdicts = {p["verdict"] for p in procs}
    if breaches:
        verdict = "breach"
    elif "pass" in verdicts and st["verdict"] in {"pass", "n/a"}:
        verdict = "pass"
    else:
        verdict = "inconclusive"
    return {
        "verdict": verdict,
        "breaches": breaches,
        "warmup_s": warm,
        "rows": len(rows),
        "duration_s": round(rows[-1]["t"] - t0, 1),
        "post_warmup_rows": len(post),
        "process_count_max": max((t["count"] for t in tot), default=0),
        "state": st,
        "processes": procs,
        "budgets": budgets,
    }


def exit_code(summary: dict) -> int:
    """Map a verdict to the CLI exit code (0 pass, 1 breach, 2 inconclusive)."""
    return {"pass": EXIT_PASS, "breach": EXIT_BREACH}.get(
        summary.get("verdict"),
        EXIT_INCONCLUSIVE,
    )


# ---------------------------------------------------------------- HTML report

_PALETTE = (
    "#0072B2",
    "#E69F00",
    "#009E73",
    "#D55E00",
    "#CC79A7",
    "#56B4E9",
    "#F0E442",
    "#000000",
)
TOP_N_CHART = 8


def _fmt(v: object) -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.3f}" if abs(v) < _BIG else f"{v:.1f}"
    return html.escape(str(v))


def svg_chart(
    title: str,
    series: list,
    t0: float,
    warm_s: float,
    unit: str,
    *,
    width: int = 900,
    height: int = 240,
) -> str:
    """Return one inline SVG line chart; series = [(label, ts, ys)].

    x is minutes since the first sample; a dashed line marks the end of
    warm-up.
    """
    pad_l, pad_r, pad_t, pad_b = 64, 16, 24, 32
    pts_all = [
        (t, y)
        for _, ts, ys in series
        for t, y in zip(ts, ys)
        if t is not None and y is not None
    ]
    cap = f"{html.escape(title)} ({html.escape(unit)})"
    head = f'<figure class="chart"><figcaption>{cap}</figcaption>'
    if not pts_all:
        return head + '<p class="empty">no data</p></figure>'
    xmax = max(*((t - t0) / 60.0 for t, _ in pts_all), 1e-09)
    ymin = min(y for _, y in pts_all)
    ymax = max(y for _, y in pts_all)
    if math.isclose(ymin, ymax):
        ymin, ymax = ymin - 1.0, ymax + 1.0
    pw, ph = width - pad_l - pad_r, height - pad_t - pad_b

    def sx(t: float) -> float:
        return pad_l + ((t - t0) / 60.0) / xmax * pw

    def sy(y: float) -> float:
        return pad_t + (1.0 - (y - ymin) / (ymax - ymin)) * ph

    aria = html.escape(title)
    parts = [
        (
            f'<svg width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-label="{aria}">'
        ),
        f'<rect x="{pad_l}" y="{pad_t}" width="{pw}" height="{ph}" class="plot"/>',
    ]
    for frac in (0.0, 0.5, 1.0):
        y = ymin + frac * (ymax - ymin)
        parts.append(
            f'<text x="{pad_l - 6}" y="{sy(y) + 4:.1f}" class="ytick">{y:.2f}</text>',
        )
    xr, yb = width - pad_r, height - 8
    parts.extend(
        (
            f'<text x="{pad_l}" y="{yb}" class="xtick">0 min</text>',
            f'<text x="{xr}" y="{yb}" class="xtick end">{xmax:.1f} min</text>',
        ),
    )
    if 0 < warm_s / 60.0 < xmax:
        wx = sx(t0 + warm_s)
        parts.append(
            f'<line x1="{wx:.1f}" y1="{pad_t}" x2="{wx:.1f}" y2="{pad_t + ph}" '
            'class="warm"/>',
        )
    for i, (label, ts, ys) in enumerate(series):
        color = _PALETTE[i % len(_PALETTE)]
        coords = " ".join(
            f"{sx(t):.1f},{sy(y):.1f}"
            for t, y in zip(ts, ys)
            if t is not None and y is not None
        )
        if coords:
            parts.append(
                f'<polyline fill="none" stroke="{color}" stroke-width="1.6" '
                f'points="{coords}"><title>{html.escape(label)}</title></polyline>',
            )
    parts.append("</svg>")
    legend = "".join(
        f'<li><span class="sw" style="background:{_PALETTE[i % len(_PALETTE)]}">'
        f"</span>{html.escape(label)}</li>"
        for i, (label, _, _) in enumerate(series)
    )
    return head + "".join(parts) + f'<ul class="legend">{legend}</ul></figure>'


_CSS = """
body{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#1a1a1a;background:#fff}
h1{font-size:22px;margin:0 0 8px}h2{font-size:17px;margin:24px 0 8px}
.verdict{display:inline-block;padding:2px 10px;border-radius:4px;font-weight:600}
.pass{background:#d9f2e3}.breach{background:#f9d6d2}
.inconclusive,.insufficient{background:#eee}
table{border-collapse:collapse;font-size:13px}
td,th{border:1px solid #ccc;padding:3px 8px;text-align:right}
td:first-child,th:first-child{text-align:left}
.chart{margin:12px 0}.chart figcaption{font-weight:600;font-size:14px}
.plot{fill:#fafafa;stroke:#bbb}.ytick{font-size:11px;text-anchor:end;fill:#555}
.xtick{font-size:11px;fill:#555}.xtick.end{text-anchor:end}
.warm{stroke:#888;stroke-dasharray:4 4}
.legend{list-style:none;padding:0;margin:4px 0;font-size:12px;display:flex;
flex-wrap:wrap;gap:4px 14px}
.sw{display:inline-block;width:12px;height:12px;margin-right:4px;vertical-align:middle}
"""


def render_html(summary: dict, rows: list, title: str = "RC perf soak") -> str:
    """Return the self-contained HTML report (inline CSS and SVG, no references)."""
    t0 = rows[0]["t"] if rows else 0.0
    warm = float(summary.get("warmup_s") or 0.0)
    series = series_by_process(rows)
    top = sorted(
        series.values(),
        key=lambda s: _last(s["private_mb"]) or 0.0,
        reverse=True,
    )[:TOP_N_CHART]
    charts = [
        svg_chart(
            label,
            [(f"{s['name']}[{s['pid']}]", s["t"], s[metric]) for s in top],
            t0,
            warm,
            unit,
        )
        for metric, label, unit in (
            ("private_mb", "Private bytes", "MB"),
            ("wset_mb", "Working set", "MB"),
            ("handles", "Handles", "count"),
            ("threads", "Threads", "count"),
            ("gdi", "GDI objects", "count"),
            ("user", "USER objects", "count"),
        )
    ]
    tot = totals(rows)
    ts = [t["t"] for t in tot]
    charts.extend(
        (
            svg_chart(
                "Total CPU",
                [("all sampled", ts, [t["cpu_pct"] for t in tot])],
                t0,
                warm,
                "percent of machine",
            ),
            svg_chart(
                "Total working set",
                [("all sampled", ts, [t["wset_mb"] for t in tot])],
                t0,
                warm,
                "MB",
            ),
        ),
    )
    cols = (
        "name",
        "pid",
        "verdict",
        "in_job",
        "post_warmup_samples",
        "window_s",
        "private_mb_last",
        "private_mb_per_h",
        "wset_mb_per_h",
        "handles_last",
        "handles_per_h",
        "threads_last",
        "threads_per_h",
        "monotonic_handles",
        "monotonic_threads",
    )
    head = "".join(f"<th>{c}</th>" for c in cols)
    body = "".join(
        "<tr>" + "".join(f"<td>{_fmt(p.get(c))}</td>" for c in cols) + "</tr>"
        for p in summary.get("processes", ())
    )
    breaches = (
        "".join(f"<li>{html.escape(b)}</li>" for b in summary.get("breaches", ()))
        or "<li>none</li>"
    )
    st = summary.get("state") or {}
    verdict = html.escape(str(summary.get("verdict")))
    st_name = html.escape(str(st.get("state")))
    st_verdict = html.escape(str(st.get("verdict")))
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        f"<title>{html.escape(title)}</title><style>{_CSS}</style></head><body>"
        f"<h1>{html.escape(title)}</h1>"
        f'<p>Verdict: <span class="verdict {verdict}">{verdict}</span> - '
        f"rows {summary.get('rows')}, "
        f"duration {summary.get('duration_s')} s, "
        f"warm-up {summary.get('warmup_s')} s, "
        f"post-warm-up rows {summary.get('post_warmup_rows')}, "
        f"max processes {summary.get('process_count_max')}</p>"
        f"<p>State {st_name}: CPU avg {_fmt(st.get('cpu_pct_avg'))} percent, "
        f"RAM total avg {_fmt(st.get('ram_mb_total_avg'))} MB ({st_verdict})</p>"
        f"<h2>Breaches</h2><ul>{breaches}</ul>"
        "<h2>Per process (slopes after warm-up)</h2>"
        f"<table><tr>{head}</tr>{body}</table>"
        f"<h2>Charts (top {TOP_N_CHART} by private bytes)</h2>{''.join(charts)}"
        "</body></html>\n"
    )


# ---------------------------------------------------------------- outputs / CLI


def _kit_lanes() -> ModuleType | None:
    try:
        return importlib.import_module("ops.fleet_kit.fleet_lanes")
    except (ImportError, OSError, RuntimeError):
        return None


def default_out_root() -> Path | None:
    """Return <sidecar>/RC/Build/perf, or None when the sidecar does not resolve."""
    kit = _kit_lanes()
    if kit is None:
        return None
    base = kit.sidecar_dir("RC", "Build")
    return None if base is None else Path(base) / "perf"


def write_outputs(
    out_dir: Path,
    summary: dict,
    rows: list,
    samples_src: Path | None = None,
) -> dict:
    """Write samples.jsonl (copied if elsewhere), summary.json and report.html."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    samples = out_dir / "samples.jsonl"
    if samples_src is not None and Path(samples_src).resolve() != samples.resolve():
        shutil.copyfile(samples_src, samples)
    paths = {
        "samples": samples,
        "summary": out_dir / "summary.json",
        "report": out_dir / "report.html",
    }
    _atomic(paths["summary"], json.dumps(summary, indent=2, ensure_ascii=True) + "\n")
    _atomic(paths["report"], render_html(summary, rows))
    return paths


def _atomic(path: Path, text: str) -> None:
    importlib.import_module("core.polled_json").atomic_write_bytes(path, text.encode("ascii", errors="replace"))


def main(argv: list | None = None) -> int:
    """CLI: sample (or re-judge --from-jsonl), write the outputs, exit by verdict."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sampler_mod.add_selector_args(ap)
    ap.add_argument(
        "--duration",
        type=float,
        default=1800.0,
        help="seconds to sample (default 30 min)",
    )
    ap.add_argument("--interval", type=float, default=10.0)
    ap.add_argument(
        "--warmup",
        type=float,
        default=None,
        help="seconds excluded from slopes (default budgets)",
    )
    ap.add_argument("--state", choices=STATES, default="none")
    ap.add_argument("--budgets", type=Path, default=BUDGETS_PATH)
    ap.add_argument("--out-root", type=Path, default=None)
    ap.add_argument(
        "--from-jsonl",
        type=Path,
        default=None,
        help="judge an existing samples file",
    )
    args = ap.parse_args(argv)
    try:
        budgets = load_budgets(args.budgets)
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"soak: budgets: {exc}\n")
        return EXIT_USAGE
    out_root = args.out_root or default_out_root()
    if out_root is None:
        sys.stderr.write("soak: no sidecar Build dir; pass --out-root\n")
        return EXIT_USAGE
    out_dir = Path(out_root) / time.strftime("%Y%m%d-%H%M%S")
    if args.from_jsonl is not None:
        rows = sampler_mod.load_jsonl(args.from_jsonl)
        src = args.from_jsonl
    else:
        try:
            # run() refuses a schedule that never ends; check it before the
            # first sample so it is the usage code, not a traceback.
            sampler_mod.check_schedule(args.duration, args.interval)
            smp = sampler_mod.Sampler(
                sampler_mod.parse_pid(args.pid),
                match=sampler_mod.split_match(args.match),
                exe_dir=args.exe_dir,
            )
        except ValueError as exc:
            sys.stderr.write(f"soak: {exc}\n")
            return EXIT_USAGE
        warm = budgets.get("leak_warmup_s") if args.warmup is None else args.warmup
        if args.duration <= float(warm or 0):
            sys.stderr.write(
                f"soak: duration {args.duration}s <= warm-up {warm}s; "
                "slopes will be inconclusive\n",
            )
        src = out_dir / "samples.jsonl"
        started = time.time()
        sampler_mod.run(smp, src, args.duration, args.interval)
        sys.stdout.write(f"soak: sampled {time.time() - started:.0f}s\n")
        rows = sampler_mod.load_jsonl(src)
    summary = analyze(rows, budgets, args.warmup, args.state)
    paths = write_outputs(out_dir, summary, rows, src)
    n_breach = len(summary.get("breaches", []))
    sys.stdout.write(
        f"soak: verdict {summary['verdict']}; {n_breach} breach(es); "
        f"report {paths['report']}\n",
    )
    for b in summary.get("breaches", ()):
        sys.stdout.write(f"soak: BREACH {b}\n")
    return exit_code(summary)


if __name__ == "__main__":
    sys.exit(main())
