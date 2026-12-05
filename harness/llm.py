"""LLM access for the harness.

The harness is its own orchestrator and calls models directly. Every call is
written to the audit log as an `llm.call` event (audience tech) with model, role,
prompt hash, the (truncated) messages, the response, latency and token usage, so
the technical department can reproduce each step.

Providers:
- OpenRouterLLM: real model via the OpenAI SDK against OpenRouter.
- ScriptedLLM:   replays given responses (tests).
- OfflineLLM:    deterministic fallback when no API key is set; produces minimal
                 valid outputs per role and says clearly "offline mode, no model".
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .contracts import Event, Role

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
from .models import FALLBACK_DEFAULT as DEFAULT_MODEL  # noqa: E402  (real list: models.yaml)
OFFLINE_NOTE = "offline mode, no model"
MAX_LOGGED_CHARS = 4000


# --------------------------------------------------------------------------- #
# Response type + JSON helpers
# --------------------------------------------------------------------------- #
@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: list[dict] = field(default_factory=list)   # [{id, name, arguments: dict}]
    model: str = ""
    usage: dict = field(default_factory=dict)

    def json(self) -> dict | None:
        return extract_json(self.content)


def extract_json(text: str | None) -> dict | None:
    """Parse a JSON object from model text: plain, fenced, or embedded in prose."""
    if not text:
        return None
    text = text.strip()
    try:
        val = json.loads(text)
        return val if isinstance(val, dict) else None
    except Exception:
        pass
    for m in re.finditer(r"```(?:json)?\s*(.*?)```", text, re.S):
        try:
            val = json.loads(m.group(1).strip())
            if isinstance(val, dict):
                return val
        except Exception:
            continue
    # first balanced {...} that parses
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        val = json.loads(text[start:i + 1])
                        if isinstance(val, dict):
                            return val
                    except Exception:
                        pass
                    break
        start = text.find("{", start + 1)
    return None


def tool_call(name: str, call_id: str | None = None, **arguments) -> LLMResponse:
    """Helper (tests/scripts): a response that asks for one tool call."""
    return LLMResponse(content="", tool_calls=[{"id": call_id or f"call_{name}", "name": name,
                                                "arguments": arguments}])


def _truncate(s: str, n: int = MAX_LOGGED_CHARS) -> str:
    return s if len(s) <= n else s[:n] + f"... [truncated {len(s) - n} chars]"


def _msg_for_log(m: dict) -> dict:
    out = dict(m)
    if isinstance(out.get("content"), str):
        out["content"] = _truncate(out["content"])
    return out


def prompt_hash(messages: list[dict], tools: list[dict] | None, model: str) -> str:
    raw = json.dumps({"model": model, "messages": messages, "tools": tools or []},
                     sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _role_enum(role) -> Role | None:
    try:
        return Role(role) if role is not None else None
    except ValueError:
        return None


# --------------------------------------------------------------------------- #
# Base class: logging + retries
# --------------------------------------------------------------------------- #
class LLM:
    model: str = "unknown"
    offline: bool = False
    max_attempts: int = 3
    backoff_s: float = 1.0

    def complete(self, messages: list[dict], *, json_schema: dict | None = None,
                 tools: list[dict] | None = None, role: str | Role | None = None,
                 run_log=None, json_mode: bool = False) -> LLMResponse:
        want_json = json_mode or json_schema is not None
        role_s = role.value if isinstance(role, Role) else role
        phash = prompt_hash(messages, tools, self.model)
        t0 = time.time()
        attempt, err, resp = 0, None, None
        while attempt < self.max_attempts:
            attempt += 1
            try:
                resp = self._complete(messages, tools=tools, want_json=want_json,
                                      json_schema=json_schema, role=role_s)
                err = None
                break
            except Exception as e:  # noqa: BLE001
                err = e
                if not self._is_transient(e) or attempt >= self.max_attempts:
                    break
                time.sleep(self.backoff_s * (2 ** (attempt - 1)))
        latency_ms = int((time.time() - t0) * 1000)
        if run_log is not None:
            data = {
                "model": (resp.model if resp and resp.model else self.model),
                "provider": type(self).__name__, "role": role_s,
                "prompt_sha256": phash, "temperature": 0, "json": want_json,
                "tools": [t.get("function", t).get("name") for t in (tools or [])],
                "messages": [_msg_for_log(m) for m in messages],
                "latency_ms": latency_ms, "attempts": attempt,
            }
            if resp is not None:
                data["response"] = {"content": _truncate(resp.content or ""),
                                    "tool_calls": resp.tool_calls}
                data["usage"] = resp.usage
            if err is not None:
                data["error"] = f"{type(err).__name__}: {err}"
            summary = (f"Model call ({role_s or 'agent'}) failed: {type(err).__name__}" if err
                       else f"Model call for {role_s or 'agent'} ({latency_ms} ms)")
            run_log.append(Event(run_id=run_log.run_id, type="llm.call", role=_role_enum(role_s),
                                 summary=summary, data=data, audience="tech"))
        if err is not None:
            raise err
        return resp

    def _is_transient(self, e: Exception) -> bool:
        return False

    def _complete(self, messages, *, tools, want_json, json_schema, role) -> LLMResponse:
        raise NotImplementedError


# --------------------------------------------------------------------------- #
# OpenRouter
# --------------------------------------------------------------------------- #
class OpenRouterLLM(LLM):
    def __init__(self, model: str | None = None, api_key: str | None = None,
                 base_url: str = OPENROUTER_BASE_URL, timeout: float = 120.0):
        from openai import OpenAI
        key = api_key or os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise RuntimeError("OPENROUTER_API_KEY is not set")
        from .models import default_model
        self.model = model or default_model()
        self.client = OpenAI(base_url=base_url, api_key=key, timeout=timeout, max_retries=0)
        self._json_format_ok = True

    def _is_transient(self, e: Exception) -> bool:
        import openai
        if isinstance(e, (openai.APIConnectionError, openai.APITimeoutError,
                          openai.RateLimitError, openai.InternalServerError)):
            return True
        status = getattr(e, "status_code", None)
        return status in (408, 409, 429, 500, 502, 503, 504)

    def _complete(self, messages, *, tools, want_json, json_schema, role) -> LLMResponse:
        import openai
        kwargs: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": 0}
        if tools:
            kwargs["tools"] = tools
        if want_json and not tools and self._json_format_ok:
            kwargs["response_format"] = {"type": "json_object"}
        try:
            r = self.client.chat.completions.create(**kwargs)
        except openai.BadRequestError:
            if "response_format" not in kwargs:
                raise
            # some models do not support json mode: fall back to prompt-only JSON
            self._json_format_ok = False
            kwargs.pop("response_format")
            r = self.client.chat.completions.create(**kwargs)
        if not getattr(r, "choices", None):
            raise RuntimeError(f"empty response from model: {getattr(r, 'error', None) or r}")
        msg = r.choices[0].message
        calls = []
        for tc in (msg.tool_calls or []):
            raw = tc.function.arguments or "{}"
            try:
                args = json.loads(raw)
            except Exception:
                args = extract_json(raw) or {"_unparsed_arguments": raw}
            calls.append({"id": tc.id, "name": tc.function.name, "arguments": args})
        usage = r.usage.model_dump() if getattr(r, "usage", None) else {}
        return LLMResponse(content=msg.content or "", tool_calls=calls,
                           model=getattr(r, "model", self.model) or self.model, usage=usage)


# --------------------------------------------------------------------------- #
# Scripted (tests)
# --------------------------------------------------------------------------- #
class ScriptedLLM(LLM):
    """Replays responses. `script` is either
    - a list consumed in order (items: LLMResponse | dict (-> JSON content) | str | callable),
    - a callable(messages, role, tools) -> item,
    - a dict {role: list | callable} for per-role scripts.
    A callable item is called with (messages, role, tools). Exhaustion raises."""

    model = "scripted"

    def __init__(self, script):
        self.script = script
        self.calls: list[dict] = []
        self._pos: dict[str, int] = {}

    def _next(self, key, seq):
        i = self._pos.get(key, 0)
        if i >= len(seq):
            raise RuntimeError(f"ScriptedLLM: no scripted response left for {key!r}")
        self._pos[key] = i + 1
        return seq[i]

    def _complete(self, messages, *, tools, want_json, json_schema, role) -> LLMResponse:
        self.calls.append({"role": role, "messages": messages, "tools": tools})
        s = self.script
        if isinstance(s, dict):
            if role not in s:
                raise RuntimeError(f"ScriptedLLM: no script for role {role!r}")
            s = s[role]
            item = s(messages, role, tools) if callable(s) else self._next(role, s)
        elif callable(s):
            item = s(messages, role, tools)
        else:
            item = self._next("*", s)
        if callable(item) and not isinstance(item, LLMResponse):
            item = item(messages, role, tools)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, LLMResponse):
            return LLMResponse(item.content, list(item.tool_calls), item.model or self.model,
                               dict(item.usage))
        if isinstance(item, (dict, list)):
            return LLMResponse(content=json.dumps(item, ensure_ascii=False), model=self.model)
        return LLMResponse(content=str(item), model=self.model)


# --------------------------------------------------------------------------- #
# Offline (no key)
# --------------------------------------------------------------------------- #
class OfflineLLM(LLM):
    """Deterministic stand-in. It makes no claims about the data; it only lets
    the pipeline run end to end and states clearly that no model was used."""

    model = "offline"
    offline = True

    @staticmethod
    def _tool_names(tools):
        return [t.get("function", t).get("name") for t in (tools or [])]

    @staticmethod
    def _called(messages) -> set[str]:
        names = set()
        for m in messages:
            for tc in m.get("tool_calls") or []:
                names.add((tc.get("function") or {}).get("name") or tc.get("name"))
        return names

    @staticmethod
    def _question(messages) -> str:
        for m in messages:
            if m.get("role") == "user":
                d = extract_json(m.get("content") or "")
                if d and isinstance(d.get("question"), str):
                    return d["question"]
                return (m.get("content") or "")[:500]
        return ""

    def _complete(self, messages, *, tools, want_json, json_schema, role) -> LLMResponse:
        names, called = self._tool_names(tools), self._called(messages)
        q = self._question(messages)
        # one deterministic exploration step so the log shows real tool use
        explore = {"clarifier": ["knowledge_search"], "planner": ["list_tables"],
                   "executor": ["list_tables"], "checker": []}.get(role or "", [])
        for t in explore:
            if t in names and t not in called:
                args = {"query": q} if t == "knowledge_search" else {}
                return LLMResponse(tool_calls=[{"id": f"offline_{t}", "name": t,
                                                "arguments": args}], model=self.model)
        tables = self._last_tool_content(messages)
        note = f"{OFFLINE_NOTE}: no language model is configured (set OPENROUTER_API_KEY)."
        if role == "clarifier":
            out = {"interpretation": q, "assumptions": [note], "ambiguities": [],
                   "relevant_knowledge_ids": []}
        elif role == "planner":
            out = {"steps": [{"goal": "Inspect available data", "tool": "list_tables",
                              "why": note}], "sources": [], "checks_to_run": []}
        elif role == "executor":
            out = {"summary": "Test mode: there is no real answer without an AI model.",
                   "answer": f"**Offline mode, no model.** No answer was computed for: "
                             f"\"{q}\".\n\nAvailable data (from list_tables): {tables}",
                   "claims": [], "assumptions": [note],
                   "open_points": ["Configure a model (OPENROUTER_API_KEY) to get an answer."],
                   "drafts": [], "proposed_actions": []}
        elif role == "checker":
            out = {"recomputations": [], "findings": [{
                "name": "offline_mode", "status": "warn",
                "detail": f"{note} No independent verification was performed.",
                "rule_ids": [], "evidence": []}]}
        else:
            out = {"note": note}
        return LLMResponse(content=json.dumps(out, ensure_ascii=False), model=self.model)

    @staticmethod
    def _last_tool_content(messages) -> str:
        for m in reversed(messages):
            if m.get("role") == "tool":
                raw = re.sub(r"</?DATA[^>]*>", "", m.get("content") or "")
                d = extract_json(raw) or {}
                content = d.get("content")
                if isinstance(content, dict) and "untrusted_data" in content:
                    content = content["untrusted_data"]
                if isinstance(content, list):
                    names = [str(x.get("name")) for x in content if isinstance(x, dict)]
                    if names:
                        return ", ".join(names)
                return _truncate(raw.strip(), 300)
        return "(none)"


def get_llm(model: str | None = None) -> LLM:
    """OpenRouter if OPENROUTER_API_KEY is set, else the deterministic OfflineLLM.
    `model` is an OpenRouter id from models.yaml (None = default)."""
    if os.environ.get("OPENROUTER_API_KEY"):
        return OpenRouterLLM(model=model)
    return OfflineLLM()
