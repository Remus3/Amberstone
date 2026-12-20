"""S144-U-729: an axis the Post Game Review rubric did not grade reads "-".

The player-snapshot card on the Post Game Review builds its four bars from
the /api/post-game-rubric components{} + weights_used{} (web/js/panels/
last_match.js _pgrSaturation). A weight of 0 - the documented
data/post_game_rubric_weights.json override takes one as given and floors a
negative weight to it - or an absent component means the grade never judged
that axis. The card used to paint it as a measured "0" with an empty bar and
could name it the weak tag ("Visionless"). Now the bar reads "-", carries
data-ungraded, and no strong / weak tag names it; a graded axis is unchanged.

Drive path: /?ui_mock=1&mode=sr#last-match with the rubric route fulfilled
by page.route (the mock server answers {} there), as in
test_last_match_view.py's rubric-decomposition test.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

# vision weight 0 (override) and obj_participation component absent; the
# other three axes are graded: kda 3.0/(2*1.5)=100, cs 0.96/(2*1.2)=40,
# dpm 2.0/(2*1.0)=100 -> COMBAT 100, INCOME 40.
_RUBRIC = {
    "ok": True,
    "match_id": "NA1_TEST",
    "role": "BOTTOM",
    "total_score": 61.0,
    "percentile_grade": "B",
    "components": {"kda": 3.0, "cs_per_min": 0.96, "vision": 0.0, "dpm": 2.0},
    "weights_used": {
        "kda": 1.5, "cs_per_min": 1.2, "obj_participation": 0.8,
        "vision_score": 0.0, "damage_per_min": 1.0,
    },
}


def _render(mock_server, pw_browser, payload):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/api/post-game-rubric**",
        lambda route: route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(payload),
        ),
    )
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector(
        "#pgr-snapshot-card:not(.ps-is-empty) .ps-bar", timeout=10_000
    )
    rows = page.evaluate(
        """() => Array.from(document.querySelectorAll(
              '#pgr-snapshot-card > .ps-bars .ps-bar')).map(b => ({
            key: b.dataset.key,
            ungraded: b.dataset.ungraded || null,
            value: b.querySelector('.ps-bar-value').textContent.trim(),
            fill: b.querySelector('.ps-bar-fill').getBoundingClientRect().width,
            visible: getComputedStyle(b.querySelector('.ps-bar-value'))
                       .visibility === 'visible',
          }))"""
    )
    tags = page.evaluate(
        """() => Array.from(document.querySelectorAll(
              '#pgr-snapshot-card > .ps-tags .ps-tag')).map(t => ({
            tone: t.dataset.tone, label: t.textContent.trim()}))"""
    )
    page.close()
    ctx.close()
    return {r["key"]: r for r in rows}, tags, errors


def test_ungraded_axes_read_dash_not_zero(mock_server, pw_browser):
    bars, _tags, errors = _render(mock_server, pw_browser, _RUBRIC)
    assert set(bars) == {"income", "combat", "objectives", "vision"}
    for key in ("vision", "objectives"):
        row = bars[key]
        assert row["value"] == "-", f"{key} reads {row['value']!r}, want '-'"
        assert row["ungraded"] == "true", f"{key} lacks data-ungraded"
        assert row["fill"] == 0, f"{key} fill {row['fill']} px, want 0"
        assert row["visible"]
    assert not errors, errors[:3]


def test_graded_axes_keep_their_numbers(mock_server, pw_browser):
    bars, _tags, errors = _render(mock_server, pw_browser, _RUBRIC)
    assert bars["income"]["value"] == "40"
    assert bars["combat"]["value"] == "100"
    for key in ("income", "combat"):
        assert bars[key]["ungraded"] is None
        assert bars[key]["fill"] > 0
    assert not errors, errors[:3]


def test_ungraded_axis_never_names_a_tag(mock_server, pw_browser):
    _bars, tags, errors = _render(mock_server, pw_browser, _RUBRIC)
    assert [t["tone"] for t in tags] == ["strong", "neutral", "weak"]
    labels = [t["label"] for t in tags]
    for never in ("Visionless", "Vision Control", "Objective Absent",
                  "Objective Focus"):
        assert never not in labels, f"ungraded axis named a tag: {labels}"
    assert labels[2] == "Farm Behind"
    assert not errors, errors[:3]


def test_measured_zero_on_a_graded_axis_still_reads_zero(mock_server, pw_browser):
    payload = json.loads(json.dumps(_RUBRIC))
    payload["weights_used"]["vision_score"] = 0.5
    payload["components"]["obj_participation"] = 0.8
    bars, tags, errors = _render(mock_server, pw_browser, payload)
    assert bars["vision"]["value"] == "0"
    assert bars["vision"]["ungraded"] is None
    assert bars["objectives"]["value"] == "50"
    assert [t["label"] for t in tags][2] == "Visionless"
    assert not errors, errors[:3]
