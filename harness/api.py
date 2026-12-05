"""HTTP API + static UI of the harness.

Use-case agnostic: everything shown comes from the use-case config and the
run's audit-log events. The API never interprets a use case.

Run:  python -m harness.api        (or: uvicorn harness.api:app --port 8000)
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
from enum import Enum
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .audit import AuditLog, verify_events
from .contracts import Decision, Event, Scope

ROOT = Path(__file__).resolve().parent.parent
UI_DIR = ROOT / "ui"
TERMINAL = {"done", "failed", "escalated", "interrupted"}

app = FastAPI(title="Agent Harness", version="1.0")

# --------------------------------------------------------------------------- #
# Lazy singletons (tests can inject fakes with set_orchestrator / set_hub)
# --------------------------------------------------------------------------- #
_lock = threading.Lock()
_orch: Any = None
_hub: Any = None


def get_orchestrator():
    global _orch
    with _lock:
        if _orch is None:
            from .orchestrator import Orchestrator  # imported lazily: built in parallel
            _orch = Orchestrator()
        return _orch


def set_orchestrator(orch) -> None:
    global _orch
    _orch = orch


def get_hub():
    global _hub
    if _hub is not None:
        return _hub
    hub = getattr(get_orchestrator(), "hub", None)
    if hub is None:
        from .knowledge import KnowledgeHub
        hub = KnowledgeHub()
    _hub = hub
    return _hub


def set_hub(hub) -> None:
    global _hub
    _hub = hub


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _plain(obj: Any) -> Any:
    """Turn pydantic models / enums / nested containers into JSON-able data."""
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, dict):
        return {str(k): _plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_plain(v) for v in obj]
    if hasattr(obj, "__dict__") and not isinstance(obj, type) and obj.__class__.__module__ != "builtins":
        return {k: _plain(v) for k, v in vars(obj).items() if not k.startswith("_")}
    return obj


def _err(status: int, msg: str):
    raise HTTPException(status_code=status, detail=msg)


def _call(fn, *args, **kwargs):
    """Call into the backend and surface errors as readable HTTP errors."""
    try:
        return fn(*args, **kwargs)
    except HTTPException:
        raise
    except KeyError as e:
        _err(404, f"not found: {e}")
    except (ValueError, PermissionError) as e:
        _err(400, str(e))
    except FileNotFoundError as e:
        _err(404, str(e))
    except Exception as e:  # never hide backend errors from the user
        _err(500, f"{type(e).__name__}: {e}")


def _state(run_id: str) -> dict:
    orch = get_orchestrator()
    st = _call(orch.get_state, run_id)
    if st is None:
        _err(404, f"run {run_id} not found")
    st = _plain(st)
    if isinstance(st, dict):
        st.setdefault("id", st.get("run_id", run_id))
        st.setdefault("run_id", st["id"])
    return st


def _audit_log(run_id: str):
    """The run's AuditLog (or something with read()) from the orchestrator."""
    orch = get_orchestrator()
    for name in ("log", "get_log", "audit_log"):
        fn = getattr(orch, name, None)
        if callable(fn):
            log = _call(fn, run_id)
            if log is not None:
                return log
    root = getattr(orch, "runs_root", None) or getattr(orch, "root", None) or "runs"
    log = AuditLog(run_id, root=root)
    if not log.path.exists():
        _err(404, f"no audit log for run {run_id}")
    return log


def _read_events(log) -> list[Event]:
    if hasattr(log, "read"):
        evs = log.read()
    else:
        evs = list(log)
    return [e if isinstance(e, Event) else Event.model_validate(e) for e in evs]


def _events(run_id: str) -> list[Event]:
    return _read_events(_audit_log(run_id))


def _status_of(run_id: str) -> str | None:
    try:
        st = get_orchestrator().get_state(run_id)
    except Exception:
        return None
    st = _plain(st)
    if not isinstance(st, dict):
        return None
    if st.get("live") is False or st.get("status_note"):
        return "interrupted"  # not running in this process: nothing new will arrive
    return st.get("status")


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@app.get("/api/health")
def health():
    """LLM mode as the running orchestrator sees it (falls back to the environment)."""
    llm = getattr(get_orchestrator_safe(), "llm", None)
    if llm is None:
        mode = "openrouter" if os.environ.get("OPENROUTER_API_KEY") else "offline"
        model = os.environ.get("HARNESS_MODEL")
        if mode == "openrouter" and not model:
            from .models import default_model
            model = default_model()
    else:
        name = type(llm).__name__.lower()
        if getattr(llm, "offline", False) or "offline" in name:
            mode = "offline"
        elif "openrouter" in name:
            mode = "openrouter"
        else:
            mode = name.removesuffix("llm") or "custom"
        model = getattr(llm, "model", None)
    if mode == "offline":
        model = "offline (deterministic, no model)"
    return {"ok": True, "llm": {"mode": mode, "model": model}}


def get_orchestrator_safe():
    try:
        return get_orchestrator()
    except Exception:
        return None


@app.get("/api/models")
def models():
    """The models a user can pick per run (from models.yaml) and the default."""
    from .models import default_model, list_models
    return {"default": default_model(), "models": [m.model_dump() for m in list_models()],
            "live": bool(os.environ.get("OPENROUTER_API_KEY"))}


@app.get("/api/usecases")
def usecases():
    from .config import list_usecases
    return [_plain(u) for u in _call(list_usecases)]


class StartRun(BaseModel):
    usecase: str
    question: str
    user: str = "demo-user"
    model: str | None = None     # OpenRouter id from models.yaml; None = default


@app.post("/api/runs")
def start_run(body: StartRun):
    if not body.question.strip():
        _err(400, "question must not be empty")
    run_id = _call(get_orchestrator().start, body.usecase, body.question, body.user,
                   body.model or None)
    return {"run_id": run_id, "id": run_id}


@app.get("/api/runs")
def list_runs():
    orch = get_orchestrator()
    runs = _plain(_call(orch.list_runs)) or []
    out = []
    for r in runs:
        if isinstance(r, str):
            r = {"id": r}
        r.setdefault("id", r.get("run_id"))
        r.setdefault("run_id", r["id"])
        out.append(r)
    return out


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    return _state(run_id)


@app.get("/api/runs/{run_id}/events")
async def run_events(run_id: str, request: Request, follow: bool = True):
    """SSE: replay every logged event, then stream new ones as they are appended.

    Reads the hash-chained log itself (not an in-memory copy), so what the UI shows
    is exactly what was audited. `follow=false` replays and closes.
    """
    log = _audit_log(run_id)

    async def gen():
        sent = 0
        idle = 0.0
        ticks = 0
        yield "retry: 2000\n\n"
        while True:
            try:
                evs = _read_events(log)
            except Exception as e:  # surface, don't hide
                yield f"event: error\ndata: {json.dumps({'error': str(e)})}\n\n"
                evs = []
            for ev in evs[sent:]:
                yield f"id: {ev.seq}\nevent: harness\ndata: {ev.model_dump_json()}\n\n"
            if len(evs) > sent:
                sent, idle = len(evs), 0.0
            if not follow:
                yield "event: end\ndata: {}\n\n"
                return
            if await request.is_disconnected():
                return
            status = _status_of(run_id)
            if status in TERMINAL and idle >= 2.0:
                yield f"event: end\ndata: {json.dumps({'status': status})}\n\n"
                return
            await asyncio.sleep(0.3)
            idle += 0.3
            ticks += 1
            if ticks % 50 == 0:
                yield ": keepalive\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class DecisionBody(BaseModel):
    request_id: str
    choice: str
    remember: bool = False
    promote_to: Scope | None = None
    user: str = "demo-user"
    comment: str | None = None
    answers: dict[str, str] = {}               # expert_review: question id -> answer


@app.post("/api/runs/{run_id}/decisions")
def post_decision(run_id: str, body: DecisionBody):
    if not body.choice.strip():
        _err(400, "choice must not be empty")
    d = Decision(run_id=run_id, **body.model_dump())
    _call(get_orchestrator().submit_decision, d)
    return {"ok": True, "decision": d.model_dump(mode="json")}


@app.get("/api/inbox")
def inbox(user: str = "demo-user"):
    """Pending decisions assigned to `user` (experts) or of runs `user` started, across runs."""
    fn = getattr(get_orchestrator(), "inbox", None)
    if not callable(fn):
        return []
    return _plain(_call(fn, user))


@app.get("/api/runs/{run_id}/log")
def run_log(run_id: str, view: str = Query("user", pattern="^(user|tech)$")):
    evs = _events(run_id)
    if view == "user":
        evs = [e for e in evs if e.audience == "user"]
    return [e.model_dump(mode="json") for e in evs]


@app.get("/api/runs/{run_id}/log/verify")
def run_log_verify(run_id: str):
    log = _audit_log(run_id)
    try:
        evs = _read_events(log)
    except Exception as e:  # unparsable line = tampered
        return {"ok": False, "message": f"log unreadable: {e}", "count": None}
    ok, msg = verify_events(evs)
    return {"ok": ok, "message": msg, "count": len(evs),
            "last_hash": evs[-1].hash if evs else None}


@app.get("/api/runs/{run_id}/export")
def run_export(run_id: str):
    log = _audit_log(run_id)
    path = getattr(log, "path", None)
    if path is not None and Path(path).exists():
        body = Path(path).read_bytes()
    else:
        body = "".join(e.model_dump_json() + "\n" for e in _read_events(log)).encode()
    return Response(body, media_type="application/x-ndjson", headers={
        "Content-Disposition": f'attachment; filename="audit-{run_id}.jsonl"'})


@app.get("/api/knowledge")
def knowledge(user: str = "demo-user", usecase: str | None = None):
    """Entries visible to `user`. With `usecase`, its knowledge sources are loaded and
    department entries are limited to that use case's department (from the config)."""
    hub = _call(get_hub)
    department = None
    if usecase:
        from .config import load_usecase
        cfg = _call(load_usecase, usecase)
        department = cfg.department
        if hasattr(hub, "load_sources"):
            _call(hub.load_sources, cfg)
    try:
        entries = _call(hub.list_entries, user=user)
    except HTTPException as e:
        if "TypeError" not in str(e.detail):
            raise
        entries = _call(hub.list_entries)
    entries = [_plain(e) for e in entries or []]
    # a user sees: own user-scope entries, all department and general entries
    entries = [e for e in entries if e.get("scope") != "user" or e.get("owner") == user]
    if department:
        entries = [e for e in entries if e.get("scope") != "department" or e.get("owner") == department]
    out = []
    for e in entries:
        hist = []
        hfn = getattr(hub, "history", None)
        if hfn and e.get("key"):
            try:
                hist = [_plain(h) for h in hfn(e["key"])]
            except Exception:
                hist = []
        e["history"] = hist
        out.append(e)
    return out


class PromoteBody(BaseModel):
    to: Scope
    by: str = "demo-user"


@app.post("/api/knowledge/{entry_id}/promote")
def promote(entry_id: str, body: PromoteBody):
    hub = _call(get_hub)
    entry = _call(hub.promote, entry_id, body.to, body.by)
    return _plain(entry)


# --------------------------------------------------------------------------- #
# Static UI
# --------------------------------------------------------------------------- #
@app.get("/", include_in_schema=False)
def index():
    f = UI_DIR / "index.html"
    if not f.exists():
        return JSONResponse({"error": "ui/index.html missing"}, status_code=500)
    return FileResponse(f, headers={"Cache-Control": "no-cache"})


if UI_DIR.exists():
    app.mount("/ui", StaticFiles(directory=UI_DIR), name="ui")


def main():
    import uvicorn
    uvicorn.run(app, host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()
