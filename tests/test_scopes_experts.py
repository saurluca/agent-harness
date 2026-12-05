"""Hard data scopes + expert in the loop (offline: ScriptedLLM, real proxy/store/hub/log).

A small synthetic, generic use case in a temp dir - nothing from the hackathon data.
"""
from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from harness import api
from harness.audit import AuditLog
from harness.contracts import (DataSource, Decision, DecisionKind, EscalationRules, ExpertSpec,
                               KnowledgeSource, Role, Scope, ScopeSpec, ToolCall, UseCaseConfig)
from harness.knowledge import KnowledgeHub
from harness.llm import extract_json, tool_call
from harness.llm import ScriptedLLM
from harness.orchestrator import Orchestrator
from harness.proxy import ToolProxy
from harness.tools.data import DataStore

QUESTION = "What is the total revenue of category A?"
EXPERT = "rev-expert"
GOOD_SQL = "SELECT SUM(amount) FROM items WHERE category='A'"
OUT_SQL = "SELECT t.target FROM targets t JOIN items i ON i.category = t.category"


# --------------------------------------------------------------------------- fixtures
@pytest.fixture
def cfg(tmp_path) -> UseCaseConfig:
    d = tmp_path / "data"
    d.mkdir()
    (d / "items.csv").write_text("id,category,amount\n1,A,10\n2,A,20\n3,B,30\n4,A,30\n")
    (d / "targets.csv").write_text("category,target\nA,55\nB,40\n")
    (d / "glossary.csv").write_text(
        "term,definition,source\n"
        "Revenue,Sum of invoiced amounts,Handbook\n"
        "Revenue,Sum of ordered amounts,Slides\n")
    (d / "notes.csv").write_text("term,definition\nTarget,Planned amount per category\n")
    return UseCaseConfig(
        id="scope_uc", title="Scoped use case", department="Finance Dept", domain="finance",
        data_sources=[DataSource(name="items", path=str(d / "items.csv")),
                      DataSource(name="targets", path=str(d / "targets.csv"))],
        knowledge_sources=[
            KnowledgeSource(name="glossary", path=str(d / "glossary.csv"), key_column="term",
                            text_columns=["definition", "source"]),
            KnowledgeSource(name="notes", path=str(d / "notes.csv"), key_column="term",
                            text_columns=["definition"])],
        scopes=[ScopeSpec(id="revenue", title="Revenue figures", description="revenue amounts",
                          data_sources=["items"], knowledge_sources=["glossary"],
                          tools=["list_tables", "describe_table", "sql_query", "python_exec",
                                 "knowledge_search", "knowledge_conflicts"]),
                ScopeSpec(id="targets", title="Targets", description="planned targets",
                          data_sources=["items", "targets"], knowledge_sources=["notes"])],
        default_scope="revenue",
        experts=[ExpertSpec(id=EXPERT, name="Revenue Expert", domain="finance")],
        user_domains={"insider": "finance", "outsider": "it", EXPERT: "finance"},
        escalation=EscalationRules(expert_topics=["new database"]),
    )


def make_orch(tmp_path, cfg, llm, **kw) -> Orchestrator:
    return Orchestrator(runs_root=tmp_path / "runs", knowledge_root=tmp_path / "ks", llm=llm,
                        load_usecase=lambda _id: cfg, wait_timeout=kw.pop("wait_timeout", 20),
                        **kw)


def _payload(messages) -> dict:
    return extract_json(next(m["content"] for m in messages if m["role"] == "user")) or {}


def _tool_results(messages) -> list[dict]:
    out = []
    for m in messages:
        if m["role"] == "tool":
            out.append(extract_json(m["content"].split("\n", 1)[1].rsplit("\n", 1)[0]) or {})
    return out


def script(*, scope="revenue", exec_sql=GOOD_SQL, recomputed=60, expert_questions=None):
    """Role callables (they are re-run on every rerun, so they inspect the messages)."""
    calls = {"executor_runs": 0}

    def clarifier(messages, role, tools):
        if "pick the ONE data scope" in messages[0]["content"]:
            return {"scope_id": scope, "why": "scripted"}
        if not _tool_results(messages):
            return tool_call("knowledge_search", query="revenue")
        p = _payload(messages)
        rel = [c["id"] for c in p.get("known_conflicts", [])
               if c["key"].lower() in p["question"].lower()]
        return {"interpretation": "Sum of amount for category A", "assumptions": [],
                "ambiguities": [], "relevant_knowledge_ids": [], "relevant_conflict_ids": rel}

    def planner(messages, role, tools):
        return {"steps": [{"goal": "sum", "tool": "sql_query", "why": "x"}], "sources": ["items"],
                "checks_to_run": []}

    def executor(messages, role, tools):
        res = _tool_results(messages)
        if not res:
            calls["executor_runs"] += 1
            return tool_call("sql_query", sql=exec_sql)
        return {"answer": "Total revenue of category A is **60** (source: items).",
                "claims": [{"text": "Revenue category A", "value": 60, "sources": ["items"],
                            "query": GOOD_SQL}],
                "assumptions": [], "open_points": [], "drafts": [], "proposed_actions": [],
                "expert_questions": list(expert_questions or [])}

    def checker(messages, role, tools):
        if not _tool_results(messages):
            return tool_call("sql_query", sql="SELECT SUM(amount) AS s FROM items "
                                              "WHERE category = 'A'")
        return {"recomputations": [{"claim_index": 0, "value": recomputed, "query": "..."}],
                "findings": [{"name": "names data source", "status": "pass", "detail": "ok",
                              "rule_ids": []}]}

    llm = ScriptedLLM({"clarifier": clarifier, "planner": planner, "executor": executor,
                       "checker": checker})
    llm.counts = calls
    return llm


def auto(choices: dict | None = None, seen: list | None = None, answers: dict | None = None):
    choices = choices or {}

    def decide(req):
        if seen is not None:
            seen.append(req)
        if req.kind == DecisionKind.expert_review:
            return {"choice": "Send answers", "user": req.assignee or "outsider",
                    "answers": {i["id"]: (answers or {}).get(i["kind"], i["options"][0])
                                for i in req.items}}
        return choices.get(req.kind.value, req.options[0])
    return decide


def wait_for(pred, timeout=15.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = pred()
        if v:
            return v
        time.sleep(0.02)
    raise AssertionError("condition not reached in time")


def events(orch, rid, type_=None):
    return [e for e in orch.events(rid) if type_ is None or e.type == type_]


# --------------------------------------------------------------------------- proxy (hard rule)
def test_proxy_blocks_everything_outside_the_scope(tmp_path, cfg):
    hub = KnowledgeHub(tmp_path / "ks")
    hub.load_sources(cfg)
    log = AuditLog("r1", tmp_path / "runs")
    p = ToolProxy(cfg, DataStore(cfg), hub, log, user="outsider")
    p.set_scope(cfg.scope("revenue"))

    def call(tool, role=Role.executor, **args):
        return p.call(ToolCall(tool=tool, args=args, role=role, run_id="r1"))

    assert [t["name"] for t in call("list_tables").content] == ["items"]
    assert call("sql_query", sql=GOOD_SQL).ok
    for sql in (OUT_SQL, 'SELECT * FROM "targets"', "SELECT * FROM main.targets",
                "SELECT (SELECT max(target) FROM targets) AS x FROM items",
                "WITH x AS (SELECT * FROM targets) SELECT * FROM x",
                "SELECT * FROM query('SELECT * FROM targets')"):
        r = call("sql_query", sql=sql)
        assert r.blocked and r.reason.startswith("out of scope"), sql
    # a CTE named like nothing in the config is fine
    assert call("sql_query", sql="WITH t AS (SELECT * FROM items) SELECT count(*) FROM t").ok
    assert call("describe_table", table="targets").blocked
    assert call("python_exec", code="result = 1", tables=["targets"]).blocked
    assert call("data_quality_profile", table="targets").blocked
    # tool not in scope.tools
    r = call("data_quality_profile")
    assert r.blocked and "tool 'data_quality_profile'" in r.reason
    assert "data_quality_profile" not in [t["function"]["name"] for t in p.tools_for(Role.executor)]
    # knowledge filtered to the scope's sources
    hits = call("knowledge_search", role=Role.clarifier, query="target planned amount").content
    assert all(h["meta"]["source_name"] == "glossary" for h in hits)
    # one pending extension request per table, with role + why
    assert [(r["table"], r["role"]) for r in p.scope_requests] == [("targets", "executor")]
    assert "sql_query" in p.scope_requests[0]["why"]
    blocked = [e for e in log.read() if e.type == "tool.blocked"]
    assert blocked and all(e.data.get("out_of_scope") for e in blocked)
    # after a human allowed it: works
    p.extend_scope(["targets"])
    assert call("sql_query", sql=OUT_SQL).ok
    assert log.verify() == (True, "ok")


def test_scope_selection_falls_back_to_keywords_and_asks_when_unclear(tmp_path, cfg):
    from harness.agents.clarifier import scope_scores
    assert scope_scores("planned targets per category", cfg.scopes)[0][0] == "targets"
    # model says unclear -> the user picks from the scope list
    seen = []
    orch = make_orch(tmp_path, cfg, script(scope=None), auto_decide=auto(seen=seen))
    rid = orch.start("scope_uc", "Tell me something", user="insider")
    st = orch.wait(rid, 20)
    assert st["status"] == "done", st["error"]
    first = seen[0]
    assert first.kind == DecisionKind.clarify and first.context.get("scope_choice")
    assert first.options[0] == "Revenue figures"        # default scope first
    sel = events(orch, rid, "scope.selected")[0]
    assert sel.data["id"] == "revenue" and "items" in sel.summary
    assert st["scope"]["title"] == "Revenue figures"


# --------------------------------------------------------------------------- scope extension
def test_llm_out_of_scope_query_is_blocked_then_allowed_once(tmp_path, cfg):
    seen = []
    llm = script(exec_sql=OUT_SQL)
    orch = make_orch(tmp_path, cfg, llm, auto_decide=auto(seen=seen))
    rid = orch.start("scope_uc", QUESTION, user="insider")
    st = orch.wait(rid, 20)
    assert st["status"] == "done", st["error"]
    ext = [r for r in seen if r.kind == DecisionKind.scope_extension]
    assert len(ext) == 1 and ext[0].context["tables"] == ["targets"]
    assert "outside scope 'Revenue figures'" in ext[0].question
    assert ext[0].options == ["Allow once", "Deny"]
    t = [e.type for e in orch.events(rid)]
    assert t.index("tool.blocked") < t.index("scope.extended")
    assert llm.counts["executor_runs"] == 2                       # step rerun once
    ok_results = [e for e in events(orch, rid, "tool.result")
                  if e.role == Role.executor and e.data.get("ok")]
    assert ok_results, "the rerun query must succeed after the extension"
    assert not any("out of scope" in p for p in st["result"]["open_points"])
    assert "targets" in st["scope"]["tables"]
    assert orch.log(rid).verify() == (True, "ok")


def test_scope_extension_denied_becomes_open_point(tmp_path, cfg):
    llm = script(exec_sql=OUT_SQL)
    orch = make_orch(tmp_path, cfg, llm, auto_decide=auto({"scope_extension": "Deny"}))
    rid = orch.start("scope_uc", QUESTION, user="insider")
    st = orch.wait(rid, 20)
    assert st["status"] == "done", st["error"]
    assert llm.counts["executor_runs"] == 1                       # no rerun
    assert "scope.extended" not in [e.type for e in orch.events(rid)]
    assert any("was denied by insider" in p and "targets" in p
               for p in st["result"]["open_points"])
    assert st["scope_denied"][0]["tables"] == ["targets"]


# --------------------------------------------------------------------------- expert routing
def test_in_domain_user_decides_conflicts_and_review_herself(tmp_path, cfg):
    seen = []
    orch = make_orch(tmp_path, cfg, script(recomputed=999), auto_decide=auto(seen=seen))
    rid = orch.start("scope_uc", QUESTION, user="insider")
    st = orch.wait(rid, 20)
    assert st["status"] == "done", st["error"]
    kinds = [r.kind for r in seen]
    assert DecisionKind.conflict in kinds and DecisionKind.review in kinds
    assert DecisionKind.expert_review not in kinds
    assert all(r.audience == "user" and r.assignee is None for r in seen)
    assert "expert.routed" not in [e.type for e in orch.events(rid)]


def test_out_of_domain_user_low_confidence_goes_to_expert_batched(tmp_path, cfg):
    seen = []
    llm = script(recomputed=999, expert_questions=["Should credit notes reduce revenue?"])
    orch = make_orch(tmp_path, cfg, llm, auto_decide=auto(seen=seen))
    rid = orch.start("scope_uc", QUESTION, user="outsider")
    st = orch.wait(rid, 20)
    assert st["status"] == "done", st["error"]
    kinds = [r.kind for r in seen]
    assert DecisionKind.conflict not in kinds                     # not asked to the outsider
    assert DecisionKind.review not in kinds                       # the expert released it
    experts = [r for r in seen if r.kind == DecisionKind.expert_review]
    assert len(experts) == 1                                      # ONE batched request
    req = experts[0]
    assert req.assignee == EXPERT and req.audience == "expert"
    assert sorted(i["kind"] for i in req.items) == ["conflict", "question", "release"]
    assert st["confidence"] < cfg.escalation.expert_confidence_threshold
    routed = events(orch, rid, "expert.routed")
    assert routed and "outside the domain 'finance'" in routed[0].summary
    st_status = [e.summary for e in events(orch, rid, "run.status")]
    assert any(s.startswith("Waiting for expert Revenue Expert (finance): 3 question(s)")
               for s in st_status)
    # answers are department knowledge owned by the expert's domain
    written = [e.data for e in events(orch, rid, "knowledge.written")]
    assert len(written) == 3
    assert all(w["scope"] == "department" and w["owner"] == "finance"
               and w["created_by"] == EXPERT for w in written)
    # binding answers -> executor recomputed once more
    assert llm.counts["executor_runs"] == 2
    assert any(a.startswith("Expert rev-expert:") for a in st["result"]["assumptions"])
    assert st["outcome"] == "accepted_with_open_points"
    assert orch.log(rid).verify() == (True, "ok")

    # second run (new process, same knowledge store): nothing is asked again
    seen2 = []
    orch2 = make_orch(tmp_path, cfg, script(recomputed=999, expert_questions=[
        "Should credit notes reduce revenue?"]), auto_decide=auto(seen=seen2))
    rid2 = orch2.start("scope_uc", QUESTION, user="outsider")
    st2 = orch2.wait(rid2, 20)
    assert st2["status"] == "done", st2["error"]
    assert DecisionKind.expert_review not in [r.kind for r in seen2]
    assert DecisionKind.conflict not in [r.kind for r in seen2]
    reused = events(orch2, rid2, "knowledge.reused")
    assert len(reused) == 3                                       # conflict + question + release
    assert orch2.log(rid2).verify() == (True, "ok")


def test_expert_topic_keyword_triggers_expert(tmp_path, cfg):
    seen = []
    orch = make_orch(tmp_path, cfg, script(), auto_decide=auto(seen=seen))
    rid = orch.start("scope_uc", "Should we build a new database for the revenue of category A?",
                     user="outsider")
    assert orch.wait(rid, 20)["status"] == "done"
    req = next(r for r in seen if r.kind == DecisionKind.expert_review)
    assert sorted(i["kind"] for i in req.items) == ["conflict", "topic"]   # one batch
    assert any("new database" in i["question"] for i in req.items)


def test_wrong_user_cannot_answer_expert_decision_and_inbox(tmp_path, cfg):
    orch = make_orch(tmp_path, cfg, script(recomputed=999))
    rid = orch.start("scope_uc", QUESTION, user="outsider")
    st = wait_for(lambda: (s := orch.get_state(rid))["pending_decisions"] and s)
    for p in st["pending_decisions"]:                              # clarify (Confirm)
        orch.submit_decision(Decision(request_id=p["id"], run_id=rid, choice=p["options"][0],
                                      user="outsider"))
    st = wait_for(lambda: (s := orch.get_state(rid))["status"] == "waiting_for_expert" and s)
    req = st["pending_decisions"][0]
    assert req["kind"] == "expert_review" and st["waiting_for_expert"]["questions"] == 2
    answers = {i["id"]: i["options"][0] for i in req["items"]}
    with pytest.raises(ValueError):                                # the asking user is not the expert
        orch.submit_decision(Decision(request_id=req["id"], run_id=rid, choice="Send answers",
                                      user="outsider", answers=answers))
    with pytest.raises(ValueError):                                # every question needs an answer
        orch.submit_decision(Decision(request_id=req["id"], run_id=rid, choice="Send answers",
                                      user=EXPERT, answers={}))

    api.set_orchestrator(orch)
    try:
        client = TestClient(api.app)
        inbox = client.get("/api/inbox", params={"user": EXPERT}).json()
        assert [r["id"] for r in inbox] == [req["id"]] and inbox[0]["asked_by"] == "outsider"
        assert client.get("/api/inbox", params={"user": "outsider"}).json() == []
        bad = client.post(f"/api/runs/{rid}/decisions", json={
            "request_id": req["id"], "choice": "Send answers", "user": "outsider",
            "answers": answers})
        assert bad.status_code == 400
        ok = client.post(f"/api/runs/{rid}/decisions", json={
            "request_id": req["id"], "choice": "Send answers", "user": EXPERT,
            "answers": answers})
        assert ok.status_code == 200, ok.text
        assert client.get("/api/inbox", params={"user": EXPERT}).json() == []
        orch.wait(rid, 20)
        st = orch.get_state(rid)
        assert st["status"] == "done", st["error"]
        rec = [e for e in events(orch, rid, "decision.received")
               if e.data["request"]["kind"] == "expert_review"]
        assert rec and rec[0].data["decision"]["user"] == EXPERT
        assert client.get(f"/api/runs/{rid}/log/verify").json()["ok"] is True
    finally:
        api.set_orchestrator(None)


def test_no_scopes_means_unchanged_behaviour(tmp_path, cfg):
    plain = cfg.model_copy(update={"scopes": [], "default_scope": None, "experts": []})
    seen = []
    orch = make_orch(tmp_path, plain, script(exec_sql=OUT_SQL), auto_decide=auto(seen=seen))
    rid = orch.start("scope_uc", QUESTION, user="outsider")
    st = orch.wait(rid, 20)
    assert st["status"] == "done", st["error"]
    t = [e.type for e in orch.events(rid)]
    assert "scope.selected" not in t and "tool.blocked" not in t
    assert DecisionKind.expert_review not in [r.kind for r in seen]
