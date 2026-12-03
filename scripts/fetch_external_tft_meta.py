"""
scripts/fetch_external_tft_meta.py
Fetches Set 17 comp data from the configured external TFT meta source and
writes it to data/meta/tft_set17_external_raw.json for manual integration.
That file is gitignored: the payload is uncleared third-party content, and a
public Apache-2.0 repo cannot absorb it (RM-846).

Every target is operator configuration, read from config/external_sources.json
(template: config/external_sources.example.json) at RUN time rather than at
import, so this module is import-safe on an install that has none. The two
header values are separate keys because the API checks them, so pointing the
endpoint elsewhere means pointing those elsewhere too; an unset one is not
sent at all.

Every fetch opens through ``lib.wiki_consent.open_consented`` (RM-1564,
the RM-1441 shape): a configured url naming the League wiki host, or a reply
redirecting into it, is refused without a consent record (ruling 51) before
its socket opens. A refused url prints a REFUSED line and the sweep moves on.

Output contract (S144-T-1997..2006, lane 8 cycle 517):
- Only http(s) urls are opened; any other scheme (``file:``, ``ftp:``,
  ``data:``) is a FAILED line, never a read.
- Each reply is read up to ``MAX_REPLY_BYTES``; a longer one is a FAILED line.
- A reply must be UTF-8 strict JSON: a NaN / Infinity token is a FAILED line,
  so the raw file is always strict JSON (written with ``allow_nan=False``).
- A GraphQL reply is kept only when it carries a ``data`` object (partial
  ``errors`` beside it are kept with it); an errors-only reply is FAILED.
- Keys: a GraphQL reply is ``<url>#<operationName>`` (both shapes POST to the
  same url), a data reply is its url. A repeated data url is fetched once.
- Expected fetch failures (network, HTTP, decode, parse, depth) are one
  FAILED line each; any other exception is a bug and raises.
- Printed lines are 7-bit ASCII (non-ASCII is backslash-escaped), so a
  redirected cp1252 stdout cannot fail a fetch that already succeeded.
- Exit 0 = the raw file was written; 1 = nothing fetched, or the write failed
  (one WRITE FAILED line on stderr, no traceback).
"""
import http.client
import json
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import external_sources  # noqa: E402
from core.polled_json import atomic_write_text  # noqa: E402
from core.tls_policy import client_context_verified  # noqa: E402
from lib.wiki_consent import WikiFetchRefused, open_consented  # noqa: E402

PROJECT = ROOT
# Raw, uncleared third-party payload for manual integration only: gitignored
# (RM-846), and written LF through the shared atomic helper (RM-441 / RM-481).
RAW_OUT = PROJECT / "data" / "meta" / "tft_set17_external_raw.json"

# RM-1175: the configured source is a public HTTPS host, so its
# certificate is verified (chain + hostname, RM-752 protocol floor).
ctx = client_context_verified()

# S144-T-2000: a meta reply is a few hundred KB; 32 MiB is far above any real
# one and still a bound on what one source can make this process hold.
MAX_REPLY_BYTES = 32 * 1024 * 1024
PREVIEW_CHARS = 500
_ALLOWED_SCHEMES = ("http", "https")
# S144-T-2004: what a fetch can legitimately raise - socket / URLError /
# HTTPError (OSError), a decode or parse or scheme refusal (ValueError, incl.
# UnicodeDecodeError and JSONDecodeError), a short read (HTTPException), and a
# reply nested past the parser's depth (RecursionError). WikiFetchRefused is
# handled first. Anything else is a bug and raises.
_FETCH_ERRORS = (OSError, ValueError, http.client.HTTPException, RecursionError)


class _NoDataError(ValueError):
    """A GraphQL reply that carries no ``data`` object."""


def _ascii(text: str, limit: int | None = None) -> str:
    """TEXT, optionally truncated, made printable on any stdout encoding."""
    if limit is not None:
        text = text[:limit]
    return text.encode("ascii", "backslashreplace").decode("ascii")


def _reject_constant(name: str):
    raise ValueError(f"reply carries a non-finite number ({name})")


def _headers() -> dict:
    hdrs = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    # S144-T-2003: an unset header key is omitted, not sent empty.
    for name, key in (("Origin", "tft_meta_origin"), ("Referer", "tft_meta_referer")):
        val = external_sources.value(key)
        if isinstance(val, str) and val:
            hdrs[name] = val
    return hdrs


def _queries(graphql_url: str) -> list:
    """The two GraphQL shapes worth trying, both against the same endpoint."""
    return [
        # Tier-list comps.
        {
            "url": graphql_url,
            "body": json.dumps({
                "operationName": "TftCompsQuery",
                "variables": {"set": 17, "region": "global"},
                "query": "query TftCompsQuery($set: Int, $region: String) { tft { comps(set: $set, region: $region) { name tier winRate top4Rate units { name position } augments items { name unit } } } }"
            }).encode()
        },
        {
            "url": graphql_url,
            "body": json.dumps({
                "operationName": "GetTftTierList",
                "variables": {"filters": {"set": "set17"}},
                "query": "query GetTftTierList($filters: TftTierListFilters) { tft { tierList(filters: $filters) { comps { name tier placement champions { name position items { name } } } } } }"
            }).encode()
        },
    ]


def _operation(query: dict) -> str:
    return json.loads(query["body"].decode("utf-8"))["operationName"]


def _check_scheme(url: str) -> None:
    """S144-T-2005: urllib's default opener reads file: and ftp: urls too."""
    if urlsplit(url).scheme.lower() not in _ALLOWED_SCHEMES:
        raise ValueError("not an http(s) url")


def _fetch_json(req: urllib.request.Request, timeout: float):
    """The reply to REQ, parsed as bounded, UTF-8, strict JSON."""
    _check_scheme(req.full_url)
    with open_consented(req, timeout=timeout, context=ctx) as r:
        body = r.read(MAX_REPLY_BYTES + 1)
    if len(body) > MAX_REPLY_BYTES:
        raise ValueError(f"reply exceeds {MAX_REPLY_BYTES} bytes")
    return json.loads(body.decode("utf-8"), parse_constant=_reject_constant)


def _require_graphql_data(reply) -> None:
    """S144-T-1998: HTTP 200 with only ``errors`` is a failed query."""
    if not isinstance(reply, dict) or not isinstance(reply.get("data"), dict):
        raise _NoDataError("GraphQL reply carries no data object")


def _unique(urls) -> list:
    """S144-T-2001: URLS in first-seen order, each once."""
    seen: dict = {}
    for u in urls:
        seen.setdefault(u, None)
    return list(seen)


def main() -> int:
    hdrs = _headers()
    graphql_url = external_sources.value("tft_meta_graphql")
    data_urls = _unique(external_sources.values("tft_meta_data_urls"))
    results = {}

    for q in _queries(graphql_url) if graphql_url else []:
        # S144-T-1997: both shapes share one url, so the key names the shape.
        key = f"{q['url']}#{_operation(q)}"
        try:
            req = urllib.request.Request(q["url"], data=q["body"], headers=hdrs, method="POST")
            data = _fetch_json(req, timeout=15)
            _require_graphql_data(data)
        except WikiFetchRefused as e:
            print(_ascii(f"REFUSED {q['url']}: {e}"))
            continue
        except _FETCH_ERRORS as e:
            print(_ascii(f"FAILED {key}: {e}"))
            continue
        # S144-T-2006: keep the reply before printing anything about it.
        results[key] = data
        print(_ascii(f"SUCCESS {key}: {str(data)[:PREVIEW_CHARS]}"))

    # The static data endpoints, swept in config order.
    for url in data_urls:
        try:
            req = urllib.request.Request(url, headers=hdrs)
            data = _fetch_json(req, timeout=10)
        except WikiFetchRefused as e:
            print(_ascii(f"REFUSED {url}: {e}"))
            continue
        except _FETCH_ERRORS as e:
            print(_ascii(f"DATA FAILED {url}: {e}"))
            continue
        results[url] = data
        print(_ascii(f"DATA SUCCESS {url}: {str(data)[:PREVIEW_CHARS]}"))

    if results:
        try:
            atomic_write_text(RAW_OUT, json.dumps(results, indent=2, allow_nan=False))
        except OSError as e:
            # S144-T-2002: one line, no traceback.
            print(_ascii(f"WRITE FAILED {RAW_OUT}: {e}"), file=sys.stderr)
            return 1
        print(_ascii(f"\nWrote to {RAW_OUT}"))
        return 0

    if not graphql_url and not data_urls:
        print("\nNo TFT meta source configured - see config/external_sources.example.json")
    else:
        print("\nNo data retrieved from the configured TFT meta source")
    return 1


if __name__ == "__main__":
    sys.exit(main())
