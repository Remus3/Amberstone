// web/js/lib/local_cell.js
//
// The operator's own champ-select cell, resolved in ONE place (S144-T-1714).
//
// The server shape (lcu/snapshot_shape.py) carries LCU localPlayerCellId as
// cs.local_cell and emits -1 as its "no local cell" sentinel when the field is
// absent or mistyped; S144-T-1712 stopped the server from matching that
// sentinel against a cell -1 row. The browser read the same field with a bare
// `p.cellId === cs.local_cell`, so a -1 sentinel still adopted a cell -1 row
// as the operator (its assignedPosition became the role chip, its spells the
// cleanse advisory, and the DS matchup headline its lane), and an absent
// local_cell matched a row with no cellId at all.
//
// A real LCU cell id is a non-negative integer. Anything else - -1, null,
// undefined, a string, a boolean, a fraction - names no cell and matches NO
// row. ASCII only.

// The local cell id when it names a real cell, else null.
export function localCellId(cs) {
  const id = cs ? cs.local_cell : undefined;
  return (Number.isInteger(id) && id >= 0) ? id : null;
}

// The cs.my_team row of the operator's own cell, or null when local_cell
// names no real cell or no row carries it.
export function findLocalCell(cs) {
  const id = localCellId(cs);
  if (id === null) return null;
  const team = Array.isArray(cs.my_team) ? cs.my_team : [];
  return team.find((p) => p && typeof p === "object" && p.cellId === id) || null;
}
