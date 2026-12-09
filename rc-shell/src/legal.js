// rc-shell/src/legal.js
//
// RM-2165: the Riot Games legal disclaimer for the shell. Riot's developer
// policy (https://developer.riotgames.com/policies/general) requires it "in a
// location that is readily visible to players"; the text is verbatim from
// docs/AMBERSTONE_PUBLIC_APP.md section 5 and is pinned there, and to every
// other surface (dashboard, starting page, site, rc-gep), by
// tests/test_riot_disclaimer_surfaces_rm2165.py. Pure: no electron, so
// test/legal.test.js loads it directly. ASCII only.

"use strict";

const RIOT_DISCLAIMER =
  "Amberstone isn't endorsed by Riot Games and doesn't reflect the views or " +
  "opinions of Riot Games or anyone officially involved in producing or " +
  "managing Riot Games properties. Riot Games, and all associated properties " +
  "are trademarks or registered trademarks of Riot Games, Inc.";

// Options for dialog.showMessageBox behind the "About Amberstone" menu item.
function aboutDialogOptions(version) {
  const v = typeof version === "string" ? version.trim() : "";
  return {
    type: "info",
    title: "About Amberstone",
    message: v ? "Amberstone Shell " + v : "Amberstone Shell",
    detail: RIOT_DISCLAIMER,
    buttons: ["OK"],
    noLink: true,
  };
}

module.exports = { RIOT_DISCLAIMER, aboutDialogOptions };
