"""Lane 8 true-audit (s144 cycle 414): ``lib/game_data/lua_text.py``.

``lua_text`` is the one RM-600 reader for the wiki's raw
``Module:ChampionData/data`` Lua text - bytes RC did not author. Its comment
stripper already knew Lua's string grammar (a ``--`` inside a string is data),
but the brace matcher and the key readers did not:

- F1 ``block_end`` counted a ``{`` / ``}`` inside a quoted string, a long
  string or a comment, so one brace in a string value either ended a block
  early or left the module "unbalanced", and ``champion_blocks`` (so
  ``sources._wiki_parse`` and ``ds_windup_offset_compare.parse_module``)
  refused the WHOLE module.
- F2 ``block_end`` never checked that ``open_idx`` names a ``{``: a wrong index
  returned a silently wrong end, and a negative one wrapped (``-3`` -> 0).
- F3 ``champion_blocks`` read a block-open key, the head ``["id"]`` /
  ``["apiname"]`` markers and the apiname value out of string literals, so a
  string could mint a champion or rename one.
- F4 ``is_primary_record`` read an ``["id"]`` written inside a string.

The fixture text is synthetic, shaped like the live module (see
``tests/test_wiki_parser_siblings_rm787.py``). No live wiki text is read.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from lib.game_data import lua_text
from lib.game_data import sources as gd_sources

_TOOLS = Path(__file__).resolve().parent.parent / "tools"
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

import ds_windup_offset_compare as windup  # noqa: E402


def _champ(key: str, cid: str, api: str, extra: str = "", head: str = "") -> str:
    return (
        f'  ["{key}"] = {{\n'
        f"{head}"
        f'    ["id"]         = {cid},\n'
        f'    ["apiname"]    = "{api}",\n'
        f"{extra}"
        '    ["stats"] = {\n'
        '      ["hp_base"]  = 600,\n'
        '      ["range"]    = 550,\n'
        '      ["ms"]       = 330,\n'
        '      ["as_base"]  = 0.625,\n'
        '      ["attack_cast_time"] = 0.3,\n'
        "    },\n"
        "  },\n"
    )


def _module(*blocks: str) -> str:
    return "-- <pre>\nreturn {\n" + "".join(blocks) + "}\n-- </pre>\n"


# ------------------------------------------------- characterization (unchanged)


def test_a_dash_dash_inside_a_string_is_data_not_a_comment():
    text = '["t"] = "a -- b", -- gone\n["u"] = 1'
    assert lua_text.strip_lua_comments(text) == '["t"] = "a -- b", \n["u"] = 1'


def test_a_block_comment_becomes_one_space_and_a_level_must_match():
    assert lua_text.strip_lua_comments("a--[==[ x ]] y ]==]b") == "a b"


def test_dash_dash_space_bracket_is_a_line_comment():
    assert lua_text.strip_lua_comments("a -- [[ x\nb ]]") == "a \nb ]]"


def test_an_unterminated_block_comment_drops_the_rest():
    assert lua_text.strip_lua_comments("a --[[ never closed\n b") == "a  "


def test_an_unterminated_short_string_ends_at_the_newline():
    assert lua_text.strip_lua_comments('"open\n-- c\nz') == '"open\n\nz'


def test_a_long_string_keeps_its_dash_dash():
    assert lua_text.strip_lua_comments("[[ -- kept ]] -- x") == "[[ -- kept ]] "


def test_an_escaped_quote_does_not_close_the_string():
    text = '"say \\"-- here\\"" -- x'
    assert lua_text.strip_lua_comments(text) == '"say \\"-- here\\"" '


def test_block_end_on_plain_nested_braces():
    text = "{ { } { { } } } tail"
    assert lua_text.block_end(text, 0) == len("{ { } { { } } }")
    assert lua_text.block_end(text, 2) == len("{ { }")


def test_block_end_raises_on_unbalanced_braces():
    with pytest.raises(ValueError):
        lua_text.block_end("{ { }", 0)


def test_champion_blocks_keeps_the_rm600_rule():
    text = _module(
        _champ("Kled & Skaarl", "240.1", "Kled"),
        _champ("Kled", "240", "Kled"),
        _champ("Mega Gnar", "150.1", "GnarBig"),
    )
    blocks = lua_text.champion_blocks(text)
    assert sorted(blocks) == ["GnarBig", "Kled"]
    assert blocks["Kled"].startswith('["Kled"] = {')


# ------------------------------------------------ F1: braces inside a literal


@pytest.mark.parametrize(
    "text",
    [
        '{ ["t"] = "a } b", ["x"] = 1 }',
        "{ ['t'] = 'x { y', ['x'] = 1 }",
        '{ ["t"] = [==[ } { ]==], ["x"] = 1 }',
        '{ ["t"] = "say \\"}\\" now" }',
        '{ -- } a stray close in a comment\n ["x"] = 1 }',
        '{ --[[ { ]] ["x"] = 1 }',
    ],
    ids=["dq-close", "sq-open", "long-string", "escaped-quote", "line-comment", "block-comment"],
)
def test_block_end_ignores_a_brace_inside_a_literal(text):
    assert lua_text.block_end(text, 0) == len(text)


def test_champion_blocks_parses_a_module_whose_string_carries_an_open_brace():
    text = _module(
        _champ("Ahri", "103", "Ahri", extra='    ["title"]      = "the {Nine-Tailed Fox",\n'),
        _champ("Gnar", "150", "Gnar"),
    )
    blocks = lua_text.champion_blocks(text)
    assert sorted(blocks) == ["Ahri", "Gnar"]
    # Before the fix the stray brace swallowed every later block into Ahri's.
    assert '["Gnar"]' not in blocks["Ahri"]
    assert blocks["Ahri"].rstrip().endswith("}")


def test_champion_blocks_keeps_a_block_whole_past_a_close_brace_in_a_string():
    text = _module(
        _champ("Ahri", "103", "Ahri", extra='    ["title"]      = "the } Fox",\n'),
    )
    blocks = lua_text.champion_blocks(text)
    assert '["attack_cast_time"] = 0.3' in blocks["Ahri"]


_TWO_OPENS = '    ["title"]      = "the {{Nine-Tailed Fox",\n'


def test_champion_blocks_never_refuses_a_module_over_braces_in_a_string():
    # Two unmatched opens inside one string left the whole module "unbalanced".
    text = _module(_champ("Ahri", "103", "Ahri", extra=_TWO_OPENS))
    assert sorted(lua_text.champion_blocks(text)) == ["Ahri"]


def test_sources_wiki_parse_survives_a_brace_in_a_string():
    text = _module(_champ("Ahri", "103", "Ahri", extra=_TWO_OPENS))
    champs = gd_sources._wiki_parse({"module": text.encode("utf-8")})["champions"]
    assert champs["Ahri"]["hp"] == 600


def test_windup_parse_module_survives_a_brace_in_a_string():
    text = _module(_champ("Ahri", "103", "Ahri", extra=_TWO_OPENS))
    assert windup.parse_module(text)["Ahri"]["attack_cast_time"] == 0.3


# ------------------------------------------------------ F2: open_idx contract


@pytest.mark.parametrize(
    ("text", "idx"),
    [("a{b}", 0), ("{x}", -3), ("{}", 2), ("{}", 99), ("", 0), ("{}", 0.0)],
    ids=["not-a-brace", "negative", "at-end", "past-end", "empty", "float"],
)
def test_block_end_refuses_an_index_that_is_not_an_open_brace(text, idx):
    with pytest.raises(ValueError):
        lua_text.block_end(text, idx)


# ------------------------------------------- F3: keys written inside a string


def test_a_string_never_mints_a_champion_block():
    fake = '    ["note"] = \'["Fake"] = { ["id"] = 1, ["apiname"] = "Fake" }\',\n'
    text = _module(_champ("Ahri", "103", "Ahri", extra=fake))
    assert sorted(lua_text.champion_blocks(text)) == ["Ahri"]


def test_a_string_never_renames_a_champion():
    head = '    ["blurb"]      = \'["apiname"] = "Evil"\',\n'
    text = _module(_champ("Ahri", "103", "Ahri", head=head))
    assert sorted(lua_text.champion_blocks(text)) == ["Ahri"]


def test_a_string_never_supplies_the_head_markers():
    # A nested subtable whose head carries the markers only inside a string is
    # not a champion block (and must not be keyed by the string's apiname).
    nested = (
        '    ["skins"] = {\n'
        '      ["s1"] = \'["id"] = 9 ["apiname"] = "Skin"\',\n'
        "    },\n"
    )
    text = _module(_champ("Ahri", "103", "Ahri", extra=nested))
    assert sorted(lua_text.champion_blocks(text)) == ["Ahri"]


# ------------------------------------------------- F4: id inside a string


def test_is_primary_record_never_reads_an_id_inside_a_string():
    block = '["Kled & Skaarl"] = { ["note"] = \'["id"] = 7\', ["id"] = 240.1, }'
    assert lua_text.is_primary_record(block) is False


def test_is_primary_record_still_reads_a_real_integer_id():
    block = '["Kled"] = { ["note"] = "x", ["id"] = 240, }'
    assert lua_text.is_primary_record(block) is True


def test_a_string_id_never_promotes_a_secondary_record_over_the_primary():
    secondary = _champ(
        "Kled & Skaarl", "240.1", "Kled",
        head='    ["note"]       = \'["id"] = 5\',\n',
    )
    text = _module(secondary, _champ("Kled", "240", "Kled"))
    assert lua_text.champion_blocks(text)["Kled"].startswith('["Kled"] = {')


def test_a_brace_inside_a_key_string_never_opens_a_block():
    # ``["a\"] = {"`` matches the block-open pattern from a code ``[``, but the
    # escaped quote keeps the ``{`` inside the string, so it opens nothing.
    text = _module(_champ("Ahri", "103", "Ahri", extra='    ["a\\"] = {",\n'))
    assert sorted(lua_text.champion_blocks(text)) == ["Ahri"]


def test_a_brace_inside_a_trailing_key_string_never_refuses_the_module():
    # Read as code, that ``{`` would never close and void the whole module.
    text = _module(_champ("Ahri", "103", "Ahri")) + '["a\\"] = {",\n'
    assert sorted(lua_text.champion_blocks(text)) == ["Ahri"]


def test_head_markers_inside_a_string_never_qualify_a_nested_table():
    # The code ``["id"]`` / ``["apiname"]`` of this nested table sit past the
    # head window; only the string copy is inside it.
    pad = "".join(f'      ["k{i}"] = {i},\n' for i in range(40))
    nested = (
        '    ["skins"] = {\n'
        '      ["s1"] = \'["id"] ["apiname"]\',\n'
        f"{pad}"
        '      ["apiname"] = "Skin",\n'
        '      ["id"] = 3,\n'
        "    },\n"
    )
    text = _module(_champ("Ahri", "103", "Ahri", extra=nested))
    assert sorted(lua_text.champion_blocks(text)) == ["Ahri"]


def _nested_with_markers(in_string: str, code_head: str) -> str:
    """A nested table: one marker only in a string in its head, both in code later."""
    pad = "".join(f'      ["k{i}"] = {i},\n' for i in range(40))
    return (
        '    ["skins"] = {\n'
        f"      [\"s1\"] = '{in_string}',\n"
        f"{code_head}"
        f"{pad}"
        '      ["apiname"] = "Skin",\n'
        '      ["id"] = 3,\n'
        "    },\n"
    )


@pytest.mark.parametrize(
    ("in_string", "code_head"),
    [
        ('["id"]', '      ["apiname"] = "Skin",\n'),
        ('["apiname"]', '      ["id"] = 3,\n'),
    ],
    ids=["id-in-string", "apiname-in-string"],
)
def test_one_head_marker_inside_a_string_never_qualifies_a_nested_table(in_string, code_head):
    text = _module(_champ("Ahri", "103", "Ahri", extra=_nested_with_markers(in_string, code_head)))
    assert sorted(lua_text.champion_blocks(text)) == ["Ahri"]


def test_a_key_right_after_a_closing_quote_is_code():
    # A literal's end offset is exclusive: the ``[`` just past ``"x"`` is code.
    assert lua_text.is_primary_record('["K"] = { ["n"]="x"["id"] = 240 }') is True


def test_a_match_starting_in_an_unterminated_string_never_mints_a_block():
    # The string opened at ``"["`` stops at the newline, so the ``{`` is code,
    # but the key began inside the string (malformed Lua; data either way).
    ghost = '    ["note"] = "["\nx"]\n= { ["id"] = 7, ["apiname"] = "Ghost" },\n'
    text = _module(_champ("Ahri", "103", "Ahri", extra=ghost))
    assert "Ghost" not in lua_text.champion_blocks(text)


def test_the_head_window_never_reads_past_the_block_end():
    # ``form`` names an apiname but no id; the next sibling's ``["id"]`` sits
    # inside 400 chars of its start but outside its braces.
    extra = (
        '    ["form"] = { ["apiname"] = "Form" },\n'
        '    ["skin"] = { ["id"] = 5 },\n'
    )
    text = _module(_champ("Ahri", "103", "Ahri", extra=extra))
    assert sorted(lua_text.champion_blocks(text)) == ["Ahri"]
