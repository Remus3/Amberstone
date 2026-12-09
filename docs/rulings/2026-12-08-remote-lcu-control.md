# Ruling 2026-12-08: remote LCU control (Overwolf notice 2026-12-03)

Policy (verbatim): "Riot Games does not allow tools or
features that let players accept queues and operate champ select on mobile."

R0 Operator order (chat, 2026-12-08): "remove tailscale as a thing".
RC is single-machine. The dashboard binds 127.0.0.1 in every profile,
with no env override. RC_DASH_BIND, RC_DASH_CONTROL_NETS, TAILNET_NETS
and the "::" default are removed. control_peer_allowed admits only
loopback or peer == local. No tunnel or proxy sits in front of :8888.
Not adjudicated. Reverses if: the operator re-orders remote access.

R1 Distribution (DISTRIBUTION_BUILD marker, core/distribution.py),
adjudicated:
- /api/lcu-cmd returns 403 for every verb; POST /api/lcu/auto-accept
  returns 403; GET returns enabled false.
- auto_accept_pref.is_enabled() returns False and set_enabled() is refused.
- lcu_agent execute_command refuses writes; auto_features is off.
Alternative considered: rely on loopback alone. Rejected because a
tunnel looks like loopback.
Reverses if: Riot or Overwolf approves desktop LCU writes in writing.

R3 Auto-accept on the PC is not covered by the policy. Frozen files
are unchanged. Default is off (core/auto_accept_pref.py:67).
Reverses if: a policy text names desktop auto-accept.

R4 No DevRel notice. R1 ships before any bundle is published or
submitted to QA. Reverses if: DevRel asks, or a bundle with these
verbs is found already published.
