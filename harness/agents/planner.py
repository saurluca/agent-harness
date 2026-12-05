"""Planner: a short, checkable plan built from the confirmed task and user decisions."""
from __future__ import annotations

from ..contracts import Role
from .base import AgentContext, as_list, dumps, run_tool_loop, system_prompt

ROLE_TEXT = """You are the PLANNER. Produce a short plan (max ~6 steps) for answering the confirmed task.
- Look at the available data (list_tables, describe_table) and knowledge (knowledge_search) first.
- The user's DECISIONS are binding: the plan must use exactly the definitions/sources the user chose.
- Name the tables / knowledge entries you will use and which checks should verify the result
  (e.g. recompute key numbers independently, data quality, rule compliance).
- Plan to make data quality issues visible (duplicates, missing values, inconsistent spellings,
  mixed formats) and handle them explicitly.
Return JSON: {"steps": [{"goal": str, "tool": str, "why": str}], "sources": [str],
"checks_to_run": [str]}"""


def run(ctx: AgentContext) -> dict:
    s = ctx.state
    user_msg = dumps({"question": ctx.question,
                      "confirmed_interpretation": s.get("interpretation", ctx.question),
                      "assumptions": s.get("assumptions", []),
                      "user_decisions": s.get("decisions", []),
                      "relevant_knowledge_ids": s.get("relevant_knowledge_ids", []),
                      "configured_checks": ctx.cfg.checks})
    out = run_tool_loop(ctx, Role.planner, system_prompt(ROLE_TEXT, ctx.cfg), user_msg)
    plan = {"steps": [st for st in as_list(out.get("steps")) if isinstance(st, dict)],
            "sources": [str(x) for x in as_list(out.get("sources"))],
            "checks_to_run": [str(x) for x in as_list(out.get("checks_to_run"))]}
    ctx.emit("agent.message", f"Planner: {len(plan['steps'])}-step plan using "
             f"{', '.join(plan['sources']) or 'no named sources'}.", plan, role=Role.planner)
    return plan
