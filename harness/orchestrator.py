"""The harness orchestrator: runs the role pipeline, asks the human, keeps the log.

clarifier -> (conflict + clarify decisions) -> planner -> executor -> checker
-> (review decision if confidence low / checks fail / escalation triggers)
-> result -> (action decisions) -> actor

Every step is an event in the hash-chained audit log; nothing is hidden: errors
become `run.failed` with the error text, blocked tools / injections / quality
issues become open points.
"""
from __future__ import annotations

import inspect
import re
import threading
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .agents import actor, checker, clarifier, executor, planner
from .agents.base import AgentContext
from .audit import AuditLog
from .contracts import (CheckResult, CheckStatus, Decision, DecisionKind, DecisionRequest, Event,
                        Role, RunResult, RunStatus, Scope, UseCaseConfig)

REVIEW_ACCEPT = "Accept with open points"
REVIEW_REJECT = "Reject"
ACTION_APPROVE = "Approve"
ACTION_REJECT = "Reject"


class DecisionTimeout(RuntimeError):
    pass


def _accepts(fn, name: str) -> bool:
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


class _Run:
    def __init__(self, run_id: str, cfg: UseCaseConfig, question: str, user: str, log: AuditLog):
        self.id, self.cfg, self.question, self.user, self.log = run_id, cfg, question, user, log
        self.status = RunStatus.created
        self.created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.cond = threading.Condition(threading.RLock())
        self.pending: dict[str, DecisionRequest] = {}
        self.answers: dict[str, Decision] = {}
        self.ctx: AgentContext | None = None
        self.result: dict | None = None
        self.checks: list[dict] = []
        self.confidence: float | None = None
        self.outcome: str | None = None
        self.error: str | None = None
        self.thread: threading.Thread | None = None


class Orchestrator:
    def __init__(self, runs_root: str | Path = "runs", knowledge_root: str | Path = "knowledge_store",
                 llm=None, *, wait_timeout: float | None = None,
                 auto_decide: Callable[[DecisionRequest], Any] | None = None,
                 load_usecase: Callable[[str], UseCaseConfig] | None = None,
                 hub=None, store_factory: Callable | None = None,
                 proxy_factory: Callable | None = None, checks=None):
        self.runs_root = Path(runs_root)
        self.runs_root.mkdir(parents=True, exist_ok=True)
        self.knowledge_root = knowledge_root
        self.wait_timeout = wait_timeout
        self.auto_decide = auto_decide
        self._llm, self._hub = llm, hub
        self._load_usecase, self._store_factory = load_usecase, store_factory
        self._proxy_factory, self._checks = proxy_factory, checks
        self._runs: dict[str, _Run] = {}
        self._lock = threading.RLock()
        self._hub_lock = threading.RLock()
        self._loaded_sources: set[str] = set()

    # ------------------------------------------------------------------ deps
    @property
    def llm(self):
        if self._llm is None:
            from .llm import get_llm
            self._llm = get_llm()
        return self._llm

    @property
    def hub(self):
        if self._hub is None:
            from .knowledge import KnowledgeHub
            self._hub = KnowledgeHub(root=self.knowledge_root)
        return self._hub

    def _cfg(self, usecase_id: str) -> UseCaseConfig:
        if self._load_usecase is None:
            from .config import load_usecase
            self._load_usecase = load_usecase
        return self._load_usecase(usecase_id)

    def _store(self, cfg):
        if self._store_factory is None:
            from .tools.data import DataStore
            self._store_factory = DataStore
        return self._store_factory(cfg)

    def _proxy(self, cfg, store, hub, log, user):
        if self._proxy_factory is None:
            from .proxy import ToolProxy
            self._proxy_factory = ToolProxy
        if _accepts(self._proxy_factory, "user"):
            return self._proxy_factory(cfg, store, hub, log, user=user)
        return self._proxy_factory(cfg, store, hub, log)

    def _checks_mod(self):
        if self._checks is None:
            from . import checks
            self._checks = checks
        return self._checks

    # ------------------------------------------------------------------ public API
    def start(self, usecase_id: str, question: str, user: str = "demo-user") -> str:
        if not question or not question.strip():
            raise ValueError("question must not be empty")
        cfg = self._cfg(usecase_id)  # an unknown use case fails here, visibly, before a run exists
        run_id = f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
        run = _Run(run_id, cfg, question.strip(), user, AuditLog(run_id, self.runs_root))
        with self._lock:
            self._runs[run_id] = run
        run.thread = threading.Thread(target=self._pipeline, args=(run,), name=f"run-{run_id}",
                                      daemon=True)
        run.thread.start()
        return run_id

    def submit_decision(self, decision: Decision | dict) -> bool:
        d = decision if isinstance(decision, Decision) else Decision.model_validate(decision)
        run = self._runs.get(d.run_id)
        if run is None:
            raise KeyError(f"unknown or finished run {d.run_id}")
        with run.cond:
            req = run.pending.get(d.request_id)
            if req is None:
                raise ValueError(f"no pending decision {d.request_id} in run {d.run_id}")
            if not req.allow_free_text and d.choice not in req.options:
                raise ValueError(f"choice must be one of {req.options}")
            if d.request_id in run.answers:
                raise ValueError(f"decision {d.request_id} was already answered")
            run.answers[d.request_id] = d
            run.cond.notify_all()
        return True

    def get_state(self, run_id: str) -> dict:
        run = self._runs.get(run_id)
        if run is None:
            return self._state_from_log(run_id)
        st = run.ctx.state if run.ctx else {}
        with run.cond:
            pending = [r.model_dump(mode="json") for r in run.pending.values()
                       if r.id not in run.answers]
        return {
            "run_id": run.id, "status": run.status.value, "usecase": run.cfg.id,
            "usecase_title": run.cfg.title, "question": run.question, "user": run.user,
            "created_at": run.created_at, "interpretation": st.get("interpretation"),
            "assumptions": st.get("assumptions", []), "decisions": st.get("decisions", []),
            "plan": st.get("plan"), "pending_decisions": pending, "result": run.result,
            "checks": run.checks, "confidence": run.confidence, "outcome": run.outcome,
            "injection_hits": st.get("injection_hits", []),
            "keyword_hits": st.get("keyword_hits", []),
            "blocked_tools": st.get("blocked_tools", []), "error": run.error,
            "model": getattr(self._llm, "model", None),
            "offline": bool(getattr(self._llm, "offline", False)),
        }

    def list_runs(self) -> list[dict]:
        out, seen = [], set()
        for run in list(self._runs.values()):
            seen.add(run.id)
            out.append({"run_id": run.id, "usecase": run.cfg.id, "question": run.question,
                        "user": run.user, "status": run.status.value,
                        "created_at": run.created_at, "confidence": run.confidence})
        for p in self.runs_root.glob("*.jsonl"):
            if p.stem in seen:
                continue
            try:
                s = self._state_from_log(p.stem)
            except Exception:  # noqa: BLE001
                continue
            out.append({k: s.get(k) for k in ("run_id", "usecase", "question", "user", "status",
                                              "created_at", "confidence")})
        return sorted(out, key=lambda r: r.get("created_at") or "", reverse=True)

    def log(self, run_id: str) -> AuditLog:
        run = self._runs.get(run_id)
        if run is not None:
            return run.log
        if not (self.runs_root / f"{run_id}.jsonl").exists():
            raise KeyError(f"unknown run {run_id}")
        return AuditLog(run_id, self.runs_root)

    def events(self, run_id: str) -> list[Event]:
        return self.log(run_id).read()

    def subscribe(self, run_id: str, callback: Callable[[Event], None]) -> None:
        self.log(run_id).subscribe(callback)

    def wait(self, run_id: str, timeout: float | None = None) -> dict:
        """Block until the run thread ends (tests / CLI)."""
        run = self._runs.get(run_id)
        if run and run.thread:
            run.thread.join(timeout)
        return self.get_state(run_id)

    # ------------------------------------------------------------------ helpers
    def _emit(self, run: _Run, type_: str, summary: str, data: dict | None = None,
              role: Role | None = None, audience: str = "user") -> Event:
        return run.log.append(Event(run_id=run.id, type=type_, role=role, summary=summary,
                                    data=data or {}, audience=audience))

    def _status(self, run: _Run, status: RunStatus, summary: str) -> None:
        run.status = status
        self._emit(run, "run.status", summary, {"status": status.value})

    def _handoff(self, run: _Run, frm: Role | None, to: Role | str, summary: str,
                 data: dict | None = None) -> None:
        self._emit(run, "agent.handoff", summary,
                   {"from": frm.value if frm else "orchestrator",
                    "to": to.value if isinstance(to, Role) else to, **(data or {})}, role=frm)

    def _ask(self, run: _Run, requests: list[DecisionRequest]) -> dict[str, Decision]:
        if not requests:
            return {}
        with run.cond:
            for r in requests:
                run.pending[r.id] = r
        for r in requests:
            self._emit(run, "decision.requested", f"Your decision is needed: {r.question}",
                       r.model_dump(mode="json"))
        self._status(run, RunStatus.waiting,
                     f"Waiting for your decision ({len(requests)} open question(s)).")
        if self.auto_decide is not None:
            for r in requests:
                d = self.auto_decide(r)
                if d is None:
                    continue
                if isinstance(d, str):
                    d = Decision(request_id=r.id, run_id=run.id, choice=d, user=run.user)
                elif isinstance(d, dict):
                    d = Decision(**{"request_id": r.id, "run_id": run.id, "user": run.user, **d})
                self.submit_decision(d)
        ids = [r.id for r in requests]
        with run.cond:
            ok = run.cond.wait_for(lambda: all(i in run.answers for i in ids),
                                   timeout=self.wait_timeout)
            if not ok:
                raise DecisionTimeout(f"no decision received within {self.wait_timeout}s for "
                                      f"{[i for i in ids if i not in run.answers]}")
            answers = {i: run.answers[i] for i in ids}
            for i in ids:
                run.pending.pop(i, None)
        return answers

    # ------------------------------------------------------------------ pipeline
    def _pipeline(self, run: _Run) -> None:
        try:
            self._run_pipeline(run)
        except Exception as e:  # noqa: BLE001 - every failure is made visible
            run.status = RunStatus.failed
            run.error = f"{type(e).__name__}: {e}"
            try:
                self._emit(run, "run.failed", f"The run failed: {run.error}",
                           {"error": run.error, "type": type(e).__name__,
                            "traceback": traceback.format_exc()[-6000:],
                            "status": RunStatus.failed.value})
            except Exception:  # noqa: BLE001
                pass

    def _run_pipeline(self, run: _Run) -> None:
        cfg = run.cfg
        llm = self.llm
        self._emit(run, "run.started", f"Question received for \"{cfg.title}\": {run.question}",
                   {"usecase": cfg.id, "question": run.question, "user": run.user,
                    "model": getattr(llm, "model", None), "provider": type(llm).__name__,
                    "offline": bool(getattr(llm, "offline", False)),
                    "config": cfg.model_dump(mode="json")})
        if getattr(llm, "offline", False):
            self._emit(run, "agent.message", "Offline mode, no model: the pipeline runs with a "
                       "deterministic stand-in and will not compute a real answer.",
                       {"offline": True})
        hub = self.hub
        with self._hub_lock:
            if cfg.id not in self._loaded_sources and hasattr(hub, "load_sources"):
                hub.load_sources(cfg)
                self._loaded_sources.add(cfg.id)
        store = self._store(cfg)
        proxy = self._proxy(cfg, store, hub, run.log, run.user)
        ctx = AgentContext(run_id=run.id, cfg=cfg, question=run.question, llm=llm, proxy=proxy,
                           hub=hub, log=run.log, user=run.user,
                           state={"deps": {"store": store, "checks": self._checks_mod()},
                                  "decisions": [], "injection_hits": [], "keyword_hits": []})
        run.ctx = ctx

        # ---- clarify + human decisions
        self._status(run, RunStatus.clarifying, "Clarifying the question and checking knowledge.")
        cl = clarifier.run(ctx)
        ctx.state.update(interpretation=cl["interpretation"], assumptions=cl["assumptions"],
                         ambiguities=cl["ambiguities"],
                         relevant_knowledge_ids=cl["relevant_knowledge_ids"])
        ctx.state["decisions"].extend(cl.get("applied_decisions", []))
        reqs = cl["decision_requests"]
        answers = self._ask(run, reqs)
        for r in reqs:
            self._apply_decision(run, ctx, r, answers[r.id], cl)

        # ---- plan / execute
        self._handoff(run, Role.clarifier, Role.planner,
                      "Clarifier hands the confirmed task to the Planner.",
                      {"interpretation": ctx.state["interpretation"],
                       "decisions": ctx.state["decisions"]})
        self._status(run, RunStatus.planning, "Planning the steps.")
        ctx.state["plan"] = planner.run(ctx)
        self._handoff(run, Role.planner, Role.executor, "Planner hands the plan to the Executor.")
        self._status(run, RunStatus.executing, "Executing the plan on the data.")
        ctx.state["result"] = executor.run(ctx)
        self._scan_keywords(ctx, ctx.state["result"])

        # ---- independent check
        self._handoff(run, Role.executor, Role.checker,
                      "Executor hands its claims (values and queries only, not its reasoning) "
                      "to the independent Checker.",
                      {"claims": len(ctx.state["result"].get("claims", []))})
        self._status(run, RunStatus.checking, "Independently checking the result.")
        chk = checker.run(ctx)
        run.checks, run.confidence = chk["checks"], chk["confidence"]
        for c in run.checks:
            self._emit(run, "check.result", f"Check {c['name']}: {c['status']} - {c['detail']}",
                       c, role=Role.checker)
        self._emit(run, "confidence", f"Confidence {run.confidence:.0%} (computed from the "
                   "checks, not from the model's self-assessment).",
                   {"confidence": run.confidence,
                    "threshold": cfg.escalation.confidence_threshold}, role=Role.checker)

        # ---- review escalation
        result = RunResult.model_validate(ctx.state["result"])
        for b in ctx.state.get("blocked_tools", []):
            result.open_points.append(f"Tool '{b['tool']}' was blocked for {b['role']}: "
                                      f"{b.get('reason')}")
        reasons = self._escalation_reasons(run, ctx)
        run.outcome = "accepted"
        if reasons:
            req = DecisionRequest(
                id=f"dec-{uuid.uuid4().hex[:8]}", run_id=run.id, kind=DecisionKind.review,
                question="The result needs your review before it is final. Accept it with the "
                         "open points, or reject it?",
                options=[REVIEW_ACCEPT, REVIEW_REJECT],
                context={"reasons": reasons, "confidence": run.confidence,
                         "answer": result.answer,
                         "checks": [c for c in run.checks if c["status"] in ("fail", "warn")]},
                allow_free_text=False)
            d = self._ask(run, [req])[req.id]
            rejected = d.choice == REVIEW_REJECT
            run.outcome = "rejected" if rejected else "accepted_with_open_points"
            self._emit(run, "decision.received", f"Review: you chose \"{d.choice}\".",
                       {"request": req.model_dump(mode="json"),
                        "decision": d.model_dump(mode="json")})
            result.open_points.extend(f"Review reason: {r}" for r in reasons)
            if d.comment:
                result.open_points.append(f"Reviewer comment: {d.comment}")
        run.result = result.model_dump(mode="json")
        self._emit(run, "result",
                   f"Result {'rejected' if run.outcome == 'rejected' else 'ready'} "
                   f"(confidence {run.confidence:.0%}, {len(result.open_points)} open point(s)).",
                   {"result": run.result, "checks": run.checks, "confidence": run.confidence,
                    "outcome": run.outcome, "interpretation": ctx.state.get("interpretation"),
                    "decisions": ctx.state.get("decisions"),
                    "injection_hits": ctx.state.get("injection_hits"),
                    "keyword_hits": ctx.state.get("keyword_hits")})

        # ---- actions (only with approval)
        if run.outcome != "rejected":
            self._handle_actions(run, ctx, result)
        elif result.proposed_actions:
            self._emit(run, "agent.message", f"{len(result.proposed_actions)} proposed action(s) "
                       "not offered because the result was rejected.",
                       {"proposed_actions": result.proposed_actions})

        final = RunStatus.escalated if run.outcome == "rejected" else RunStatus.done
        self._status(run, final, "Run finished." if final == RunStatus.done
                     else "Run finished; result rejected and handed back for follow-up.")
        self._emit(run, "run.finished", f"Run finished ({run.outcome}).",
                   {"status": final.value, "outcome": run.outcome,
                    "confidence": run.confidence})

    def _apply_decision(self, run: _Run, ctx: AgentContext, req: DecisionRequest,
                        d: Decision, cl: dict) -> None:
        rec: dict = {"kind": req.kind.value, "decision_id": req.id, "choice": d.choice,
                     "comment": d.comment, "user": d.user}
        summary = f"You decided: {d.choice}"
        if req.kind == DecisionKind.conflict:
            conflict = cl["conflicts"][req.context["conflict_id"]]
            idx = req.options.index(d.choice) if d.choice in req.options else None
            entry = conflict.entries[idx] if idx is not None else None
            text = entry.text if entry else d.choice
            rec.update(key=conflict.key, conflict_id=conflict.id, choice=text,
                       chosen_entry_id=entry.id if entry else None,
                       chosen_source=entry.source if entry else "user free text")
            summary = f"You decided for \"{conflict.key}\": {text}"
        elif req.kind == DecisionKind.clarify:
            changed = d.choice.strip().lower() != "confirm"
            if changed:
                new = (d.comment or "").strip() if d.choice.strip().lower() == "change" else d.choice
                if new:
                    ctx.state["interpretation"] = new
                    rec["new_interpretation"] = new
                    summary = f"You changed the task to: {new}"
                else:
                    ctx.state["assumptions"].append("User chose 'Change' without giving a new "
                                                    "text; original interpretation kept.")
                    summary = "You chose to change the task but gave no text; kept as is."
            else:
                summary = "You confirmed the interpretation and assumptions."
        ctx.state["decisions"].append(rec)
        self._emit(run, "decision.received", summary,
                   {"request": req.model_dump(mode="json"), "decision": d.model_dump(mode="json")})

        if not (d.remember or d.promote_to):
            return
        subject = cl["conflicts"][req.context["conflict_id"]] if req.kind == DecisionKind.conflict \
            else f"clarification: {run.question}"
        text = rec.get("choice") if req.kind == DecisionKind.conflict \
            else ctx.state["interpretation"]
        with self._hub_lock:
            entry = self.hub.record_decision(d, subject, text, d.user, run.cfg.department)
        rec["knowledge_id"] = entry.id
        self._emit(run, "knowledge.written", f"Saved as your personal knowledge (version "
                   f"{entry.version}): {entry.key} = {entry.text}", entry.model_dump(mode="json"))
        if d.promote_to and d.promote_to != Scope.user:
            with self._hub_lock:
                promoted = self.hub.promote(entry.id, d.promote_to, d.user)
            rec["promoted_id"] = promoted.id
            self._emit(run, "knowledge.promoted", f"Promoted to {d.promote_to.value} knowledge by "
                       f"{d.user}: {promoted.key}", promoted.model_dump(mode="json"))

    def _scan_keywords(self, ctx: AgentContext, result: dict) -> None:
        kws = ctx.cfg.escalation.keywords
        if not kws:
            return
        text = " ".join([result.get("answer") or ""] + [str(p) for p in result.get("open_points",
                                                                                   [])]
                        + [str(dr) for dr in result.get("drafts", [])])
        for kw in kws:
            if re.search(rf"\b{re.escape(kw)}\b", text, re.I):
                ctx.state["keyword_hits"].append({"keyword": kw, "where": "answer"})

    def _escalation_reasons(self, run: _Run, ctx: AgentContext) -> list[str]:
        esc = run.cfg.escalation
        reasons = []
        if getattr(ctx.llm, "offline", False):
            reasons.append("Offline mode, no model: no answer was computed or verified.")
        if run.confidence is not None and run.confidence < esc.confidence_threshold:
            reasons.append(f"Confidence {run.confidence:.0%} is below the threshold "
                           f"{esc.confidence_threshold:.0%}.")
        failed = [c["name"] for c in run.checks if c["status"] == CheckStatus.failed.value]
        if failed:
            reasons.append(f"Failed checks: {', '.join(failed)}.")
        hits = ctx.state.get("keyword_hits", [])
        if hits:
            kws = sorted({h["keyword"] for h in hits})
            reasons.append(f"Escalation keyword(s) found: {', '.join(kws)}.")
        if esc.on_injection and ctx.state.get("injection_hits"):
            reasons.append(f"{len(ctx.state['injection_hits'])} possible prompt injection(s) "
                           "found in the data (not followed).")
        return reasons

    def _handle_actions(self, run: _Run, ctx: AgentContext, result: RunResult) -> None:
        allowed = {a.name: a for a in run.cfg.allowed_actions}
        drafts = {str(d.get("id")): d for d in result.drafts}
        reqs, by_req = [], {}
        for pa in result.proposed_actions:
            name = str(pa.get("action") or "")
            if name not in allowed:
                self._emit(run, "agent.message", f"Proposed action \"{name}\" is not allowed for "
                           "this use case; it stays a draft.", {"proposed_action": pa})
                continue
            req = DecisionRequest(
                id=f"dec-{uuid.uuid4().hex[:8]}", run_id=run.id, kind=DecisionKind.action,
                question=f"Approve action \"{name}\"? {pa.get('why') or ''}".strip(),
                options=[ACTION_APPROVE, ACTION_REJECT],
                context={"action": name, "args": pa.get("args") or {}, "why": pa.get("why"),
                         "draft": drafts.get(str(pa.get("draft_id"))),
                         "description": allowed[name].description},
                allow_free_text=False)
            reqs.append(req)
            by_req[req.id] = pa
        if not reqs:
            return
        answers = self._ask(run, reqs)
        approved = []
        for r in reqs:
            d = answers[r.id]
            ok = d.choice == ACTION_APPROVE
            self._emit(run, "decision.received",
                       f"Action \"{r.context['action']}\" {'approved' if ok else 'rejected'} "
                       f"by {d.user}.", {"request": r.model_dump(mode="json"),
                                          "decision": d.model_dump(mode="json")})
            if ok:
                pa = by_req[r.id]
                approved.append({"action": r.context["action"], "args": r.context["args"],
                                 "decision_id": r.id, "approved_by": d.user,
                                 "why": pa.get("why")})
                # the proxy only executes actions whose approval it knows (decision id + args)
                ctx.proxy.approve_action(r.id, r.context["action"], r.context["args"])
        if not approved:
            return
        ctx.state["approved_actions"] = approved
        self._handoff(run, None, Role.actor, f"{len(approved)} approved action(s) handed to the "
                      "Actor.", {"actions": approved})
        self._status(run, RunStatus.executing, "Executing approved action(s).")
        ctx.state["actions_executed"] = actor.run(ctx)["executed"]

    # ------------------------------------------------------------------ replay from log
    def _state_from_log(self, run_id: str) -> dict:
        events = self.log(run_id).read()
        if not events:
            raise KeyError(f"unknown run {run_id}")
        st: dict = {"run_id": run_id, "status": RunStatus.created.value, "pending_decisions": [],
                    "result": None, "checks": [], "confidence": None, "outcome": None,
                    "injection_hits": [], "error": None, "decisions": [], "live": False}
        pending: dict[str, dict] = {}
        for ev in events:
            d = ev.data
            if ev.type == "run.started":
                st.update(usecase=d.get("usecase"), question=d.get("question"),
                          user=d.get("user"), created_at=ev.at, model=d.get("model"),
                          offline=d.get("offline"))
            elif ev.type == "run.status":
                st["status"] = d.get("status", st["status"])
            elif ev.type == "decision.requested":
                pending[d["id"]] = d
            elif ev.type == "decision.received":
                req = d.get("request") or {}
                pending.pop(req.get("id"), None)
                st["decisions"].append(d.get("decision"))
            elif ev.type == "check.result":
                st["checks"].append(d)
            elif ev.type == "confidence":
                st["confidence"] = d.get("confidence")
            elif ev.type == "injection.detected":
                st["injection_hits"].append(d)
            elif ev.type == "result":
                st.update(result=d.get("result"), outcome=d.get("outcome"))
            elif ev.type == "run.failed":
                st.update(status=RunStatus.failed.value, error=d.get("error"))
            elif ev.type == "run.finished":
                st["status"] = d.get("status", st["status"])
        # a run not in memory cannot continue: pending questions are shown but not answerable
        st["pending_decisions"] = list(pending.values())
        if st["status"] not in (RunStatus.done.value, RunStatus.failed.value,
                                RunStatus.escalated.value):
            st["status_note"] = "run not active in this process (interrupted)"
        return st
