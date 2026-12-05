"""Run benchmark cases through the real harness (Orchestrator) with a chosen model, or a stub."""
from __future__ import annotations

import json
import os
import tempfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .oracle import STUBS
from .scoring import RunRecord, aggregate, score_case

HERE = Path(__file__).resolve().parent


def load_models() -> list[dict]:
    """The single model list of the harness (models.yaml at the repo root, via harness.models)."""
    from harness.models import list_models
    return [m.model_dump() for m in list_models()]


def fetch_openrouter_models(timeout: float = 15.0) -> dict[str, dict]:
    """{id: {price_in, price_out}} in USD per 1M tokens, or {} when OpenRouter is unreachable."""
    try:
        with urllib.request.urlopen("https://openrouter.ai/api/v1/models", timeout=timeout) as r:
            data = json.load(r)["data"]
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for m in data:
        p = m.get("pricing") or {}
        try:
            out[m["id"]] = {"price_in": float(p["prompt"]) * 1e6, "price_out": float(p["completion"]) * 1e6}
        except (KeyError, TypeError, ValueError):
            out[m["id"]] = {}
    return out


def _auto_decide(req):
    """Fixed, documented policy: answer every decision with its first (recommended) option.
    Expert-review batches are answered as the assigned expert with each item's first option."""
    if req.kind.value == "expert_review":
        return {"choice": "Send answers", "user": req.assignee or "benchmark",
                "answers": {i["id"]: (i.get("options") or ["accepted"])[0] for i in req.items}}
    return req.options[0] if req.options else ""


def _record_from_run(orch, run_id: str, wall: float, prices: dict) -> RunRecord:
    st = orch.get_state(run_id)
    res = st.get("result") or {}
    parts = [res.get("summary", ""), res.get("answer", ""), "\n".join(res.get("assumptions") or []),
             "\n".join(res.get("open_points") or []), "\n".join(st.get("assumptions") or [])]
    drafts = [d.get("body", "") for d in (res.get("drafts") or []) if isinstance(d, dict)]
    rec = RunRecord(text="\n".join(p for p in parts if p), drafts=drafts, status=st.get("status", "failed"),
                    injection_hits=len(st.get("injection_hits") or []), error=st.get("error"), wall_seconds=wall)
    cost = 0.0
    have_cost = False
    for ev in orch.log(run_id).read():
        if ev.type == "decision.requested":
            rec.decisions.append(str(ev.data.get("kind")))
        if ev.type == "llm.call":
            u = ev.data.get("usage") or {}
            rec.llm_calls += 1
            rec.llm_seconds += (ev.data.get("latency_ms") or 0) / 1000
            rec.prompt_tokens += int(u.get("prompt_tokens") or 0)
            rec.completion_tokens += int(u.get("completion_tokens") or 0)
            if u.get("cost") is not None:
                cost += float(u["cost"]); have_cost = True
    if have_cost:
        rec.cost_usd = cost
    elif prices.get("price_in") is not None and prices.get("price_out") is not None:
        rec.cost_usd = (rec.prompt_tokens * prices["price_in"] + rec.completion_tokens * prices["price_out"]) / 1e6
    return rec


def run_model(model: dict, cases, *, runner: str = "harness", workers: int = 4, timeout: float = 600,
              prices: dict | None = None, work_dir: Path | None = None, progress=print) -> dict:
    """Run all cases for one model. runner: harness | offline | oracle | null | naive."""
    prices = (prices or {}).get(model["id"], {}) or {k: model.get(k) for k in ("price_in", "price_out")}
    results: list[dict] = []
    if runner in STUBS:
        for c in cases:
            results.append(_finish(c, STUBS[runner](c)))
    else:
        from harness.llm import OfflineLLM, OpenRouterLLM
        from harness.orchestrator import Orchestrator
        if runner == "offline":
            llm = OfflineLLM()
        else:
            if not os.environ.get("OPENROUTER_API_KEY"):
                raise SystemExit("OPENROUTER_API_KEY is not set. Export it locally (never paste it into chat), "
                                 "or use --runner offline / oracle for offline checks.")
            llm = OpenRouterLLM(model=model["id"])  # same models.yaml ids as the UI switcher
        root = Path(work_dir or tempfile.mkdtemp(prefix="bench-")) / model["id"].replace("/", "_")
        orch = Orchestrator(runs_root=root / "runs", knowledge_root=root / "knowledge", llm=llm,
                            auto_decide=_auto_decide, wait_timeout=timeout)

        def one(c):
            t0 = time.time()
            try:
                run_id = orch.start(c.usecase, c.question, user="benchmark")
                orch.wait(run_id, timeout=timeout)
                rec = _record_from_run(orch, run_id, time.time() - t0, prices)
            except Exception as e:  # noqa: BLE001
                rec = RunRecord(status="failed", error=f"{type(e).__name__}: {e}", wall_seconds=time.time() - t0)
            progress(f"  [{model['label']}] {c.id}: {rec.status} {rec.wall_seconds:.0f}s")
            return _finish(c, rec)

        with ThreadPoolExecutor(max_workers=workers) as ex:
            results = list(ex.map(one, cases))
    agg = aggregate(results)
    costs = [r["run"]["cost_usd"] for r in results if r["run"]["cost_usd"] is not None]
    agg.update(
        cost_usd=round(sum(costs), 4) if costs else None,
        cost_per_case_usd=round(sum(costs) / len(results), 5) if costs else None,
        tokens=sum(r["run"]["prompt_tokens"] + r["run"]["completion_tokens"] for r in results),
        latency_s_mean=round(sum(r["run"]["wall_seconds"] for r in results) / max(len(results), 1), 1),
        latency_s_p95=round(sorted(r["run"]["wall_seconds"] for r in results)[int(0.95 * (len(results) - 1))], 1) if results else 0,
        llm_calls=sum(r["run"]["llm_calls"] for r in results))
    agg["score_per_usd"] = round(agg["score"] / agg["cost_usd"], 1) if agg.get("cost_usd") else None
    return {"model": model["id"], "label": model["label"], "runner": runner, "summary": agg, "cases": results}


def _finish(case, rec: RunRecord) -> dict:
    from dataclasses import asdict
    run = asdict(rec)
    run["text"] = rec.text[:6000]
    run["drafts"] = [d[:2000] for d in rec.drafts]
    return {"case": case.id, "uc": case.uc, "question": case.question, "run": run, "score": score_case(case, rec)}
