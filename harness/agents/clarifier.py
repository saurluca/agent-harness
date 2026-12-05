"""Clarifier: understands the question, finds relevant knowledge and contradictions.

Deterministic part: every knowledge conflict (from the hub) that is relevant to the
question and not yet decided by this user becomes a `conflict` decision request.
The user - not the model - resolves contradictions. Additionally there is always a
`clarify` decision that confirms the interpretation and assumptions.
"""
from __future__ import annotations

import re
import uuid

from ..contracts import (Conflict, DecisionKind, DecisionRequest, KnowledgeEntry, Role, Scope,
                         ScopeSpec)
from ..llm import extract_json
from .base import AgentContext, as_list, dumps, run_tool_loop, system_prompt

SCOPE_TEXT = """You are the CLARIFIER. Before any data is touched, pick the ONE data scope that fits
the user's request. A scope is a hard limit: the agents can only read the tables of that scope.
If the request clearly fits none or several scopes equally, answer null - the user will choose.
Return JSON: {"scope_id": str | null, "why": str}"""

ROLE_TEXT = """You are the CLARIFIER. Understand what the business user is asking before any work starts.
1. Search the knowledge hub (knowledge_search; knowledge_conflicts) for definitions, rules and
   terms the question depends on.
2. Restate the task precisely (interpretation) and list the assumptions you make.
3. List ambiguities: things that could be understood in more than one way.
4. From the list of KNOWN CONFLICTS given to you, select the ids of those that matter for
   answering this question (relevant_conflict_ids). Do NOT resolve them yourself - the user decides.
Return JSON: {"interpretation": str, "assumptions": [str], "ambiguities": [{"topic": str,
"options": [str], "sources": [str]}], "relevant_knowledge_ids": [str], "relevant_conflict_ids": [str]}"""

_STOP = {"the", "and", "for", "with", "what", "which", "how", "are", "was", "were", "per", "von",
         "der", "die", "das", "und", "mit", "wie", "was", "ist", "sind", "den", "dem", "des",
         "ein", "eine", "from", "this", "that", "all", "les", "des", "est", "pour"}


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-zA-ZÀ-ÿ0-9]{3,}", (text or "").lower()) if t not in _STOP}


def heuristic_relevant(question: str, conflict: Conflict) -> bool:
    """Fallback when no model judged relevance: the conflict's key terms occur in the question."""
    q = _tokens(question)
    key_t = _tokens(conflict.key)
    if key_t and key_t & q:
        return True
    text_t = set().union(*[_tokens(e.text) for e in conflict.entries]) if conflict.entries else set()
    return len(text_t & q) >= 3


def _stem(t: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if len(t) > len(suf) + 3 and t.endswith(suf):
            return t[: -len(suf)]
    return t


def _stems(text: str) -> set[str]:
    return {_stem(t) for t in _tokens(re.sub(r"[_\-]", " ", text or ""))}


def scope_scores(question: str, scopes: list[ScopeSpec]) -> list[tuple[str, int]]:
    """Keyword overlap: title/description words count 2, data source names 1."""
    q = _stems(question)
    out = []
    for sc in scopes:
        words = _stems(f"{sc.title} {sc.description}")
        names = _stems(" ".join(sc.data_sources))
        out.append((sc.id, 2 * len(q & words) + len(q & (names - words))))
    return sorted(out, key=lambda x: -x[1])


def select_scope(ctx: AgentContext) -> dict:
    """Pick exactly one scope id. Model first (if any); deterministic keyword overlap as
    fallback. Returns {scope: ScopeSpec | None, method, scores, why}; scope None = unclear,
    the orchestrator then asks the user."""
    scopes = ctx.cfg.scopes
    scores = scope_scores(ctx.question, scopes)
    if not getattr(ctx.llm, "offline", False):
        listing = [{"id": s.id, "title": s.title, "description": s.description,
                    "tables": s.data_sources} for s in scopes]
        try:
            resp = ctx.llm.complete(
                [{"role": "system", "content": system_prompt(SCOPE_TEXT, ctx.cfg)},
                 {"role": "user", "content": dumps({"question": ctx.question, "scopes": listing})}],
                role=Role.clarifier, run_log=ctx.log, json_mode=True)
            out = extract_json(resp.content) or {}
        except Exception as e:  # noqa: BLE001 - fall back visibly
            out = {"why": f"model error: {type(e).__name__}: {e}"}
        sc = ctx.cfg.scope(str(out.get("scope_id"))) if out.get("scope_id") else None
        if sc is not None:
            return {"scope": sc, "method": "model", "scores": scores, "why": out.get("why")}
        if "scope_id" in out:   # the model judged it unclear
            return {"scope": None, "method": "model: unclear", "scores": scores,
                    "why": out.get("why")}
    if scores and scores[0][1] > 0 and (len(scores) == 1 or scores[0][1] > scores[1][1]):
        return {"scope": ctx.cfg.scope(scores[0][0]), "method": "keyword overlap",
                "scores": scores, "why": "best keyword overlap with the scope descriptions"}
    return {"scope": None, "method": "keyword overlap: unclear", "scores": scores,
            "why": "no scope clearly matches the request"}


def _gather_conflicts(ctx: AgentContext) -> list[Conflict]:
    """Structural + text-hint conflicts; conflicts on the same key are merged into one
    question so the user decides each concept once."""
    hub, out, seen, by_key = ctx.hub, [], set(), {}
    getters = [getattr(hub, "conflicts", None), getattr(hub, "conflicts_by_text", None)]
    for g in getters:
        if g is None:
            continue
        try:
            found = g(ctx.cfg, user=ctx.user)
        except TypeError:
            found = g(ctx.cfg)
        for c in found or []:
            c = c if isinstance(c, Conflict) else Conflict.model_validate(c)
            if c.id in seen:
                continue
            seen.add(c.id)
            k = " ".join(c.key.casefold().split())
            if k in by_key:
                first = by_key[k]
                ids = {e.id for e in first.entries}
                first.entries.extend(e for e in c.entries if e.id not in ids)
                if c.summary not in first.summary:
                    first.summary = f"{first.summary} {c.summary}"
                first.resolved_by = first.resolved_by or c.resolved_by
                continue
            allowed = getattr(ctx.proxy, "knowledge_allowed", None)
            if callable(allowed) and getattr(ctx.proxy, "scope", None) is not None \
                    and not all(allowed(e) for e in c.entries):
                continue   # hard scope: conflicts of other knowledge sources are not this run's
            c = c.model_copy(deep=True)
            by_key[k] = c
            out.append(c)
    return out


def prior_decision(ctx: AgentContext, conflict: Conflict) -> KnowledgeEntry | None:
    """The approved decision that resolves this conflict for this user, if any:
    a user-scope entry of this user, or a decision promoted to department/general."""
    hub = ctx.hub
    try:
        hist = list(hub.history(conflict.key) or [])
    except Exception:  # noqa: BLE001
        hist = []
    hist = [e if isinstance(e, KnowledgeEntry) else KnowledgeEntry.model_validate(e) for e in hist]
    by_id = {e.id: e for e in hist}
    if conflict.resolved_by and conflict.resolved_by in by_id:
        e = by_id[conflict.resolved_by]
        if e.status == "approved" and (e.scope != Scope.user or e.owner == ctx.user):
            return e
    cands = [e for e in hist if e.status == "approved" and (
        (e.scope == Scope.user and e.owner == ctx.user)
        or (e.scope != Scope.user and str(e.source).startswith("decision:")))]
    if not cands:
        return None
    rank = {Scope.user: 0, Scope.department: 1, Scope.general: 2}
    # user > department > general; newest version within that scope
    best_scope = min(rank[e.scope] for e in cands)
    same = [e for e in cands if rank[e.scope] == best_scope]
    return max(same, key=lambda e: (e.version, e.created_at))


def option_label(e: KnowledgeEntry) -> str:
    extra = f", v{e.version}" if e.version and e.version != 1 else ""
    status = "" if e.status == "approved" else f", {e.status}"
    return f"{e.text} (source: {e.source}{extra}{status}; id {e.id})"


def run(ctx: AgentContext) -> dict:
    conflicts = _gather_conflicts(ctx)
    open_conflicts, decided = [], []
    for c in conflicts:
        prev = prior_decision(ctx, c)
        (decided if prev else open_conflicts).append((c, prev))

    known = [{"id": c.id, "key": c.key, "summary": c.summary,
              "entries": [{"id": e.id, "text": e.text, "source": e.source} for e in c.entries]}
             for c, _ in open_conflicts]
    prior = [{"key": c.key, "decision": e.text, "knowledge_id": e.id, "scope": e.scope.value}
             for c, e in decided]
    user_msg = dumps({"question": ctx.question, "user": ctx.user,
                      "known_conflicts": known, "earlier_decisions_of_this_user": prior})
    out = run_tool_loop(ctx, Role.clarifier, system_prompt(ROLE_TEXT, ctx.cfg), user_msg)

    interpretation = str(out.get("interpretation") or ctx.question)
    assumptions = [str(a) for a in as_list(out.get("assumptions"))]
    ambiguities = [a for a in as_list(out.get("ambiguities")) if isinstance(a, dict)]
    knowledge_ids = [str(k) for k in as_list(out.get("relevant_knowledge_ids"))]

    # Relevance: the model decides; without a model judgement fall back to term overlap.
    if "relevant_conflict_ids" in out and out["relevant_conflict_ids"] is not None:
        rel_ids = {str(i) for i in as_list(out["relevant_conflict_ids"])}
        relevance_by = "model"
    else:
        rel_ids = {c.id for c, _ in open_conflicts if heuristic_relevant(ctx.question, c)}
        relevance_by = "term-overlap fallback"
    relevant = [c for c, _ in open_conflicts if c.id in rel_ids or c.key in rel_ids]
    skipped = [c.id for c, _ in open_conflicts if c not in relevant]
    if skipped:
        ctx.emit("agent.message", f"{len(skipped)} other known conflict(s) judged not relevant "
                 "to this question.", {"conflict_ids": skipped, "relevance_by": relevance_by},
                 role=Role.clarifier, audience="tech")

    # earlier decisions that apply to this question -> reused visibly
    applied = []
    for c, e in decided:
        if c.id in rel_ids or c.key in rel_ids or heuristic_relevant(ctx.question, c):
            applied.append({"kind": "conflict", "key": c.key, "conflict_id": c.id,
                            "choice": e.text, "knowledge_id": e.id, "scope": e.scope.value,
                            "from_memory": True})
            if e.meta.get("expert_answer"):
                ctx.emit("knowledge.reused", f"Using the answer of expert {e.created_by} on "
                         f"\"{c.key}\": {e.text} (not asked again)",
                         {"knowledge_id": e.id, "conflict_id": c.id, "scope": e.scope.value,
                          "version": e.version, "expert": e.created_by}, role=Role.clarifier)
            else:
                ctx.emit("knowledge.read", f"Using your earlier decision on \"{c.key}\": {e.text}",
                         {"knowledge_id": e.id, "conflict_id": c.id, "scope": e.scope.value,
                          "version": e.version}, role=Role.clarifier)

    if knowledge_ids:
        ctx.emit("knowledge.read", f"Clarifier found {len(knowledge_ids)} relevant knowledge "
                 "entries.", {"knowledge_ids": knowledge_ids}, role=Role.clarifier)

    requests: list[DecisionRequest] = []
    if ctx.cfg.escalation.on_conflict:
        for c in relevant:
            ctx.emit("knowledge.conflict", f"Contradiction in knowledge about \"{c.key}\": "
                     f"{c.summary}", {"conflict": c.model_dump(mode="json")}, role=Role.clarifier)
            requests.append(DecisionRequest(
                id=f"dec-{uuid.uuid4().hex[:8]}", run_id=ctx.run_id, kind=DecisionKind.conflict,
                question=f"The sources disagree on \"{c.key}\". Which one should apply to your "
                         "question?",
                options=[option_label(e) for e in c.entries],
                context={"conflict_id": c.id, "key": c.key, "summary": c.summary,
                         "entries": [e.model_dump(mode="json") for e in c.entries]},
                allow_free_text=True, remember_option=True))
    elif relevant:
        ctx.emit("agent.message", f"{len(relevant)} relevant knowledge conflict(s) found; this "
                 "use case is configured not to ask (escalation.on_conflict=false).",
                 {"conflict_ids": [c.id for c in relevant]}, role=Role.clarifier)

    requests.append(DecisionRequest(
        id=f"dec-{uuid.uuid4().hex[:8]}", run_id=ctx.run_id, kind=DecisionKind.clarify,
        question=f"Is this how I should understand your request? {interpretation}",
        options=["Confirm", "Change"],
        context={"interpretation": interpretation, "assumptions": assumptions,
                 "ambiguities": ambiguities,
                 "hint": "Choose 'Change' and write the corrected task as free text."},
        allow_free_text=True, remember_option=False))

    result = {"interpretation": interpretation, "assumptions": assumptions,
              "ambiguities": ambiguities, "relevant_knowledge_ids": knowledge_ids,
              "relevant_conflict_ids": [c.id for c in relevant], "relevance_by": relevance_by,
              "applied_decisions": applied,
              "conflicts": {c.id: c for c in relevant},
              "decision_requests": requests}
    ctx.emit("agent.message", f"Clarifier: understood the task as \"{interpretation}\" "
             f"({len(assumptions)} assumption(s), {len(relevant)} open conflict(s)).",
             {k: v for k, v in result.items() if k not in ("conflicts", "decision_requests")},
             role=Role.clarifier)
    return result
