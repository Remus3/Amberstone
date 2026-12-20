#!/usr/bin/env python
"""Generate both installer license pages from the site's legal pages.

One tool, two outputs (s185 C44 unified the C38 and C42 generators). Overwolf's
release rule (docs/AMBERSTONE_PUBLIC_APP.md section 2) wants every Amberstone
installer to show the Terms of Service and the Privacy Policy the operator
approved on 2026-12-08 before it installs anything. The approved wording lives
in site/terms.html and site/privacy.html and must not change, so each NSIS
license file is DERIVED from those two pages, never hand-copied:

    sources   site/terms.html, site/privacy.html (each <main>, minus div.toc)
    rc-shell  rc-shell/installer/license.txt (s185 C38, ADR-021 D5): a header
              naming both public URLs, upper-cased headings, "- " list items,
              site-relative and mailto links resolved to absolute targets.
              rc-shell/electron-builder.yml `nsis.license` names it.
    rc-gep    rc-gep/legal/installer-license.txt (s185 C42, REL-6): the pages
              as written, headings underlined, "  - " list items, a URL after
              an absolute http(s) link, a rule between the pages.
              rc-gep/package.json `build.nsis.license` names it.

Both are plain text (ASCII, LF, no BOM): electron-builder's NSIS target shows a
.txt license in the stock MUI license page, while an .html license needs the
EmbedHTML plugin and takes ONE file. Each paragraph and list item is one line
(the installer's text box wraps it), so nothing depends on the box width.

Both output paths are set EXPLICITLY in the builder configs: electron-builder
26.18 rewrites an AUTO-DISCOVERED license file in place with a UTF-8 BOM
(app-builder-lib targets/nsis/nsisLicense.js convertFileToUtf8WithBOMSync), but
never an explicit `nsis.license` (measured, s185 C38).

One parser reads the pages; each output has its own renderer, so each file stays
byte-identical to what its original generator wrote. The rc-gep renderer is
strict: a tag in <main> the parser does not know, a block nested in a block, or
a block or link left open, is an error (extend the generator), never silently
dropped. The rc-shell renderer tolerates those (it loses no text over them) but
both renderers refuse a page whose <main> holds no text or holds text outside
any block, because that text would be missing from the installer
(S144-T-2895, S144-T-2896).

Exit codes: 0 written / up to date, 1 --check found a stale file, 2 a source
page could not be read or rendered (one stderr line; nothing is written - every
target renders before the first write, S144-T-2899).

Deterministic: stdlib only, no timestamps. Guards (fail when a tracked file
drifts from the site pages; re-run this script after editing either page):
tests/test_installer_license_c38.py (rc-shell) and
tests/test_gep_installer_license_c42.py (rc-gep, plus an independent
word-for-word check against the pages).

Usage (from the repo root):
    python tools/build_installer_license.py [--target rc-shell|rc-gep|all] [--check]
"""
from __future__ import annotations

import argparse
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import urldefrag, urljoin, urlsplit

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Where core.polled_json is imported from; main() reads _PROJECT_ROOT at call
# time, so a test may point the tool at another tree without breaking imports.
_IMPORT_ROOT = _PROJECT_ROOT
SITE_BASE = "https://amberstone.lol/"
# (repo-relative source, public page name), in license order.
SOURCES = (("site/terms.html", "terms.html"), ("site/privacy.html", "privacy.html"))

HEADER = (
    "AMBERSTONE - TERMS OF SERVICE AND PRIVACY POLICY",
    "",
    (
        "Please read the Terms of Service and the Privacy Policy below. By "
        "installing Amberstone you agree to both. The current versions are "
        "always published at:"
    ),
    "Terms of Service: " + SITE_BASE + "terms.html",
    "Privacy Policy: " + SITE_BASE + "privacy.html",
)
GEP_PAGE_RULE = "=" * 72

_BLOCKS = frozenset({"h1", "h2", "h3", "p", "li"})
_INLINE = frozenset({"ul", "ol", "section", "strong", "em", "b", "i", "code", "br"})
_SKIP_CLASSES = frozenset({"toc"})
_WS = re.compile(r"\s+")
_ABSOLUTE = re.compile(r"https?://")

# A block is (tag, segments). A segment is ("text", data), ("br", "") or
# ("link", href, link_text).
Segment = tuple[str, ...]
Block = tuple[str, list[Segment]]


def default_sources(root: Path = _PROJECT_ROOT) -> tuple[Path, ...]:
    """Return the two site pages under ``root``, in license order."""
    return tuple(root / rel for rel, _public in SOURCES)


class _LegalText(HTMLParser):
    """Collect (tag, segments) blocks from <main>, skipping the table of contents.

    Tolerant: an unknown tag, a nested block or a block / link left open is
    recorded in ``problems`` (its text is still kept), and the renderer decides
    whether that is an error. Text in <main> outside any block cannot be kept;
    it is recorded in both ``problems`` and ``lost`` (S144-T-2896).
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self.problems: list[str] = []
        self.lost: list[str] = []
        self._in_main = False
        self._skip_depth = 0
        self._block: str | None = None
        self._segs: list[Segment] = []
        self._link: tuple[str, list[str]] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: (v or "") for k, v in attrs}
        if tag == "main":
            self._in_main = True
            return
        if not self._in_main:
            return
        if tag == "div":
            if self._skip_depth or _SKIP_CLASSES & set(a.get("class", "").split()):
                self._skip_depth += 1
            return
        if self._skip_depth:
            return
        self._start_visible(tag, a)

    def _start_visible(self, tag: str, a: dict[str, str]) -> None:
        if tag in _BLOCKS:
            if self._block is None:
                self._block, self._segs = tag, []
            else:
                self.problems.append(f"nested block <{tag}> inside <{self._block}>")
        elif tag == "a":
            if self._block is not None:
                if self._link is not None:
                    self.problems.append("unclosed <a> before another <a>")
                    self._flush_link()
                self._link = (a.get("href", ""), [])
            else:
                self.problems.append("unexpected <a> in <main>; extend the generator")  # outside a block
        elif tag == "br":
            if self._block is not None:
                self._segs.append(("br", ""))
        elif tag not in _INLINE:
            self.problems.append(f"unexpected <{tag}> in <main>; extend the generator")

    def _flush_link(self) -> None:
        if self._link is not None:
            href, parts = self._link
            self._segs.append(("link", href, "".join(parts)))
            self._link = None

    def _end_block(self) -> None:
        if self._block is None:
            return
        if self._link is not None:
            self.problems.append(f"unclosed <a> inside <{self._block}>")
            self._flush_link()
        self.blocks.append((self._block, self._segs))
        self._block, self._segs = None, []

    def _end_open_block(self, where: str) -> None:
        if self._block is not None:
            self.problems.append(f"unclosed <{self._block}> at {where}")
            self._end_block()

    def close(self) -> None:
        """Flush the buffered input, then keep any block still open at the end."""
        super().close()
        if self._in_main:
            self._end_open_block("end of input")

    def handle_endtag(self, tag: str) -> None:
        if tag == "main":
            if self._in_main and not self._skip_depth:
                self._end_open_block("</main>")
            self._in_main = False
            return
        if not self._in_main:
            return
        if tag == "div":
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag == "a" and self._link is not None:
            self._flush_link()
        elif tag == self._block:
            self._end_block()

    def handle_data(self, data: str) -> None:
        if not self._in_main or self._skip_depth:
            return
        if self._block is None:
            stray = " ".join(data.split())
            if stray:
                msg = f"text outside a block in <main>: {stray[:40]!r}"
                self.problems.append(msg)
                self.lost.append(msg)
            return
        if self._link is not None:
            self._link[1].append(data)
        else:
            self._segs.append(("text", data))


def parse_page(html: str) -> _LegalText:
    """Parse one legal page's <main> into blocks (and any problems)."""
    parser = _LegalText()
    parser.feed(html)
    parser.close()
    return parser


# --- rc-shell (s185 C38) ----------------------------------------------------


def link_suffix(href: str, text: str) -> str:
    """Return what follows a link's text in rc-shell: its absolute target, or nothing.

    The suffix is `` (<target>)`` for an external, mailto or site-relative link
    whose target the text does not already show; an empty string otherwise.
    An href with a scheme (``https:``, ``tel:``) is shown as written, fragment
    included, never site-prefixed; any other href (``faq.html``, ``/faq.html``,
    ``//host/x``) resolves against the site, without its fragment (S144-T-2898).
    """
    href = href.strip()
    if not href or href.startswith("#"):
        return ""
    if href.startswith("mailto:"):
        target = href[len("mailto:"):]
    elif urlsplit(href).scheme:
        target = href
    else:
        target = urldefrag(urljoin(SITE_BASE, href))[0]
    return "" if target in text else " (" + target + ")"


def _shell_text(segs: list[Segment]) -> str:
    out: list[str] = []
    for seg in segs:
        if seg[0] == "text":
            out.append(seg[1])
        elif seg[0] == "br":
            out.append(" ")  # S144-T-2897: a line break separates words
        elif seg[0] == "link":
            out += [seg[2], link_suffix(seg[1], seg[2])]
    return " ".join("".join(out).split())


def page_lines(html: str) -> list[str]:
    """Render one legal page as rc-shell plain-text lines.

    Headings are upper-cased; paragraphs and ``- `` list items are one per line.

    Raises:
        ValueError: when <main> holds text outside any block, or no text at all.

    """
    parser = parse_page(html)
    if parser.lost:
        raise ValueError(parser.lost[0])
    out: list[str] = []
    prev = ""
    for tag, segs in parser.blocks:
        text = _shell_text(segs)
        if not text:
            continue
        if prev == "li" and tag != "li":
            out.append("")  # a list ends with a blank line
        prev = tag
        if tag == "h1":
            out += ["", "=" * 8, text.upper(), ""]
        elif tag in {"h2", "h3"}:
            out += ["", text.upper()]
        elif tag == "li":
            out.append("- " + text)
        else:
            out += [text, ""]
    if not out:
        msg = "no <main> text found"
        raise ValueError(msg)
    return out


def render_shell(sources: Sequence[Path] | None = None) -> str:
    """Render the rc-shell license text: ASCII, LF line ends, one trailing newline.

    A non-ASCII character in a source page raises UnicodeEncodeError (a
    ValueError); a page with no <main> text raises ValueError (S144-T-2895).
    """
    pages = default_sources() if sources is None else tuple(sources)
    lines = list(HEADER)
    for src, (_rel, public) in zip(pages, SOURCES, strict=True):
        lines += page_lines(Path(src).read_text(encoding="utf-8"))
        lines += ["", "Published at: " + SITE_BASE + public]
    text = "\n".join(lines).strip("\n") + "\n"
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    text.encode("ascii")
    return text


# --- rc-gep (s185 C42) ------------------------------------------------------


def _gep_text(segs: list[Segment]) -> str:
    out: list[str] = []
    for seg in segs:
        if seg[0] == "text":
            out.append(seg[1])
        elif seg[0] == "br":
            out.append(" ")
        else:
            href, link_text = seg[1], seg[2]
            out.append(link_text)
            if _ABSOLUTE.match(href) and href != _WS.sub(" ", link_text).strip():
                out.append(" (" + href + ")")
    return _WS.sub(" ", "".join(out)).strip()


def page_blocks(page_html: str) -> list[tuple[str, str]]:
    """Return the rc-gep (tag, text) blocks of one page; strict about the markup.

    Raises:
        ValueError: on an unknown tag or a nested block in <main>, or no text.

    """
    parser = parse_page(page_html)
    if parser.problems:
        raise ValueError(parser.problems[0])
    blocks = [(tag, _gep_text(segs)) for tag, segs in parser.blocks]
    blocks = [(tag, text) for tag, text in blocks if text]
    if not blocks:
        msg = "no <main> text found"
        raise ValueError(msg)
    return blocks


def _render_gep_page(blocks: list[tuple[str, str]]) -> list[str]:
    lines: list[str] = []
    for tag, text in blocks:
        if tag == "li":
            lines.append("  - " + text)
            continue
        if lines and lines[-1]:
            lines.append("")
        if tag == "h1":
            lines += [text, "=" * len(text), ""]
        elif tag in {"h2", "h3"}:
            lines += [text, "-" * len(text), ""]
        else:
            lines += [text, ""]
    while lines and not lines[-1]:
        lines.pop()
    return lines


def render_gep(sources: Sequence[Path] | None = None) -> str:
    """Render the rc-gep license text (ASCII, LF, one trailing newline).

    Raises:
        ValueError: when the rendered text is not ASCII.

    """
    pages = default_sources() if sources is None else tuple(sources)
    parts = [
        "\n".join(_render_gep_page(page_blocks(Path(src).read_bytes().decode("utf-8"))))
        for src in pages
    ]
    text = ("\n\n" + GEP_PAGE_RULE + "\n\n").join(parts) + "\n"
    try:
        text.encode("ascii")
    except UnicodeEncodeError as exc:
        msg = f"license text is not ASCII: {exc}"
        raise ValueError(msg) from exc
    return text


# --- targets and CLI --------------------------------------------------------


class Target(NamedTuple):
    """One installer license output.

    A NamedTuple, not a dataclass: the rc-gep guard loads this file by path
    (importlib, never in sys.modules), which a dataclass cannot survive.
    """

    name: str
    output: str  # repo-relative path of the tracked file
    nsis_license: str  # the path the package's builder config names
    builder_config: str  # repo-relative path of that config
    renderer: Callable[[Sequence[Path] | None], str]


TARGETS: dict[str, Target] = {
    "rc-shell": Target(
        "rc-shell",
        "rc-shell/installer/license.txt",
        "installer/license.txt",
        "rc-shell/electron-builder.yml",
        render_shell,
    ),
    "rc-gep": Target(
        "rc-gep",
        "rc-gep/legal/installer-license.txt",
        "legal/installer-license.txt",
        "rc-gep/package.json",
        render_gep,
    ),
}


def render(target: str, sources: Sequence[Path] | None = None) -> str:
    """Render one target's license text from ``sources`` (default: the site pages)."""
    return TARGETS[target].renderer(sources)


def _rendered(target: str, root: Path) -> bytes:
    return render(target, default_sources(root)).encode("ascii")


def _matches(out: Path, data: bytes) -> bool:
    return out.is_file() and out.read_bytes() == data


def _write_bytes(out: Path, data: bytes) -> bool:
    """Write ``data`` to ``out`` atomically unless it already holds it; True on a write.

    RM-258 / RM-261: through core.polled_json.atomic_write_bytes (per-writer
    scratch name, fsync, bounded WinError 5 retry), never a hand-rolled
    destination-derived tmp then rename.
    """
    if _matches(out, data):
        return False
    out.parent.mkdir(parents=True, exist_ok=True)
    project = str(_IMPORT_ROOT)
    if project not in sys.path:
        sys.path.insert(0, project)
    from core.polled_json import atomic_write_bytes

    atomic_write_bytes(out, data)
    return True


def write(target: str, root: Path | None = None) -> bool:
    """Write one target atomically; True when its bytes changed."""
    root = _PROJECT_ROOT if root is None else root
    return _write_bytes(root / TARGETS[target].output, _rendered(target, root))


def is_current(target: str, root: Path | None = None) -> bool:
    """Return True when the tracked file equals what the generator renders."""
    root = _PROJECT_ROOT if root is None else root
    return _matches(root / TARGETS[target].output, _rendered(target, root))


def _one_line(exc: BaseException) -> str:
    return " ".join(f"{type(exc).__name__}: {exc}".split())


def main(argv: Sequence[str] | None = None) -> int:
    """Write the license texts, or with --check exit 1 when one is stale.

    Every selected target renders before anything is written or compared, so
    a source page that cannot be read or rendered is exit 2 with one stderr
    line and no file touched (S144-T-2899), never a traceback whose exit 1
    reads like "stale" to a --check caller.
    """
    ap = argparse.ArgumentParser(description="Generate the installer license texts.")
    ap.add_argument("--target", choices=[*TARGETS, "all"], default="all", help="which output (default all)")
    ap.add_argument("--check", action="store_true", help="exit 1 if a file is stale")
    args = ap.parse_args(argv)
    root = _PROJECT_ROOT
    names = list(TARGETS) if args.target == "all" else [args.target]
    try:
        rendered = {name: _rendered(name, root) for name in names}
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"build_installer_license: cannot render: {_one_line(exc)}\n")
        return 2
    stale = 0
    for name in names:
        output = TARGETS[name].output
        out = root / output
        try:
            if args.check:
                ok = _matches(out, rendered[name])
                stale += not ok
                state = "up to date" if ok else "STALE - run tools/build_installer_license.py"
            else:
                state = "written" if _write_bytes(out, rendered[name]) else "unchanged"
        except OSError as exc:
            sys.stderr.write(f"build_installer_license: {output}: {_one_line(exc)}\n")
            return 2
        sys.stdout.write(f"{output}: {state}\n")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
