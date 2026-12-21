// The view router as it was before RM-2238: _viewAutoDerive, _viewIsUrgent and
// _viewResolveAndApply cut verbatim out of web/js/main.js at 49b40ca423, the parent
// of the RM-2238 fix. tests/test_tft_view_phase_rm2238.py compares the current page
// code with it, so a mode the fix must not touch cannot move unseen. A frozen
// record: never edited to follow main.js. Read as text by that test, never served.
function _viewAutoDerive(lcu, mode) {
    const phase = lcu && lcu.phase;
    // item 281: is a real game live? Cross-mode signal = liveclient
    // non-empty. Mirrors the `live` param in dashboard/view_router_state.py.
    // Guards a stale in-game mode flag (e.g. health.aram_mode left true while
    // sitting in an ARAM lobby) from promoting a phantom active-match that
    // renders an old coach payload as a live 14:54 match. An explicit
    // GameStart/InProgress phase is itself a live signal (game may be loading
    // before LiveClient answers), so those paths are not gated on `live`.
    const _lcLive = (state.latest && state.latest.liveclient) || null;
    const live = !!(_lcLive && Object.keys(_lcLive).length);
    // Hoisted above the sticky block (was declared just before its first
    // read, further down) so the null-phase sticky arm can use it. Mirrors
    // IN_GAME_MODES in dashboard/view_router_state.py.
    const inGame = ["sr", "aram", "arena", "brawl", "tft"].includes(mode);
    // s171 post-CS sticky guard: once we've entered ChampSelect, the
    // dashboard should never drop back to home/lobby until the game has
    // cleanly resolved. LCU briefly emits phase=null or stale phase=Lobby
    // during the CS->GameStart->InProgress flip; track the highest
    // game-state we've observed so transient blips don't flush the view.
    //
    // s209: dropped the "game-start" sticky tier - loading view retired,
    // GameStart is treated as in-progress (advances sticky directly).
    // CS->null inference now advances to "in-progress" so the gap renders
    // active-match instead of the now-deleted loading screen.
    if (phase === "ChampSelect")                _VIEW.gameStarted = "champ-select";
    else if (phase === "GameStart")             _VIEW.gameStarted = "in-progress";
    else if (phase === "InProgress")            _VIEW.gameStarted = "in-progress";
    else if (phase === "EndOfGame" || phase === "PreEndOfGame"
            || phase === "WaitingForStats" || phase === "TerminatedInError"
            || phase === "Lobby" || phase === "Matchmaking"
            || phase === "ReadyCheck" || phase === "None") {
      // Only clear the sticky guard on a STABLE post-game phase. Treat
      // Lobby/Matchmaking/ReadyCheck/None as "post-game" when the prior
      // session-state was in-progress.
      if (_VIEW.gameStarted === "in-progress"
          && (phase === "EndOfGame" || phase === "PreEndOfGame"
              || phase === "WaitingForStats" || phase === "TerminatedInError"
              || phase === "Lobby")) {
        _VIEW.gameStarted = null;
        // PGR (last-match view) otherwise only refetches on view-navigation
        // (applyView L615 is its sole caller). If the operator sat on the
        // PGR page through the game it kept showing the prior match. Re-fire
        // the fetch once on this game-end edge (fires exactly once: the
        // sticky is now null) + one delayed retry to cover the LCU
        // end-of-game ingest lag, so the just-played match surfaces without
        // a manual reload. Guarded on still being on the last-match view.
        // Auto-show the Post Game Review on game-end: set the last-match view
        // as a manual selection so the just-played review surfaces without a
        // click, even when the operator was on active-match through the game.
        // Safe from a view-fight: post-game auto-derive is the non-urgent
        // "home" (mode=client/!live), so a later manual "home" is NOT force-
        // cleared by the _midFlight stale-manual guard; the next game's
        // champ-select (urgent) auto-clears this stale last-match manual and
        // advances normally. One delayed retry covers the LCU end-of-game
        // ingest lag so the just-played match surfaces without a reload.
        try { _viewSaveManual("last-match"); } catch (_) {}
        try { fetchAndRenderLastMatch(); } catch (_) {}
        try {
          setTimeout(function () {
            if (_VIEW.current === "last-match") fetchAndRenderLastMatch();
          }, 10000);
        } catch (_) {}
      }
      // s171.8: dodge handling - ChampSelect -> Lobby/Matchmaking/etc.
      // means user backed out before game start. Clear the sticky guard
      // so the auto-derive doesn't keep them on the now-stale CS view.
      else if (_VIEW.gameStarted === "champ-select"
               && (phase === "Lobby" || phase === "Matchmaking"
                   || phase === "ReadyCheck" || phase === "None")) {
        _VIEW.gameStarted = null;
      }
    }
    // s209: ChampSelect ended but phase isn't a stable state - must be
    // the gap between CS ending and InProgress firing. Advance sticky
    // straight to "in-progress" so the gap renders active-match (the
    // loading view used to live here pre-s209). Gated on `live`: lcu.phase
    // is a polled/relayed value that blips null on any agent/relay/poll
    // failure, which happens frequently DURING champ select - without the
    // gate a single blip flipped the view to the in-game page (active-match)
    // ~half the time and could stick there. A genuine CS->game flip is still
    // caught by the ungated GameStart/InProgress arms below, so this loses no
    // real promotion.
    else if (_VIEW.gameStarted === "champ-select" && !phase && live) {
      _VIEW.gameStarted = "in-progress";
    }
    // 2026-07-20: the item-281 null-phase in-game promotion below (which
    // returns "active-match" off `!phase && inGame && live`) has to ARM the
    // sticky too, not just render. Without this, a page session that never
    // observed an explicit ChampSelect/GameStart/InProgress phase runs the
    // whole game with gameStarted === null, so the post-game arm above is
    // skipped and the operator lands on home instead of the Post Game
    // Review. That is the common case, not a blip: tools/lcu_agent.py
    // capture_state finishes 8-11s behind in-game (LCU calls run slow under
    // League CPU pressure) while dashboard/_liveclient.lcu_summary drops any
    // snapshot older than 5s and returns {}, so /api/state.lcu carries no
    // `phase` for much of a live game - and any mid-game reload (ADR-008
    // asset-hash auto-reload) or tab opened mid-game starts from null.
    // Same gate the derivation already trusts: a real live game (liveclient
    // non-empty) in a real in-game mode.
    else if (!phase && live && inGame) {
      _VIEW.gameStarted = "in-progress";
    }
    // s209: GameStart routes directly to active-match. The loading
    // view was retired (games load too fast for it to be useful);
    // active-match panels render their own "waiting for liveclient"
    // empty state until data arrives.
    if (phase === "GameStart" && activeMatchEnabled()) return "active-match";
    // s159: Active Match is mid-game-only. s171.2: tightened gate -
    // require LCU phase=InProgress explicitly. Previously fell back to
    // the legacy `state.mode in {sr,aram,arena,brawl,tft}` heuristic,
    // but that mode_key sticks at "sr" through ChampSelect for the
    // next game, which wrongly promoted active-match (with stale
    // coach data from the previous game) during champ-select.
    // The mode-key fallback now only fires when LCU phase is unknown
    // (empty/null) - i.e. the LCU agent isn't reporting - AND mode
    // says in-game, which is the rare crash-recovery path.
    if (activeMatchEnabled() && phase === "InProgress") {
      return "active-match";
    }
    // item 281: require a live game for the null-phase in-game promotion.
    if (activeMatchEnabled() && !phase && inGame && live) {
      return "active-match";
    }
    // s164: ChampSelect routes to the dedicated full-page view.
    if (phase === "ChampSelect") return "champ-select";
    if (phase === "InProgress") return "last-match";  // panels are in-game in game mode
    // s209 sticky guard: in-progress sticky carries through transient
    // null/Lobby blips so the view doesn't flush mid-game.
    if (_VIEW.gameStarted === "in-progress") {
      return activeMatchEnabled() ? "active-match" : "last-match";
    }
    if (_VIEW.gameStarted === "champ-select") return "champ-select";
    if (phase === "Lobby" || phase === "Matchmaking" || phase === "ReadyCheck") return "lobby";
    // item 281: no live game + a stale in-game mode flag falls back to home,
    // not the in-game last-match grid (mirror: `or not live` in the Python).
    if (mode === "client" || mode === "lobby" || !mode || !live) return "home";
    return "last-match";  // in-game default -> main panels
  }
  // Should we auto-promote past a manual selection? Only for urgent
  // game-state events where missing the actual view is harmful.
function _viewIsUrgent(targetView) {
    return targetView === "lobby"   // pre-queue lobby
        || targetView === "champ-select"  // s164: full-page CS
        || targetView === "active-match"  // s209: in-game (was loading->active)
        || targetView === "last-match";  // game InProgress fallback
  }
function _viewResolveAndApply(latestLcu) {
    // HZ-D1 overlay shell: the in-game overlay window always pins the
    // active-match surface. Hash / manual sticky / auto derivation are
    // all bypassed - the overlay has no nav chrome, so any other view
    // would strand the HUD on a surface overlay.css hides anyway.
    if (document.body.dataset.shell === "overlay") {
      applyView("active-match");
      return;
    }
    const lcu = latestLcu || (state.latest && state.latest.lcu) || {};
    const auto = _viewAutoDerive(lcu, state.mode);
    const hashView = _viewFromHash();
    let manual = hashView || _VIEW.manual;
    // s209: auto-clear a stale manual game-state selection whenever the
    // auto-derived view is ALSO a game-state surface (lobby / champ-select
    // / active-match / last-match). Pre-s209 only the in-game surfaces
    // triggered the clear, which left operators stuck on a stale "lobby"
    // manual when phase advanced to ChampSelect - they saw the SWITCH
    // banner instead of the actual CS page. hashView (?#lobby etc) wins
    // since it's URL-level.
    //
    // Sticky-allowed during in-game: session / history / replay /
    // user-builds / settings / dev. The operator may intentionally
    // pull these up mid-game to check past stats or tweak settings;
    // those aren't in _staleManual so they stay sticky.
    const _midFlight = (auto === "lobby"
                      || auto === "champ-select"
                      || auto === "active-match"
                      || auto === "last-match");
    const _staleManual = (manual === "home" || manual === "lobby"
                       || manual === "champ-select"
                       || manual === "active-match"
                       || manual === "last-match");
    // A hash pointing at a *game-state* surface (e.g. #lobby set by the
    // Home Find-Match route at the lcuCmd callsite, or a menu-nav to
    // lobby) is itself stale once the live game advances to a DIFFERENT
    // game-state surface. The s209 stale-manual clear used to bail
    // whenever ANY hash was present (`!hashView`), which froze the
    // operator on #lobby through the whole lobby->champ-select->active-
    // match flow - the urgent-promote banner showed but it never auto-
    // switched. Treat a stale game-state hash like a stale manual: clear
    // it AND the URL hash so the flow auto-advances. Non-game-state
    // hashes (#settings/#history/#replay/#session/#user-builds) stay
    // sticky exactly as before - the operator pulled those up on purpose.
    const _hashIsStaleGameState = !!hashView && hashView !== auto
                      && (hashView === "home" || hashView === "lobby"
                          || hashView === "champ-select"
                          || hashView === "active-match"
                          || hashView === "last-match");
    if (_midFlight && _staleManual && (!hashView || _hashIsStaleGameState)) {
      _viewSaveManual(null);
      if (_hashIsStaleGameState) { try { location.hash = ""; } catch (_) {} }
      _VIEW.bannerDismissed = null;
      manual = null;
    }
    if (manual) {
      // Manual sticky - apply it
      applyView(manual);
      // Banner if auto wants to promote to an urgent target we're not on
      if (_viewIsUrgent(auto) && auto !== manual && auto !== _VIEW.bannerDismissed) {
        let urgentLead = "Game in progress";
        if (auto === "lobby" || auto === "champ-select") urgentLead = "Champ Select active";
        _viewBannerShow(auto,
          urgentLead + " - switch to " + (VIEW_LABELS[auto] || auto) + "?");
      } else {
        _viewBannerHide();
      }
    } else {
      _VIEW.bannerDismissed = null;
      applyView(auto);
      _viewBannerHide();
    }
  }
