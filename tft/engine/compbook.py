"""tft/engine/compbook.py - the Comp Book: one static list of comps per set.

WHAT
----
build_compbook() merges four sources into one list, in fixed precedence
(rulings s182 R2), each row carrying a fixed SOURCE LABEL:

    operator -> PINNED       the operator's own comp file (validate_curated)
    own      -> OWN-HISTORY  comps.build_catalogue over the operator's boards
    lobby    -> CLUSTER      the same clustering over FINISHED lobbies' boards
    solver   -> UNTESTED     tft/engine/solver.py over set data alone

A lower-precedence comp whose LATE board has unit Jaccard >= DEDUPE_JACCARD
with a comp already kept is dropped and its origin appended to the kept
comp's `merged` list; an operator comp that absorbs an own-history comp
takes its sample. Operator comps never fold into each other: every comp the
player pinned stays listed. Untested math never poses as evidence: a solver row has no
sample. A lobby cluster under the MIN_GAMES floor is left out (one past
opponent's board is not a cluster).

CARRY ITEMS (R12) come only from observed votes (item_votes over finished
final boards of the set): the carry unit's own completed items, then items
on units sharing a trait with it, then items on any unit; ties by item api.
No item-strength table, no third-party list, no LLM. Only when NO completed
item was observed at all (a brand-new set) does computed_items() pick from
component evidence (components seen on the carry, then its trait-mates,
then same-cost units, then any unit) against recipe-known completed items:
`items_source` "computed" + `items_basis`, and the UI marks it. With no
evidence of either kind the slots stay empty ("none") and the UI shows "-".
Every carry item names its source in `carry.item_sources` (s182 C4c):
observed | borrowed-recipe (seen, but completed only through a recipe
borrowed from the previous set) | operator | computed.

DATA BASIS (s182 C4c): a comp whose trait targets or units rest on trait
data that is not the set's own game data (Riot patch notes, own-match
inference) carries `inferred: true` and `data_basis`; the book lists every
such source the set data holds in `data_basis`.

OPERATOR COMP FILE (validate_curated): never paste a comp from a guide site,
tier list or stats site into it (RM-846 class). The file is gitignored
runtime state; its provenance is checked here because the tracked-file guard
(tests/test_tft_meta_provenance_rm846.py) cannot see it, with that guard's
own constants (RC_OWN, DESCRIPTOR_RE, HOST_RE, STAT_KEYS; a test pins
equality). A wrong-shaped value costs its own comp, never the book, and file
text reaches a problem string (a log line) escaped and cut to SHOWN_MAX.

PURITY: no file I/O, no clock, no randomness, no network (rulings R10;
tests/test_tft_engine_guards.py sweeps this module). The caller reads the
files and passes `built_at`; the engine's display name reaches the book only
through engine_meta().
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence

from tft.engine import comps, engine_meta, solver

COMPBOOK_SCHEMA = 1
COMPBOOK_LIMIT = 12
DEDUPE_JACCARD = 0.7
ORIGINS = ("operator", "own", "lobby", "solver")
SOURCE_LABELS = {"operator": "PINNED", "own": "OWN-HISTORY", "lobby": "CLUSTER",
                 "solver": "UNTESTED"}

ITEM_SLOTS = 3
ITEM_SOURCES = ("observed", "borrowed-recipe", "operator", "computed")
OBSERVED_TIERS = frozenset({"unit", "trait", "global"})
BORROWED_PREFIX = "borrowed"
RECIPE_PARTS = 2
EARLY_MAX = 4
EARLY_MAX_COST = 2
EARLY_MIN_FILL = 2
MID_MAX = 6
MID_MAX_COST = 3
CATALOGUE_LATE_MAX = 9
LABEL_TARGETS = 2
HEX_DIGITS = 10
CURATED_SCHEMA = 1
LABEL_MAX = 40
NOTES_MAX = 120
SHOWN_MAX = 64
STAGES = ("early", "mid", "late")
BOARD_LIMITS = {"early": (1, 6), "mid": (1, 8), "late": (1, 10)}
COMP_ID_RE = re.compile(r"^op-[a-z0-9-]{1,40}$")
_CATALOGUE_ID_RE = re.compile(r"^c-([0-9a-f]{10})$")
_ROUTE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")

# Provenance constants, equal to tests/test_tft_meta_provenance_rm846.py
# (a test pins the equality).
RC_OWN = ("rc-authored", "rc-measured", "operator-measured")
CURATED_SOURCE_MARKERS = ("operator-measured", "rc-authored")
STAT_KEYS = frozenset({
    "top4_pct", "top4_rate", "top_4_rate", "top4", "win_rate", "winrate",
    "win_pct", "avg_placement", "average_placement", "avg_place",
    "play_rate", "playrate", "pick_rate", "pickrate", "games_played",
    "sample_size",
})
DESCRIPTOR_RE = re.compile(
    r"\b(?i:aggregator|guide site|guide author|guide|overlay app|overlay|"
    r"draft tool|stats site|tool|site|app|platform|tracker)\s+[A-Z]\b")
HOST_RE = re.compile(
    r"\b((?:[a-z0-9-]+\.)+(?:gg|com|net|org|io|lol|app|co|kr|cn|tv|me|xyz))\b",
    re.IGNORECASE)
_SCHEME_MARK = "://"


# ------------------------------------------------------------------ helpers

def _rows(value: object) -> list:
    """Return the items of an iterable; a str, bytes, Mapping or scalar is none."""
    if value is None or isinstance(value, (str, bytes, Mapping)):
        return []
    try:
        return list(value)
    except TypeError:
        return []


def _hex(text: str) -> str:
    digest = hashlib.sha1(text.encode("utf-8"), usedforsecurity=False)
    return digest.hexdigest()[:HEX_DIGITS]


def _family(api: str, setdata: comps.SetData) -> str:
    return solver.unit_family(setdata.unit_name(api)) or api.lower()


def _cost(api: str, setdata: comps.SetData) -> int:
    cost = setdata.unit_cost(api)
    return cost if isinstance(cost, int) else 0


def _traits(api: str, setdata: comps.SetData) -> set:
    info = setdata.units.get(api)
    return set(info.traits) if info else set()


def _completed(item: object, setdata: comps.SetData) -> bool:
    """Return True for a 2-component recipe item that is no emblem or component."""
    if not isinstance(item, str) or item in setdata.components:
        return False
    if item in setdata.emblem_traits:
        return False
    recipe = setdata.recipes.get(item)
    return (recipe is not None and len(recipe) == RECIPE_PARTS
            and setdata.item_kind(item) == "crafted")


def _has_host(text: str) -> bool:
    return _SCHEME_MARK in text or HOST_RE.search(text) is not None


def _stat_keys(node: object) -> list:
    """Return every STAT_KEYS key found at any depth, sorted."""
    found: set = set()
    stack = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, Mapping):
            found.update(k for k in cur if k in STAT_KEYS)
            stack.extend(cur.values())
        elif isinstance(cur, (list, tuple)):
            stack.extend(cur)
    return sorted(found)


# ------------------------------------------------------------------ items, R12

def _with_item_ids(raw: object) -> object:
    """Map RM-616 item rows ({"name_id", "name"}) to their api ids; else as given."""
    if not isinstance(raw, Mapping) or not isinstance(raw.get("items"), list):
        return raw
    items = [i.get("name_id") if isinstance(i, Mapping) and i.get("name_id") else i
             for i in raw["items"]]
    return dict(raw, items=items)


def item_votes(boards: Iterable[Iterable[object]],
               setdata: comps.SetData) -> dict[str, dict[str, int]]:
    """Return unit api -> completed item api -> count over boards of raw units."""
    votes: dict = {}
    for board in _rows(boards):
        for raw in _rows(board):
            unit = comps.normalize_unit(_with_item_ids(raw), setdata)
            if unit is None:
                continue
            for item in unit.items:
                if _completed(item, setdata):
                    votes.setdefault(unit.api, Counter())[item] += 1
    return {api: {i: votes[api][i] for i in sorted(votes[api])}
            for api in sorted(votes)}


def _tally(rows: object, setdata: comps.SetData) -> Counter:
    out: Counter = Counter()
    if not isinstance(rows, Mapping):
        return out
    for item, count in rows.items():
        if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
            continue
        if _completed(item, setdata):
            out[item] += count
    return out


def carry_items(carry_api: str, votes: Mapping | None,
                setdata: comps.SetData) -> tuple[list[str], str]:
    """Return (up to 3 completed item apis, items_source) from observed votes.

    Tiers: the carry's own items ("unit"), then items on units sharing a trait
    with it ("trait"), then items on any unit ("global"); ties by item api
    ascending. The source is the LAST tier that supplied an item (the weakest
    evidence used); no item -> ([], "none"). Nothing is ever invented.
    """
    votes = votes if isinstance(votes, Mapping) else {}
    mine = _traits(carry_api, setdata) if isinstance(carry_api, str) else set()
    own = _tally(votes.get(carry_api), setdata)
    mates: Counter = Counter()
    every: Counter = Counter()
    for api in sorted(k for k in votes if isinstance(k, str)):
        tally = _tally(votes[api], setdata)
        every.update(tally)
        if api != carry_api and mine & _traits(api, setdata):
            mates.update(tally)
    chosen: list = []
    source = "none"
    for label, tally in (("unit", own), ("trait", mates), ("global", every)):
        for item in sorted(tally, key=lambda i: (-tally[i], i)):
            if len(chosen) >= ITEM_SLOTS:
                return chosen, source
            if item not in chosen:
                chosen.append(item)
                source = label
    return chosen, source


def item_sources(items: Sequence[str], items_source: str,
                 setdata: comps.SetData) -> list[str]:
    """Return one source per carry item (parallel to `items`)."""
    out = []
    for item in _rows(items):
        if items_source in OBSERVED_TIERS:
            src = setdata.recipe_sources.get(item, "") if isinstance(item, str) else ""
            out.append("borrowed-recipe" if src.startswith(BORROWED_PREFIX) else "observed")
        elif items_source in ("operator", "computed"):
            out.append(items_source)
        else:
            out.append("observed")
    return out


def component_votes(boards: Iterable[Iterable[object]],
                    setdata: comps.SetData) -> dict[str, dict[str, int]]:
    """Return unit api -> component api -> count over boards of raw units."""
    votes: dict = {}
    for board in _rows(boards):
        for raw in _rows(board):
            unit = comps.normalize_unit(_with_item_ids(raw), setdata)
            if unit is None:
                continue
            for item in unit.items:
                if isinstance(item, str) and item in setdata.components:
                    votes.setdefault(unit.api, Counter())[item] += 1
    return {api: {i: votes[api][i] for i in sorted(votes[api])}
            for api in sorted(votes)}


def _profile(apis: Iterable[str], comp_votes: Mapping) -> Counter:
    out: Counter = Counter()
    for api in apis:
        rows = comp_votes.get(api)
        if not isinstance(rows, Mapping):
            continue
        for comp, count in rows.items():
            if isinstance(comp, str) and isinstance(count, int) and not isinstance(count, bool):
                out[comp] += max(0, count)
    return +out


def computed_items(carry_api: str, comp_votes: Mapping | None,
                   setdata: comps.SetData) -> tuple[list[str], str | None]:
    """Return (up to 3 completed item apis, basis) from component evidence.

    Used only when no completed item was observed. Profile = components seen
    on the carry ("unit"), else on units sharing a trait with it ("trait"),
    else on same-cost units ("cost"), else on any unit ("global"). Each
    recipe-known completed item (never an emblem or a component) scores the
    dot product of the profile with its two components; top 3 with a score
    above 0, ties by api. No evidence -> ([], None).
    """
    if not isinstance(comp_votes, Mapping) or not isinstance(carry_api, str):
        return [], None
    keys = sorted(k for k in comp_votes if isinstance(k, str))
    mine = _traits(carry_api, setdata)
    cost = setdata.unit_cost(carry_api)
    tiers = (
        ("unit", [carry_api]),
        ("trait", [a for a in keys if a != carry_api and mine & _traits(a, setdata)]),
        ("cost", [a for a in keys if a != carry_api and cost is not None
                  and setdata.unit_cost(a) == cost]),
        ("global", keys),
    )
    for basis, apis in tiers:
        profile = _profile(apis, comp_votes)
        if not profile:
            continue
        scored = []
        for item in sorted(setdata.recipes):
            if not _completed(item, setdata):
                continue
            score = sum(profile[c] * n for c, n in Counter(setdata.recipes[item]).items())
            if score > 0:
                scored.append((-score, item))
        if scored:
            return [i for _, i in sorted(scored)[:ITEM_SLOTS]], basis
    return [], None


def _pick_items(carry_api: str, votes: Mapping | None, comp_votes: Mapping | None,
                setdata: comps.SetData) -> tuple[list[str], str, str | None]:
    """Return (items, items_source, items_basis): observed first, computed last."""
    items, source = carry_items(carry_api, votes, setdata)
    if source == "none":
        got, basis = computed_items(carry_api, comp_votes, setdata)
        if got:
            return got, "computed", basis
    return items, source, None


# ------------------------------------------------------------------ data basis

def _source_parts(value: object) -> set:
    if not isinstance(value, str) or not value:
        return set()
    return {p for p in value.split("+") if p}


def set_data_basis(setdata: comps.SetData) -> list[str]:
    """Return the trait-data sources the set data holds beyond its own game data."""
    out: set = set()
    for src in setdata.trait_sources.values():
        out |= _source_parts(src)
    for info in setdata.units.values():
        out |= _source_parts(info.trait_source)
    return sorted(out)


def _row_basis(late: Sequence[str], carry: str, targets: list,
               setdata: comps.SetData) -> list[str]:
    out: set = set()
    for t in targets:
        if isinstance(t, Mapping):
            out |= _source_parts(setdata.trait_sources.get(t.get("trait")))
    for api in [*late, carry]:
        info = setdata.units.get(api) if isinstance(api, str) else None
        if info is not None:
            out |= _source_parts(info.trait_source)
    return sorted(out)


# ------------------------------------------------------------------ stages

def _take(cands: Iterable[str], picked: list, cap: int,
          setdata: comps.SetData) -> None:
    families = {_family(a, setdata) for a in picked}
    for api in cands:
        if len(picked) >= cap:
            return
        fam = _family(api, setdata)
        if api not in picked and fam not in families:
            picked.append(api)
            families.add(fam)


def _early(late: list, setdata: comps.SetData, prio: object,
           primary_trait: str | None) -> list:
    cheap = [a for a in sorted(setdata.units)
             if 1 <= _cost(a, setdata) <= EARLY_MAX_COST]
    early: list = []
    on_late = (a for a in late if 1 <= _cost(a, setdata) <= EARLY_MAX_COST)
    _take(sorted(on_late, key=prio), early, EARLY_MAX, setdata)
    if primary_trait:
        mates = (a for a in cheap if primary_trait in _traits(a, setdata))
        _take(sorted(mates, key=prio), early, EARLY_MAX, setdata)
    if len(early) < EARLY_MIN_FILL:
        late_traits = set()
        for api in late:
            late_traits |= _traits(api, setdata)
        shared = [a for a in cheap if _traits(a, setdata) & late_traits]
        shared.sort(key=lambda a: (-len(_traits(a, setdata) & late_traits),
                                   -_cost(a, setdata), a))
        _take(shared, early, EARLY_MIN_FILL, setdata)
    return early


def stage_boards(late: Sequence[str], setdata: comps.SetData, *,
                 primary_trait: str | None = None) -> dict:
    """Return {"early", "mid", "late"} unit apis for a late board.

    early: <= 4 units of cost <= 2 from the late board, filled from the
    roster's cost <= 2 units of the primary trait (then, while under 2 units,
    any cost <= 2 unit sharing a late-board trait). mid: <= 6 units of cost
    <= 3 from the late board, then from early. late: the board as given.
    early and mid are ordered cost asc, then api asc; deterministic.
    """
    late = [a for a in _rows(late) if isinstance(a, str)]

    def prio(api: str) -> tuple:
        return (primary_trait not in _traits(api, setdata), -_cost(api, setdata), api)

    def order(rows: list) -> list:
        return sorted(rows, key=lambda a: (_cost(a, setdata), a))

    early = _early(late, setdata, prio, primary_trait)
    mid: list = []
    on_late = (a for a in late if 1 <= _cost(a, setdata) <= MID_MAX_COST)
    _take(sorted(on_late, key=prio), mid, MID_MAX, setdata)
    _take(early, mid, MID_MAX, setdata)
    return {"early": order(early), "mid": order(mid), "late": list(late)}


# ------------------------------------------------------------------ rows

def _label(targets: list, carry_name: str | None) -> str:
    if targets:
        top = targets[:LABEL_TARGETS]
        return " + ".join(f"{t['trait']} {t['count']}" for t in top)
    return carry_name or "Comp"


def _row(spec: Mapping, setdata: comps.SetData) -> dict:
    """Build one book row from a spec dict (comp_id, origin, carry, boards...)."""
    boards = spec["boards"]
    carry = spec["carry"]
    apis: list = []
    for api in [*boards["early"], *boards["mid"], *boards["late"], carry]:
        if api not in apis:
            apis.append(api)
    targets = spec.get("trait_targets")
    if targets is None:
        targets = solver.trait_targets(boards["late"], setdata)
    items = list(spec.get("items") or [])
    items_source = spec.get("items_source") or "none"
    carry_row = {"unit_api": carry, "name": setdata.unit_name(carry),
                 "cost": setdata.unit_cost(carry), "items": items,
                 "item_names": [setdata.item_name(i) for i in items],
                 "items_source": items_source,
                 "item_sources": item_sources(items, items_source, setdata),
                 "items_basis": spec.get("items_basis")}
    basis = _row_basis(boards["late"], carry, targets, setdata)
    return {
        "comp_id": spec["comp_id"],
        "origin": spec["origin"],
        "source_label": SOURCE_LABELS[spec["origin"]],
        "label": spec.get("label") or _label(targets, setdata.unit_name(carry)),
        "carry": carry_row,
        "boards": {s: list(boards[s]) for s in STAGES},
        "units": {a: {"name": setdata.unit_name(a), "cost": setdata.unit_cost(a)}
                  for a in apis},
        "trait_targets": [dict(t) for t in targets],
        "three_star": list(spec.get("three_star") or []),
        "sample": spec.get("sample"),
        "merged": [],
        "notes": spec.get("notes") or "",
        "inferred": bool(basis),
        "data_basis": basis,
    }


def _sample(comp: Mapping) -> dict:
    return {"games": comp.get("games"), "top4_games": comp.get("top4_games"),
            "avg_placement": comp.get("avg_placement"),
            "top4_rate": comp.get("top4_rate"),
            "insufficient": bool(comp.get("insufficient"))}


def _catalogue_id(comp: Mapping, origin: str, late: list) -> str:
    raw = comp.get("comp_id")
    raw = raw if isinstance(raw, str) else ""
    units = "|".join(sorted(late))
    if origin == "own":
        if raw.startswith("c-") and _ROUTE_ID_RE.fullmatch(raw):
            return raw
        return "c-" + _hex("own|" + units)
    m = _CATALOGUE_ID_RE.match(raw)
    return "l-" + (m.group(1) if m else _hex("lobby|" + raw + "|" + units))


def _late_of(comp: Mapping, setdata: comps.SetData) -> list:
    core = comps.comp_units(comp, "core")
    late: list = []
    _take(core, late, max(CATALOGUE_LATE_MAX, len(core)), setdata)
    _take(comps.comp_units(comp, "flex"), late, CATALOGUE_LATE_MAX, setdata)
    return late


def _catalogue_row(comp: Mapping, origin: str, setdata: comps.SetData,
                   votes: Mapping | None, comp_votes: Mapping | None = None) -> dict | None:
    late = _late_of(comp, setdata)
    if not late:
        return None
    carry_row = comp.get("carry")
    carry = carry_row.get("api") if isinstance(carry_row, Mapping) else None
    if not isinstance(carry, str) or carry not in late:
        carry = min(late, key=lambda a: (-_cost(a, setdata), a))
    targets = solver.trait_targets(late, setdata)
    primary = targets[0]["trait"] if targets else None
    items, source, basis = _pick_items(carry, votes, comp_votes, setdata)
    stars = [a for a in comps.comp_units(comp, "three_star") if a in late]
    return _row({
        "comp_id": _catalogue_id(comp, origin, late), "origin": origin,
        "carry": carry, "items": items, "items_source": source, "items_basis": basis,
        "trait_targets": targets, "three_star": stars, "sample": _sample(comp),
        "boards": stage_boards(late, setdata, primary_trait=primary)}, setdata)


def _catalogue_rows(catalogue: Mapping | None, origin: str,
                    setdata: comps.SetData, votes: Mapping | None,
                    comp_votes: Mapping | None = None) -> list:
    """Return rows for a comps.build_catalogue doc (lobby: floor applied)."""
    if not isinstance(catalogue, Mapping):
        return []
    out = []
    for comp in _rows(catalogue.get("comps")):
        if not isinstance(comp, Mapping):
            continue
        if origin == "lobby" and comp.get("insufficient"):
            continue
        row = _catalogue_row(comp, origin, setdata, votes, comp_votes)
        if row is not None:
            out.append(row)
    return out


def _solver_rows(setdata: comps.SetData, votes: Mapping | None,
                 comp_votes: Mapping | None = None) -> list:
    out = []
    for comp in solver.solve(setdata):
        items, source, basis = _pick_items(comp["carry"], votes, comp_votes, setdata)
        boards = stage_boards(comp["units"], setdata,
                              primary_trait=comp["primary_trait"])
        out.append(_row({
            "comp_id": "s-" + _hex("solver|" + "|".join(sorted(comp["units"]))),
            "origin": "solver", "carry": comp["carry"], "items": items,
            "items_source": source, "items_basis": basis,
            "trait_targets": comp["trait_targets"],
            "boards": boards}, setdata))
    return out


def _curated_ok(raw: object) -> bool:
    if not isinstance(raw, Mapping) or not isinstance(raw.get("comp_id"), str):
        return False
    boards, carry = raw.get("boards"), raw.get("carry")
    if not isinstance(boards, Mapping) or not isinstance(carry, Mapping):
        return False
    return all(isinstance(boards.get(s), list) for s in STAGES)


def _curated_rows(curated: Sequence[Mapping], setdata: comps.SetData,
                  votes: Mapping | None, comp_votes: Mapping | None = None) -> list:
    """Return validated operator rows, origin operator; empty items from votes."""
    out = []
    for raw in _rows(curated):
        if not _curated_ok(raw):
            continue
        carry = raw["carry"]
        items = [i for i in _rows(carry.get("items")) if isinstance(i, str)]
        items, source, basis = items[:ITEM_SLOTS], "operator", None
        if not items:
            items, source, basis = _pick_items(carry.get("unit_api"), votes, comp_votes,
                                               setdata)
        targets = [t for t in _rows(raw.get("trait_targets")) if isinstance(t, Mapping)]
        out.append(_row({
            "comp_id": raw["comp_id"], "origin": "operator", "label": raw.get("label"),
            "carry": carry.get("unit_api"), "items": items, "items_source": source,
            "items_basis": basis, "trait_targets": targets, "boards": raw["boards"],
            "three_star": raw.get("three_star"), "sample": raw.get("sample"),
            "notes": raw.get("notes")}, setdata))
    return out


def _best_match(row: dict, kept: list) -> dict | None:
    best, best_j = None, -1.0
    for k in kept:
        j = comps.jaccard(row["boards"]["late"], k["boards"]["late"])
        if j >= DEDUPE_JACCARD and j > best_j:
            best, best_j = k, j
    return best


def _merge(candidates: list, limit: int) -> list:
    """Return kept rows in precedence order; a near-duplicate folds into a match."""
    kept: list = []
    seen_ids: set = set()
    for row in candidates:
        best = None if row["origin"] == "operator" else _best_match(row, kept)
        if best is not None:
            if row["origin"] not in best["merged"]:
                best["merged"].append(row["origin"])
            takes_sample = best["origin"] == "operator" and row["origin"] == "own"
            if takes_sample and best["sample"] is None:
                best["sample"] = row["sample"]
            continue
        base, n = row["comp_id"], 1
        while row["comp_id"] in seen_ids:
            n += 1
            row["comp_id"] = f"{base}-{n}"
        seen_ids.add(row["comp_id"])
        kept.append(row)
    return kept[:max(0, limit)]


# ------------------------------------------------------------------ fit, version

def fit(board: Iterable[str], comp: Mapping) -> float:
    """Return the Jaccard of a board's unit apis vs the comp's late board."""
    boards = comp.get("boards") if isinstance(comp, Mapping) else None
    late = boards.get("late") if isinstance(boards, Mapping) else None
    mine = {a for a in _rows(board) if isinstance(a, str)}
    theirs = {a for a in _rows(late) if isinstance(a, str)}
    return round(comps.jaccard(mine, theirs), 3)


def book_version(book: Mapping, selected_comp_id: str | None) -> str:
    """Return a 10-hex version over comp ids, boards, carries and the selection."""
    raw = book.get("comps") if isinstance(book, Mapping) else None
    rows = [{"comp_id": c.get("comp_id"), "boards": c.get("boards"),
             "carry": c.get("carry")}
            for c in _rows(raw) if isinstance(c, Mapping)]
    return _hex(comps.canonical({"comps": rows, "selected": selected_comp_id}))


# ------------------------------------------------------------------ curated file

def _source_problems(src: object) -> list:
    if not isinstance(src, str) or not src.strip():
        return ["source_missing"]
    out = []
    if not any(m in src.lower() for m in CURATED_SOURCE_MARKERS):
        out.append("source_not_rc_own")
    if _has_host(src):
        out.append("source_names_host")
    if DESCRIPTOR_RE.search(src):
        out.append("source_names_descriptor")
    return out


def _shown(value: object) -> str:
    """Return file text as one printable ASCII line of at most SHOWN_MAX."""
    if not isinstance(value, str):
        return f"<{type(value).__name__}>"
    return ascii(value[:SHOWN_MAX])[1:-1][:SHOWN_MAX]


def _known(api: object, setdata: comps.SetData) -> bool:
    """Return True for a unit api of the set; an unhashable value is simply unknown."""
    return isinstance(api, str) and api in setdata.units


def _file_set_id(value: object) -> int | None:
    """Return the file's set id; a fraction is none (as_int cuts 19.9 to 19)."""
    sid = comps.as_int(value)
    return None if isinstance(value, float) and sid != value else sid


def _doc_problems(doc: Mapping, setdata: comps.SetData) -> list:
    out = _source_problems(doc.get("_source"))
    schema = doc.get("schema")
    if isinstance(schema, bool) or schema != CURATED_SCHEMA:
        out.append("bad_schema")
    sid = _file_set_id(doc.get("set_id"))
    if sid is None or (setdata.set_id is not None and sid != setdata.set_id):
        out.append("set_id_mismatch")
    rest = {k: v for k, v in doc.items() if k != "comps"}
    out.extend(f"stat_key:{k}" for k in _stat_keys(rest))
    if not isinstance(doc.get("comps"), list):
        out.append("comps_not_a_list")
    return out


def _text_ok(value: object, cap: int) -> bool:
    return (isinstance(value, str) and value.isascii() and len(value) <= cap
            and not _has_host(value))


def _carry_problems(carry: object, setdata: comps.SetData) -> list:
    if not isinstance(carry, Mapping) or not _known(carry.get("unit_api"), setdata):
        return ["unknown_carry"]
    items = carry.get("items", [])
    if not isinstance(items, list) or len(items) > ITEM_SLOTS:
        return ["bad_items"]
    known = setdata.item_names
    return [f"unknown_item:{_shown(i)}" for i in items
            if not isinstance(i, str) or i not in known]


def _board_problems(boards: object, setdata: comps.SetData) -> list:
    if not isinstance(boards, Mapping):
        return ["bad_board:boards"]
    out = []
    for stage in STAGES:
        rows = boards.get(stage)
        low, high = BOARD_LIMITS[stage]
        if not isinstance(rows, list) or not low <= len(rows) <= high:
            out.append(f"bad_board:{stage}")
            continue
        unknown = [a for a in rows if not _known(a, setdata)]
        out.extend(f"unknown_unit:{_shown(a)}" for a in unknown)
        if not unknown and len({_family(a, setdata) for a in rows}) != len(rows):
            out.append(f"duplicate_unit:{stage}")
    return out


def _comp_problems(comp: object, setdata: comps.SetData) -> list:
    if not isinstance(comp, Mapping):
        return ["not_an_object"]
    out = [f"stat_key:{k}" for k in _stat_keys(comp)]
    cid = comp.get("comp_id")
    if not isinstance(cid, str) or not COMP_ID_RE.fullmatch(cid):
        out.append("bad_comp_id")
    label = comp.get("label", "-")
    if not (_text_ok(label, LABEL_MAX) and label.strip()):
        out.append("bad_label")
    out.extend(_carry_problems(comp.get("carry"), setdata))
    out.extend(_board_problems(comp.get("boards"), setdata))
    if not out:
        on_board = {a for s in STAGES for a in comp["boards"][s]}
        stars = comp.get("three_star", [])
        if not isinstance(stars, list) or any(
                not isinstance(a, str) or a not in on_board for a in stars):
            out.append("bad_three_star")
    if not _text_ok(comp.get("notes", ""), NOTES_MAX):
        out.append("bad_notes")
    return out


def _curated_row(comp: Mapping, setdata: comps.SetData) -> dict:
    items = list(comp["carry"].get("items", []))
    targets = None if solver.has_trait_data(setdata) else []
    return _row({
        "comp_id": comp["comp_id"], "origin": "operator", "label": comp.get("label"),
        "carry": comp["carry"]["unit_api"], "items": items,
        "items_source": "operator" if items else "none", "trait_targets": targets,
        "boards": comp["boards"],
        "three_star": list(dict.fromkeys(comp.get("three_star", []))),
        "notes": comp.get("notes")}, setdata)


def validate_curated(doc: object,
                     setdata: comps.SetData) -> tuple[list[dict], list[str]]:
    """Return (accepted operator comps as book rows, problem strings).

    A document-level problem (provenance, schema, set, a ladder statistic
    outside the comps) rejects the whole file; a bad comp is dropped with its
    named problems and the rest of the file still loads.
    """
    if not isinstance(doc, Mapping):
        return [], ["not_an_object"]
    problems = _doc_problems(doc, setdata)
    if problems:
        return [], problems
    raw = doc["comps"]
    if len(raw) > COMPBOOK_LIMIT:
        problems.append(f"too_many_comps:{len(raw)}")
    accepted: list = []
    ids: set = set()
    for i, comp in enumerate(raw[:COMPBOOK_LIMIT]):
        bad = _comp_problems(comp, setdata)
        if not bad and comp["comp_id"] in ids:
            bad = ["duplicate_comp_id"]
        if bad:
            problems.extend(f"comps[{i}]: {p}" for p in bad)
            continue
        ids.add(comp["comp_id"])
        accepted.append(_curated_row(comp, setdata))
    return accepted, problems


# ------------------------------------------------------------------ the book

def build_compbook(setdata: comps.SetData, *, set_id: int,
                   content_version: str | None, set_complete: bool,
                   catalogue: Mapping | None, lobby_catalogue: Mapping | None,
                   curated: Sequence[Mapping] = (), votes: Mapping | None = None,
                   built_at: float | None = None,
                   limit: int = COMPBOOK_LIMIT,
                   component_votes: Mapping | None = None) -> dict:
    """Return the BOOK document (rulings s182 3.2); the route applies selection.

    component_votes (s182 C4c, optional): unit api -> component -> count,
    the evidence for a computed carry-item pick when nothing completed was
    observed.
    """
    cv = component_votes
    candidates = [*_curated_rows(curated, setdata, votes, cv),
                  *_catalogue_rows(catalogue, "own", setdata, votes, cv),
                  *_catalogue_rows(lobby_catalogue, "lobby", setdata, votes, cv),
                  *_solver_rows(setdata, votes, cv)]
    rows = _merge(candidates, limit)
    counts = Counter(r["origin"] for r in rows)
    status = "ok" if solver.has_trait_data(setdata) else "no_trait_data"
    book = dict(engine_meta(), compbook_schema=COMPBOOK_SCHEMA, set_id=set_id,
                set_content_version=content_version,
                set_complete=bool(set_complete), built_at=built_at, version="",
                selected_comp_id=None,
                sources={o: counts.get(o, 0) for o in ORIGINS},
                solver_status=status, comps=rows, data_basis=set_data_basis(setdata))
    book["version"] = book_version(book, None)
    return book
