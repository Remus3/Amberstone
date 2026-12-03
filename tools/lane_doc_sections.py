"""Print the parts of a lane doc (tools/headless-<lane>.md) a lane worker must read.

The rotating lane directive used to inline the whole lane doc. Most of each doc is
the sections a lane directive overrides (push, CI, dual suite, wrap, banner) plus
the three standing banners every doc repeats. This prints:
  - the doc's own preamble, minus those three banners and the frontmatter
  - every section in MUST, and every numbered section the map does not know
  - a one-line index of the ON_DEMAND sections, each with its read trigger

An unclassified section prints in full, so a section added to a doc is read rather
than lost. A named section missing from a doc exits 2: the worker then reads the
whole doc. Nothing here deletes or edits a lane doc; every section stays reachable.

A section heading is a `## N.` or `### N.` line OUTSIDE a fenced code block (``` or
~~~); `### 4.1 x` is not one, it stays in section 4. Anything that would lose text
fails closed with exit 2 instead: a section number used twice, an unclosed fence that
hides a mapped section, an unreadable or non-UTF-8 doc, a lane with no map, an
absent --section. A leading BOM is ignored.

Usage:
  python tools/lane_doc_sections.py <lane>                 the pre-flight read
  python tools/lane_doc_sections.py <lane> --section <n>   one on-demand section
Long form: docs/LANE_PROMPT_REFERENCE.md.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# "## 4. Title" or "### 4." - never "### 4.1 Sub" (a subsection stays in its parent).
HEADING = re.compile(r"^#{2,3} (\d+)\.(?:[ \t][^\n]*)?$")
# CommonMark fence opener: up to 3 spaces, then 3+ backticks or 3+ tildes.
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
BANNERS = ("> **SUBAGENT-FIRST", "> **DISPATCH", "> **RACE GUARDS")
SUPERSEDED = "superseded by the directive; read only if the directive is silent"

MAP: dict[str, dict] = {
    "ds": {
        "must": ("1", "2", "4", "6", "10"),
        "on_demand": {
            "3": "before believing a registry-count or ASCII-hygiene test failure",
            "5": "when a spec or finding involves a default-flip",
            "7": "when writing a Tier-2 / ENGINE_VERSION spec",
            "8": "when writing a DS restart MERGER FOLLOW-UP (a lane never restarts DS)",
            "9": SUPERSEDED,
            "11": SUPERSEDED,
        },
    },
    "gated": {
        "must": ("0", "1", "2", "3", "4", "7"),
        "on_demand": {
            "5": "when classifying a change's tier",
            "6": "before committing an edit to docs/LIVE_GAME_GATED_SYNC.md",
        },
    },
    "queue": {
        "must": ("1", "2", "4", "6", "12", "13"),
        "on_demand": {
            "3": "only when rows 1-7 of the directive are all closed, taken or blocked",
            "5": SUPERSEDED + " (a lane never mints an id)",
            "7": SUPERSEDED,
            "8": SUPERSEDED,
            "9": SUPERSEDED,
            "10": SUPERSEDED,
            "11": SUPERSEDED,
            "14": SUPERSEDED,
        },
    },
    "repo": {
        "must": ("1", "3", "5", "6", "8", "9", "11"),
        "on_demand": {
            "2": "before reading any area outside the worktree (writing there is suspended)",
            "4": "if a row names ops/loop/slots.py or ops/loop/winmutex.py (never edit them)",
            "7": "before any rename, move or module split",
            "10": SUPERSEDED + " (the guards in its step 2 are in the lane section)",
            "12": SUPERSEDED,
        },
    },
    "research": {
        "must": ("1", "2", "3", "4", "5", "6", "7", "9"),
        "on_demand": {"8": SUPERSEDED, "10": SUPERSEDED},
    },
    "true-audit": {
        "must": ("1", "2", "3", "4", "5", "6", "7", "8", "10"),
        "on_demand": {
            "9": SUPERSEDED + " (its backfill step is in the lane section)",
            "11": SUPERSEDED,
        },
    },
    "uiux": {
        "must": ("1", "2", "3", "4", "5", "6", "7", "9"),
        "on_demand": {
            "8": SUPERSEDED + " (its QA-doc step is in the lane section)",
            "10": SUPERSEDED,
        },
    },
}


class MapError(Exception):
    """The map names a doc or section that is not there."""


def doc_path(lane: str, root: Path = ROOT) -> Path:
    # Only a mapped lane names a doc: the path is never built from a raw name.
    if lane not in MAP:
        raise MapError(f"no section map for lane {lane!r}")
    return root / "tools" / f"headless-{lane}.md"


def _read_doc(lane: str, root: Path) -> str:
    path = doc_path(lane, root)
    if not path.is_file():
        raise MapError(f"lane doc missing: {path.name}")
    try:
        # utf-8-sig: a BOM must not hide the frontmatter or the first heading.
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise MapError(f"lane doc unreadable: {path.name} ({type(exc).__name__})") from exc


def _heading_marks(text: str) -> list[tuple[int, str]]:
    """(offset, number) of every section heading outside a fenced code block."""
    marks: list[tuple[int, str]] = []
    fence = ""
    pos = 0
    for line in text.split("\n"):
        opener = FENCE.match(line)
        if not fence:
            if opener:
                fence = opener.group(1)
            else:
                heading = HEADING.match(line)
                if heading:
                    marks.append((pos, heading.group(1)))
        elif (opener and opener.group(1)[0] == fence[0]
              and len(opener.group(1)) >= len(fence) and not line[opener.end():].strip()):
            fence = ""
        pos += len(line) + 1
    return marks


def split_doc(text: str) -> tuple[str, dict[str, str]]:
    """Return (preamble, {section number: heading + body}). Numbered headings only.

    Raises MapError on a section number used twice: keeping either copy would drop
    the other one's text without a word.
    """
    text = text.replace("\r\n", "\n")
    marks = _heading_marks(text)
    pre = text[: marks[0][0]] if marks else text
    sections: dict[str, str] = {}
    for i, (start, num) in enumerate(marks):
        if num in sections:
            raise MapError(f"duplicate section {num}")
        end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        sections[num] = text[start:end].rstrip() + "\n"
    return pre, sections


def strip_preamble(pre: str) -> str:
    """Drop the frontmatter and the three standing banners; keep everything else."""
    pre = pre.removeprefix("\ufeff")
    if pre.startswith("---\n"):
        end = pre.find("\n---\n", 3)
        if end != -1:
            pre = pre[end + 5:]
    keep = []
    for raw_para in re.split(r"\n\s*\n", pre):
        para = raw_para
        if para.lstrip().startswith(BANNERS):
            # Drop the banner's own quote lines only; prose glued to it is kept.
            lines = para.split("\n")
            while lines and (lines[0].lstrip().startswith(">") or not lines[0].strip()):
                lines.pop(0)
            para = "\n".join(lines)
        if para.strip():
            keep.append(para.strip("\n"))
    return "\n\n".join(keep) + "\n"


def must_read(lane: str, root: Path = ROOT) -> str:
    path = doc_path(lane, root)
    cfg = MAP[lane]
    pre, sections = split_doc(_read_doc(lane, root))
    known = set(cfg["must"]) | set(cfg["on_demand"])
    missing = sorted(known - set(sections))
    if missing:
        raise MapError(f"{path.name}: map names absent section(s) {missing}")
    out = [f"LANE DOC {path.name}, required parts. Your directive wins wherever they differ.\n",
           strip_preamble(pre)]
    for num, body in sections.items():
        if num not in cfg["on_demand"]:  # MUST, or unclassified: read it
            out.append(body)
    index = [f"  section {num}: {why}" for num, why in cfg["on_demand"].items()]
    out.append(f"ON-DEMAND (python tools/lane_doc_sections.py {lane} --section <n>):\n"
               + "\n".join(index) + "\n")
    return "\n".join(out)


def one_section(lane: str, num: str, root: Path = ROOT) -> str:
    path = doc_path(lane, root)
    _pre, sections = split_doc(_read_doc(lane, root))
    if num not in sections:
        raise MapError(f"{path.name}: no section {num!r}")
    return sections[num]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("lane", choices=sorted(MAP))
    ap.add_argument("--section", help="print this one section")
    args = ap.parse_args(argv)
    try:
        # `is not None`: an empty --section is refused, never the whole pre-flight read.
        if args.section is not None:
            text = one_section(args.lane, args.section, ROOT)
        else:
            text = must_read(args.lane, ROOT)
    except MapError as exc:
        print(f"lane_doc_sections: {exc}. Read the whole lane doc instead.", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(text.encode("ascii", "replace"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
