# arch: GET /api/skins | section=dashboard | frozen=no
"""GET /api/skins?champion=<Slug>[&skin=<id>] - read-only skin + chroma lookup.

Always HTTP 200 JSON ``{"champion", "count", "skins": [...], "chromas": [...]}``;
an unknown champion or missing data degrades to empty lists (spec:
docs/SKINS_CHROMAS.md). No art is served; names and numeric ids only.

The payload describes ONE champion (lane 8 true-audit, s144 cycle 474):

- ``champion`` is the requested slug only when it is a valid champion slug
  (``core.skins._NAME_RE``, the same check ``skins_for`` applies), else "".
  The raw query value used to be echoed verbatim, so a markup or 5000-char
  value came straight back in a field a panel prints (S144-T-1764).
- ``chromas`` are served only for a skin listed in this champion's
  ``skins[]`` (``skin`` given as its plain decimal id). Any other id used to
  return that skin's chromas next to this champion's list (S144-T-1765).

Pinned by tests/test_routes_skins_true_audit_s144.py.
"""
from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

from core import skins
from core.skins import _NAME_RE
from dashboard._dispatch import equals


def _first(query: dict, key: str) -> str:
    """First value of ``key`` from a parse_qs dict, "" when absent."""
    return (query.get(key) or [""])[0]


def build_payload(query: dict, *, detail_dir=None, cache=None) -> dict:
    champ = _first(query, "champion")
    if not _NAME_RE.fullmatch(champ):
        champ = ""
    lst = skins.skins_for(champ, detail_dir=detail_dir) if champ else []
    out = {"champion": champ, "count": sum(1 for s in lst if s["num"] > 0),
           "skins": lst, "chromas": []}
    raw = _first(query, "skin")
    own = next((s["id"] for s in lst if str(s["id"]) == raw), None)
    if own is not None:
        out["chromas"] = skins.chromas_for(own, cache=cache)
    return out


def _serve_skins(h) -> None:
    q = parse_qs(urlparse(h.path).query)
    h._send(200, json.dumps(build_payload(q)).encode("utf-8"), "application/json")


GET_ROUTES = [
    (equals("/api/skins"), _serve_skins),
]
