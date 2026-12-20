# arch: generates web/js/lib/state_schema.js JSDoc typedefs from pydantic models | section=tools | frozen=no
"""Generate JSDoc @typedef blocks from RC pydantic schema models.

Sources introspected:
    dashboard/api_schema.py  - HTTP envelope shapes (StateResponse, HealthBlock, ...)
    core/coaching_payload.py - per-mode coaching payload fields

Output:
    web/js/lib/state_schema.js

The generated file gives VS Code's JS language server enough type information
to flag field-name typos (e.g. state.coach.enemy_comp vs enemy_team) without
requiring TypeScript compilation. A name with no typedef reads as "any" there, so
every model a field refers to (through a list, dict or Optional) is written too,
after the listed ones, and a list or dict carries its element type when it has one.

Run:
    python tools/gen_state_schema.py           # rewrite in-place
    python tools/gen_state_schema.py --check   # exit 1 if out of sync
"""
from __future__ import annotations

import argparse
import sys
import types as builtin_types
import typing
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from pydantic import BaseModel  # noqa: E402 - after sys.path insert

from dashboard.api_schema import (  # noqa: E402
    DsPreviewItem,
    DsPreviewResponse,
    HealthAllResponse,
    HealthBlock,
    HealthResponse,
    PeerHealth,
    StateResponse,
)
from core.coaching_payload import (  # noqa: E402
    AramPayload,
    ArenaPayload,
    BrawlPayload,
    SrPayload,
    TftPayload,
)
from core.polled_json import atomic_write_bytes  # noqa: E402

OUTPUT = ROOT / "web" / "js" / "lib" / "state_schema.js"

# Manual field-type overrides: model name -> {field name -> JSDoc type string}.
# Use when the Python annotation is looser than what JS callers actually need.
_OVERRIDES: dict[str, dict[str, str]] = {
    "StateResponse": {
        "coach": "CoachPayload",
    },
}

# The per-mode coaching payloads, the members of the CoachPayload union.
_COACH_MODELS: tuple[type[BaseModel], ...] = (
    AramPayload,
    ArenaPayload,
    BrawlPayload,
    SrPayload,
    TftPayload,
)

# Models to emit, in document order; models they refer to follow on their own.
# Coaching payloads first - they contain the field names most likely to be mistyped.
_MODELS: list[type[BaseModel]] = [
    *_COACH_MODELS,
    HealthBlock,
    StateResponse,
    HealthAllResponse,
    HealthResponse,
    PeerHealth,
    DsPreviewItem,
    DsPreviewResponse,
]


_SCALARS: dict[object, str] = {
    typing.Any: "*",
    None: "null",
    type(None): "null",
    str: "string",
    int: "number",
    float: "number",
    bool: "boolean",
}


def _union_type(args: tuple) -> str:
    """Join union members, each name once, with null last."""
    names = dict.fromkeys(_js_type(a) for a in args if a is not type(None))
    if type(None) in args:
        names["null"] = None
    return "|".join(names)


def _js_type(annotation: object) -> str:
    """Convert a Python type annotation to a JSDoc type string."""
    origin = typing.get_origin(annotation) or annotation
    args = typing.get_args(annotation)

    # Optional[X] / Union[X, Y] and the X | Y syntax (one type from Python 3.14 on).
    if origin is typing.Union or origin is builtin_types.UnionType:
        return _union_type(args)
    if origin is list:
        item = _js_type(args[0]) if args else "*"
        return "Array" if item == "*" else f"Array<{item}>"
    if origin is dict:
        value = _js_type(args[1]) if args else "*"
        return "Object" if value == "*" else f"Object<string, {value}>"
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation.__name__
    return _SCALARS.get(annotation, "*")


def _models_in(annotation: object) -> list[type[BaseModel]]:
    """Return the pydantic models an annotation refers to, at any depth."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return [m for arg in typing.get_args(annotation) for m in _models_in(arg)]


def _models_to_emit() -> list[type[BaseModel]]:
    """Return _MODELS, then every model their fields reach, each once."""
    models = list(dict.fromkeys(_MODELS))
    for model_cls in models:  # grows while it is walked, so nested models are walked too
        for field_info in model_cls.model_fields.values():
            models.extend(m for m in dict.fromkeys(_models_in(field_info.annotation))
                          if m not in models)
    return models


def _check_overrides(models: list[type[BaseModel]]) -> None:
    """Refuse an override that names no emitted field: it would do nothing."""
    fields = {f"{m.__name__}.{name}" for m in models for name in m.model_fields}
    named = {f"{model}.{name}" for model, over in _OVERRIDES.items() for name in over}
    if named - fields:
        raise ValueError(f"_OVERRIDES names unknown fields: {sorted(named - fields)}")


def _model_typedef(model_cls: type[BaseModel]) -> str:
    """Generate a JSDoc @typedef block for one pydantic model."""
    name = model_cls.__name__
    overrides = _OVERRIDES.get(name, {})
    lines = ["/**", f" * @typedef {{Object}} {name}"]
    for field_name, field_info in model_cls.model_fields.items():
        if field_name in overrides:
            js_type = overrides[field_name]
        else:
            js_type = _js_type(field_info.annotation)
        lines.append(f" * @property {{{js_type}}} {field_name}")
    lines.append(" */")
    return "\n".join(lines)


def _generate() -> str:
    models = _models_to_emit()
    _check_overrides(models)
    coach_union = "|".join(m.__name__ for m in _COACH_MODELS)
    sections: list[str] = [
        "// AUTO-GENERATED by tools/gen_state_schema.py - do not edit manually.",
        "// To regenerate: python tools/gen_state_schema.py",
        "// Import in a JS module: /** @import {StateResponse} from './lib/state_schema.js' */",
        "",
        "/**",
        f" * @typedef {{{coach_union}}} CoachPayload",
        " */",
        "",
    ]
    for model_cls in models:
        sections.append(_model_typedef(model_cls))
        sections.append("")
    sections.append("export {};")
    sections.append("")
    return "\n".join(sections)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit 1 if state_schema.js is out of sync with pydantic models.",
    )
    args = parser.parse_args()

    content = _generate().encode("utf-8")

    if args.check:
        # Bytes, not text: read_text hides CRLF line ends and raises on non-UTF-8.
        if OUTPUT.exists() and OUTPUT.read_bytes() == content:
            return 0
        print("state_schema.js is out of sync - run: python tools/gen_state_schema.py")
        return 1

    # Atomic LF bytes, not write_text: on Windows write_text turns LF into
    # CRLF and state_schema.js is TRACKED (RM-441). RM-258: the shared writer
    # (per-writer scratch in the same dir, fsync, WinError 5 retry, scratch
    # removed if the write or rename raises - the RM-447 contract).
    atomic_write_bytes(OUTPUT, content)
    print(f"Wrote {OUTPUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
