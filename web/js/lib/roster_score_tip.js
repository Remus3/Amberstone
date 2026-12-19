// web/js/lib/roster_score_tip.js
//
// S144-U-1078: the words on a Team Comp score cell, shared by the Post Game
// Review (panels/last_match.js) and its archive view
// (panels/historical_pgr.js). The "#2" in the cell is counted inside one
// list: the player's team, or the list of everyone else. The tooltip called
// it a "Lobby rank", so one game held two players at "Lobby rank" #2.
//
// cell:  {badge: "MVP" | "SVP" | "", rank, score}
// group: {size, arena, others, place, teams}
//   size   players the rank was counted over
//   arena  the list is an Arena team (others false) or every other Arena
//          team together (others true)
//   place  where the player's Arena team came, 0 when not sent, of `teams`
//
// Returns plain words and numbers, safe inside a quoted attribute.
export function rosterScoreTip(cell, group) {
  const c = cell || {};
  const g = group || {};
  const score = `${(typeof c.score === "number" ? c.score : 0).toFixed(1)}/100`;
  const where = g.others ? "across the other teams" : "on this team";
  if (c.badge !== "MVP" && c.badge !== "SVP") {
    const tail = `overall score ${score} - blend of KDA, damage, gold, CS, vision, tanked`;
    if (!(c.rank > 0)) return `O${tail.slice(1)}`;
    return `Rank ${Number(c.rank)} of ${Number(g.size) || 0} ${where}, by ${tail}`;
  }
  let best = c.badge === "MVP" ? "best on the winning side" : "best on the losing side";
  if (g.arena) {
    // Arena has no one winning side: say where the player's team came.
    best = `best ${where}`;
    if (g.place > 0) {
      best += `${g.others ? ", from the team that" : ", which"} came ` +
        `#${Number(g.place)} of ${Number(g.teams) || 0}`;
    }
  }
  return `${c.badge} - ${best} (overall score ${score})`;
}
