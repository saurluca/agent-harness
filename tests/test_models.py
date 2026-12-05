"""Model list (models.yaml), per-run model choice and its logging."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from harness import api
from harness.models import default_model, list_models, resolve_model
from harness.orchestrator import Orchestrator


def test_models_yaml_is_the_single_list(monkeypatch):
    monkeypatch.delenv("HARNESS_MODEL", raising=False)
    ids = [m.id for m in list_models()]
    assert default_model() == "deepseek/deepseek-v4.1-flash"
    assert default_model() in ids and len(ids) >= 3 and len(set(ids)) == len(ids)
    assert all(m.price_in is not None and m.price_out is not None for m in list_models())


def test_resolve_model(monkeypatch):
    monkeypatch.delenv("HARNESS_MODEL", raising=False)
    assert resolve_model(None) == default_model()
    assert resolve_model("anthropic/claude-haiku-5.5") == "anthropic/claude-haiku-5.5"
    with pytest.raises(ValueError):
        resolve_model("some/unknown-model")


class _FakeOpenRouter:   # stands in for OpenRouterLLM without network
    def __init__(self, model=None):
        self.model = model or "deepseek/deepseek-v4.1-flash"


def test_per_run_llm_is_created_for_chosen_model(tmp_path, monkeypatch):
    _FakeOpenRouter.__name__ = "OpenRouterLLM"
    orch = Orchestrator(runs_root=tmp_path / "runs", knowledge_root=tmp_path / "ks",
                        llm=_FakeOpenRouter())
    assert orch._llm_for(None) is orch.llm
    haiku = orch._llm_for("anthropic/claude-haiku-5.5")
    assert haiku.model == "anthropic/claude-haiku-5.5"
    assert orch._llm_for("anthropic/claude-haiku-5.5") is haiku   # cached


def test_offline_run_logs_requested_model(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    from harness.llm import OfflineLLM
    orch = Orchestrator(runs_root=tmp_path / "runs", knowledge_root=tmp_path / "ks",
                        llm=OfflineLLM(), wait_timeout=5, auto_decide=lambda r: r.options[0] if r.options else "ok")
    with pytest.raises(ValueError):
        orch.start("uc1_sales_kpis", "Umsatz?", model="nope/nope")
    rid = orch.start("uc1_sales_kpis", "Wie hoch war der Umsatz 2024?", model="z-ai/glm-5.3-flash")
    orch.wait(rid, timeout=60)
    started = next(e for e in orch.events(rid) if e.type == "run.started")
    assert started.data["model_requested"] == "z-ai/glm-5.3-flash"
    assert orch.get_state(rid)["model_requested"] == "z-ai/glm-5.3-flash"


def test_api_models_endpoint():
    c = TestClient(api.app)
    r = c.get("/api/models")
    assert r.status_code == 200
    body = r.json()
    assert body["default"] in [m["id"] for m in body["models"]]
