"""Generate the rc-gep installer license page from the site's legal pages.

s185 C42 (REL-6). Overwolf requires the Amberstone installer to show the
Terms of Use and the Privacy Policy for acceptance. The approved wording lives
in site/terms.html and site/privacy.html and must not change, so the NSIS
license file is DERIVED from those two pages, never hand-copied.

Format: plain text (.txt). electron-builder's NSIS target shows a .txt
license in the stock MUI license page (a RichEdit control); an .html license
needs the EmbedHTML plugin and takes ONE file, and the site pages carry
navigation, a stylesheet and relative links that would not resolve inside an
installer. Plain text keeps every word, renders the same on every Windows
build, and both pages fit one file.

What is kept: the text of each page's <main>, in order: headings, the dated
line, paragraphs and list items. Inline markup (strong, links) is reduced to
its text; an absolute http(s) link also gets its URL in parentheses, because a
plain-text page cannot carry the link. What is dropped: the page chrome
outside <main> and the in-page contents list (div.toc), which only repeats
the section headings as links.

Usage (from the repo root):
    python tools/gen_gep_installer_license.py          # rewrite the file
    python tools/gen_gep_installer_license.py --check  # exit 1 on drift

Guard: tests/test_gep_installer_license_c42.py.

ASCII only. No em/en dashes, no smart quotes.
"""

from __future__ import annotations

import argparse
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCES = (REPO_ROOT / "site" / "terms.html", REPO_ROOT / "site" / "privacy.html")
OUTPUT = REPO_ROOT / "rc-gep" / "legal" / "installer-license.txt"
# The path rc-gep/package.json build.nsis.license names (relative to rc-gep/).
NSIS_LICENSE_REL = "legal/installer-license.txt"

PAGE_RULE = "=" * 72
_BLOCK_TAGS = {"h1", "h2", "h3", "p", "li"}
_WS = re.compile(r"\s+")


class _MainText(HTMLParser):
    """Collect (tag, text) blocks from <main>, skipping div.toc."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []
        self._in_main = 0
        self._skip_depth = 0  # >0 while inside div.toc
        self._div_stack: list[bool] = []  # True for the toc div
        self._block: str | None = None
        self._buf: list[str] = []
        self._href: str | None = None
        self._link_text: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "main":
            self._in_main += 1
            return
        if not self._in_main:
            return
        if tag == "div":
            is_toc = "toc" in (a.get("class") or "").split()
            self._div_stack.append(is_toc)
            if is_toc:
                self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag in _BLOCK_TAGS:
            if self._block is not None:
                raise ValueError(f"nested block <{tag}> inside <{self._block}>")
            self._block = tag
            self._buf = []
        elif tag == "a" and self._block is not None:
            self._href = a.get("href") or ""
            self._link_text = []
        elif tag in {"ul", "ol", "section", "strong", "em", "b", "i", "code", "br"}:
            if tag == "br" and self._block is not None:
                self._buf.append(" ")
        else:
            raise ValueError(f"unexpected <{tag}> in <main>; extend the generator")

    def handle_endtag(self, tag):
        if tag == "main":
            self._in_main -= 1
            return
        if not self._in_main:
            return
        if tag == "div":
            if self._div_stack and self._div_stack.pop():
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag == "a" and self._href is not None:
            href = self._href
            text = _WS.sub(" ", "".join(self._link_text)).strip()
            self._href = None
            if re.match(r"https?://", href) and href != text:
                self._buf.append(" (" + href + ")")
        elif tag == self._block:
            text = _WS.sub(" ", "".join(self._buf)).strip()
            if text:
                self.blocks.append((tag, text))
            self._block = None
            self._buf = []

    def handle_data(self, data):
        if not self._in_main or self._skip_depth or self._block is None:
            return
        self._buf.append(data)
        if self._href is not None:
            self._link_text.append(data)


def page_blocks(page_html: str) -> list[tuple[str, str]]:
    parser = _MainText()
    parser.feed(page_html)
    parser.close()
    if not parser.blocks:
        raise ValueError("no <main> text found")
    return parser.blocks


def _render_page(blocks: list[tuple[str, str]]) -> list[str]:
    lines: list[str] = []
    for tag, text in blocks:
        if tag == "li":
            lines.append("  - " + text)
            continue
        if lines and lines[-1] != "":
            lines.append("")
        if tag == "h1":
            lines += [text, "=" * len(text), ""]
        elif tag in {"h2", "h3"}:
            lines += [text, "-" * len(text), ""]
        else:
            lines += [text, ""]
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def render(sources=SOURCES) -> str:
    """Return the license text (ASCII, LF, one trailing newline)."""
    parts: list[str] = []
    for src in sources:
        raw = Path(src).read_bytes().decode("utf-8")
        page = "\n".join(_render_page(page_blocks(raw)))
        parts.append(page)
    text = ("\n\n" + PAGE_RULE + "\n\n").join(parts) + "\n"
    try:
        text.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError(f"license text is not ASCII: {exc}") from exc
    return text


def write(target: Path = OUTPUT) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(render().encode("ascii"))
    tmp.replace(target)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if the file differs")
    args = ap.parse_args(argv)
    if args.check:
        want = render().encode("ascii")
        have = OUTPUT.read_bytes() if OUTPUT.exists() else b""
        if have != want:
            print("installer license is stale: run python tools/gen_gep_installer_license.py")
            return 1
        print("installer license up to date")
        return 0
    write()
    print("wrote " + OUTPUT.relative_to(REPO_ROOT).as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main())
