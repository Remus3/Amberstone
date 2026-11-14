"""S144-R-31 (a1): the ARAM coach's owned-items string comes from the state list.

Before this fix `coaches/aram_coach.py` `Coach._run_coach` rebuilt the
owned-items string by splitting the RENDERED user prompt,
`user.split("Items:")[-1].split("\\n")[0]`, at two sites: the
`_dedup_build_vs_owned` input and the written `items_display`. That takes
the LAST "Items:" in the whole user turn, so any field interpolated after
the template's `Items: {items}` line (HUD augment OCR in `{augs}`,
`{matchup_ctx}`, `{ds_picks}`, `{event_line}`) that happens to contain
"Items:" hijacked both values, and a template wording change emptied them
silently.

The fix joins `state["items"]` once and reuses that one string for the
prompt fill, the dedup input and `items_display`.

These are BEHAVIORAL tests: the coach is built via __new__ (the harness of
tests/test_aram_state_debounce.py), the Anthropic client is a stub, and the
assertions read the artifact `_run_coach` writes plus the argument the
dedup helper received. The live-metrics streamer and the coaching
timestamp writer are stubbed so nothing outside tmp_path is written.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from coaches import aram_coach  # noqa: E402


class _FakeUsage:
    input_tokens = 10
    output_tokens = 20
    cache_read_input_tokens = 0
    cache_creation_input_tokens = 0


class _FakeBlock:
    text = (
        "Action: POKE\n"
        "Fight rule: trade when Q up\n"
        "Reset / item: Buy after next death - Liandry's\n"
        "Risk: enemy Zed R\n"
        "Item build: Item A, Liandry's Torment, Zhonya's Hourglass\n"
        "Item reasons: Liandry's=anti-tank HP burn\n"
        "Choices: []\n"
    )


class _FakeResp:
    model = "claude-haiku-4-5-20251001"
    usage = _FakeUsage()
    content = (_FakeBlock(),)


class _FakeMessages:
    def __init__(self) -> None:
        self.users: list[str] = []

    def create(self, *args, **kwargs):  # noqa: ANN002, ANN003, ARG002
        self.users.append(kwargs["messages"][0]["content"])
        return _FakeResp()


class _FakeClient:
    def __init__(self) -> None:
        self.messages = _FakeMessages()


def _state(items: list[str]) -> dict:
    return {
        "champion": "Caitlyn",
        "game_mode": "ARAM",
        "game_time": "10:00",
        "game_seconds": 600,
        "hp_pct": 90,
        "mana_pct": 80,
        "gold": 1200,
        "level": 6,
        "kda": "3/1/4",
        "items": items,
        "ally_comp": ["Lux", "Sett"],
        "enemy_comp": ["Zed", "Lulu"],
        "enemy_items": "unknown",
        "enemies": [],
        "dead_enemies": [],
        "alive_enemies": ["Zed", "Lulu"],
        "dead_respawn_str": "",
        "my_abilities": {},
        "my_runes": "",
        "enemy_runes": {},
        "summoner_d": "Flash",
        "summoner_f": "Heal",
        "my_team": "ORDER",
    }


@pytest.fixture
def harness(tmp_path, monkeypatch):
    """A __new__-built coach writing to tmp_path, with a dedup spy."""
    import core.coaching_timestamps as ts_mod

    monkeypatch.setattr(aram_coach, "_STATE_DEBOUNCE", False)
    monkeypatch.setattr(aram_coach.live_metrics, "stream",
                        lambda *a, **k: None)
    monkeypatch.setattr(ts_mod, "write_coaching_ts", lambda *a, **k: None)

    dedup_inputs: list[str] = []
    real_dedup = aram_coach._dedup_build_vs_owned

    def _spy(item_build: str, items_display: str) -> str:
        dedup_inputs.append(items_display)
        return real_dedup(item_build, items_display)

    monkeypatch.setattr(aram_coach, "_dedup_build_vs_owned", _spy)

    out = tmp_path / "aram_coaching_data.json"
    out.write_text(json.dumps({"mode": "aram"}), encoding="utf-8")
    c = aram_coach.Coach.__new__(aram_coach.Coach)
    c._client = _FakeClient()
    c._out = out
    c._vision_state = {}
    c._overlay = {}
    c._api_key = "sk-ant-test"
    c._MODE_NAME = "aram"

    def _run(items: list[str], augments: list[str] | None = None) -> dict:
        c._vision_state = {"augments": list(augments or [])}
        c._run_coach(_state(items))
        return json.loads(out.read_text(encoding="utf-8"))

    return c, _run, dedup_inputs


def test_augment_text_with_items_label_does_not_hijack_items_display(harness):
    c, run, dedup_inputs = harness
    art = run(["Item A", "Item B"], augments=["Items: Bogus"])
    # The hijack vector really reached the prompt (the probe is live).
    assert "Augments: Items: Bogus" in c._client.messages.users[-1]
    assert art["items_display"] == "Item A, Item B"
    assert dedup_inputs == ["Item A, Item B"]


def test_owned_item_is_still_deduped_from_the_build(harness):
    _c, run, _dedup_inputs = harness
    art = run(["Item A", "Item B"], augments=["Items: Bogus"])
    # "Item A" is owned, so the dedup strips it from the model's build.
    assert "Item A" not in art["item_build"]
    assert "Liandry's Torment" in art["item_build"]


def test_prompt_items_line_carries_the_same_string(harness):
    c, run, _dedup_inputs = harness
    art = run(["Item A", "Item B"])
    assert "\nItems: Item A, Item B\n" in c._client.messages.users[-1]
    assert art["items_display"] == "Item A, Item B"


def test_no_items_keeps_the_none_sentinel(harness):
    c, run, dedup_inputs = harness
    art = run([], augments=["Items: Bogus"])
    assert "\nItems: none\n" in c._client.messages.users[-1]
    assert art["items_display"] == "none"
    assert dedup_inputs == ["none"]


def test_template_wording_change_does_not_empty_items_display(
        harness, monkeypatch):
    """A relabelled template line used to make the split return the whole
    prompt's first line; the state list does not depend on the label."""
    tmpl = aram_coach._USER_TMPL
    assert "Items: {items}" in tmpl
    monkeypatch.setattr(aram_coach, "_USER_TMPL",
                        tmpl.replace("Items: {items}", "Owned: {items}"))
    _c, run, dedup_inputs = harness
    art = run(["Item A", "Item B"])
    assert art["items_display"] == "Item A, Item B"
    assert dedup_inputs == ["Item A, Item B"]


def test_no_rendered_prompt_reparse_left_in_the_module():
    src = (_PROJECT_ROOT / "coaches" / "aram_coach.py").read_text(
        encoding="utf-8")
    assert 'user.split("Items:")' not in src
