#!/usr/bin/env python
"""Generate the Amberstone installer license page text (s185 C38, ADR-021 D5).

The NSIS installer (rc-shell/electron-builder.yml `nsis.license`) shows the Terms
of Service and the Privacy Policy the operator approved on 2026-12-08, with their
public URLs, before it installs anything (Overwolf's release rule,
docs/AMBERSTONE_PUBLIC_APP.md section 2). This script turns the two site pages
into one plain-text file:

    sources  site/terms.html, site/privacy.html (each <main>, minus the TOC)
    output   rc-shell/installer/license.txt (tracked; ASCII, LF, no BOM)

The output path is set EXPLICITLY in the builder config: electron-builder 26.18
rewrites an AUTO-DISCOVERED license file in place with a UTF-8 BOM
(app-builder-lib targets/nsis/nsisLicense.js convertFileToUtf8WithBOMSync), but
never an explicit `nsis.license` (measured, s185 C38). Each paragraph and list
item is one line (the installer's text box wraps it), so nothing depends on the
box width.

Deterministic: stdlib only, no timestamps. tests/test_installer_license_c38.py
fails when the tracked file drifts from the site pages; re-run this script after
editing either page.

Usage: python tools/build_installer_license.py [--check]
"""
from __future__ import annotations

import argparse
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
SITE_BASE = "https://amberstone.lol/"
SOURCES = (("site/terms.html", "terms.html"), ("site/privacy.html", "privacy.html"))
OUTPUT = "rc-shell/installer/license.txt"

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

_BLOCKS = frozenset({"h1", "h2", "h3", "p", "li"})
_SKIP_CLASSES = frozenset({"toc"})


def link_suffix(href: str, text: str) -> str:
    """Return what follows a link's text: its absolute target, or nothing.

    The suffix is `` (<target>)`` for an external, mailto or site-relative link
    whose target the text does not already show; an empty string otherwise.
    """
    href = href.strip()
    if not href or href.startswith("#"):
        return ""
    if href.startswith("mailto:"):
        target = href[len("mailto:"):]
    elif href.startswith(("http://", "https://")):
        target = href
    else:
        target = SITE_BASE + href.split("#", 1)[0]
    return "" if target in text else " (" + target + ")"


class _LegalText(HTMLParser):
    """Collect (tag, text) blocks from <main>, skipping the table of contents."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []
        self._in_main = False
        self._skip_depth = 0
        self._block: str | None = None
        self._buf: list[str] = []
        self._link: tuple[str, int] | None = None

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
        if tag in _BLOCKS and self._block is None:
            self._block, self._buf = tag, []
        elif tag == "a" and self._block is not None:
            self._link = (a.get("href", ""), len(self._buf))

    def handle_endtag(self, tag: str) -> None:
        if tag == "main":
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
            href, start = self._link
            self._buf.append(link_suffix(href, "".join(self._buf[start:])))
            self._link = None
        elif tag == self._block:
            text = " ".join("".join(self._buf).split())
            if text:
                self.blocks.append((tag, text))
            self._block, self._buf = None, []

    def handle_data(self, data: str) -> None:
        if self._in_main and not self._skip_depth and self._block is not None:
            self._buf.append(data)


def page_lines(html: str) -> list[str]:
    """Render one legal page as plain-text lines.

    Headings are upper-cased; paragraphs and ``- `` list items are one per line.
    """
    parser = _LegalText()
    parser.feed(html)
    parser.close()
    out: list[str] = []
    prev = ""
    for tag, text in parser.blocks:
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
    return out


def render(root: Path = _PROJECT_ROOT) -> str:
    """Render the full license text: ASCII, LF line ends, one trailing newline.

    A non-ASCII character in a source page raises UnicodeEncodeError.
    """
    lines = list(HEADER)
    for rel, public in SOURCES:
        lines += page_lines((root / rel).read_text(encoding="utf-8"))
        lines += ["", "Published at: " + SITE_BASE + public]
    text = "\n".join(lines).strip("\n") + "\n"
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    text.encode("ascii")
    return text


def write(root: Path = _PROJECT_ROOT) -> bool:
    """Write the output atomically (tmp then replace); True when its bytes changed."""
    target = root / OUTPUT
    data = render(root).encode("ascii")
    if target.is_file() and target.read_bytes() == data:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(target)
    return True


def main(argv: Sequence[str] | None = None) -> int:
    """Write the license text, or with --check exit 1 when it is stale."""
    ap = argparse.ArgumentParser(description="Generate the installer license text.")
    ap.add_argument("--check", action="store_true", help="exit 1 if the file is stale")
    args = ap.parse_args(argv)
    target = _PROJECT_ROOT / OUTPUT
    if args.check:
        ok = target.is_file() and target.read_bytes() == render().encode("ascii")
        state = "up to date" if ok else "STALE - run tools/build_installer_license.py"
        sys.stdout.write(f"{OUTPUT}: {state}\n")
        return 0 if ok else 1
    changed = write()
    sys.stdout.write(f"{OUTPUT}: {'written' if changed else 'unchanged'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
