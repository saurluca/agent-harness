"""Actor: executes ONLY actions a human approved, via the proxy, citing the decision id."""
from __future__ import annotations

from ..contracts import Role
from .base import AgentContext, call_tool


def run(ctx: AgentContext) -> dict:
    """ctx.state['approved_actions'] = [{"action", "args", "decision_id", ...}]"""
    done = []
    for a in ctx.state.get("approved_actions", []):
        if not a.get("decision_id"):
            ctx.emit("agent.message", f"Action {a.get('action')} skipped: no approval on record.",
                     {"action": a}, role=Role.actor)
            continue
        args = {"action": a.get("action"), "args": a.get("args") or {},
                "decision_id": a["decision_id"]}
        res = call_tool(ctx, Role.actor, "execute_action", args)
        ok = bool(res.get("ok")) and not res.get("blocked")
        summary = (f"Action \"{a.get('action')}\" executed after your approval."
                   if ok else f"Action \"{a.get('action')}\" was NOT executed: "
                              f"{res.get('reason') or 'unknown error'}")
        # the proxy itself logs `action.executed` / `tool.blocked`; this is the actor's report
        ctx.emit("agent.message", summary,
                 {"action": a.get("action"), "args": a.get("args"), "decision_id": a["decision_id"],
                  "ok": ok, "blocked": res.get("blocked"), "reason": res.get("reason"),
                  "content": res.get("content")}, role=Role.actor)
        done.append({"action": a.get("action"), "decision_id": a["decision_id"], "ok": ok,
                     "reason": res.get("reason")})
    return {"executed": done}
