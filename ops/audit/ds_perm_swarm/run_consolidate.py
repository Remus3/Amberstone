"""DSP10 CLI: write the consolidated mismatch report (worst-N anchor-matched champ-
modes, DS-top vs buried empirical winners) to report/dsp10_consolidated.{json,md}.

    python ops/audit/ds_perm_swarm/run_consolidate.py [--db PATH] [--cross-eval-dir DIR]
        [--out-dir DIR] [--top-k 6] [--min-item-n 5] [--worst-n 40]

Needs the gitignored data/rewind_history.db present (dev box / Legion). The hermetic
tests synthesize their own sqlite + cross-eval fixtures and never touch it.

Exit codes: 0 = both reports written; 2 = an input was refused (a negative size, a
missing / unreadable db or cross-eval dir, a malformed cross-eval file, or inputs
that leave nothing to consolidate) and NOTHING was written, so the committed report
is never overwritten by an empty one; 1 = the report could not be published (a
non-finite number in it, or an unwritable out dir). Every refusal is one "[dsp10]"
line on stdout, never a traceback. argparse usage errors keep argparse's own exit 2.

The db is opened strictly read-only through a percent-encoded file URI, so a '#',
'%' or space in its path names that file and nothing else (S144-T-1526).
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.polled_json import atomic_write_bytes  # noqa: E402

from ops.audit.ds_perm_swarm.consolidate import consolidate  # noqa: E402
from ops.audit.ds_perm_swarm.cross_eval_loader import CrossEval, load_cross_eval  # noqa: E402
from ops.audit.ds_perm_swarm.perm_score import PermConfig  # noqa: E402
from ops.audit.ds_perm_swarm.win_anchor import compute_win_rates  # noqa: E402

_DEFAULT_DB = _ROOT / "data" / "rewind_history.db"
_DEFAULT_CE = _ROOT / "ops" / "audit" / "ds_cross_eval" / "data"
_DEFAULT_OUT = _ROOT / "ops" / "audit" / "ds_perm_swarm" / "report"

EXIT_OK = 0
EXIT_WRITE = 1
EXIT_INPUT = 2

_JSON_NAME = "dsp10_consolidated.json"
_MD_NAME = "dsp10_consolidated.md"

# (flag, argparse dest) for every size the report config carries; each must be >= 0.
_SIZE_FLAGS = (("--top-k", "top_k"), ("--min-item-n", "min_item_n"), ("--worst-n", "worst_n"))

# What a malformed cross-eval file raises inside the loader: unreadable (OSError),
# undecodable / bad JSON / bad number (ValueError, incl. UnicodeDecodeError and
# JSONDecodeError), a missing key (KeyError), a wrong-typed value (TypeError) or a
# wrong-typed container (AttributeError, e.g. a list where a dict is read with .get).
_CE_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError)


class _RefusedError(Exception):
    """An input or output the CLI declines, carrying its exit code and one-line reason."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def _atomic_write(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def _ro_uri(db: Path) -> str:
    """Read-only sqlite URI for db: resolved and percent-encoded by Path.as_uri.

    A raw f"file:{db}?mode=ro" let a '#' in the path start a URI fragment (dropping
    mode=ro and opening - creating - a different, truncated name read-write) and a
    '%xx' in the path decode to another name.
    """
    return db.resolve().as_uri() + "?mode=ro"


def _load_cross_evals(ce_dir: Path) -> dict[str, CrossEval]:
    """name (file stem) -> CrossEval, like load_cross_eval_dir, naming a bad file."""
    out: dict[str, CrossEval] = {}
    for p in sorted(ce_dir.glob("*.json")):
        try:
            out[p.stem] = load_cross_eval(p)
        except _CE_ERRORS as exc:
            raise _RefusedError(
                EXIT_INPUT,
                f"cross-eval file {p.name} in {ce_dir} is malformed: "
                f"{type(exc).__name__}: {exc}",
            ) from exc
    return out


def _read_win_rates(db: Path) -> dict:
    try:
        conn = sqlite3.connect(_ro_uri(db), uri=True)
        try:
            return compute_win_rates(conn)
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise _RefusedError(
            EXIT_INPUT, f"rewind db {db} is unreadable: {type(exc).__name__}: {exc}"
        ) from exc


def _render_md(report: dict) -> str:
    cfg = report["config"]
    lines = [
        "# DS Permutation Swarm - Consolidated Mismatch Report (DSP10)",
        "",
        f"top_k={cfg['top_k']} min_item_n={cfg['min_item_n']} worst_n={cfg['worst_n']}",
        f"consolidated (anchor-matched, scored) champ-modes: {report['n_consolidated']}",
        "",
        "Each row: DS-favored top-K (union across target-preset buckets, with live "
        "rewind n/wr) vs the above-baseline empirical winners DS buries. A per-champion "
        "fix should lift the buried winners; an empty buried list = DS already favors "
        "the winners (the negative lift is thin-sample / cost-axis noise).",
        "",
    ]
    for m in report["worst"]:
        lines.append(
            f"## {m['champion']} ({m['mode']}) - {m['scorer']}/{m['archetype']} "
            f"- n={m['n_games']} base_wr={m['baseline_wr']} mean_lift={m['mean_lift']}"
        )
        lines.append("")
        lines.append("DS top (rank: item [rewind n/wr]):")
        ds = ", ".join(
            f"{v['best_rank']}:{v['name']}"
            f"[{v['rewind_n']}/{v['rewind_wr'] if v['rewind_wr'] is not None else '-'}]"
            for v in m["ds_top"]
        )
        lines.append(f"  {ds or '(none)'}")
        lines.append("")
        if m["buried_winners"]:
            lines.append("BURIED winners (item n/wr +lift):")
            bw = ", ".join(
                f"{b['name']}[{b['n']}/{b['wr']} +{b['lift_over_baseline']}]"
                for b in m["buried_winners"]
            )
            lines.append(f"  {bw}")
        else:
            lines.append("BURIED winners: (none - DS already favors the winning items)")
        lines.append("")
    return "\n".join(lines)


def _build(args: argparse.Namespace) -> tuple[Path, dict, str, str]:
    """Validate every input and render both bodies; writes nothing."""
    for flag, dest in _SIZE_FLAGS:
        value = getattr(args, dest)
        if value < 0:
            raise _RefusedError(EXIT_INPUT, f"{flag} must be >= 0, got {value}")

    db = Path(args.db)
    if not db.is_file():
        reason = "is not a file" if db.exists() else "not found"
        raise _RefusedError(EXIT_INPUT, f"rewind db {reason}: {db} (gitignored; run where it exists)")
    ce_dir = Path(args.cross_eval_dir)
    if not ce_dir.is_dir():
        reason = "is not a directory" if ce_dir.exists() else "not found"
        raise _RefusedError(EXIT_INPUT, f"cross-eval dir {reason}: {ce_dir}")

    cross = _load_cross_evals(ce_dir)
    if not cross:
        raise _RefusedError(
            EXIT_INPUT, f"no <Champ>.json in cross-eval dir {ce_dir}; nothing to consolidate"
        )
    win = _read_win_rates(db)
    if not win:
        raise _RefusedError(
            EXIT_INPUT, f"rewind db {db} has no ARAM / SR champion rows; nothing to consolidate"
        )

    cfg = PermConfig(top_k=args.top_k, min_item_n=args.min_item_n)
    report = consolidate(cross, win, cfg, worst_n=args.worst_n)
    try:
        body_json = json.dumps(report, indent=2, allow_nan=False)
    except ValueError as exc:
        raise _RefusedError(
            EXIT_WRITE, f"report carries a non-finite number ({exc}); nothing written"
        ) from exc
    # Render before either write, so a render error never half-publishes the pair.
    body_md = _render_md(report)
    return Path(args.out_dir), report, body_json, body_md


def _publish(out: Path, body_json: str, body_md: str) -> None:
    written: list[str] = []
    for name, text in ((_JSON_NAME, body_json), (_MD_NAME, body_md)):
        try:
            _atomic_write(out / name, text)
        except OSError as exc:
            already = f" ({', '.join(written)} already replaced)" if written else ""
            raise _RefusedError(
                EXIT_WRITE, f"cannot write {name} in {out}: {type(exc).__name__}: {exc}{already}"
            ) from exc
        written.append(name)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="DSP10 consolidated mismatch report")
    ap.add_argument("--db", default=str(_DEFAULT_DB))
    ap.add_argument("--cross-eval-dir", default=str(_DEFAULT_CE))
    ap.add_argument("--out-dir", default=str(_DEFAULT_OUT))
    ap.add_argument("--top-k", type=int, default=6)
    ap.add_argument("--min-item-n", type=int, default=5)
    ap.add_argument("--worst-n", type=int, default=40)
    args = ap.parse_args(argv)

    try:
        out, report, body_json, body_md = _build(args)
        _publish(out, body_json, body_md)
    except _RefusedError as refused:
        print(f"[dsp10] {refused}")
        return refused.code
    print(
        f"[dsp10] consolidated {report['n_consolidated']} champ-modes; "
        f"wrote worst {len(report['worst'])} to {out}"
    )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
