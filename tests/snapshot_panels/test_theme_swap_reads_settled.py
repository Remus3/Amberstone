"""
tests/snapshot_panels/test_theme_swap_reads_settled.py
RM-1132 (s144 uiux): every snapshot test that swaps the theme inside one
page and then reads a computed colour or box-shadow must read the SETTLED
value, never one mid-transition.

Why: a CSS transition on the measured element (or an ancestor whose colour
or background it inherits or composites over) keeps getComputedStyle on the
PREVIOUS theme's value right after the swap. test_tab_bars_selected_state.py
measured exactly that on .bi-tab, .home-mode-tab and the History .view-tab
(every theme read back arcane's --text-dim), and a relative assertion
("selected is brighter", "AA on its own fill") can stay GREEN on the wrong
theme's colours. The same holds for a focus() followed by a box-shadow read
when box-shadow transitions.

Audit (2026-10-30, headless Chromium, document.getAnimations() after each
swap, focus and blur, over the measured elements and all their ancestors):
  - test_tab_bars_selected_state, test_lobby_mains_tabs,
    test_view_menu_items: the Home mode, History scope and Build Insights
    tab bars, the Lobby mains tabs and the view-menu rows DO transition (the
    five Build Insights mode / metric bars do not); settled only because
    their shared _open adds a `transition: none !important` sheet.
  - test_user_builds_rune_tabs, test_user_builds_rune_cells_focus_ring,
    test_user_builds_spell_chooser_keyboard: the rune cells, spell slots and
    spell cells DO transition background and border colours; settled only
    because the shared rune-tabs _open adds the same sheet.
  - test_panel_visibility_tab_selected_state,
    test_settings_checkbox_hit_targets, test_am_call_eyebrow_contrast: no
    sheet, and none needed - nothing they read transitions.
Audit (2026-10-30, s144 L6 merger, the same detector), the six later
s144 uiux modules. Each stamps its theme at BOOT (?theme=) for every theme
it uses and never swaps in-page, so the sweep each depends on is its boot,
plus the focus / blur its ring reads use; the in-page swaps run as well:
  - test_ds_combo_controls_hit_floor, test_ds_knob_inputs_focus_ring,
    test_lm_hero_stats_disclosure, test_ds_matchup_text_contrast,
    test_ds_cards_muted_text_contrast: no sheet, and none needed - nothing
    they read transitions on boot, swap, focus or blur.
  - test_champ_select_lock_button_focus: #csv-lock-btn DOES transition
    box-shadow on focus ("transition: 0.15s", all properties); settled only
    because both of its reads await getAnimations().finished.
Audit (2026-10-31, s145 L7 merger, the same detector), the six s144 uiux
modules landed in L7:
  - test_champ_select_arena_pane_contrast, test_champ_select_enemy_wr_slot_
    contrast, test_champ_select_enemy_wr_slot_stale_cue: boot-stamped
    (?theme=), no sheet, and none needed - nothing they read transitions on
    boot or swap.
  - test_champ_select_arena_augment_options: boot-stamped, never swaps
    in-page (an in-page swap DOES transition the rows' background and
    border); the option rows DO transition box-shadow on focus; settled only
    because its ring read awaits getAnimations().finished.
  - test_home_history_nav_focus_ring, test_lobby_queue_buttons_focus_ring:
    flip data-theme in-page, and the Home tiles, History tabs and Lobby
    queue buttons DO transition their colours, so the ring / surface reads
    straddled the swap; settled now because both openers add the sheet
    (added by the L7 merger with this audit).
Audit (2026-10-31, s144 uiux cycle 95, RM-1314, the same detector):
  - test_match_row_focus_ring: flips data-theme in-page and reads the
    Session / History match rows' focus ring; the rows DO transition
    background and border colour, so its opener adds a transitions-off
    (and animations-off, for the deep-link pulse) sheet.
Audit (2026-11-01, s144 uiux cycle 102, RM-1321, the same detector), the
four s144 uiux modules added since:
  - test_lobby_lane_popup_keyboard, test_view_menu_keyboard: flip data-theme
    in-page and read the focused lane cells and the view trigger's ring; both
    pages add the transitions-off sheet before those reads.
  - test_theme_soft_token_hue, test_theme_signal_prim_hue: flip data-theme
    in-page but read only a bare probe div each read creates, with an explicit
    inline color. No sheet, and none needed: no transition applies to it.
Audit (2026-11-05, s150 landing fix, the same detector, each module's own
opener with and without its sheet), the six s144 uiux modules of RM-1546,
RM-1549, RM-1550, RM-1551, RM-1554 and RM-1555, landed with no row here:
  - test_history_result_marks_contrast, test_match_row_grade_chip_contrast,
    test_history_row_hover_marks_contrast: flip data-theme in-page (the
    hover module with each row under the real mouse) and read the History /
    Session rows, W / L counts, filter toggles and grade chips, which DO
    transition background and border colours on swap and hover; settled
    only because each opener adds a transitions-off (and animations-off)
    sheet.
  - test_home_accent2_focus_ring: flips data-theme in-page and reads the
    Home mode tabs' and champion name's focus ring; the mode tabs DO
    transition colour and border colour; settled only because its opener
    adds the sheet.
  - test_ops_page_state_text_contrast: flips data-theme in-page on
    /ops.html; nothing it reads transitioned with its sheet removed
    (measured once, not pinned: its pin runs with the opener's sheet), so
    the sheet it adds is belt and braces today.
  - test_zone_pill_contrast: boot-stamped (?theme=), never swaps in-page,
    no sheet; it re-classes the zone pill through its four states and reads
    colour and background. No transition runs on a re-class; ENEMY ZONE and
    DEEP ENEMY DO run the zoneWarn animation, on box-shadow only, which no
    read touches, so none is needed.
Audit (2026-11-06, s144 uiux cycle 153, RM-1773, the same detector plus
a no-swap sweep right after a real mouse hover and un-hover), the two s144
uiux hover modules of RM-1763 and RM-1764:
  - test_build_insights_sort_header_hover: boot-stamped (?theme=), never
    swaps in-page, no sheet; it reads the sort header's colour right after
    page.hover() and after the mouse leaves, with no wait. Nothing it reads
    transitions on boot, hover or un-hover, so none is needed.
  - test_last_match_review_nav_hover: boot-stamped, never swaps in-page;
    the Review nav tab and the Graph tab (.lm-tab) DO transition background
    and colour over 0.12s on hover and un-hover. Its reads were settled only
    by a 250 ms sleep; they now await getAnimations().finished on the tab
    (its _SETTLE), and the pin holds the sleep out of the module.
Audit (2026-11-07, s144 uiux cycle 186, S144-U-196, the same detector at
each read moment), the s144 uiux module of S144-U-194, landed on lane/uiux
with no row here:
  - test_lobby_mains_recent_cell: boot-stamped (?theme=), never swaps
    in-page, no sheet; it clicks a MAINS tab and reads the RECENT result
    word and the OVERALL W / L colours of the freshly rendered rows. Nothing
    it reads, nor any ancestor, transitions at that moment, so none is
    needed.
Audit (2026-11-08, s144 uiux cycle 207, S144-U-214, a document-wide
detector: every transition or animation running anywhere in the page at
each getComputedStyle read the module's own _measure makes, with its fixed
sleeps taken out and no sheet), the nine s144 uiux contrast modules of
S144-U-199..U-209, landed on lane/uiux with no row here. All nine stamp
the theme at BOOT (?theme=) and never swap in-page:
  - test_footer_mode_pill_contrast, test_home_muted_text_contrast,
    test_lobby_text_contrast, test_session_text_contrast: no sheet, and
    none needed - nothing runs at their reads. The footer and Lobby reads
    re-class the mode pill and the Accept / Party toggles inside one
    evaluate: nothing on the pill transitions on a re-class, and the
    toggles DO transition their four border colours, which no read touches
    (each reads colour and the background under it), so none is needed;
    the pin holds those transitions to the border colours. (Lobby
    superseded by S144-U-319 below: it now adds the sheet.)
  - test_historical_pgr_text_contrast: its archive read is settled without
    its 400 ms sleep (nothing runs at it), so the sleep goes and no sheet
    is needed; its state-marks read keeps a sheet, now this full
    transitions-off sheet in place of a bare `*` rule plus a 200 ms sleep.
  - test_build_insights_chart_text_contrast, test_pgr_text_contrast,
    test_home_pick_name_contrast, test_user_builds_text_contrast: the
    Build Insights tabs and Clear button, the PGR tabs, the Tonight's Pick
    name and the User Builds champion input, Delete and Add buttons DO
    transition at their reads (tab click, hover, fill, click); they were
    settled only by 400 / 400 / 300 / 250 ms sleeps. Each opener now adds
    the sheet and the sleeps are gone. Measured on the way: the Build
    Insights sleep was also the only wait for the Skills / Runes / Spells
    / Bench async paint (without it a read saw 14 rows ending in
    "loading..." instead of 83), now a wait for each tab's own content;
    and the User Builds "+ Add build" read straddled its background
    transition with every sleep in place (no sleep sat before it), so it
    measured a mid-transition fill (hextech 201,172,115 for the settled
    205,181,132) until the sheet.
Audit (2026-11-08, s144 uiux cycle 208, S144-U-215, the same
document-wide detector at each getComputedStyle read its own _measure
makes), the s144 uiux module of S144-U-215:
  - test_ui_mock_active_match_complete: boot-stamped (?theme=), never
    swaps in-page, no sheet and no sleep; it waits for the BUILD module to
    land and reads the Daemon Slayer row's "All six item slots full" line
    and the pane surface under it. Nothing runs anywhere in the page at
    that read, so none is needed.
Audit (2026-11-08, s144 uiux cycle 216, S144-U-223, the same
document-wide detector at each getComputedStyle read its own _measure
makes), the s144 uiux module of S144-U-223:
  - test_am_map_roster_state_contrast: boot-stamped (?theme=), never swaps
    in-page, no sheet and no sleep; it reads the MAP roster's state words
    and the row under them on a live feed, then again after the page clock
    runs the feed past its stale cut and the rows re-class to "no feed".
    Nothing runs anywhere in the page at either read, so none is needed.
Audit (2026-11-08, s144 uiux cycle 235, S144-U-240, the same
document-wide detector at each getComputedStyle read its own _measure
makes), the s144 uiux module of S144-U-240:
  - test_header_placeholder_pill_contrast: boot-stamped (?theme=), never
    swaps in-page; it waits for the zone and CS placeholders, adds the
    transitions-off sheet, then reads the Active Match header's text and
    re-classes the hidden zone pill through its stale zone classes inside
    the same evaluate. The sheet covers the zone pill's colour and the
    hidden rule drops its pulse, so nothing runs at that read.
Audit (2026-11-08, s144 uiux cycle 236, S144-U-241, the same
document-wide detector at each getComputedStyle read its own _measure
makes), the seven s144 uiux modules of S144-U-233..239, landed on
lane/uiux with no row here:
  - test_champ_select_ban_phase_over_head_contrast,
    test_champ_select_personal_build_contrast: flip dataset.theme in-page
    on the booted champ-select page and read at once. In five of six
    themes (all but arcane) the swap left transitions running at the read
    (the view trigger's colours, the heartbeat and title caret colour, the
    rune-save button, build-path rows and items, bench cells): 10 of 12
    runs straddled. Settled now because both openers add the sheet before
    the swap; every contrast verdict in both modules still holds.
  - test_last_match_build_wpa_contrast,
    test_lobby_mains_placeholder_contrast,
    test_lobby_roster_row_dimming_contrast,
    test_session_hygiene_inert_contrast: boot-stamped (?theme=), never
    swap in-page; each opener adds the sheet before its read (the roster
    module reads again after a real mouse hover, the Lobby mains one after
    a tab click), and nothing runs at their reads with it.
  - test_ui_mock_active_match_build_eyebrows: boot-stamped, never swaps
    in-page, no sheet and no sleep; nothing runs anywhere in the page at
    its read. Its reader is now _measure(mock_server, pw_browser, theme,
    surface) so the pin drives it with its first surface.
Audit (2026-11-09, s144 uiux cycle 237, S144-U-242, the same
document-wide detector at each getComputedStyle read its own _measure
makes), the s144 uiux module of S144-U-242:
  - test_replay_match_row_text_contrast: boot-stamped (?theme=), never
    swaps in-page; it waits for the four RECENT MATCHES rows, adds the
    transitions-off sheet, then reads them at rest, under a real mouse
    hover on each row and after a click picks each row. The rows DO
    transition their background (120ms) on hover and pick, so the sheet is
    what settles those reads.
Audit (2026-11-09, s144 uiux cycle 238, S144-U-243, the same
document-wide detector at each getComputedStyle read its own _measure
makes), the s144 uiux module of S144-U-243:
  - test_am_empty_line_contrast: boot-stamped (?theme=), never swaps
    in-page; it waits for the mode's Active Match empty lines (the spike
    curve's and, outside aram, the ward heat strip's), adds the
    transitions-off sheet, then reads them in one evaluate. Nothing it
    reads transitions, so the sheet is belt and braces, not a fix.
Audit (2026-11-09, s144 uiux cycle 240, S144-U-245, the same
document-wide detector at each getComputedStyle read its own _measure
makes), the s144 uiux module of S144-U-245:
  - test_zoi_debug_readout: boot-stamped (?theme=), never swaps in-page;
    it adds the transitions-off sheet, drives map_state.js
    renderZonePill() with a deep-enemy call (no style read), then
    reads the ?debug=1 readout under the Active Match map in one
    evaluate. Nothing it reads transitions, so the sheet is belt and
    braces, not a fix.
Audit (2026-11-09, s144 uiux cycle 245, S144-U-250, the same
detector), the s144 uiux module of S144-U-250:
  - test_lobby_queue_fill_text_contrast: flips data-theme in-page on the
    polled Lobby page and reads the live Find Match / Cancel Queue labels
    at rest and under a real mouse hover. The queue buttons DO transition
    background and border colour on a swap and a hover, so its opener adds
    the transitions-off sheet before the flip, and emulates reduced motion
    so the searching Find Match pulse (an animation) is a static ring. It
    joins the contrast pin below on its Searching state.
Audit (2026-11-09, s144 uiux cycle 246, S144-U-251, the same
detector), the s144 uiux module of S144-U-251:
  - test_lobby_mode_menu_current_contrast: boots the ui_mock Lobby in the
    theme (?theme=), opens the Change Lobby Mode menu and the lane popup
    and reads their labels at rest and under a real mouse hover. The menu
    items DO transition background and border colour on a hover, so its
    opener adds the transitions-off sheet before the first click. It joins
    the contrast pin below.
Audit (2026-11-09, s144 uiux cycle 248, S144-U-253, the same
detector), the s144 uiux module of S144-U-253:
  - test_home_find_match_picker_contrast: boots the ui_mock Home in the
    theme (?theme=), opens the Find Match picker from the hero CTA and
    reads its labels at rest, under a real mouse hover and on the item a
    keyboard Tab focuses. The queue items DO transition background and
    border colour on a hover, so its opener adds the transitions-off sheet
    before the first click. It joins the contrast pin below.
Audit (2026-11-09, s144 uiux cycle 250, S144-U-255, the same
detector), the s144 uiux module of S144-U-255:
  - test_item_value_bar_relocated: boot-stamped (?theme=), never swaps
    in-page; it adds the transitions-off sheet, then drives map_state.js
    renderItemValueDiff() under the Active Match map and reads the label
    and the signed number in the same evaluate. The bar's fill DOES
    transition left / right / background-color on a render, but no read
    is on the fill or an ancestor of it, and the sheet is on before the
    first render. It joins the contrast pin below.
Audit (2026-11-09, s144 uiux cycle 263, S144-U-269, the same
detector), the s144 uiux module of S144-U-269:
  - test_coach_decisions_banner_contrast: boots the ui_mock Active Match
    in the theme (?theme=) with a routed /api/decisions, emulates reduced
    motion, adds the transitions-off sheet and waits out the row's
    slide-in animation, then reads the coach decisions banner at rest,
    under a real mouse hover and on each keyboard-focused button. The
    buttons carry no transition; the sheet and the animation wait are on
    before the first read. It joins the contrast pin below.
Audit (2026-11-09, s144 uiux cycle 266, S144-U-272, the same
detector), the s144 uiux module of S144-U-272:
  - test_overlay_empty_caption_contrast: boot-stamped (?theme=), never
    swaps in-page; it waits for the overlay fight-model pane's caption and
    empty line (?overlay=1&ui_mock=1) or for the Active Match .am-empty
    placeholders (no mock, dashboard and ?overlay=1), adds the
    transitions-off sheet, then reads them in one evaluate. Nothing it
    reads transitions, so the sheet is belt and braces, not a fix. It joins
    the contrast pin below.
Audit (2026-11-09, s144 uiux cycle 269, S144-U-275, the same
detector), the s144 uiux module of S144-U-275:
  - test_overlay_call_glyph_contrast: boot-stamped (?theme=), never
    swaps in-page; it waits for the w-call ACTION row's band glyph
    (?overlay=1&ui_mock=1), adds the transitions-off sheet, then reads the
    glyph and bar per band and the widget's live and idle opacity in one
    evaluate (the widget's own opacity transition is also switched off
    inline for that read). It joins the contrast pin below.
Audit (2026-11-09, s144 uiux cycle 270, S144-U-277, the same
detector), the s144 uiux module of S144-U-277:
  - test_overlay_lead_bar_contrast: boot-stamped (?theme=), never swaps
    in-page; it waits for the #rn-lead widget mount (?overlay=1&ui_mock=1),
    adds the transitions-off sheet, then renders the pill per state through
    callouts.js renderLead and reads the bar, the pill's backing and the
    widget's live and idle opacity in one evaluate (the widget's own
    opacity transition is also switched off inline for that read). It
    joins the contrast pin below.
Audit (2026-11-09, s144 uiux cycle 271, S144-U-278, the same
detector), the s144 uiux module of S144-U-278:
  - test_overlay_hotkey_hint_contrast: boot-stamped (?theme=), never
    swaps in-page; it waits for the launcher reminder (and, off TFT, the
    fight-model pane's) on ?overlay=1&ui_mock=1, renders a synthetic A/B
    pick through coach_choices.js, adds the transitions-off sheet, then
    reads every reminder's ink, its backing chain and its widget's opacity
    in one evaluate live and one idle (the sheet also stops the widget's
    own opacity transition the idle flip starts). It joins the contrast
    pin below.
Audit (2026-11-09, s144 uiux cycle 272, S144-U-279, the same
detector), the s144 uiux module of S144-U-279:
  - test_overlay_build_knobs_empty_contrast: boot-stamped (?theme=), never
    swaps in-page; it waits for the build widget's and the fight-model
    pane's empty lines to be visible on ?overlay=1&ui_mock=1, adds the
    transitions-off sheet, then reads each line's ink, its backing chain
    and its widget's opacity in one evaluate live and one idle (the sheet
    also stops the widget's own opacity transition the idle flip starts).
    It joins the contrast pin below.
Audit (2026-11-09, s144 uiux cycle 273, S144-U-280, the same
detector), the s144 uiux module of S144-U-280:
  - test_overlay_build_rerank_clip: boot-stamped (?theme=), never swaps
    in-page; it waits for the build widget's shaper note to attach and
    the fight-model pane to be visible on ?overlay=1&ui_mock=1, adds the
    transitions-off sheet, then reads the widget clip, the rerank row
    boxes, the note's ink, its backing chain and its widget's opacity in
    one evaluate live and one idle (the sheet also stops the widget's own
    opacity transition the idle flip starts). It joins the contrast pin
    below.
Audit (2026-11-09, s144 uiux cycle 274, S144-U-281, the same
detector), the s144 uiux module of S144-U-281:
  - test_overlay_build_delta_contrast: boot-stamped (?theme=), never swaps
    in-page; it waits for the build widget's power deltas to be visible on
    ?overlay=1&ui_mock=1, adds the transitions-off sheet, then reads the
    widget clip, each delta's ink, its backing chain and its widget's
    opacity in one evaluate live and one idle (the sheet also stops the
    widget's own opacity transition the idle flip starts). Its dashboard
    case reads no theme swap either (?theme= at boot). It joins the
    contrast pin below.
Audit (2026-11-09, s144 uiux cycle 281, S144-U-288, the same
detector), the s144 uiux module of S144-U-288:
  - test_overlay_call_objective_contrast: boot-stamped (?theme=), never
    swaps in-page; it waits for the call widget's OBJECTIVE footer and
    ACTION verb to be visible on ?overlay=1&ui_mock=1, adds the
    transitions-off sheet, then reads each line's ink, its backing chain
    and its widget's opacity in one evaluate live and one idle (the sheet
    also stops the widget's own opacity transition the idle flip starts).
    It joins the contrast pin below.
Audit (2026-11-10, s144 uiux cycle 289, S144-U-297, the same
detector), the three s144 uiux modules of S144-U-293 / U-295 / U-296 (each
landed on the lane without joining this audit, so the inventory test below
was red) and the module of S144-U-297:
  - test_tft_last_match_baseline_contrast (U-293),
    test_tft_active_match_theme_contrast (U-295): boot-stamped (?theme=,
    under ?ui_mock=1), never swap in-page; each waits for its card, adds
    the transitions-off sheet, then reads in one evaluate. They join the
    contrast pin below.
  - test_tft_strip_hp_band_colour (U-296): boot-stamped (?theme=), never
    swaps in-page; it adds the sheet after the live fallback paints, then
    reads the strip's HP value at each live tick (36 / 13 / 70 HP), each
    read after two animation frames. It joins the contrast pin below on
    its first size.
  - test_overlay_tft_hp_band_contrast: boot-stamped (?theme=), never
    swaps in-page; it waits for the TFT vitals HP cell to carry its band
    on the live ?overlay=1 route (no mock, a real crit / low HP), adds the
    transitions-off sheet, then reads the HP value's ink, its backing
    chain and its widget's opacity in one evaluate live and one idle (the
    widget's own opacity transition is also switched off inline for that
    read). It joins the contrast pin below.
Audit (2026-11-10, s144 uiux cycle 290, S144-U-298, the same detector):
  - test_overlay_tft_text_contrast: boot-stamped (?theme=), never swaps
    in-page; it waits for the Lobby HP widget to show a crit chip on the
    live ?overlay=1 route (no mock, the tft_overlay_feed payload), adds the
    transitions-off sheet, then reads every text line of the three TFT
    widgets, its backing chain and its widget's opacity in one evaluate
    live and one idle (each widget's own opacity transition is switched
    off inline for that read). It joins the contrast pin below.
Audit (2026-11-10, s144 uiux cycle 291, S144-U-299, the same detector):
  - test_overlay_league_text_contrast: boot-stamped (?theme=), never swaps
    in-page; it waits for the call widget and for the w-build THREATS strip
    to settle (no tile still loading) on ?overlay=1&ui_mock=1, adds the
    transitions-off sheet, then reads every text line of every League
    widget, its backing chain and its widget's opacity in one evaluate live
    and one idle (the sheet also stops the widget's own opacity transition
    the idle flip starts). Its dashboard case reads no theme swap either
    (?theme= at boot) and adds the same sheet. It joins the contrast pin
    below.
    Its objective-chip case (cycle 293, S144-U-301) boots ?overlay=1
    without ui_mock on a static live envelope, waits for the three chips'
    text, and adds the same sheet before its two reads; it swaps no theme.
Audit (2026-11-10, s144 uiux cycle 294, S144-U-302, the same detector):
  - test_overlay_coach_widgets_contrast: boot-stamped (?theme=), never
    swaps in-page; on ?overlay=1&ui_mock=1 it waits for the call widget,
    renders w-lead, w-callouts and w-choices through their own modules
    with a no-feed state, adds the transitions-off sheet, then reads every
    text line of every widget (the shared S144-U-299 read) in one evaluate
    live and one idle. It joins the contrast pin below.
Audit (2026-11-10, s144 uiux cycle 295, S144-U-303, the same detector):
  - test_overlay_aram_balance_contrast: boot-stamped (?theme=), never
    swaps in-page; on ?overlay=1&mode=aram&ui_mock=1 with /api/aram-balance
    route-stubbed (the real map, or a 503) it waits for the w-arambalance
    chips (or its failure line), adds the transitions-off sheet, then reads
    every text line of the widget (the shared S144-U-299 read) in one
    evaluate live and one idle, plus one read of the chip borders. Its
    dashboard case boots ?theme= too and adds the same sheet. It joins the
    contrast pin below.
Audit (2026-11-10, s144 uiux cycle 296, S144-U-304, the same detector):
  - test_overlay_stale_tag_contrast: boot-stamped (?theme=), never swaps
    in-page; on ?overlay=1&mode=sr&ui_mock=1 it waits for the w-lead frame,
    adds the transitions-off sheet, then per stage (stale, severe) and idle
    state stamps w-lead, w-callouts and w-choices, ages #right-now through
    web/js/lib/state.js and reads each widget's ::after STALE tag in one
    evaluate.
    It joins the contrast pin below.
Audit (2026-11-11, s144 uiux cycle 311, S144-U-319, the same detector):
  - test_lobby_text_contrast: the cycle-207 verdict above (no sheet, none
    needed) no longer holds. The Find Match button (#lv-find-match) boots
    disabled and the lobby render enables it, so its background-color runs
    the .lq-btn 0.12s transition from the disabled mix to --good; the
    module's whole-view read, landed on that same render, read the Find /
    Match line over a mid-transition fill (red here in all six themes). Its
    opener now adds the transitions-off sheet after the landing wait, which
    also stops the toggles' border transitions, so its re-class tolerates
    nothing. It moves to the sheeted list below.
Audit (2026-11-11, s144 uiux cycle 331, S144-U-335, the document-wide
detector at each read moment, with and without the module's sheet), the
two s144 uiux modules of S144-U-322 and S144-U-328, landed on lane/uiux
with no row here (the inventory test below was red from cycle 318):
  - test_champ_select_rune_side_hover_fill: boot-stamped (?theme=), never
    swaps in-page; it hovers the rune side page options and "Save as
    default" with a real mouse, un-hovers them and reads fill, border and
    text. The options and the button DO transition background and border
    colour on hover and un-hover (and the app tooltip its opacity); settled
    only because its opener adds the transitions- and animations-off init
    sheet (_NO_MOTION), not by the 50 ms wait after each move. Its pin's
    dropped-sheet control first waits for the app tooltip to be down
    (_TIP_HIDDEN, S144-U-336): the last un-hover's 80 ms hide timer, landing
    after the drop, ran the tooltip's opacity transition before the hover
    (measured: 3 of 3 red with the drop inside those 80 ms).
  - test_champ_select_counter_keyboard: boot-stamped (?theme=, or no theme,
    the arcane default, for its ring reads), never swaps in-page; it reads
    the PICK INTO THIS COMP list's text and surfaces, and each
    keyboard-focused entry's ring. Its opener adds the same init sheet;
    nothing it reads transitions at those reads even with the sheet dropped
    (after its 300 ms wait), so the sheet is belt and braces, not a fix.
Audit (2026-11-11, s144 uiux cycle 334, S144-U-338, the same detector):
  - test_champ_select_lock_button_focus: the 2026-10-30 verdict "settled at
    boot and across swaps" no longer holds for the swaps. #csv-lock-btn
    now paints theme tokens (var(--text), var(--good) tints), so an in-page
    swap DOES transition its colour, background and border ("transition:
    0.15s", all properties). Still settled: it boot-stamps (?theme=) and
    never swaps in-page, and both its reads await getAnimations().finished.
  - test_champ_select_lock_button_palette (new, imports the focus module's
    opener, so the inventory regex does not list it): boot-stamped, never
    swaps in-page; it reads the button at rest and under a real hover,
    which DOES transition background and border colour; settled only
    because its read awaits getAnimations().finished before reading.
Audit (2026-11-12, s144 uiux cycle 356, S144-U-360, the document-wide
detector at each read of each module's own test, with and without its
sheet; a read that un-hides the view-switch banner itself is probed right
after that un-hide, since the entry animation starts there), the five
s144 uiux modules of S144-U-345, U-346, U-349, U-355 and U-356, landed on
lane/uiux with no row here (the inventory test below was red):
  - test_history_filter_toggle_focus_state: flips data-theme in-page and
    reads the History result toggles' and grade chips' ring and surface;
    the toggles DO transition background, border and text colour on the
    swap (measured with the sheet removed); settled only because its
    opener adds the transitions- and animations-off sheet.
  - test_view_banner_clears_header, geometry read: no theme stamp, never
    swaps; its read un-hides the banner, and without its sheet bannerSlide
    is running there and its clip-path hides the Switch button from
    elementFromPoint (its own assertion went red, both themes measured);
    settled only because its opener adds the animations-off sheet.
  - test_view_banner_clears_header, fill read: boot-stamped (?theme=),
    never swaps in-page, no sheet. Its read un-hides the banner, so
    bannerSlide IS running at it, but that animation moves only opacity and
    clip-path and the read takes the banner's background colour and image
    and the header's background colour, so none is needed; the pin holds
    the running set to bannerSlide and its keyframes to those two
    properties.
  - test_view_banner_controls, test_view_banner_type_floor: boot-stamped,
    never swap in-page; each raises the banner after adding the
    transitions- and animations-off sheet. Without it bannerSlide runs at
    their reads (opacity and clip-path only, which their sizes, fonts and
    rings do not read), so the sheet is belt and braces, not a fix.
  - test_pgr_hero_champ_focus_ring: boot-stamped, never swaps in-page; it
    reads the champion name after a real hover and with keyboard focus.
    Without its sheet only the app tooltip's opacity transition (shown by
    the hover) runs at its reads, which no read touches, so its sheet is
    belt and braces too.
Audit (2026-11-12, s144 uiux cycle 381, S144-U-387, the same detector),
the s144 uiux module of S144-U-384, landed on lane/uiux with no row here
(the inventory test below was red):
  - test_tft_last_match_merged_view: boot-stamped (?theme=, under
    ?ui_mock=1&mode=tft_merged), never swaps in-page; it waits for the TFT
    Post Game Review card's placement and lobby, adds the transitions-off
    sheet, then reads every trait chip's ink, border and fill in one
    evaluate. It joins the contrast pin below through its _measure (its
    1920x920 render).
Audit (2026-12-04, s144 uiux cycle 591, S144-U-635, the page-wide
detector at the read plus the swap detector over the read elements, run
inside the probe just before the read), the two s144 uiux modules of
S144-U-605 and S144-U-606, landed on lane/uiux with no row here (the
inventory test below was red from cycle 587):
  - test_build_owned_next_s144u605, test_build_plan_tile_s144u606: no
    theme stamp at boot; one evaluate reads the Daemon Slayer build row's
    cells, then flips data-theme through all six themes reading the
    fallback tiles' monogram ink and fill, and puts the theme back. U-606
    reads through U-605's opener with its own read swapped in. The opener
    adds the transitions-off sheet before the read, but with the sheet
    dropped nothing runs at the read nor on any in-read swap (fallback
    tiles, dashboard 1920x920 and overlay 1920x1080 measured), so the
    sheet is belt and braces, not a fix. Not in the contrast map: their
    _measure takes a case, not a theme, and the U-605 opener keeps a
    500 ms wait for the overlay layout observer, not as a settle.
Audit (2026-12-05, s144 uiux cycle 696, S144-U-747, the page-wide
detector at each read of each module's own opener, plus a re-class probe
for the read that re-classes My Pick, with and without each opener's sheet
and with its fixed sleep skipped), the two s144 uiux modules of
S144-U-703 and S144-U-705, landed on lane/uiux with no row here (the
inventory test below was red from cycle 652):
  - test_champ_select_bench_empty_icon_s144u703: boot-stamped (?theme=, or
    no theme for its geometry read), never swaps in-page; one read per
    boot of the ARAM bench "?" boxes (size, tone, box geometry, and the
    "?" over its resolved surface). Its opener adds a transitions- and
    animations-off sheet and then sleeps 200 ms, but with the sheet
    dropped and the sleep skipped nothing runs at the read (1920x920, no
    theme and every theme measured), so both are belt and braces.
  - test_champ_select_question_mark_tone_s144u705: boot-stamped (?theme=),
    never swaps in-page; one read per boot of every "?" box, which also
    turns My Pick into its no-pick box (drops locked / hovering, adds
    empty) and reads it in the same evaluate. Its opener adds the
    _NO_MOTION init sheet and sleeps 300 ms between two ready waits; with
    the sheet dropped and the sleep skipped nothing runs at the read nor
    on the re-class (sr, aram, arena measured), so both are belt and
    braces. Neither module is in the contrast map: their openers take a
    memo dict first, and keep their fixed sleeps.
Audit (2026-12-13, s144 uiux cycle 714, S144-U-767, the page-wide
detector at the read plus the _RUNNING focus sweep over every Tab stop on
the booted theme, run inside the probe just before the read, with and
without each opener's sheet and with its fixed sleep skipped), the two
s144 uiux focus-ring modules of S144-U-762 and S144-U-763, landed on
lane/uiux with no row here (the inventory test below was red from cycle
709):
  - test_focus_visible_every_page_s144u762: boot-stamped (?theme=, or the
    arcane default for its 28-page sweep), never swaps in-page; one read
    per boot that focuses every Tab stop and reads its outline and new
    box-shadow at once. Its opener adds a transitions- and animations-off
    sheet, and that sheet is LOAD-BEARING: with it dropped, focus DOES
    transition the champ select lock button's box-shadow (SR and ARAM, all
    six themes), the ARAM bench cells' box-shadow, the User Builds champion
    input's border and box-shadow and the Historical PGR back button's
    fill and border, and the read then reports 1 (SR), 10 (ARAM) and 1
    (User Builds) rings under 3:1 that are settled at 3:1 or better. Its
    1200 ms sleep is a content wait, not a settle: skipped, nothing runs
    and every page focuses the same count.
  - test_overlay_focus_ring_every_control_s144u763: boot-stamped
    (&theme=), never swaps in-page; the same focus-then-read over every
    overlay Tab stop with the launcher menu open. Its opener adds the same
    sheet, but with it dropped nothing runs at the read nor on any focus
    (all 30 theme x family loads), so there it is belt and braces.
  Neither module is in the contrast map: their reads focus inside the
  evaluate, which only the focus sweep sees.
Audit (2026-12-16, s197 landing, the _RUNNING detector over the elements each
module reads, focus and blur included, with and without the sheet), the two
s144 uiux focus-ring modules of S144-U-880 and S144-U-881, landed with no row
here:
  - test_lobby_top8_reorder_focus_ring_s144u881: flips data-theme in-page and
    reads each MY TOP 8 chevron's ring. Its opener adds the transitions- and
    animations-off sheet; with it dropped nothing runs, so it is belt and
    braces.
  - test_replay_grid_scroll_stop_named_s144u880: flips data-theme in-page,
    then adds the same sheet before it reads the scoreboard box's ring. The
    box runs nothing on swap, focus or blur without it: belt and braces.
Audit (2026-12-17, s144 uiux cycle 907, S144-U-972, the page-wide detector
at each colour read plus the failed-class re-class probe, with and without
the opener's sheet, and with the fixed sleep vs a wait for the class), the
s144 uiux module of S144-U-955, landed on lane/uiux with no row here (the
inventory test below was red from cycle 892):
  - test_lobby_copy_buttons_tell_the_truth_s144u955: boot-stamped
    (?theme=, or no theme for its --bad vs --good read), never swaps
    in-page; each colour read clicks a MAINS or PARTY copy button under a
    refused clipboard write and reads its failed ink, border and surface.
    The buttons fade color, border-color and background over 0.12s
    (web/css/panels/header.css), and with no sheet a read taken as soon as
    the failed class lands DOES straddle that fade (color and all four
    border colours on .lv-mc-copy, no theme, hextech and arcane measured;
    a themed boot also still fades the Lobby mains tabs and Find Match).
    Before this cycle the read slept 200 ms and nothing ran then: settled
    by a sleep with an 80 ms margin. Now the opener adds the transitions-
    and animations-off sheet and both colour reads wait for the failed
    class, so the sheet is LOAD-BEARING and the sleep is gone. Not in the
    contrast map: its opener takes the clipboard mode first, and the read
    clicks inside the test, which only the re-class probe sees.
Audit (2026-12-17, s144 uiux cycle 945, S144-U-1013, the page-wide detector
at each colour read, arcane, with and without each opener's sheet), two s144
uiux modules; the first landed in cycle 944 with no row here (the inventory
test below was red from that cycle):
  - test_augment_reco_text_contrast_s144u1012: boot-stamped (?theme=), never
    swaps in-page; its reads re-render the card between states, and with no
    sheet the card's background and border fade DOES run at a read. It had a
    card-only transitions-off sheet; now the page-wide one. LOAD-BEARING.
  - test_state_word_contrast_s144u1013: boot-stamped, never swaps in-page;
    with no sheet the Lobby mains tabs, Find Match and the tooltip DO still
    fade at a read. LOAD-BEARING.
Audit (2026-12-17, s144 uiux cycle 946, S144-U-1014 and -1015, the page-wide
detector at each colour read, arcane, with and without each opener's sheet),
two s144 uiux modules, both boot-stamped (?theme=), neither swaps in-page:
  - test_input_hint_contrast_s144u1014: with no sheet the Build Insights tabs
    DO still fade at a read. LOAD-BEARING.
  - test_lobby_full_party_name_contrast_s144u1015: with no sheet the Lobby
    mains tabs and Find Match DO still fade at a read. LOAD-BEARING.
Audit (2026-12-18, s144 uiux cycle 974, S144-U-1049, the same detector):
  - test_native_controls_are_dark_s144u1049: flips data-theme in-page and reads
    the painted pixels of a Settings checkbox, the slider and their card. No
    sheet, and none needed: nothing it reads transitions on a swap.
Audit (2026-12-19, s144 uiux cycle 993, S144-U-1074, the module's own read
with and without its sheet, hextech, 1920x920):
  - test_item_value_number_is_whole_s144u1074: boot-stamped (?theme=), never
    swaps in-page. Its colour, size and text reads are the same without the
    sheet, but the bar fill IS still sliding at a read. LOAD-BEARING.
Audit (2026-12-18, s144 queue cycle 599), the S144-Q-517 module, landed with
no row here:
  - test_screen_read_active_match_mount_s144q517: boot-stamped (?theme=),
    never swaps in-page; it re-classes the read pill through its three states
    inside the evaluate. Its opener adds the transitions- and animations-off
    sheet; with it dropped nothing runs at the read nor on a re-class (all six
    themes), so it is belt and braces.
This module pins all one hundred and three verdicts at runtime with each test's own opener,
so a new transition on a no-sheet surface, or the sheet dropped from a
shared opener, fails HERE with the element and property named. The fix is
the sheet in that test's opener, not a sleep. The inventory test keeps the
list complete: a new snapshot test that swaps the theme and reads computed
style must be added below.
"""
import copy
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_am_call_eyebrow_contrast import _EXPECT_LINES
from tests.snapshot_panels.test_am_call_eyebrow_contrast import (
    _THEMES as _EYEBROW_THEMES,
)
from tests.snapshot_panels.test_champ_select_arena_augment_options import (
    _OPT as _AUG_OPT,
)
from tests.snapshot_panels.test_champ_select_arena_augment_options import (
    _SILVER as _AUG_SILVER,
)
from tests.snapshot_panels.test_champ_select_arena_augment_options import (
    _fixture as _aug_fixture,
)
from tests.snapshot_panels.test_champ_select_arena_augment_options import (
    _open as _aug_open,
)
from tests.snapshot_panels.test_champ_select_lock_button_focus import (
    _BTN as _LOCK_BTN,
)
from tests.snapshot_panels.test_champ_select_lock_button_focus import (
    _READ_BTN as _LOCK_READ_BTN,
)
from tests.snapshot_panels.test_champ_select_lock_button_focus import (
    _open as _lock_open,
)
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import (
    _open as _cards_open,
)
from tests.snapshot_panels.test_ds_combo_controls_hit_floor import (
    _INPUT as _COMBO_INPUT,
)
from tests.snapshot_panels.test_ds_combo_controls_hit_floor import (
    _SELECT as _COMBO_SELECT,
)
from tests.snapshot_panels.test_ds_combo_controls_hit_floor import (
    _open as _combo_open,
)
from tests.snapshot_panels.test_ds_knob_inputs_focus_ring import _DSK, _DSS
from tests.snapshot_panels.test_ds_knob_inputs_focus_ring import (
    _open as _knob_open,
)
from tests.snapshot_panels.test_home_history_nav_focus_ring import (
    TABS as _HISTORY_TABS,
)
from tests.snapshot_panels.test_home_history_nav_focus_ring import (
    TILES as _HOME_TILES,
)
from tests.snapshot_panels.test_home_history_nav_focus_ring import (
    _open as _nav_open,
)
from tests.snapshot_panels.test_lm_hero_stats_disclosure import _SEL as _LM_SEL
from tests.snapshot_panels.test_lm_hero_stats_disclosure import (
    _open as _lm_open,
)
from tests.snapshot_panels.test_lobby_queue_buttons_focus_ring import (
    _POLL_LCU as _LQ_LCU,
)
from tests.snapshot_panels.test_lobby_queue_buttons_focus_ring import (
    _open as _lq_open,
)
from tests.snapshot_panels.test_match_row_focus_ring import _open as _mr_open
from tests.snapshot_panels.test_settings_checkbox_hit_targets import (
    _open as _settings_open,
)
from tests.snapshot_panels.test_tab_bars_selected_state import (
    _BARS,
    _THEMES,
)
from tests.snapshot_panels.test_tab_bars_selected_state import (
    _open as _bars_open,
)
from tests.snapshot_panels.test_user_builds_rune_tabs import _open as _ub_open

_HERE = Path(__file__).resolve().parent

# The one hundred and three modules audited above, keyed by file name.
_COVERED = {
    "test_am_call_eyebrow_contrast.py",
    "test_am_empty_line_contrast.py",
    "test_am_map_roster_state_contrast.py",
    "test_augment_reco_text_contrast_s144u1012.py",
    "test_build_insights_chart_text_contrast.py",
    "test_build_insights_sort_header_hover.py",
    "test_build_owned_next_s144u605.py",
    "test_build_plan_tile_s144u606.py",
    "test_champ_select_arena_augment_options.py",
    "test_champ_select_arena_pane_contrast.py",
    "test_champ_select_ban_phase_over_head_contrast.py",
    "test_champ_select_bench_empty_icon_s144u703.py",
    "test_champ_select_counter_keyboard.py",
    "test_champ_select_enemy_wr_slot_contrast.py",
    "test_champ_select_enemy_wr_slot_stale_cue.py",
    "test_champ_select_lock_button_focus.py",
    "test_champ_select_personal_build_contrast.py",
    "test_champ_select_question_mark_tone_s144u705.py",
    "test_champ_select_rune_side_hover_fill.py",
    "test_coach_decisions_banner_contrast.py",
    "test_ds_cards_muted_text_contrast.py",
    "test_ds_combo_controls_hit_floor.py",
    "test_ds_knob_inputs_focus_ring.py",
    "test_ds_matchup_text_contrast.py",
    "test_focus_visible_every_page_s144u762.py",
    "test_footer_mode_pill_contrast.py",
    "test_header_placeholder_pill_contrast.py",
    "test_historical_pgr_text_contrast.py",
    "test_history_filter_toggle_focus_state.py",
    "test_history_result_marks_contrast.py",
    "test_history_row_hover_marks_contrast.py",
    "test_home_accent2_focus_ring.py",
    "test_home_find_match_picker_contrast.py",
    "test_home_history_nav_focus_ring.py",
    "test_home_muted_text_contrast.py",
    "test_home_pick_name_contrast.py",
    "test_input_hint_contrast_s144u1014.py",
    "test_item_value_bar_relocated.py",
    "test_item_value_number_is_whole_s144u1074.py",
    "test_last_match_build_wpa_contrast.py",
    "test_last_match_review_nav_hover.py",
    "test_lm_hero_stats_disclosure.py",
    "test_lobby_copy_buttons_tell_the_truth_s144u955.py",
    "test_lobby_full_party_name_contrast_s144u1015.py",
    "test_lobby_lane_popup_keyboard.py",
    "test_lobby_mains_placeholder_contrast.py",
    "test_lobby_mains_recent_cell.py",
    "test_lobby_mains_tabs.py",
    "test_lobby_mode_menu_current_contrast.py",
    "test_lobby_queue_buttons_focus_ring.py",
    "test_lobby_queue_fill_text_contrast.py",
    "test_lobby_roster_row_dimming_contrast.py",
    "test_lobby_text_contrast.py",
    "test_lobby_top8_reorder_focus_ring_s144u881.py",
    "test_match_row_focus_ring.py",
    "test_match_row_grade_chip_contrast.py",
    "test_native_controls_are_dark_s144u1049.py",
    "test_ops_page_state_text_contrast.py",
    "test_overlay_aram_balance_contrast.py",
    "test_overlay_build_delta_contrast.py",
    "test_overlay_build_knobs_empty_contrast.py",
    "test_overlay_build_rerank_clip.py",
    "test_overlay_call_glyph_contrast.py",
    "test_overlay_call_objective_contrast.py",
    "test_overlay_coach_widgets_contrast.py",
    "test_overlay_empty_caption_contrast.py",
    "test_overlay_focus_ring_every_control_s144u763.py",
    "test_overlay_hotkey_hint_contrast.py",
    "test_overlay_lead_bar_contrast.py",
    "test_overlay_league_text_contrast.py",
    "test_overlay_stale_tag_contrast.py",
    "test_overlay_tft_hp_band_contrast.py",
    "test_overlay_tft_text_contrast.py",
    "test_panel_visibility_tab_selected_state.py",
    "test_pgr_hero_champ_focus_ring.py",
    "test_pgr_text_contrast.py",
    "test_replay_grid_scroll_stop_named_s144u880.py",
    "test_replay_match_row_text_contrast.py",
    "test_screen_read_active_match_mount_s144q517.py",
    "test_session_hygiene_inert_contrast.py",
    "test_session_text_contrast.py",
    "test_settings_checkbox_hit_targets.py",
    "test_state_word_contrast_s144u1013.py",
    "test_tab_bars_selected_state.py",
    "test_tft_active_match_theme_contrast.py",
    "test_tft_last_match_baseline_contrast.py",
    "test_tft_last_match_merged_view.py",
    "test_tft_strip_hp_band_colour.py",
    "test_theme_signal_prim_hue.py",
    "test_theme_soft_token_hue.py",
    "test_ui_mock_active_match_build_eyebrows.py",
    "test_ui_mock_active_match_complete.py",
    "test_user_builds_rune_cells_focus_ring.py",
    "test_user_builds_rune_tabs.py",
    "test_user_builds_spell_chooser_keyboard.py",
    "test_user_builds_text_contrast.py",
    "test_view_banner_clears_header.py",
    "test_view_banner_controls.py",
    "test_view_banner_type_floor.py",
    "test_view_menu_items.py",
    "test_view_menu_keyboard.py",
    "test_zone_pill_contrast.py",
    "test_zoi_debug_readout.py",
}

_SHEET = "*, *::before, *::after { transition: none !important; }"

# Swap through every theme; after each swap (and each focus / blur when
# asked) force style on every measured element, then list the transitions
# and animations running on a measured element or any ancestor of one.
_RUNNING = """
([sel, themes, focus]) => {
  const root = document.documentElement;
  const els = Array.from(document.querySelectorAll(sel));
  const watched = new Set();
  for (const el of els) {
    for (let n = el; n; n = n.parentElement) watched.add(n);
  }
  const name = (n) => n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') +
    (typeof n.className === 'string' && n.className.trim()
      ? '.' + n.className.trim().split(/\\s+/).join('.') : '');
  const touch = (el) => {
    const cs = getComputedStyle(el);
    return cs.color + cs.backgroundColor + cs.boxShadow + cs.borderTopColor;
  };
  const running = [];
  const sweep = (t, step) => {
    for (const a of document.getAnimations()) {
      const tg = a.effect && a.effect.target;
      if (!tg || !watched.has(tg)) continue;
      running.push(t + '/' + step + ': ' + name(tg) + ' :: ' +
        (a.transitionProperty || a.animationName || 'animation'));
    }
  };
  if (document.activeElement) document.activeElement.blur();
  sweep('boot', 'load');
  for (const t of themes) {
    if (t === 'hextech') root.removeAttribute('data-theme');
    else root.dataset.theme = t;
    for (const n of watched) touch(n);
    sweep(t, 'swap');
    if (focus) {
      for (const el of els) {
        el.focus(); touch(el); sweep(t, 'focus');
        el.blur(); touch(el); sweep(t, 'blur');
      }
    }
  }
  root.removeAttribute('data-theme');
  return {n: els.length, running: Array.from(new Set(running))};
}
"""


def _check(page, sel, focus, tag, themes=_THEMES):
    got = page.evaluate(_RUNNING, [sel, themes, focus])
    assert got["n"] > 0, f"{tag}: {sel!r} matched nothing"
    assert not got["running"], (
        f"{tag}: a theme-swap read would straddle a transition "
        f"(add the transitions-off sheet to its opener): {got['running'][:6]}"
    )
    return got["n"]


def _close(ctx, page):
    page.close()
    ctx.close()


@pytest.mark.parametrize("bar", _BARS, ids=[b[0] for b in _BARS])
def test_tab_bar_reads_are_settled(mock_server, pw_browser, bar):
    # test_tab_bars_selected_state: one page per bar, as its fixture opens it.
    _name, view, bi_tab, sel, _count = bar
    ctx, page, _errors = _bars_open(pw_browser, mock_server, view, bi_tab, sel)
    try:
        _check(page, sel, False, _name)
    finally:
        _close(ctx, page)


def test_lobby_mains_tab_reads_are_settled(mock_server, pw_browser):
    from tests.snapshot_panels.test_lobby_mains_tabs import _SEL

    ctx, page, _errors = _bars_open(pw_browser, mock_server, "lobby", None, _SEL)
    try:
        # Focus too: its ring test reads box-shadow right after focus().
        _check(page, _SEL, True, "lobby mains tabs")
    finally:
        _close(ctx, page)


def test_view_menu_row_reads_are_settled(mock_server, pw_browser):
    from tests.snapshot_panels.test_view_menu_items import _ALL, _ROWS, _VIEW

    ctx, page, _errors = _bars_open(
        pw_browser, mock_server, _VIEW, None, "#history-scope-tabs .view-tab",
    )
    try:
        page.click("#view-trigger")
        page.wait_for_function(
            f"document.querySelector({_ALL!r}).getBoundingClientRect().width > 0",
            timeout=10_000,
        )
        _check(page, _ROWS, True, "view menu rows")
    finally:
        _close(ctx, page)


def test_settings_reads_are_settled(mock_server, pw_browser):
    # test_panel_visibility_tab_selected_state reads the .pv-tab colours over
    # the card; test_settings_checkbox_hit_targets focuses every checkbox and
    # reads its box-shadow. The settings opener (dev mode on) is a superset
    # of the panel-visibility fixture's page: same view, same card.
    ctx, page, _errors = _settings_open(pw_browser, mock_server, (1920, 920))
    try:
        page.keyboard.press("Tab")  # keyboard modality, as both tests do
        _check(page, "#panel-visibility-card .pv-tab", True, "pv tabs")
        # test_native_controls_are_dark_s144u1049 reads the slider too.
        _check(page, "#set-pgr-baseline", False, "slider")
        n = _check(page, "#view-settings input[type=checkbox]", True, "checkboxes")
        # Anchor against an empty read. S144-U-263 cut the PANEL VISIBILITY
        # card to the eight panels a view can show, which left the view
        # with 18 checkboxes; the old ">= 20" predated that cut. S144-U-664
        # offers 7 rows on the OUT-OF-GAME tab this page opens on: 17.
        # S144-U-942 dropped the dead "Force Flash + Snowball in ARAM" box: 16.
        assert n >= 16, f"only {n} settings checkboxes"
    finally:
        _close(ctx, page)


@pytest.mark.parametrize("theme", _EYEBROW_THEMES)
@pytest.mark.parametrize("mode", sorted(_EXPECT_LINES))
def test_am_call_eyebrow_reads_are_settled(mock_server, pw_browser, mode, theme):
    # test_am_call_eyebrow_contrast stamps the theme at BOOT (?theme=) and
    # boots each of its six themes, so the boot sweep is the one it depends
    # on: every boot theme it uses is booted here too (RM-1135; one boot
    # theme left the other five boot paths unmeasured). The swaps still run.
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode={mode}&theme={theme}#active-match",
            wait_until="domcontentloaded", timeout=15_000,
        )
        page.wait_for_function(
            "(n) => document.querySelectorAll("
            "'#am-call-body > div[data-call-line]').length >= n",
            arg=len(_EXPECT_LINES[mode]),
            timeout=10_000,
        )
        # The boot really ran on this theme (a dropped ?theme= would boot
        # the default for all six and still pass the sweep).
        assert page.evaluate(
            "document.documentElement.dataset.theme || 'hextech'"
        ) == theme, f"{mode}: booted on the wrong theme, not {theme}"
        _check(
            page, "#am-call-body > div[data-call-line] > span", False,
            f"{mode}/{theme}",
        )
    finally:
        _close(ctx, page)


_UB_SELS = {
    "rune cells": "#ub-rp-primary-rows .ub-rp-rune, #ub-rp-secondary-rows .ub-rp-rune",
    "rune tabs": "#ub-rp-tabs > button, #ub-rp-sec-trees > button",
    "spell controls": "#ub-sp-slot-d, #ub-sp-slot-f, #ub-sp-grid .ub-sp-cell",
}


@pytest.fixture(scope="module")
def ub_page(mock_server, pw_browser):
    ctx, page, _errors = _ub_open(pw_browser, mock_server)
    try:
        yield page
    finally:
        _close(ctx, page)


@pytest.mark.parametrize("what", sorted(_UB_SELS))
def test_user_builds_reads_are_settled(ub_page, what):
    ub_page.keyboard.press("Shift")
    _check(ub_page, _UB_SELS[what], True, what)


def _matchup_open(mock_server, pw_browser, theme):
    # test_ds_matchup_text_contrast boots inline in its _measure: the same
    # URL, viewport and ready wait, kept in step with it by hand.
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.goto(
        mock_server.url + f"/?ui_mock=1&mode=sr&theme={theme}#active-match",
        wait_until="domcontentloaded", timeout=15_000,
    )
    page.wait_for_function(
        "(() => { const g = document.querySelector("
        "'#csv-sugg-ds-matchup .dsm-grid');"
        " return !!g && g.checkVisibility(); })()",
        timeout=10_000,
    )
    return ctx, page, []


def _cs_boot_open(mode, ready):
    # test_champ_select_arena_pane_contrast, test_champ_select_enemy_wr_slot_
    # contrast and test_champ_select_enemy_wr_slot_stale_cue boot inline: the
    # same URL, viewport and ready element, kept in step with them by hand.
    def opener(mock_server, pw_browser, theme):
        mock_server._store["data"] = {}
        ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 1080}
        )
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode={mode}&theme={theme}#champ-select",
            wait_until="domcontentloaded", timeout=15_000,
        )
        page.wait_for_function(ready, timeout=10_000)
        return ctx, page, []
    return opener


# The boot-theme modules: (opener(mock_server, pw_browser, theme), the
# elements they read, whether they read after focus()).
_BOOT = {
    "arena duo tag and augment title": (
        _cs_boot_open(
            "arena",
            "!!(document.querySelector('#view-champ-select .csv-duo-row')"
            " && document.querySelector("
            "'#view-champ-select .csv-augment-options .csv-augments-title'))",
        ),
        "#view-champ-select .csv-duo-cell-tag,"
        " #view-champ-select .csv-augment-options .csv-augments-title",
        False,
    ),
    "sr enemy win-rate slot": (
        _cs_boot_open(
            "sr",
            "!!document.querySelector("
            "'#view-champ-select #csv-enemies-list .csv-enemy-wr-slot')",
        ),
        "#view-champ-select #csv-enemies-list .csv-enemy-wr-slot", False,
    ),
    "ds combo controls": (
        lambda ms, pw, t: _combo_open(ms, pw, "sr", t),
        f"{_COMBO_INPUT}, {_COMBO_SELECT}", True,
    ),
    "ds knob inputs": (
        lambda ms, pw, t: _knob_open(ms, pw, t), f"{_DSK}, {_DSS}", True,
    ),
    "lm hero stats summary": (
        lambda ms, pw, t: _lm_open(ms, pw, "sr", t), _LM_SEL, True,
    ),
    "ds matchup card": (
        _matchup_open, "#csv-sugg-ds-matchup, #csv-sugg-ds-matchup *", False,
    ),
    "ds relscore and shaper": (
        lambda ms, pw, t: _cards_open(ms, pw, t, {"ok": False})[:3],
        "#csv-ds-relscore, #csv-ds-relscore *,"
        " #view-active-match .bm-shaper, #view-active-match .bm-shaper *",
        False,
    ),
}


@pytest.mark.parametrize("theme", _THEMES)
@pytest.mark.parametrize("what", sorted(_BOOT))
def test_boot_theme_reads_are_settled(mock_server, pw_browser, what, theme):
    opener, sel, focus = _BOOT[what]
    ctx, page, _errors = opener(mock_server, pw_browser, theme)
    try:
        assert page.evaluate(
            "document.documentElement.dataset.theme || 'hextech'"
        ) == theme, f"{what}: booted on the wrong theme, not {theme}"
        page.keyboard.press("Shift")  # keyboard modality, as the ring reads do
        # The boot this module depends on, then focus / blur on that theme.
        _check(page, sel, focus, f"{what}/{theme}", themes=[theme])
        # The in-page swaps still run.
        _check(page, sel, False, f"{what}/{theme} swaps")
    finally:
        _close(ctx, page)


@pytest.mark.parametrize("theme", _THEMES)
def test_lock_button_reads_wait_out_its_transition(mock_server, pw_browser, theme):
    # #csv-lock-btn is settled at boot, but its box-shadow DOES transition on
    # focus, and since S144-U-338 (theme tokens) its colours DO transition on
    # an in-page swap and its fill and border on hover. Neither lock module
    # swaps in-page, and every read awaits the transitions.
    ctx, page, _errors = _lock_open(mock_server, pw_browser, "sr", theme)
    try:
        assert page.evaluate(
            "document.documentElement.dataset.theme || 'hextech'"
        ) == theme, f"booted on the wrong theme, not {theme}"
        page.keyboard.press("Shift")
        _check(page, _LOCK_BTN, False, f"lock button/{theme}", themes=[theme])
        swaps = page.evaluate(
            _RUNNING, [_LOCK_BTN, [t for t in _THEMES if t != theme], False]
        )
        got = page.evaluate(_RUNNING, [_LOCK_BTN, [theme], True])
    finally:
        _close(ctx, page)
    assert got["n"] == 1, got
    assert any("box-shadow" in r for r in got["running"]), (
        f"{theme}: the LOCK IN focus transition is gone - re-audit "
        f"test_champ_select_lock_button_focus and update the verdict: {got}"
    )
    assert any("border-top-color" in r for r in swaps["running"]), (
        f"{theme}: an in-page swap no longer transitions LOCK IN - re-audit "
        f"the S144-U-338 verdict: {swaps}"
    )
    swap_in_page = re.compile(
        r"dataset\.theme\s*=(?!=)|Attribute\(['\"]data-theme"
    )
    for name in ("test_champ_select_lock_button_focus.py",
                 "test_champ_select_lock_button_palette.py"):
        src = (_HERE / name).read_text(encoding="utf-8")
        assert not swap_in_page.search(src), (
            f"{name} now swaps the theme in-page, over the LOCK IN colour "
            "transition - add the transitions-off sheet to its opener"
        )
        assert "await Promise.allSettled(as.map((a) => a.finished));" in src, (
            f"{name}: a LOCK IN read no longer waits out its transition"
        )
    assert "await Promise.allSettled(as.map((x) => x.finished));" in (
        _LOCK_READ_BTN
    ), "the pending-lock read no longer waits out the transition"


@pytest.mark.parametrize("theme", _THEMES)
def test_augment_option_reads_wait_out_their_transition(mock_server, pw_browser, theme):
    # The Arena augment option rows are settled at boot and across swaps, but
    # their box-shadow DOES transition on focus, so the focused-ring read in
    # test_champ_select_arena_augment_options must await it.
    ctx, page, _errors = _aug_open(mock_server, pw_browser, _aug_fixture(_AUG_SILVER), theme)
    try:
        assert page.evaluate(
            "document.documentElement.dataset.theme || 'hextech'"
        ) == theme, f"booted on the wrong theme, not {theme}"
        page.keyboard.press("Shift")
        # Only the boot this module depends on: it never swaps in-page (an
        # in-page swap here does transition the rows' background and border).
        _check(page, _AUG_OPT, False, f"augment options/{theme}", themes=[theme])
        got = page.evaluate(_RUNNING, [_AUG_OPT, [theme], True])
    finally:
        _close(ctx, page)
    assert got["n"] >= 1, got
    assert any("box-shadow" in r for r in got["running"]), (
        f"{theme}: the augment option focus transition is gone - re-audit "
        f"test_champ_select_arena_augment_options and update the verdict: {got}"
    )
    src = (_HERE / "test_champ_select_arena_augment_options.py").read_text(
        encoding="utf-8"
    )
    assert "await Promise.allSettled(as.map((a) => a.finished));" in src, (
        "the focused augment option read no longer waits out the box-shadow transition"
    )


@pytest.mark.parametrize("what", ["home tiles", "history tabs", "lobby queue buttons"])
def test_nav_and_queue_ring_reads_are_settled(mock_server, pw_browser, what):
    # test_home_history_nav_focus_ring and test_lobby_queue_buttons_focus_ring
    # flip data-theme in-page and read each control's focus ring after a key
    # press, with each module's own opener.
    if what == "lobby queue buttons":
        ctx, page, _errors = _lq_open(pw_browser, mock_server, copy.deepcopy(_LQ_LCU))
        sel = ".lobby-view-queue-controls .lq-btn"
    else:
        view, sel = (("home", _HOME_TILES) if what == "home tiles"
                     else ("history", _HISTORY_TABS))
        ctx, page, _errors = _nav_open(pw_browser, mock_server, view)
    try:
        page.keyboard.press("Shift")  # keyboard modality, as the ring reads do
        _check(page, sel, True, what)
    finally:
        _close(ctx, page)


@pytest.mark.parametrize("view", ["session", "history"])
def test_match_row_ring_reads_are_settled(mock_server, pw_browser, view):
    # test_match_row_focus_ring flips data-theme in-page and reads each
    # focused Session / History match row's ring, with its own opener.
    ctx, page, _errors, sel, _n = _mr_open(pw_browser, mock_server, view)
    try:
        page.keyboard.press("Shift")  # keyboard modality, as the ring reads do
        _check(page, sel, True, f"{view} match rows")
    finally:
        _close(ctx, page)


def test_view_trigger_ring_reads_are_settled(mock_server, pw_browser):
    # test_view_menu_keyboard flips data-theme in-page and reads the focused
    # trigger's outline over its header, with its own opener.
    from tests.snapshot_panels.test_view_menu_keyboard import _open_view

    ctx, page, _errors = _open_view(pw_browser, mock_server)
    try:
        page.keyboard.press("Shift")  # keyboard modality, as the ring read does
        _check(page, "#view-trigger", True, "view trigger")
    finally:
        _close(ctx, page)


def test_lane_cell_ring_reads_are_settled(mock_server, pw_browser):
    # test_lobby_lane_popup_keyboard adds the sheet in its ring test, not in
    # its opener, so the pin holds the sheet there by source and the verdict
    # with the sheet on.
    from tests.snapshot_panels.test_lobby_lane_popup_keyboard import (
        _CELLS,
        _NO_TRANSITIONS,
        _keyboard_open,
        _open_lobby,
    )

    assert _NO_TRANSITIONS == _SHEET
    src = (_HERE / "test_lobby_lane_popup_keyboard.py").read_text(encoding="utf-8")
    assert "page.add_style_tag(content=_NO_TRANSITIONS)" in src, (
        "the lane cell ring test no longer adds the transitions-off sheet"
    )
    ctx, page, _errors, _posts = _open_lobby(
        pw_browser, mock_server, (1920, 920),
    )
    try:
        page.add_style_tag(content=_SHEET)
        _keyboard_open(page)
        page.keyboard.press("Shift")  # keyboard modality, as the ring read does
        _check(page, _CELLS, True, "lobby lane cells")
    finally:
        _close(ctx, page)


@pytest.mark.parametrize(
    "module", ["test_theme_soft_token_hue.py", "test_theme_signal_prim_hue.py"],
)
def test_token_probe_reads_are_settled(mock_server, pw_browser, module):
    # Both modules read tokens only through a bare div each read creates, so
    # the source pin keeps that shape and the runtime read proves no
    # transition applies to such a div under the same swaps. Both load the
    # same /?ui_mock=1#home page; the signal module opens it inline, so the
    # soft-token module's opener stands in for both.
    from tests.snapshot_panels.test_theme_soft_token_hue import _open as _hue_open

    src = (_HERE / module).read_text(encoding="utf-8")
    assert "const d = document.createElement('div');" in src, module
    assert "return getComputedStyle(d).color;" in src, module
    assert src.count("getComputedStyle") == 1, module
    ctx, page, _errors = _hue_open(pw_browser, mock_server)
    try:
        page.evaluate(
            """() => {
              const d = document.createElement('div');
              d.id = 'probe-u105';
              document.body.appendChild(d);
            }"""
        )
        _check(page, "#probe-u105", False, module)
    finally:
        _close(ctx, page)


def _plain_page(pw_browser, mock_server):
    # The context the History / Session contrast fixtures make for their
    # own _open_view pages.
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    return ctx, page


def test_history_result_mark_reads_are_settled(mock_server, pw_browser):
    # test_history_result_marks_contrast flips data-theme in-page over the
    # match rows (their ::before glyph and tint), the session W / L counts
    # and the filter toggles, with its own opener.
    from tests.snapshot_panels.test_history_result_marks_contrast import (
        _READS,
        _open,
    )

    ctx, page, _errors = _open(pw_browser, mock_server)
    try:
        _check(page, _READS, False, "history result marks")
    finally:
        _close(ctx, page)


@pytest.mark.parametrize("scan", ["session-rows", "history", "session"])
def test_history_row_hover_reads_are_settled(mock_server, pw_browser, scan):
    # test_history_row_hover_marks_contrast reads each row's marks with that
    # row under the real mouse, after each data-theme flip, on its own
    # _open_view page: every row is hovered here, then swept.
    from tests.snapshot_panels.test_history_row_hover_marks_contrast import (
        _SCANS,
        _open_view,
    )

    ctx, page = _plain_page(pw_browser, mock_server)
    try:
        _open_view(page, mock_server, "session" if scan == "session" else "history")
        rows, _grades = _SCANS[scan]
        sel = f"{rows}, {rows} .hs-w, {rows} .hs-l, {rows} > .home-recent-grade"
        n = page.evaluate("(s) => document.querySelectorAll(s).length", rows)
        assert n >= 2, f"{scan}: only {n} rows to hover"
        for i in range(n):
            page.locator(rows).nth(i).hover()
            _check(page, sel, False, f"{scan} row {i} hovered")
    finally:
        _close(ctx, page)


@pytest.mark.parametrize("view", ["history", "session"])
def test_grade_chip_reads_are_settled(mock_server, pw_browser, view):
    # test_match_row_grade_chip_contrast flips data-theme in-page and
    # re-classes each match row's grade chip, on its own _open_view page.
    from tests.snapshot_panels.test_match_row_grade_chip_contrast import (
        _LISTS,
        _open_view,
    )

    ctx, page = _plain_page(pw_browser, mock_server)
    try:
        _open_view(page, mock_server, view)
        lst = _LISTS[view]
        _check(page, f"{lst} > li, {lst} > li > .home-recent-grade", False,
               f"{view} grade chips")
    finally:
        _close(ctx, page)


def test_home_accent_ring_reads_are_settled(mock_server, pw_browser):
    # test_home_accent2_focus_ring flips data-theme in-page and reads each
    # focused mode tab's and the champion name's ring, with its own opener.
    from tests.snapshot_panels.test_home_accent2_focus_ring import (
        CHAMP,
        TABS,
        _open,
    )

    ctx, page, _errors = _open(pw_browser, mock_server)
    try:
        _check(page, f"{TABS}, {CHAMP}", True, "home accent rings")
    finally:
        _close(ctx, page)


def test_ops_page_state_text_reads_are_settled(mock_server, pw_browser):
    # test_ops_page_state_text_contrast flips data-theme in-page on /ops.html
    # and reads every state-coloured text, with its own opener.
    from tests.snapshot_panels.test_ops_page_state_text_contrast import (
        _READS,
        _open,
    )

    ctx, page, _errors = _open(pw_browser, mock_server)
    try:
        _check(page, _READS, False, "ops page state text")
    finally:
        _close(ctx, page)


_ZONE_SEL = "#zone-pill, #zone-label"

# Re-class the zone pill through each state, as test_zone_pill_contrast's
# _MEASURE_JS does, and list every transition / animation then running on
# the pill, its label or an ancestor, with the properties it animates.
_ZONE_RECLASS = """
(labels) => {
  const p = document.getElementById('zone-pill');
  const b = document.getElementById('zone-label');
  const watched = new Set();
  for (const el of [p, b]) {
    for (let n = el; n; n = n.parentElement) watched.add(n);
  }
  const skip = new Set(['offset', 'computedOffset', 'easing', 'composite']);
  const out = {};
  const prev = [p.className, b.textContent];
  for (const [key, [text, cls]] of Object.entries(labels)) {
    p.className = cls;
    b.textContent = text;
    for (const n of watched) {
      const cs = getComputedStyle(n);
      void (cs.color + cs.backgroundColor + cs.boxShadow);
    }
    const rows = [];
    for (const a of document.getAnimations()) {
      const tg = a.effect && a.effect.target;
      if (!tg || !watched.has(tg)) continue;
      const props = new Set();
      for (const kf of a.effect.getKeyframes()) {
        for (const k of Object.keys(kf)) if (!skip.has(k)) props.add(k);
      }
      rows.push({kind: a.transitionProperty ? 'transition' : 'animation',
                 name: a.transitionProperty || a.animationName || '',
                 props: Array.from(props).sort()});
    }
    out[key] = rows;
  }
  // Back to the boot state, so the boot / swap sweeps after this see it.
  [p.className, b.textContent] = prev;
  getComputedStyle(p).backgroundColor;
  return out;
}
"""


@pytest.mark.parametrize("theme", _THEMES)
def test_zone_pill_reads_are_settled(mock_server, pw_browser, theme):
    # test_zone_pill_contrast boots each theme (?theme=), never swaps
    # in-page, and re-classes the pill through its four states, reading the
    # label's colour and the pill's (and ancestors') background.
    from tests.snapshot_panels.test_zone_pill_contrast import _LABELS
    from tests.snapshot_panels.test_zone_pill_contrast import _open as _zone_open

    ctx, page, _errors = _zone_open(pw_browser, mock_server, theme)
    booted = "document.documentElement.dataset.theme || 'hextech'"
    try:
        assert page.evaluate(booted) == theme, (
            f"zone pill: booted on the wrong theme, not {theme}"
        )
        # The re-class first, on the booted theme: _check ends by removing
        # data-theme, so a re-class after it would run on hextech only.
        got = page.evaluate(_ZONE_RECLASS, _LABELS)
        assert page.evaluate(booted) == theme, (
            f"zone pill: the re-class ran off the booted theme {theme}"
        )
        assert sorted(got) == sorted(_LABELS), got
        # No transition on any re-class, and every animation leaves the read
        # properties (colour, background) alone.
        bad = [(k, r) for k, rows in got.items() for r in rows
               if r["kind"] == "transition" or r["props"] != ["boxShadow"]]
        assert not bad, (
            f"{theme}: a zone pill re-class read would straddle a transition"
            f" or a colour animation (add the transitions-off sheet): {bad}"
        )
        # The detector is not blind: the box-shadow pulse it tolerates is seen.
        pulsing = sorted(k for k, rows in got.items()
                         if any(r["name"] == "zoneWarn" for r in rows))
        assert pulsing == ["deep", "enemy"], (
            f"{theme}: the zoneWarn pulse moved - re-audit"
            f" test_zone_pill_contrast and update the verdict: {got}"
        )
        _check(page, _ZONE_SEL, False, f"zone pill/{theme}", themes=[theme])
        _check(page, _ZONE_SEL, False, f"zone pill/{theme} swaps")
    finally:
        _close(ctx, page)


# Force style on every element sel matches and its ancestors, then list the
# transitions / animations running on one of them, with no theme change:
# the read a hover-then-measure module makes right after the mouse moves.
_RUNNING_NOW = """
(sel) => {
  const watched = new Set();
  for (const el of document.querySelectorAll(sel)) {
    for (let n = el; n; n = n.parentElement) watched.add(n);
  }
  for (const n of watched) {
    const cs = getComputedStyle(n);
    void (cs.color + cs.backgroundColor + cs.boxShadow + cs.borderTopColor);
  }
  const out = [];
  for (const a of document.getAnimations()) {
    const tg = a.effect && a.effect.target;
    if (!tg || !watched.has(tg)) continue;
    out.push((tg.id || tg.className) + ' :: ' +
      (a.transitionProperty || a.animationName || 'animation'));
  }
  return out;
}
"""

_BOOTED = "document.documentElement.dataset.theme || 'hextech'"


@pytest.mark.parametrize("theme", _THEMES)
def test_bi_sort_header_hover_reads_are_settled(mock_server, pw_browser, theme):
    # test_build_insights_sort_header_hover boots each theme (?theme=), never
    # swaps in-page, and reads the sort header's colour right after a real
    # mouse hover and un-hover, with no wait. Nothing it reads transitions.
    from tests.snapshot_panels.test_build_insights_sort_header_hover import (
        _EXP,
        _SEL,
    )
    from tests.snapshot_panels.test_build_insights_sort_header_hover import (
        _open as _bi_open,
    )

    ctx, page, _errors = _bi_open(pw_browser, mock_server, theme)
    try:
        assert page.evaluate(_BOOTED) == theme, (
            f"bi sort header: booted on the wrong theme, not {theme}"
        )
        # The hovers first, on the booted theme: _check ends on hextech.
        for sel in (_SEL, _EXP):
            page.hover(sel)
            got = page.evaluate(_RUNNING_NOW, sel)
            assert not got, (
                f"{theme}: a hovered {sel!r} read would straddle a transition"
                f" (settle the read in its module): {got}"
            )
            page.mouse.move(2, 2)
            got = page.evaluate(_RUNNING_NOW, sel)
            assert not got, (
                f"{theme}: an un-hovered {sel!r} read would straddle a"
                f" transition (settle the read in its module): {got}"
            )
        _check(page, f"{_SEL}, {_EXP}", False, f"bi sort header/{theme}",
               themes=[theme])
    finally:
        _close(ctx, page)


@pytest.mark.parametrize("theme", _THEMES)
def test_review_nav_hover_reads_wait_out_their_transition(mock_server, pw_browser, theme):
    # test_last_match_review_nav_hover boots each theme (?theme=) and never
    # swaps in-page (an in-page swap here does transition the tabs' colour),
    # but .lm-tab DOES transition background and colour on hover and
    # un-hover, so its colour reads must await the transition.
    from tests.snapshot_panels import test_last_match_review_nav_hover as lm

    ctx, page, _errors = lm._open(pw_browser, mock_server, theme)
    try:
        assert page.evaluate(_BOOTED) == theme, (
            f"review nav: booted on the wrong theme, not {theme}"
        )
        for sel, own in ((lm._NAV, "lm-go-to-review"), (lm._TAB, "lm-tab-graph")):
            # On the tab itself, not an ancestor: "<id or class> :: color".
            # S144-U-771 gave each Post Game Review tab an id (lm-tab-<key>,
            # the tablist wiring), so the Graph tab is named by it.
            want = f"{own} :: color"
            for step, move in (("hover", lambda s=sel: page.hover(s)),
                               ("un-hover", lambda: page.mouse.move(2, 2))):
                move()
                raw = page.evaluate(_RUNNING_NOW, sel)
                assert want in raw, (
                    f"{theme}: the {sel!r} {step} colour transition is gone -"
                    f" re-audit test_last_match_review_nav_hover and update"
                    f" the verdict: {raw}"
                )
                # The module's own settle leaves nothing running.
                page.evaluate(lm._SETTLE, sel)
                after = page.evaluate(_RUNNING_NOW, sel)
                assert not after, (
                    f"{theme}: {sel!r} still moving after _SETTLE ({step}): {after}"
                )
            lm._hover(page, sel)
            assert not page.evaluate(_RUNNING_NOW, sel), sel
            lm._unhover(page, sel)
            assert not page.evaluate(_RUNNING_NOW, sel), sel
        _check(page, f"{lm._NAV}, {lm._TAB}", False, f"review nav/{theme}",
               themes=[theme])
    finally:
        _close(ctx, page)
    src = (_HERE / "test_last_match_review_nav_hover.py").read_text(encoding="utf-8")
    assert "await Promise.allSettled(as.map((a) => a.finished));" in lm._SETTLE
    assert "wait_for_timeout" not in src, "a fixed sleep stands in for the settle"
    # Every hover and un-hover in the module goes through the settled pair.
    assert src.count("page.hover(") == 1 and src.count("page.mouse.move(2, 2)") == 2, (
        "a hover or un-hover in the module bypasses _hover / _unhover"
    )


@pytest.mark.parametrize("tab", ("you", "party"))
@pytest.mark.parametrize("theme", _THEMES)
def test_lobby_mains_recent_cell_reads_are_settled(
    mock_server, pw_browser, theme, tab
):
    # test_lobby_mains_recent_cell boots each theme (?theme=), never swaps
    # in-page, clicks a MAINS tab and reads the rows it renders. Replays its
    # read path and lists what runs on the read elements at that moment.
    from tests.snapshot_panels import test_lobby_mains_recent_cell as rc

    mock_server._store["data"] = rc._STATE
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": rc._SIZES[0][0], "height": rc._SIZES[0][1]},
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&theme={theme}#lobby",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.view === 'lobby'"
            " && !!document.getElementById('lv-mc-tab-party')",
            timeout=10_000,
        )
        page.click(f"#lv-mc-tab-{tab}")
        page.wait_for_function(
            "(tab) => { const l = document.getElementById("
            "'lv-mainchamps-list'); return !!l && l.dataset.tab === tab"
            " && l.querySelectorAll('.lv-mc-result').length >= 3; }",
            arg=tab, timeout=10_000,
        )
        page.evaluate(rc._SETTLE)
        booted = page.evaluate(_BOOTED)
        running = page.evaluate(
            _RUNNING_NOW,
            "#lv-mainchamps-list .lv-mc-result, "
            "#lv-mainchamps-list .lv-mc-wl .lv-mc-w, "
            "#lv-mainchamps-list .lv-mc-wl .lv-mc-l",
        )
    finally:
        ctx.close()
        mock_server._store["data"] = {}
    assert booted == theme, (theme, booted)
    assert running == [], f"{theme} {tab}: {running}"


# The forty-nine contrast modules (S144-U-214, U-215, U-223, U-240, U-241,
# U-242, U-243, U-245, U-250, U-251, U-253, U-255, U-269, U-272, U-275,
# U-277, U-278, U-279, U-280, U-281, U-288, U-293, U-295, U-296, U-297,
# U-298, U-299, U-302, U-303, U-304, U-384, U-1012 to U-1015):
# each one's _measure extra arguments after (mock_server, pw_browser, theme),
# taken from its own constants (its first viewport, its first mode, the TFT
# footer state, the mixed Session scenario, its first surface, its first size,
# its first lead state, its first balance state).
_CONTRAST = {
    "test_am_empty_line_contrast": ("mode", "vp"),
    "test_am_map_roster_state_contrast": (),
    "test_augment_reco_text_contrast_s144u1012": (),
    "test_build_insights_chart_text_contrast": ("vp",),
    "test_champ_select_ban_phase_over_head_contrast": (),
    "test_champ_select_personal_build_contrast": (),
    "test_coach_decisions_banner_contrast": (),
    "test_footer_mode_pill_contrast": ("fixture",),
    "test_header_placeholder_pill_contrast": ("vp",),
    "test_historical_pgr_text_contrast": ("mode", "vp"),
    "test_home_find_match_picker_contrast": (),
    "test_home_muted_text_contrast": ("vp",),
    "test_home_pick_name_contrast": ("vp",),
    "test_input_hint_contrast_s144u1014": (),
    "test_item_value_bar_relocated": ("vp",),
    "test_last_match_build_wpa_contrast": (),
    "test_lobby_full_party_name_contrast_s144u1015": (),
    "test_lobby_mains_placeholder_contrast": (),
    "test_lobby_mode_menu_current_contrast": (),
    "test_lobby_queue_fill_text_contrast": (),
    "test_lobby_roster_row_dimming_contrast": (),
    "test_lobby_text_contrast": ("vp",),
    "test_overlay_aram_balance_contrast": ("state",),
    "test_overlay_build_delta_contrast": ("mode",),
    "test_overlay_build_knobs_empty_contrast": ("mode",),
    "test_overlay_build_rerank_clip": ("mode",),
    "test_overlay_call_glyph_contrast": (),
    "test_overlay_call_objective_contrast": ("mode",),
    "test_overlay_coach_widgets_contrast": ("lead",),
    "test_overlay_empty_caption_contrast": ("surface",),
    "test_overlay_hotkey_hint_contrast": ("mode",),
    "test_overlay_lead_bar_contrast": (),
    "test_overlay_league_text_contrast": ("mode",),
    "test_overlay_stale_tag_contrast": (),
    "test_overlay_tft_hp_band_contrast": (),
    "test_overlay_tft_text_contrast": (),
    "test_pgr_text_contrast": ("mode", "vp"),
    "test_replay_match_row_text_contrast": (),
    "test_session_hygiene_inert_contrast": ("vp", "scenario"),
    "test_session_text_contrast": ("vp",),
    "test_state_word_contrast_s144u1013": (),
    "test_tft_active_match_theme_contrast": ("mode",),
    "test_tft_last_match_baseline_contrast": (),
    "test_tft_last_match_merged_view": (),
    "test_tft_strip_hp_band_colour": ("size",),
    "test_ui_mock_active_match_build_eyebrows": ("surface",),
    "test_ui_mock_active_match_complete": (),
    "test_user_builds_text_contrast": ("vp",),
    "test_zoi_debug_readout": ("vp",),
}
# The forty-two whose opener adds the sheet before its first interaction.
_CONTRAST_SHEETED = (
    "test_am_empty_line_contrast",
    "test_augment_reco_text_contrast_s144u1012",
    "test_build_insights_chart_text_contrast",
    "test_champ_select_ban_phase_over_head_contrast",
    "test_champ_select_personal_build_contrast",
    "test_coach_decisions_banner_contrast",
    "test_header_placeholder_pill_contrast",
    "test_home_find_match_picker_contrast",
    "test_home_pick_name_contrast",
    "test_input_hint_contrast_s144u1014",
    "test_item_value_bar_relocated",
    "test_last_match_build_wpa_contrast",
    "test_lobby_full_party_name_contrast_s144u1015",
    "test_lobby_mains_placeholder_contrast",
    "test_lobby_mode_menu_current_contrast",
    "test_lobby_queue_fill_text_contrast",
    "test_lobby_roster_row_dimming_contrast",
    "test_lobby_text_contrast",
    "test_overlay_aram_balance_contrast",
    "test_overlay_build_delta_contrast",
    "test_overlay_build_knobs_empty_contrast",
    "test_overlay_build_rerank_clip",
    "test_overlay_call_glyph_contrast",
    "test_overlay_call_objective_contrast",
    "test_overlay_coach_widgets_contrast",
    "test_overlay_empty_caption_contrast",
    "test_overlay_hotkey_hint_contrast",
    "test_overlay_lead_bar_contrast",
    "test_overlay_league_text_contrast",
    "test_overlay_stale_tag_contrast",
    "test_overlay_tft_hp_band_contrast",
    "test_overlay_tft_text_contrast",
    "test_pgr_text_contrast",
    "test_replay_match_row_text_contrast",
    "test_session_hygiene_inert_contrast",
    "test_state_word_contrast_s144u1013",
    "test_tft_active_match_theme_contrast",
    "test_tft_last_match_baseline_contrast",
    "test_tft_last_match_merged_view",
    "test_tft_strip_hp_band_colour",
    "test_user_builds_text_contrast",
    "test_zoi_debug_readout",
)
# Sheeted modules whose sheet is this module's sheet plus one declaration
# (S144-U-298: U-295 and U-296 also stop animations; the exact-sheet check
# was red on the lane from their registration in cycle 289 until this map).
_SHEET_EXTRA = {
    "test_augment_reco_text_contrast_s144u1012": "animation: none !important;",
    "test_input_hint_contrast_s144u1014": "animation: none !important;",
    "test_lobby_full_party_name_contrast_s144u1015": "animation: none !important;",
    "test_state_word_contrast_s144u1013": "animation: none !important;",
    "test_tft_active_match_theme_contrast": "animation: none !important;",
    "test_tft_strip_hp_band_colour": "animation: none !important;",
}

# Force style on every element, then list every transition / animation
# running anywhere in the page: what the module's next colour read would see.
_RUNNING_PAGE = """() => {
  void document.documentElement.offsetHeight;
  for (const n of document.querySelectorAll('*')) {
    const cs = getComputedStyle(n);
    void (cs.color + cs.backgroundColor + cs.boxShadow + cs.borderTopColor);
  }
  return document.getAnimations().map((a) => {
    const tg = a.effect && a.effect.target;
    return (tg ? (tg.id || tg.className || tg.tagName) : '?') + ' :: ' +
      (a.transitionProperty || a.animationName || 'animation');
  });
}"""

# Re-class each [id, classes] element through its classes, as the footer and
# Lobby reads do inside their evaluate, and list what runs on it, its
# children or an ancestor after each re-class; the class is put back after
# and what the re-class started is finished, so the module reads as before.
_RECLASS_RUNNING = """(specs) => {
  const out = [];
  let n = 0;
  for (const [id, classes] of specs) {
    const el = document.getElementById(id);
    if (!el) { out.push('missing #' + id); continue; }
    const watched = new Set([el, ...el.querySelectorAll('*')]);
    for (let p = el.parentElement; p; p = p.parentElement) watched.add(p);
    n += 1;
    const keep = el.className;
    for (const cls of classes) {
      el.classList.remove(...classes);
      el.classList.add(cls);
      for (const w of watched) {
        const cs = getComputedStyle(w);
        void (cs.color + cs.backgroundColor + cs.boxShadow + cs.borderTopColor);
      }
      for (const a of document.getAnimations()) {
        const tg = a.effect && a.effect.target;
        if (!tg || !watched.has(tg)) continue;
        out.push(id + '.' + cls + ': ' + (tg.id || tg.className) + ' :: ' +
          (a.transitionProperty || a.animationName || 'animation'));
      }
    }
    el.className = keep;
    void getComputedStyle(el).color;
    for (const a of document.getAnimations()) {
      const tg = a.effect && a.effect.target;
      if (tg && watched.has(tg) && a.transitionProperty) a.finish();
    }
  }
  return {n, running: out};
}"""


# Re-class the first element matching sel (remove drop, add add), force style
# on it, its children and its ancestors, list what runs on them, then put the
# class back and finish what that started (S144-U-747: the U-705 read turns
# the My Pick box into its no-pick state and reads it in the same evaluate).
_RECLASS_SEL_RUNNING = """([sel, drop, add]) => {
  const el = document.querySelector(sel);
  if (!el) return {n: 0, running: []};
  const watched = new Set([el, ...el.querySelectorAll('*')]);
  for (let p = el.parentElement; p; p = p.parentElement) watched.add(p);
  const keep = el.className;
  el.classList.remove(...drop);
  el.classList.add(...add);
  for (const w of watched) {
    const cs = getComputedStyle(w);
    void (cs.color + cs.backgroundColor + cs.boxShadow + cs.borderTopColor);
  }
  const out = [];
  for (const a of document.getAnimations()) {
    const tg = a.effect && a.effect.target;
    if (!tg || !watched.has(tg)) continue;
    out.push(sel + ': ' + (tg.id || tg.className) + ' :: ' +
      (a.transitionProperty || a.animationName || 'animation'));
  }
  el.className = keep;
  void getComputedStyle(el).color;
  for (const a of document.getAnimations()) {
    const tg = a.effect && a.effect.target;
    if (tg && watched.has(tg) && a.transitionProperty) a.finish();
  }
  return {n: 1, running: out};
}"""


# What a module's re-class may transition: properties its read never touches.
# Empty since S144-U-319: the Lobby opener's sheet stops the Accept / Party
# toggles' border-colour transitions too, so its re-class sees nothing run.
_RECLASS_TOLERATED: dict[str, tuple[str, ...]] = {}


def _reclass_specs(mod):
    if mod.__name__.endswith("test_footer_mode_pill_contrast"):
        return [["mode-pill", list(mod._TAGS)]]
    if mod.__name__.endswith("test_lobby_text_contrast"):
        return [[k, [c for c, _t in v]] for k, v in mod._TOGGLES.items()]
    return None


class _ProbePage:
    """A module's own page, with a probe before each colour read: every
    evaluate whose script calls getComputedStyle first lists what runs."""

    def __init__(self, page, rec):
        self._page, self._rec = page, rec

    def evaluate(self, expr, *args, **kw):
        if "getComputedStyle" in expr:
            self._rec["reads"] += 1
            self._rec["running"] += self._page.evaluate(_RUNNING_PAGE)
            if self._rec["reclass"] and expr == self._rec["measure"]:
                got = self._page.evaluate(_RECLASS_RUNNING, self._rec["reclass"])
                self._rec["reclassed"] += got["n"]
                self._rec["reclass_running"] += got["running"]
            if self._rec.get("swap") and expr == self._rec["measure"]:
                # A read that flips data-theme inside itself (S144-U-635):
                # sweep the same swaps first, then put the theme back.
                keep = self._page.evaluate(
                    "() => document.documentElement.getAttribute('data-theme')")
                got = self._page.evaluate(_RUNNING, self._rec["swap"])
                self._rec["swap_n"] += got["n"]
                self._rec["swap_running"] += got["running"]
                if keep is not None:
                    self._page.evaluate(
                        "(t) => document.documentElement.setAttribute("
                        "'data-theme', t)", keep)
            if self._rec.get("reclass_sel") and expr == self._rec["measure"]:
                # A read that re-classes one element inside itself and reads
                # it at once (S144-U-747): the same re-class first, undone.
                got = self._page.evaluate(_RECLASS_SEL_RUNNING,
                                          self._rec["reclass_sel"])
                self._rec["reclassed"] += got["n"]
                self._rec["reclass_running"] += got["running"]
        return self._page.evaluate(expr, *args, **kw)

    def add_style_tag(self, **kw):
        # drop_sheet: True drops this module's _SHEET; a string drops that
        # exact sheet (a module whose own sheet differs, S144-U-747).
        sheet = self._rec.get("drop_sheet")
        if sheet and kw.get("content") == (_SHEET if sheet is True else sheet):
            self._rec["dropped"] += 1
            return None
        return self._page.add_style_tag(**kw)

    def add_init_script(self, script=None, **kw):
        # drop_init: that exact init script is not added (an opener's
        # _NO_MOTION sheet, S144-U-747).
        if script is not None and script == self._rec.get("drop_init"):
            self._rec["dropped"] += 1
            return None
        return self._page.add_init_script(script, **kw)

    def wait_for_timeout(self, ms):
        # Every fixed sleep the opener takes is listed; skip_sleep leaves it
        # out, so a verdict can say whether the sleep is what settles a read.
        self._rec.setdefault("sleeps", []).append(ms)
        if self._rec.get("skip_sleep"):
            return None
        return self._page.wait_for_timeout(ms)

    def __getattr__(self, name):
        return getattr(self._page, name)


class _ProbeContext:
    def __init__(self, ctx, rec):
        self._ctx, self._rec = ctx, rec

    def new_page(self):
        page = self._ctx.new_page()
        for css in self._rec.get("inject", ()):
            page.add_init_script(
                "document.addEventListener('DOMContentLoaded', () => {"
                " const s = document.createElement('style');"
                f" s.textContent = {css!r}; document.head.appendChild(s); }});"
            )
        return _ProbePage(page, self._rec)

    def __getattr__(self, name):
        return getattr(self._ctx, name)


class _ProbeBrowser:
    def __init__(self, browser, rec):
        self._browser, self._rec = browser, rec

    def new_context(self, **kw):
        return _ProbeContext(self._browser.new_context(**kw), self._rec)


def _contrast_run(mock_server, pw_browser, name, theme, **opts):
    import importlib

    mod = importlib.import_module(f"tests.snapshot_panels.{name}")
    pick = {"vp": lambda: mod._VIEWPORTS[0], "mode": lambda: mod._MODES[0],
            "fixture": lambda: "tft", "scenario": lambda: "mixed",
            "surface": lambda: min(mod._SURFACES),
            "size": lambda: mod._SIZES[0], "lead": lambda: mod._LEADS[0],
            "state": lambda: mod._STATES[0]}
    extra = [pick[axis]() for axis in _CONTRAST[name]]
    rec = {"reads": 0, "running": [], "reclass_running": [], "reclassed": 0,
           "dropped": 0,
           "measure": getattr(mod, "_MEASURE", None),
           "reclass": _reclass_specs(mod), **opts}
    try:
        mod._measure(mock_server, _ProbeBrowser(pw_browser, rec), theme, *extra)
    finally:
        mock_server._store["data"] = {}
    return rec


@pytest.mark.parametrize("theme", _THEMES)
@pytest.mark.parametrize("name", sorted(_CONTRAST))
def test_contrast_module_reads_are_settled(mock_server, pw_browser, name, theme):
    # Each module's own _measure, run through a probe that lists everything
    # running in the page at each of its colour reads (and, for the footer
    # and Lobby, after each re-class their read makes).
    rec = _contrast_run(mock_server, pw_browser, name, theme)
    assert rec["reads"] >= 1, f"{name}: the probe saw no colour read"
    assert not rec["running"], (
        f"{name}/{theme}: a read would straddle a transition (add the"
        f" transitions-off sheet to its opener): {sorted(set(rec['running']))[:8]}"
    )
    if not rec["reclass"]:
        return
    assert rec["reclassed"] == len(rec["reclass"]), (
        f"{name}: the re-class probe did not reach every element: {rec}"
    )
    ok = _RECLASS_TOLERATED.get(name, ())
    bad = [r for r in rec["reclass_running"] if r.rsplit(" :: ", 1)[1] not in ok]
    assert not bad, (
        f"{name}/{theme}: a re-class read would straddle a transition on a"
        f" property it reads (add the transitions-off sheet): {sorted(set(bad))[:8]}"
    )
    # What a module tolerates must still be seen, so a tolerance cannot
    # outlive its transition. With nothing tolerated (S144-U-319) this reads
    # "nothing runs"; test_contrast_reclass_probe_sees_a_transition keeps
    # the re-class probe's not-blind control.
    seen = {r.rsplit(" :: ", 1)[1] for r in rec["reclass_running"]}
    assert seen == set(ok), (
        f"{name}/{theme}: the re-class transitions moved - re-audit {name}"
        f" and update the verdict: {sorted(seen)}"
    )


def test_contrast_modules_hold_their_sheet_and_no_sleep():
    # A fixed sleep in place of the sheet (or of a content wait) comes back
    # here, and each sheeted opener adds this module's exact sheet.
    import importlib

    for name in sorted(_CONTRAST):
        src = (_HERE / f"{name}.py").read_text(encoding="utf-8")
        assert "wait_for_timeout" not in src, f"{name}: a fixed sleep is back"
    for name in (*_CONTRAST_SHEETED, "test_historical_pgr_text_contrast"):
        mod = importlib.import_module(f"tests.snapshot_panels.{name}")
        src = (_HERE / f"{name}.py").read_text(encoding="utf-8")
        extra = _SHEET_EXTRA.get(name)
        want = _SHEET if extra is None else _SHEET.replace(" }", f" {extra} }}")
        assert want == mod._SHEET, name
        assert "add_style_tag(content=_SHEET)" in src, name


def test_contrast_probe_sees_a_dropped_sheet(mock_server, pw_browser):
    # The page probe is not blind: with its sheet dropped, the Tonight's
    # Pick name's hover colour transition is caught at the hover read.
    rec = _contrast_run(mock_server, pw_browser,
                        "test_home_pick_name_contrast", "hextech",
                        drop_sheet=True)
    assert rec["dropped"] == 1, rec
    assert any(r.startswith("home-coach-pick-champ") and r.endswith(":: color")
               for r in rec["running"]), rec["running"]


def test_contrast_reclass_probe_sees_a_transition(mock_server, pw_browser):
    # The re-class probe is not blind: given a colour transition on the
    # footer pill, it is caught on the pill's re-class.
    rec = _contrast_run(
        mock_server, pw_browser, "test_footer_mode_pill_contrast", "hextech",
        inject=("#mode-pill { transition: color 2s linear !important; }",),
    )
    assert rec["reclassed"] == 1, rec
    assert any(r.startswith("mode-pill.") and r.endswith(":: color")
               for r in rec["reclass_running"]), rec["reclass_running"]

def test_positive_control_detects_a_real_transition(mock_server, pw_browser):
    # The detector is not blind: with the opener's sheet removed, the spell
    # cells' background / border transitions are caught after a swap.
    ctx, page, _errors = _ub_open(pw_browser, mock_server)
    try:
        removed = page.evaluate(
            """(sheet) => {
              let k = 0;
              for (const s of document.querySelectorAll('style')) {
                if (s.textContent.trim() === sheet) { s.remove(); k++; }
              }
              return k;
            }""",
            _SHEET,
        )
        assert removed >= 1, "the opener's transitions-off sheet was not found"
        got = page.evaluate(_RUNNING, [_UB_SELS["spell controls"], _THEMES, False])
    finally:
        _close(ctx, page)
    assert got["n"] > 0
    assert any("background-color" in r for r in got["running"]), got


# Remove the init-script sheet a champ select opener added (_NO_MOTION):
# the one <style> whose text turns transitions off. Returns how many went.
_DROP_NO_MOTION = """() => {
  let k = 0;
  for (const s of document.querySelectorAll('style')) {
    if (s.textContent.includes('transition: none !important')) { s.remove(); k++; }
  }
  return k;
}"""


# The app tooltip is down: no `show` class (so a hide timer still pending
# changes no style) and fully transparent. With the mouse parked on the
# header (no title) nothing shows it again.
_TIP_HIDDEN = """() => {
  const t = document.querySelector('.app-tooltip');
  return !!t && !t.classList.contains('show')
    && getComputedStyle(t).opacity === '0';
}"""


def _holds_no_motion(module, sheet):
    # The opener adds the transitions- and animations-off init sheet.
    src = (_HERE / module).read_text(encoding="utf-8")
    assert "page.add_init_script(_NO_MOTION)" in src, (
        f"{module}: the opener no longer adds the _NO_MOTION init sheet"
    )
    for rule in ("transition: none !important", "animation: none !important"):
        assert rule in sheet, f"{module}: _NO_MOTION lost {rule!r}"


@pytest.mark.parametrize("theme", _THEMES)
def test_rune_side_hover_reads_are_settled(mock_server, pw_browser, theme):
    # test_champ_select_rune_side_hover_fill boots each theme (?theme=),
    # never swaps in-page, and reads each control right after a real mouse
    # hover / un-hover. The hover DOES transition the controls' fill and
    # border, so its reads are settled only by its opener's _NO_MOTION sheet.
    from tests.snapshot_panels import test_champ_select_rune_side_hover_fill as rh

    _holds_no_motion("test_champ_select_rune_side_hover_fill.py", rh._NO_MOTION)
    ctx, page, errors = rh._open(mock_server, pw_browser, theme)
    try:
        assert page.evaluate(_BOOTED) == theme, (
            f"rune side hover: booted on the wrong theme, not {theme}"
        )
        # Each move the module makes, then everything running in the page.
        for sel in (rh._PLAIN, rh._MARKED, rh._SAVE):
            for step, move in (("un-hover", lambda: page.mouse.move(1, 1)),
                               ("hover", lambda s=sel: page.hover(s))):
                move()
                got = page.evaluate(_RUNNING_PAGE)
                assert not got, (
                    f"{theme}: a {step} read of {sel!r} would straddle a"
                    f" transition (the opener's sheet is off?): {sorted(set(got))[:6]}"
                )
        page.mouse.move(1, 1)
        _check(page, f"{rh._OPT}, {rh._SAVE}", False, f"rune side/{theme}",
               themes=[theme])
        _rune_side_drop_control(page, theme, rh)
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]


def _rune_side_drop_control(page, theme, rh, stall_ms=0):
    # Not blind, and the verdict cannot outlive its transition: with the
    # sheet dropped, the hover does transition the option's fill. On the
    # booted theme: _check ends by removing data-theme, so re-stamp it,
    # and force style on every element while the sheet is still on (a
    # re-stamp left uncomputed until after the drop transitions every
    # themed fill and would satisfy the hover assertion by itself).
    # First let the app tooltip finish hiding while the sheet is on: the last
    # un-hover started its 80 ms hide timer, and a hide landing after the
    # drop runs its opacity transition before the hover (S144-U-336).
    # stall_ms: a pause after the drop, standing in for a stalled box.
    page.wait_for_function(_TIP_HIDDEN, timeout=5_000)
    page.evaluate(
        "(t) => { const r = document.documentElement;"
        " if (t === 'hextech') r.removeAttribute('data-theme');"
        " else r.dataset.theme = t; }",
        theme,
    )
    assert page.evaluate(_BOOTED) == theme, f"rune side: not back on {theme}"
    got = page.evaluate(_RUNNING_PAGE)
    assert not got, f"{theme}: the re-stamp ran with the sheet on: {got[:6]}"
    assert page.evaluate(_DROP_NO_MOTION) == 1, "the _NO_MOTION sheet was not found"
    if stall_ms:
        page.wait_for_timeout(stall_ms)
    got = page.evaluate(_RUNNING_PAGE)
    assert not got, f"{theme}: something ran before the hover: {got[:6]}"
    page.hover(rh._PLAIN)
    raw = page.evaluate(_RUNNING_PAGE)
    assert "csv-rune-side-opt :: background-color" in raw, (
        f"{theme}: the rune side option hover transition is gone - re-audit"
        f" test_champ_select_rune_side_hover_fill and update the verdict: {raw}"
    )


def test_rune_side_drop_control_outlasts_a_late_tooltip_hide(mock_server, pw_browser):
    # The control right after an un-hover, with no _check between: the app
    # tooltip (web/js/main.js initTooltips) hides on an 80 ms mouseout timer
    # and its opacity has a 120 ms transition (web/css/panels/base.css), so a
    # hide that fires after the drop would read as "something ran before the
    # hover". The stall stands in for a box slow enough to land the drop
    # inside those 80 ms.
    from tests.snapshot_panels import test_champ_select_rune_side_hover_fill as rh

    ctx, page, errors = rh._open(mock_server, pw_browser, "ember")
    try:
        page.hover(rh._SAVE)
        up = "() => document.querySelector('.app-tooltip').classList.contains('show')"
        assert page.evaluate(up), "the Save as default hover did not show the app tooltip"
        page.mouse.move(1, 1)
        _rune_side_drop_control(page, "ember", rh, stall_ms=100)
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]


@pytest.mark.parametrize("theme", [None, *_THEMES], ids=["no-theme", *_THEMES])
def test_counter_list_reads_are_settled(mock_server, pw_browser, theme):
    # test_champ_select_counter_keyboard boots each theme for its contrast
    # read (?theme=) and no theme for its ring reads, never swaps in-page,
    # and reads the list at rest and each keyboard-focused entry's ring.
    from tests.snapshot_panels import test_champ_select_counter_keyboard as ck

    _holds_no_motion("test_champ_select_counter_keyboard.py", ck._NO_MOTION)
    ctx, page, errors, _sent = ck._open(mock_server, pw_browser, theme=theme)
    try:
        # No ?theme= boots web/js/lib/theme.js DEFAULT_THEME (arcane).
        booted = page.evaluate(_BOOTED)
        assert booted == (theme or "arcane"), (
            f"counter list: booted on {booted}, not {theme or 'the default'}"
        )
        got = page.evaluate(_RUNNING_PAGE)
        assert not got, f"{theme}: the list read would straddle a transition: {got[:6]}"
        for sel in (f"{ck._BOX} .csv-counter-hero", f"{ck._BOX} .csv-counter-pick"):
            ck._focus(page, sel)
            got = page.evaluate(_RUNNING_PAGE)
            assert not got, (
                f"{theme}: the focused {sel!r} ring read would straddle a"
                f" transition: {got[:6]}"
            )
        page.evaluate("document.activeElement && document.activeElement.blur()")
        _check(page, ck._ENTRY, True, f"counter list/{booted}", themes=[booted])
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]


def test_history_filter_toggle_reads_are_settled(mock_server, pw_browser):
    # test_history_filter_toggle_focus_state flips data-theme in-page and
    # reads each toggle's ring and surface, focused and blurred. Settled only
    # by its opener's sheet: dropped, the swap transitions the toggles.
    from tests.snapshot_panels import test_history_filter_toggle_focus_state as hf

    ctx, page, errors = hf._open(pw_browser, mock_server)
    try:
        n = _check(page, hf.TOGGLES, True, "history filter toggles")
        removed = page.evaluate(_DROP_NO_MOTION)
        raw = page.evaluate(_RUNNING, [hf.TOGGLES, _THEMES, False])
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]
    assert n == hf.N_RESULT + hf.N_GRADE, n
    assert removed == 1, "the opener's transitions-off sheet was not found"
    props = {r.rsplit(" :: ", 1)[1] for r in raw["running"]}
    assert {"background-color", "color"} <= props, (
        "the toggles' theme-swap transition is gone - re-audit"
        f" test_history_filter_toggle_focus_state and update the verdict: {raw}"
    )


# The banner reads that un-hide #view-banner themselves start bannerSlide
# there, after the page probe ran: un-hide first, so the probe lists what
# runs at the read (the module's own un-hide is then a no-op).
_BANNER_UNHIDE = "document.getElementById('view-banner').classList.remove('hidden')"


class _BannerProbePage(_ProbePage):
    def evaluate(self, expr, *args, **kw):
        if "getComputedStyle" in expr and "classList.remove('hidden')" in expr:
            self._page.evaluate(_BANNER_UNHIDE)
            self._rec["unhid"] += 1
        return super().evaluate(expr, *args, **kw)

    def add_style_tag(self, **kw):
        css = kw.get("content") or ""
        if self._rec.get("drop_sheet") and "transition: none !important" in css:
            self._rec["dropped"] += 1
            return None
        return self._page.add_style_tag(**kw)


class _BannerProbeContext(_ProbeContext):
    def new_page(self):
        return _BannerProbePage(self._ctx.new_page(), self._rec)


class _BannerProbeBrowser(_ProbeBrowser):
    def new_context(self, **kw):
        return _BannerProbeContext(self._browser.new_context(**kw), self._rec)


def _banner_run(mock_server, pw_browser, key, theme, drop_sheet=False):
    # One module's own test function, run through the probe.
    from tests.snapshot_panels import test_pgr_hero_champ_focus_ring as pg
    from tests.snapshot_panels import test_view_banner_clears_header as ch
    from tests.snapshot_panels import test_view_banner_controls as vc
    from tests.snapshot_panels import test_view_banner_type_floor as tf

    run = {
        "pgr": lambda b: pg.test_armed_name_draws_the_house_ring_and_hover_does_not(
            theme, pg._VIEWPORTS[0], mock_server, b),
        "geometry": lambda b: ch.test_view_banner_covers_no_header_control(
            theme, ch._VIEWPORTS[0], mock_server, b),
        "fill": lambda b: ch.test_view_banner_fill_is_opaque_over_page_content(
            theme, mock_server, b),
        "controls": lambda b: vc.test_view_banner_buttons_are_named_sized_and_ringed(
            theme, vc._VIEWPORTS[0], mock_server, b),
        "floor": lambda b: tf.test_view_banner_text_is_on_the_type_floor_and_one_line(
            theme, tf._VIEWPORTS[0], mock_server, b),
    }[key]
    rec = {"reads": 0, "running": [], "reclass_running": [], "reclassed": 0,
           "dropped": 0, "unhid": 0, "measure": None, "reclass": None,
           "drop_sheet": drop_sheet}
    try:
        run(_BannerProbeBrowser(pw_browser, rec))
    finally:
        mock_server._store["data"] = {}
    return rec


# key -> (the theme axis it runs over, the reads that un-hide the banner).
# The geometry read takes no theme; its axis is its two views.
_BANNER_SHEETED = {
    "pgr": (_THEMES, 0),
    "geometry": (("home", "active-match"), 1),
    "controls": (_THEMES, 0),
    "floor": (_THEMES, 4),
}


@pytest.mark.parametrize(
    "key,axis",
    [(k, a) for k, (axes, _n) in _BANNER_SHEETED.items() for a in axes],
)
def test_banner_and_pgr_name_reads_are_settled(mock_server, pw_browser, key, axis):
    # test_pgr_hero_champ_focus_ring, test_view_banner_controls and
    # test_view_banner_type_floor boot each theme (?theme=) and never swap
    # in-page; the clears-header geometry read takes no theme. Each one's own
    # test runs here, with the page probe at every colour or box read.
    rec = _banner_run(mock_server, pw_browser, key, axis)
    assert rec["reads"] >= 1, f"{key}: the probe saw no read"
    assert rec["unhid"] == _BANNER_SHEETED[key][1], rec
    assert not rec["running"], (
        f"{key}/{axis}: a read would straddle a transition or animation"
        f" (the opener's sheet is off?): {sorted(set(rec['running']))[:8]}"
    )


@pytest.mark.parametrize("theme", _THEMES)
def test_banner_fill_read_overlaps_only_the_entry_reveal(mock_server, pw_browser, theme):
    # test_view_banner_clears_header's fill read adds no sheet; its own
    # un-hide starts bannerSlide, which must be all that runs, and must move
    # only opacity and clip-path: the read is background colour and image.
    rec = _banner_run(mock_server, pw_browser, "fill", theme)
    assert rec["reads"] == 1 and rec["unhid"] == 1, rec
    assert sorted(set(rec["running"])) == ["view-banner :: bannerSlide"], (
        f"{theme}: the fill read's running set moved - re-audit"
        f" test_view_banner_clears_header and update the verdict: {rec['running']}"
    )


def test_banner_entry_reveal_moves_no_colour(mock_server, pw_browser):
    # The keyframes behind the fill verdict: bannerSlide animates opacity and
    # clip-path and nothing the fill read takes.
    from tests.snapshot_panels import test_view_banner_clears_header as ch

    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "() => !!document.getElementById('view-banner')"
            " && !!document.body.dataset.uiMock",
            timeout=12_000,
        )
        page.evaluate(_BANNER_UNHIDE)
        props = page.evaluate(
            """() => {
              const out = new Set();
              for (const a of document.getAnimations()) {
                if (a.animationName !== 'bannerSlide') continue;
                for (const k of a.effect.getKeyframes()) {
                  for (const p of Object.keys(k)) {
                    if (!['offset', 'computedOffset', 'easing',
                          'composite'].includes(p)) out.add(p);
                  }
                }
              }
              return Array.from(out).sort();
            }"""
        )
    finally:
        _close(ctx, page)
        mock_server._store["data"] = {}
    assert props == ["clipPath", "opacity"], (
        f"bannerSlide now animates {props}: re-audit the fill read of"
        f" {ch.__name__.rsplit('.', 1)[1]}"
    )


def test_banner_probe_sees_the_entry_reveal_inside_a_read(mock_server, pw_browser):
    # The un-hide probe is not blind: with the geometry read's sheet dropped,
    # the bannerSlide its own read starts is caught. (Whether the module's
    # own assertion then fails depends on how far the reveal got by its read,
    # so it is not asserted here; the audit measured it red.)
    from tests.snapshot_panels import test_view_banner_clears_header as ch

    rec = {"reads": 0, "running": [], "reclass_running": [], "reclassed": 0,
           "dropped": 0, "unhid": 0, "measure": None, "reclass": None,
           "drop_sheet": True}
    try:
        ch.test_view_banner_covers_no_header_control(
            "home", ch._VIEWPORTS[0], mock_server,
            _BannerProbeBrowser(pw_browser, rec))
    except AssertionError:
        pass
    finally:
        mock_server._store["data"] = {}
    assert rec["dropped"] == 1 and rec["unhid"] == 1, rec
    assert "view-banner :: bannerSlide" in rec["running"], rec["running"]


def test_inventory_covers_every_theme_swapping_reader():
    # A module that swaps or resets the theme in-page (dataset.theme =,
    # ?theme=, or a data-theme attribute call after an imported swap such as
    # test_lobby_mains_tabs' shared _MEASURE) and reads getComputedStyle
    # belongs in the audit above.
    swap = re.compile(
        r"dataset\.theme\s*=(?!=)|[?&]theme=|Attribute\(['\"]data-theme"
    )
    found = set()
    for path in sorted(_HERE.glob("test_*.py")):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8")
        if swap.search(text) and "getComputedStyle" in text:
            found.add(path.name)
    assert found, "enumeration found no theme-swapping reader at all"
    assert found == _COVERED, (
        f"new: {sorted(found - _COVERED)}; gone: {sorted(_COVERED - found)}"
    )


# S144-U-635: the two Daemon Slayer build-row modules of S144-U-605 and
# U-606. Each reads in ONE evaluate that flips data-theme through every
# theme; the probe sweeps those swaps over the read elements first.
_BUILD_ROW = ("test_build_owned_next_s144u605", "test_build_plan_tile_s144u606")
_BUILD_ROW_SEL = ", ".join(
    f"#am-build-body .bm-strip {s}"
    for s in (".bm-fb", ".bm-fb-name", ".bm-check", ".bm-state", "img")
)


def _build_row_cases():
    from tests.snapshot_panels import test_build_owned_next_s144u605 as m605

    # Fallback tiles (every icon 404), dashboard and overlay at 1920 wide:
    # the tiles carry the monogram, band and check reads.
    return [c for c in m605._CASES
            if not c[3] and c[1] in ((1920, 920), (1920, 1080))]


def _build_row_run(mock_server, pw_browser, name, case, **opts):
    import importlib

    from tests.snapshot_panels import test_build_owned_next_s144u605 as m605

    mod = importlib.import_module(f"tests.snapshot_panels.{name}")
    themes = [t or "hextech" for t in m605._THEMES]
    rec = {"reads": 0, "running": [], "reclass_running": [], "reclassed": 0,
           "dropped": 0, "measure": mod._READ, "reclass": None,
           "swap": [_BUILD_ROW_SEL, themes, False], "swap_n": 0,
           "swap_running": [], **opts}
    try:
        mod._measure(mock_server, _ProbeBrowser(pw_browser, rec), case)
    finally:
        mock_server._store["data"] = {}
    return rec


@pytest.mark.parametrize("case", _build_row_cases(),
                         ids=lambda c: f"{c[0]}-{c[1][0]}x{c[1][1]}")
@pytest.mark.parametrize("name", _BUILD_ROW)
def test_build_row_reads_are_settled(mock_server, pw_browser, name, case):
    rec = _build_row_run(mock_server, pw_browser, name, case)
    assert rec["reads"] >= 1, f"{name}: the probe saw no colour read"
    assert rec["swap_n"] > 0, f"{name}: the swap probe matched nothing"
    assert not rec["running"], (
        f"{name}: a read would straddle a transition: "
        f"{sorted(set(rec['running']))[:8]}"
    )
    assert not rec["swap_running"], (
        f"{name}: an in-read theme swap would straddle a transition (keep the"
        f" transitions-off sheet in the S144-U-605 opener):"
        f" {sorted(set(rec['swap_running']))[:8]}"
    )


def test_build_row_sheet_is_belt_and_braces(mock_server, pw_browser):
    # With the opener's sheet dropped nothing runs at the read, nor on any
    # of its in-read swaps: the sheet is belt and braces, not a fix. A new
    # transition on the build row fails here; re-audit then.
    rec = _build_row_run(mock_server, pw_browser, _BUILD_ROW[0],
                         _build_row_cases()[0], drop_sheet=True)
    assert rec["dropped"] == 1, rec
    assert rec["swap_n"] > 0, rec
    assert not rec["running"], sorted(set(rec["running"]))
    assert not rec["swap_running"], sorted(set(rec["swap_running"]))


def test_build_row_swap_probe_sees_a_transition(mock_server, pw_browser):
    # The in-read swap probe is not blind: given a colour transition on the
    # tile monogram, it is caught on a swap.
    rec = _build_row_run(
        mock_server, pw_browser, _BUILD_ROW[0], _build_row_cases()[0],
        drop_sheet=True,
        inject=(".bm-fb-name { transition: color 2s linear !important; }",),
    )
    assert rec["dropped"] == 1, rec
    assert any("bm-fb-name" in r and r.endswith(":: color")
               for r in rec["swap_running"]), rec["swap_running"]


def test_build_row_modules_hold_the_sheet():
    # Both read through the S144-U-605 opener, which adds this module's
    # exact sheet before the read.
    from tests.snapshot_panels import test_build_owned_next_s144u605 as m605

    assert m605._SHEET == _SHEET
    src605 = (_HERE / f"{_BUILD_ROW[0]}.py").read_text(encoding="utf-8")
    src606 = (_HERE / f"{_BUILD_ROW[1]}.py").read_text(encoding="utf-8")
    assert src605.count("add_style_tag(content=_SHEET)") == 1
    assert "_measure as _measure605" in src606
    assert "add_style_tag" not in src606 and "new_context" not in src606


# S144-U-747: the two champ select "?" placeholder modules of S144-U-703 and
# U-705. Both boot-stamp (?theme=) and never swap in-page; each reads through
# its own opener, probed at every colour read.
_QMARK_BENCH = "test_champ_select_bench_empty_icon_s144u703"
_QMARK_TONE = "test_champ_select_question_mark_tone_s144u705"
_MYPICK_RECLASS = ["#view-champ-select .csv-mypick-icon",
                   ["locked", "hovering"], ["empty"]]


def _qmark_run(mock_server, pw_browser, name, case, **opts):
    import importlib

    mod = importlib.import_module(f"tests.snapshot_panels.{name}")
    rec = {"reads": 0, "running": [], "reclass_running": [], "reclassed": 0,
           "dropped": 0, "sleeps": [], "measure": mod._READ, "reclass": None,
           **opts}
    probe = _ProbeBrowser(pw_browser, rec)
    try:
        if name == _QMARK_BENCH:
            # case = the theme (None: the geometry read on the default boot).
            mod._get({}, mock_server, probe, mod._VPS[0], case)
        else:
            mode, theme = case
            rec.setdefault("reclass_sel", _MYPICK_RECLASS)
            mod._render({}, mock_server, probe, mode, theme)
    finally:
        mock_server._store["data"] = {}
    return rec


@pytest.mark.parametrize("theme", [None, *_THEMES], ids=["no-theme", *_THEMES])
def test_bench_question_mark_reads_are_settled(mock_server, pw_browser, theme):
    # test_champ_select_bench_empty_icon_s144u703: one read per boot, the
    # geometry read (no theme) or the contrast read (?theme=).
    rec = _qmark_run(mock_server, pw_browser, _QMARK_BENCH, theme)
    assert rec["reads"] == 1, f"bench/{theme}: the probe saw {rec['reads']} reads"
    assert not rec["running"], (
        f"bench/{theme}: a read would straddle a transition:"
        f" {sorted(set(rec['running']))[:8]}"
    )


@pytest.mark.parametrize("theme", _THEMES)
@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_question_mark_tone_reads_are_settled(mock_server, pw_browser, mode, theme):
    # test_champ_select_question_mark_tone_s144u705: one read per boot,
    # which also turns My Pick into its no-pick box and reads it at once,
    # so the re-class is probed too (the Arena pane has no My Pick).
    from tests.snapshot_panels import test_champ_select_question_mark_tone_s144u705 as m705

    rec = _qmark_run(mock_server, pw_browser, _QMARK_TONE, (mode, theme))
    assert rec["reads"] == 1, f"{mode}/{theme}: the probe saw {rec['reads']} reads"
    assert not rec["running"], (
        f"{mode}/{theme}: a read would straddle a transition:"
        f" {sorted(set(rec['running']))[:8]}"
    )
    assert rec["reclassed"] == (1 if mode in m705._HAS_MYPICK else 0), rec
    assert not rec["reclass_running"], (
        f"{mode}/{theme}: the no-pick re-class would straddle a transition:"
        f" {sorted(set(rec['reclass_running']))[:8]}"
    )


_QMARK_CASES = [
    (_QMARK_BENCH, None), (_QMARK_BENCH, "ember"),
    (_QMARK_TONE, ("sr", "hextech")), (_QMARK_TONE, ("aram", "moonlit")),
    (_QMARK_TONE, ("arena", "arcane")),
]


def _qmark_drop(name):
    import importlib

    mod = importlib.import_module(f"tests.snapshot_panels.{name}")
    if name == _QMARK_BENCH:
        return {"drop_sheet": mod._SHEET}
    return {"drop_init": mod._NO_MOTION}


@pytest.mark.parametrize(("name", "case"), _QMARK_CASES,
                         ids=[f"{n[-7:]}-{c}" for n, c in _QMARK_CASES])
def test_question_mark_sheet_and_sleep_are_belt_and_braces(
        mock_server, pw_browser, name, case):
    # With the opener's sheet dropped AND its fixed sleep skipped, nothing
    # runs at the read nor on the no-pick re-class: neither the sheet nor
    # the sleep is what settles these reads. A new transition on a "?" box
    # or its surfaces fails here; re-audit then.
    rec = _qmark_run(mock_server, pw_browser, name, case, skip_sleep=True,
                     **_qmark_drop(name))
    assert rec["dropped"] == 1, rec
    assert rec["reads"] == 1, rec
    assert not rec["running"], sorted(set(rec["running"]))
    assert not rec["reclass_running"], sorted(set(rec["reclass_running"]))


# An endless animation on the "?" box: the page probe must list it with the
# sheet dropped, and must not with the sheet on (so the drop is real too).
_QMARK_SPIN = ("@keyframes u747spin { from { opacity: 1; } to { opacity: 0.99; } }"
               " %s { animation: u747spin 2s linear infinite; }")


@pytest.mark.parametrize(("name", "case", "box"), [
    (_QMARK_BENCH, "ember", "csv-bench-cell-icon"),
    (_QMARK_TONE, ("aram", "ember"), "csv-mypick-icon"),
], ids=["u703", "u705"])
def test_question_mark_page_probe_sees_an_animation(
        mock_server, pw_browser, name, case, box):
    spin = (_QMARK_SPIN % f".{box}",)
    on = _qmark_run(mock_server, pw_browser, name, case, inject=spin)
    assert on["reads"] == 1 and not on["running"], on["running"]
    off = _qmark_run(mock_server, pw_browser, name, case, inject=spin,
                     **_qmark_drop(name))
    assert off["dropped"] == 1, off
    assert any(r.startswith(box) and r.endswith(":: u747spin")
               for r in off["running"]), off["running"]


def test_question_mark_reclass_probe_sees_a_transition(mock_server, pw_browser):
    # The no-pick re-class probe is not blind: given a colour transition on
    # the no-pick box, it is caught with the _NO_MOTION sheet dropped, and
    # stopped by the sheet when it is on.
    fade = (".csv-mypick-icon.empty { color: rgb(250, 0, 0);"
            " transition: color 2s linear; }",)
    on = _qmark_run(mock_server, pw_browser, _QMARK_TONE, ("sr", "ember"),
                    inject=fade)
    assert on["reclassed"] == 1 and not on["reclass_running"], on
    off = _qmark_run(mock_server, pw_browser, _QMARK_TONE, ("sr", "ember"),
                     inject=fade, **_qmark_drop(_QMARK_TONE))
    assert off["dropped"] == 1 and off["reclassed"] == 1, off
    assert any("csv-mypick-icon" in r and r.endswith(":: color")
               for r in off["reclass_running"]), off["reclass_running"]


def test_question_mark_modules_hold_their_sheets():
    # Belt and braces, still held: the U-703 opener adds its transitions-
    # and animations-off sheet once, the U-705 opener the _NO_MOTION sheet.
    from tests.snapshot_panels import test_champ_select_bench_empty_icon_s144u703 as m703
    from tests.snapshot_panels import test_champ_select_question_mark_tone_s144u705 as m705

    for rule in ("transition: none !important", "animation: none !important"):
        assert rule in m703._SHEET, rule
    src = (_HERE / f"{_QMARK_BENCH}.py").read_text(encoding="utf-8")
    assert src.count("add_style_tag(content=_SHEET)") == 1
    _holds_no_motion(f"{_QMARK_TONE}.py", m705._NO_MOTION)


# S144-U-767: the two focus-ring modules of S144-U-762 (every ui_mock page)
# and S144-U-763 (the in-game overlay). Both boot-stamp (?theme=, or the
# default arcane boot) and never swap in-page, but their one read focuses
# every Tab stop INSIDE the evaluate and reads its ring at once, so the
# probe sweeps the same focus / blur over the same Tab stops first (the
# _RUNNING focus sweep on the booted theme, theme put back after).
_RING_PAGES = "test_focus_visible_every_page_s144u762"
_RING_OVERLAY = "test_overlay_focus_ring_every_control_s144u763"
_RING_FOC = ("a[href],button,input,select,textarea,summary,"
             '[tabindex]:not([tabindex="-1"])')


def _ring_run(mock_server, pw_browser, name, case, **opts):
    import importlib

    mod = importlib.import_module(f"tests.snapshot_panels.{name}")
    rec = {"reads": 0, "running": [], "reclass_running": [], "reclassed": 0,
           "dropped": 0, "sleeps": [], "measure": mod._MEASURE,
           "reclass": None, "swap_n": 0, "swap_running": [], **opts}
    probe = _ProbeBrowser(pw_browser, rec)
    ctx = page = None
    try:
        if name == _RING_PAGES:
            # case = (theme or None for the arcane default boot, query).
            theme, query = case
            if theme:
                query = query.replace("/?", f"/?theme={theme}&", 1)
            ctx, page = mod._open(probe, mock_server, query)
        else:
            theme, family = case
            ctx, page, _errors = mod._open(probe, mock_server, family, theme)
        booted = page.evaluate(_BOOTED)
        rec.setdefault("swap", [_RING_FOC, [booted], True])
        rec["booted"] = booted
        rec["result"] = mod._measure(page)
    finally:
        if page is not None:
            page.close()
        if ctx is not None:
            ctx.close()
        mock_server._store["data"] = {}
    return rec


def _ring_page_cases():
    from tests.snapshot_panels import test_focus_visible_every_page_s144u762 as m762

    return ([(None, q) for _n, q in m762.PAGES]
            + [(t, q) for t, _n, q in m762.THEME_CASES])


def _ring_overlay_cases():
    from tests.snapshot_panels import test_overlay_focus_ring_every_control_s144u763 as m763

    return list(m763.CASES)


def _ring_settled(rec, tag):
    assert rec["reads"] == 1, f"{tag}: the probe saw {rec['reads']} reads"
    assert rec["swap_n"] > 0, f"{tag}: the focus probe matched no Tab stop"
    assert rec["result"]["measured"] >= 1, f"{tag}: the read focused nothing"
    assert not rec["running"], (
        f"{tag}: a read would straddle a transition:"
        f" {sorted(set(rec['running']))[:8]}"
    )
    assert not rec["swap_running"], (
        f"{tag}: a focus inside the read would straddle a transition (keep"
        f" the _NO_MOTION sheet in the opener): {sorted(set(rec['swap_running']))[:8]}"
    )


@pytest.mark.parametrize("case", _ring_page_cases(),
                         ids=lambda c: f"{c[0] or 'arcane'}-{c[1].split('?', 1)[1]}")
def test_focus_ring_page_reads_are_settled(mock_server, pw_browser, case):
    # test_focus_visible_every_page_s144u762: one read per boot (all 28
    # pages on the arcane default, the three theme pages in the other
    # five themes), with every focus inside it probed first.
    rec = _ring_run(mock_server, pw_browser, _RING_PAGES, case)
    assert rec["booted"] == (case[0] or "arcane"), rec["booted"]
    _ring_settled(rec, f"{case[0] or 'arcane'}/{case[1]}")


@pytest.mark.parametrize("case", _ring_overlay_cases(),
                         ids=lambda c: f"{c[0]}-{c[1]}")
def test_overlay_ring_reads_are_settled(mock_server, pw_browser, case):
    # test_overlay_focus_ring_every_control_s144u763: one read per boot (six
    # themes x five families, launcher menu open), every focus probed first.
    rec = _ring_run(mock_server, pw_browser, _RING_OVERLAY, case)
    assert rec["booted"] == case[0], rec["booted"]
    _ring_settled(rec, f"{case[0]}/{case[1]}")


# The four U-762 pages whose Tab stops DO transition on focus, measured with
# the opener's _NO_MOTION sheet dropped (s144 uiux cycle 714, every theme on
# the champ select SR page), and how many rings the module's own read then
# reports under 3:1 because it read the ring mid-transition.
_RING_LOAD_BEARING = [
    ("/?ui_mock=1&mode=sr#champ-select",
     {"button#csv-lock-btn.csv-lock-btn :: box-shadow"}, 1),
    ("/?ui_mock=1&mode=aram#champ-select",
     {"button#csv-lock-btn.csv-lock-btn :: box-shadow",
      "div.csv-bench-cell.is-clickable :: box-shadow"}, 10),
    ("/?ui_mock=1#user-builds",
     {"input#ub-champion-input :: box-shadow",
      "input#ub-champion-input :: border-top-color"}, 1),
    ("/?ui_mock=1#historical-pgr",
     {"button#hpgr-back.hpgr-back :: background-color",
      "button#hpgr-back.hpgr-back :: border-top-color"}, 0),
]


def _ring_drop(name):
    import importlib

    mod = importlib.import_module(f"tests.snapshot_panels.{name}")
    return {"drop_sheet": mod._NO_MOTION}


@pytest.mark.parametrize(("query", "want", "faint"), _RING_LOAD_BEARING,
                         ids=[q.split("?", 1)[1] for q, _w, _f in _RING_LOAD_BEARING])
def test_focus_ring_page_sheet_is_load_bearing(
        mock_server, pw_browser, query, want, faint):
    # With the U-762 opener's sheet dropped, these Tab stops transition on
    # focus and the read lands mid-transition: the sheet is the fix, not
    # belt and braces. This is also the focus probe's not-blind control.
    rec = _ring_run(mock_server, pw_browser, _RING_PAGES, (None, query),
                    **_ring_drop(_RING_PAGES))
    assert rec["dropped"] == 1, rec
    assert not rec["running"], sorted(set(rec["running"]))
    seen = {r.split(": ", 1)[1] for r in rec["swap_running"]}
    assert want <= seen, f"{query}: the focus probe missed {sorted(want - seen)}"
    assert len(rec["result"]["faint"]) == faint, rec["result"]["faint"]


@pytest.mark.parametrize("query", [q for q, _w, _f in _RING_LOAD_BEARING]
                         + ["/?ui_mock=1#home"],
                         ids=lambda q: q.split("?", 1)[1])
def test_focus_ring_page_sleep_settles_nothing(mock_server, pw_browser, query):
    # The U-762 opener's 1200 ms sleep is a content wait for the ui_mock
    # fetches, not a settle: with the sheet on and the sleep skipped,
    # nothing runs at the read nor on any focus inside it.
    rec = _ring_run(mock_server, pw_browser, _RING_PAGES, (None, query),
                    skip_sleep=True)
    assert rec["sleeps"] == [1200], rec["sleeps"]
    _ring_settled(rec, query)


@pytest.mark.parametrize("family", ["sr", "aram", "arena", "mayhem", "tft"])
def test_overlay_ring_sheet_is_belt_and_braces(mock_server, pw_browser, family):
    # With the U-763 opener's sheet dropped nothing runs at the read nor on
    # any focus inside it (all 30 theme x family loads measured, s144 uiux
    # cycle 714): the sheet is belt and braces there. A new focus
    # transition on an overlay control fails here; re-audit then.
    rec = _ring_run(mock_server, pw_browser, _RING_OVERLAY, ("ember", family),
                    **_ring_drop(_RING_OVERLAY))
    assert rec["dropped"] == 1, rec
    _ring_settled(rec, f"ember/{family}")


def test_overlay_ring_focus_probe_sees_a_transition(mock_server, pw_browser):
    # The focus probe is not blind on the overlay: given a box-shadow
    # transition on the launcher menu rows, it is caught on their focus.
    rec = _ring_run(
        mock_server, pw_browser, _RING_OVERLAY, ("arcane", "sr"),
        inject=("#ovx-launcher-menu .ovx-menu-row"
                " { transition: box-shadow 2s linear !important; }",),
        **_ring_drop(_RING_OVERLAY))
    assert rec["dropped"] == 1, rec
    assert any("ovx-menu-row" in r and r.endswith(":: box-shadow")
               for r in rec["swap_running"]), sorted(set(rec["swap_running"]))[:8]


def test_focus_ring_modules_hold_their_sheet():
    # Both openers add their transitions- and animations-off sheet once,
    # before the read (load-bearing on U-762, belt and braces on U-763).
    import importlib

    for name in (_RING_PAGES, _RING_OVERLAY):
        mod = importlib.import_module(f"tests.snapshot_panels.{name}")
        for rule in ("transition:none!important", "animation:none!important"):
            assert rule in mod._NO_MOTION, (name, rule)
        src = (_HERE / f"{name}.py").read_text(encoding="utf-8")
        assert src.count("page.add_style_tag(content=_NO_MOTION)") == 1, name
        assert src.index("add_style_tag(content=_NO_MOTION)") < src.index(
            "def _measure("), name


def test_top8_chevron_ring_reads_are_settled(mock_server, pw_browser):
    # S144-U-881: one page, data-theme flipped in-page, each chevron focused.
    from tests.snapshot_panels import (
        test_lobby_top8_reorder_focus_ring_s144u881 as m881,
    )

    ctx, page, _errors = m881._open(pw_browser, mock_server, (1920, 920))
    try:
        _check(page, m881._SEL, True, "top 8 chevrons")
    finally:
        _close(ctx, page)


def test_replay_scoreboard_ring_reads_are_settled(mock_server, pw_browser):
    # S144-U-880: data-theme flipped in-page, then the box is tabbed to. The
    # module adds its sheet after the flip; nothing runs even without it.
    from tests.snapshot_panels import (
        test_replay_grid_scroll_stop_named_s144u880 as m880,
    )

    ctx, page, _errors = m880._new_page(pw_browser, mock_server, (923, 1280))
    try:
        m880._load_first_match(page, mock_server)
        _check(page, ".replay-grid-wrap", True, "replay scoreboard box")
    finally:
        _close(ctx, page)


# S144-U-972: the Lobby copy buttons of S144-U-955. Boot-stamped (?theme=,
# or no theme for the --bad vs --good read), never swaps in-page; each read
# clicks a copy button under a refused clipboard write and reads its failed
# ink, border and surface. The buttons fade color / border / background
# over 0.12s, so the opener's sheet is what makes the read settled.
_COPY = "test_lobby_copy_buttons_tell_the_truth_s144u955"


def _copy_mod():
    import importlib

    return importlib.import_module(f"tests.snapshot_panels.{_COPY}")


def _copy_failed_reads(page, m955):
    # Each colour read of the module: click, wait for the failed mark, then
    # list what runs page-wide and what the failed re-class itself starts.
    out = []
    for sel in (m955._PARTY_MAINS, m955._PARTY_USER):
        page.click(sel)
        m955._wait_failed(page, sel)
        out.extend(f"{sel} at read: {r}" for r in page.evaluate(_RUNNING_PAGE))
        got = page.evaluate(_RECLASS_SEL_RUNNING,
                            [sel, ["is-copy-failed"], []])
        assert got["n"] == 1, f"{sel} matched nothing"
        out.extend(got["running"])
    return out


@pytest.mark.parametrize("theme", [None, *_THEMES], ids=["no-theme", *_THEMES])
def test_copy_failed_mark_reads_are_settled(mock_server, pw_browser, theme):
    m955 = _copy_mod()
    ctx, page, _errors = m955._open(pw_browser, mock_server, "reject", theme)
    try:
        running = _copy_failed_reads(page, m955)
        assert not running, (
            f"{theme}: a copy-failed colour read would straddle a "
            f"transition (the opener's sheet): {running[:6]}")
    finally:
        _close(ctx, page)


def test_copy_failed_probe_sees_the_fade_without_the_sheet(mock_server, pw_browser):
    # Positive control: with the opener's sheet dropped the same probe sees
    # the 0.12s colour fade, so an empty list above is the sheet's doing.
    m955 = _copy_mod()
    ctx, page, _errors = m955._open(pw_browser, mock_server, "reject", None)
    try:
        assert page.evaluate(_DROP_NO_MOTION) == 1
        running = _copy_failed_reads(page, m955)
        assert any(r.endswith(":: color") for r in running), running
    finally:
        _close(ctx, page)


def test_copy_module_holds_its_sheet_and_no_sleep():
    # The opener adds the sheet once, before any test reads; the two colour
    # reads wait for the failed class, never a fixed sleep.
    import inspect

    m955 = _copy_mod()
    for rule in ("transition: none !important", "animation: none !important"):
        assert rule in m955._NO_MOTION, rule
    src = inspect.getsource(m955._open)
    assert src.count("page.add_style_tag(content=_NO_MOTION)") == 1, src
    for fn in (m955.test_the_failed_mark_reads_unlike_the_copied_one,
               m955.test_the_failed_mark_reads_3_to_1_on_its_surface):
        body = inspect.getsource(fn)
        assert "wait_for_timeout" not in body, fn.__name__
        assert "_wait_failed(page" in body, fn.__name__


def _screen_read_run(mock_server, pw_browser, theme, **opts):
    from tests.snapshot_panels import (
        test_screen_read_active_match_mount_s144q517 as m517,
    )

    rec = {"reads": 0, "running": [], "reclass": None, "measure": None,
           "dropped": 0, "drop_sheet": m517._STILL, **opts}
    with m517._Page(mock_server, _ProbeBrowser(pw_browser, rec),
                    doc=m517._doc("ok", m517._NOTE),
                    query=f"?theme={theme}") as p:
        p.wait_pill("is-ok")
        got = p.page.evaluate(
            _RECLASS_RUNNING,
            [["rn-sr-pill", ["is-pending", "is-ok", "is-error"]]])
    assert rec["dropped"] == rec["reads"] == got["n"] == 1, (rec, got)
    return rec["running"] + got["running"]


@pytest.mark.parametrize("theme", _THEMES)
def test_screen_read_button_and_pill_reads_are_settled(
        mock_server, pw_browser, theme):
    # S144-Q-517, with its sheet dropped: the sheet is belt and braces, so a
    # new transition on the button or the pill fails here; re-audit then.
    assert _screen_read_run(mock_server, pw_browser, theme) == []


def test_screen_read_probe_sees_a_transition(mock_server, pw_browser):
    # Not blind: given a colour transition on the pill, the re-class shows it.
    running = _screen_read_run(
        mock_server, pw_browser, "hextech",
        inject=("#rn-sr-pill { transition: color 2s linear !important; }",))
    assert any("rn-sr-pill" in r and r.endswith(":: color")
               for r in running), running
