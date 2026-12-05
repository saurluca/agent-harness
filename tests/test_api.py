"""API tests: a small fake orchestrator (real AuditLog + real KnowledgeHub in tmp dirs),
plus an end-to-end smoke test against the real Orchestrator when it is importable."""
from __future__ import annotations

import json
import os
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from harness import api
from harness.audit import AuditLog
from harness.contracts import Decision, DecisionKind, DecisionRequest, Event, Role, RunResult


class FakeOrchestrator:
    def __init__(self, root):
        self.root = root
        self.runs: dict[str, dict] = {}
        self.logs: dict[str, AuditLog] = {}
        self.llm = None

    def start(self, usecase_id, question, user, model=None):
        if usecase_id == "missing":
            raise KeyError(usecase_id)
        rid = "run-" + uuid.uuid4().hex[:8]
        log = AuditLog(rid, root=self.root)
        self.logs[rid] = log
        self.runs[rid] = {"id": rid, "usecase": usecase_id, "question": question, "user": user,
                          "status": "waiting_for_user"}
        log.append(Event(run_id=rid, type="run.started", summary="Run started", data={"question": question}))
        log.append(Event(run_id=rid, type="llm.call", role=Role.clarifier, summary="LLM call",
                         audience="tech", data={"model": "fake"}))
        req = DecisionRequest(id="req-1", run_id=rid, kind=DecisionKind.clarify,
                              question="Which meaning?", options=["A", "B"])
        log.append(Event(run_id=rid, type="decision.requested", role=Role.clarifier,
                         summary="Need a decision", data=req.model_dump(mode="json")))
        return rid

    def submit_decision(self, d: Decision):
        run = self.runs[d.run_id]
        if run["status"] != "waiting_for_user":
            raise ValueError("no open decision")
        log = self.logs[d.run_id]
        log.append(Event(run_id=d.run_id, type="decision.received", summary=f"User chose {d.choice}",
                         data=d.model_dump(mode="json")))
        log.append(Event(run_id=d.run_id, type="result", summary="Result ready",
                         data=RunResult(answer="**done**").model_dump(mode="json")))
        log.append(Event(run_id=d.run_id, type="run.finished", summary="Finished", data={"status": "done"}))
        run["status"] = "done"

    def get_state(self, run_id):
        return self.runs[run_id]

    def list_runs(self):
        return list(self.runs.values())

    def log(self, run_id):
        if run_id not in self.logs:
            raise KeyError(run_id)
        return self.logs[run_id]


@pytest.fixture()
def client(tmp_path):
    from harness.knowledge import KnowledgeHub
    prev_o, prev_h = api._orch, api._hub
    api.set_orchestrator(FakeOrchestrator(tmp_path / "runs"))
    api.set_hub(KnowledgeHub(root=tmp_path / "ks"))
    yield TestClient(api.app)
    api._orch, api._hub = prev_o, prev_h


def _sse_events(text: str) -> list[dict]:
    out = []
    for block in text.split("\n\n"):
        lines = block.splitlines()
        if "event: harness" in lines:
            data = "".join(l[6:] for l in lines if l.startswith("data: "))
            out.append(json.loads(data))
    return out


def test_health_and_ui(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["llm"]["mode"] in ("offline", "openrouter")
    r = client.get("/")
    assert r.status_code == 200 and "Agent Harness" in r.text
    assert client.get("/ui/app.js").status_code == 200


def test_usecases(client):
    r = client.get("/api/usecases")
    assert r.status_code == 200
    ucs = r.json()
    assert isinstance(ucs, list)
    for u in ucs:
        assert {"id", "title", "department"} <= set(u)


def test_run_flow(client):
    r = client.post("/api/runs", json={"usecase": "x", "question": "q?", "user": "u1"})
    assert r.status_code == 200
    rid = r.json()["run_id"]

    assert any(x["id"] == rid for x in client.get("/api/runs").json())
    assert client.get(f"/api/runs/{rid}").json()["status"] == "waiting_for_user"

    # SSE replays everything logged so far (replay-only mode closes the stream)
    r = client.get(f"/api/runs/{rid}/events?follow=false")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    evs = _sse_events(r.text)
    assert [e["type"] for e in evs] == ["run.started", "llm.call", "decision.requested"]

    # user view hides tech events
    assert [e["type"] for e in client.get(f"/api/runs/{rid}/log?view=user").json()] == \
        ["run.started", "decision.requested"]
    assert len(client.get(f"/api/runs/{rid}/log?view=tech").json()) == 3
    assert client.get(f"/api/runs/{rid}/log?view=bogus").status_code == 422

    # decision
    r = client.post(f"/api/runs/{rid}/decisions", json={"request_id": "req-1", "choice": "A",
                                                        "remember": True, "user": "u1"})
    assert r.status_code == 200, r.text
    assert client.get(f"/api/runs/{rid}").json()["status"] == "done"
    # backend errors are surfaced, not swallowed
    r = client.post(f"/api/runs/{rid}/decisions", json={"request_id": "req-1", "choice": "A"})
    assert r.status_code == 400 and "no open decision" in r.json()["detail"]
    assert client.post(f"/api/runs/{rid}/decisions", json={"request_id": "req-1", "choice": " "}).status_code == 400

    # live stream: run is terminal -> replays all and ends by itself
    r = client.get(f"/api/runs/{rid}/events")
    types = [e["type"] for e in _sse_events(r.text)]
    assert types[-3:] == ["decision.received", "result", "run.finished"]
    assert "event: end" in r.text

    # verify + export
    v = client.get(f"/api/runs/{rid}/log/verify").json()
    assert v["ok"] is True and v["count"] == 6
    r = client.get(f"/api/runs/{rid}/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    lines = [json.loads(l) for l in r.text.splitlines() if l.strip()]
    assert [l["seq"] for l in lines] == list(range(1, 7))

    # tamper with the log -> verify reports it
    log = api._orch.logs[rid]
    raw = log.path.read_text().splitlines()
    rec = json.loads(raw[1]); rec["summary"] = "edited"; raw[1] = json.dumps(rec)
    log.path.write_text("\n".join(raw) + "\n")
    v = client.get(f"/api/runs/{rid}/log/verify").json()
    assert v["ok"] is False and "modified" in v["message"]


def test_errors(client):
    assert client.get("/api/runs/nope").status_code == 404
    assert client.get("/api/runs/nope/log/verify").status_code == 404
    assert client.post("/api/runs", json={"usecase": "missing", "question": "q"}).status_code == 404
    assert client.post("/api/runs", json={"usecase": "x", "question": "  "}).status_code == 400


def test_knowledge_and_promote(client):
    hub = api._hub
    d = Decision(request_id="r", run_id="run-x", choice="A", user="u1")
    e = hub.record_decision(d, "Some concept", "Use A", user="u1", department="Dept")
    other = hub.record_decision(d, "Other", "secret", user="u2", department="Dept")

    ents = client.get("/api/knowledge?user=u1").json()
    ids = {x["id"] for x in ents}
    assert e.id in ids and other.id not in ids
    assert all("history" in x for x in ents)

    r = client.post(f"/api/knowledge/{e.id}/promote", json={"to": "department", "by": "u1"})
    assert r.status_code == 200, r.text
    assert r.json()["scope"] == "department"
    scopes = {x["scope"] for x in client.get("/api/knowledge?user=u1").json()}
    assert {"user", "department"} <= scopes
    assert client.post("/api/knowledge/nope/promote", json={"to": "general", "by": "u1"}).status_code == 404
    assert client.post(f"/api/knowledge/{e.id}/promote", json={"to": "bogus", "by": "u1"}).status_code == 422


# --------------------------------------------------------------------------- #
# Real orchestrator (offline LLM), skipped while it does not exist yet
# --------------------------------------------------------------------------- #
def test_real_orchestrator_end_to_end(tmp_path, monkeypatch):
    orch_mod = pytest.importorskip("harness.orchestrator")
    from harness.config import list_usecases
    ucs = list_usecases()
    if not ucs:
        pytest.skip("no use cases configured")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)  # runs/ and knowledge_store/ land in tmp
    prev_o, prev_h = api._orch, api._hub
    api._orch, api._hub = None, None
    try:
        c = TestClient(api.app)
        assert c.get("/api/health").json()["llm"]["mode"] == "offline"
        uc = ucs[0]
        q = uc.example_questions[0] if uc.example_questions else "What can you tell me?"
        rid = c.post("/api/runs", json={"usecase": uc.id, "question": q, "user": "tester"}).json()["run_id"]
        answered: set[str] = set()
        deadline = time.time() + 90
        status = None
        while time.time() < deadline:
            status = c.get(f"/api/runs/{rid}").json().get("status")
            evs = c.get(f"/api/runs/{rid}/log?view=tech").json()
            for ev in evs:
                if ev["type"] == "decision.requested":
                    req = ev["data"].get("request", ev["data"])
                    if req["id"] not in answered:
                        answered.add(req["id"])
                        choice = (req.get("options") or ["ok"])[0]
                        body = {"request_id": req["id"], "choice": choice, "user": "tester"}
                        if req.get("assignee"):   # expert_review: only the assigned expert answers
                            body |= {"user": req["assignee"], "answers": {
                                i["id"]: i["options"][0] for i in req.get("items", [])}}
                        r = c.post(f"/api/runs/{rid}/decisions", json=body)
                        assert r.status_code == 200, r.text
            if status in ("done", "failed", "escalated"):
                break
            time.sleep(0.3)
        assert status in ("done", "failed", "escalated"), status
        assert c.get(f"/api/runs/{rid}/log/verify").json()["ok"] is True
        replay = _sse_events(c.get(f"/api/runs/{rid}/events?follow=false").text)
        assert replay and replay[0]["seq"] == 1
        assert c.get(f"/api/runs/{rid}/export").status_code == 200
        assert c.get("/api/knowledge?user=tester").status_code == 200
    finally:
        api._orch, api._hub = prev_o, prev_h
