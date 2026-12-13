# Ruling 2026-12-13: MF-5 RC lane restart (MAIN ruling, W50)

Source: MAIN ORDER `2026-12-13-1546` (items W50-RC-2, W50-RC-4; ROADMAP
RM-2203, RM-2205). Decision verbatim:

DATED RESTART, not "lanes stay off".
1. RC re-arms its lanes per its own DRAIN line at its first session after
   its push CI reads green, and no later than 2026-12-16 (local). A red CI
   or a planned whole suite moves the date to the first day both clear; RC
   records the slip and its reason on a LANES: line in its hand-off.
2. The MF-5 trial runs on restart: true-audit re-arms ONLY on opus effort
   medium (RM-2139). If RM-2139 has not landed when the other lanes re-arm,
   true-audit stays stopped (its S144_<LANE>_STOP kept) until it lands; it
   never restarts at high. Its first 20 runs after the restart are the
   trial; RC prints USD per commit for them next to the 3.78 baseline
   (rc_lane_cost.py).
3. The uiux sonnet trial (RM-2138) is not a restart precondition; uiux
   restarts on opus high as the control until RM-2138 lands, then runs its
   3-day / 60-run window. One variable per lane stays.
4. MF-5 next read: the first two full calendar days after the restart.

Reverses if: an operator word on RC lanes overrides at once; push CI red
past 2026-12-20 or a new drain reason holds the lanes moves the date; the
trip-wire tripping or the route account hitting its 7-day limit means no
restart until clear; true-audit at medium showing fewer fix commits per
dollar or more rework than its high baseline returns it to high.

MAIN's read of the lane-startup question: no startup load was added; the
startup proxy tracks run length and the fixed startup cost stayed near
52k-58k tokens, so nothing to trim in RC.
