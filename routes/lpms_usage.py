"""
routes/lpms_usage.py -- Practice: AI usage visibility (3 levels) + credit balance.

Read-only, Senior-gated (perm="manage_team") endpoints on the Practice blueprint
(/api/practice). They aggregate the existing per-call metering (`ai_events`) over
the firm/team/member org model, and surface the firm's AI credit balance.

METADATA ONLY -- token counts, estimated cost, call counts. Never prompt/response
text or document content (same contract as utils/ai_events.py).

See docs/AI_USAGE_AND_CREDITS.md for the design and the hierarchy mapping.
"""
from flask import jsonify, request

from utils import ai_usage, ai_credits


def _days():
    try:
        d = int(request.args.get("days", 30))
    except (TypeError, ValueError):
        d = 30
    return max(1, min(d, 365))


def register(env):
    @env.api("/usage/org", perm="manage_team")
    def usage_org():
        """Whole-firm AI usage: totals, by model, by day over a rolling window."""
        return jsonify(ai_usage.org_usage(env.conn(), env.m["firm_id"], _days()))

    @env.api("/usage/teams", perm="manage_team")
    def usage_teams():
        """AI usage grouped by the teams this firm's members belong to."""
        return jsonify(ai_usage.team_usage(env.conn(), env.m["firm_id"], _days()))

    @env.api("/usage/members", perm="manage_team")
    def usage_members():
        """AI usage per active member of the firm (zero-filled)."""
        return jsonify(ai_usage.member_usage(env.conn(), env.m["firm_id"], _days()))

    @env.api("/usage/credits", perm="manage_team")
    def usage_credits():
        """Firm AI credit allocation / consumed / balance. Seeds the one-time
        free-trial allocation lazily, so the write runs inside a transaction."""
        if not ai_credits.enabled():
            return jsonify({
                "firm_id": env.m["firm_id"],
                "enabled": False,
                "allocation": 0, "consumed": 0, "balance": 0,
                "free_trial": True, "enforcing": False,
            })
        with env.tx() as c:
            data = ai_credits.balance(c, env.m["firm_id"])
        data["enabled"] = True
        return jsonify(data)
