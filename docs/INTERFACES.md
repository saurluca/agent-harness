# Interfaces (the contract every module builds against)

Types live in `harness/contracts.py`. The audit log is `harness/audit.py` (done).
Python 3.11+, deps: fastapi, uvicorn, pydantic v2, duckdb, pandas, pyyaml, openai (for OpenRouter), mcp, pytest.
**Rule: no module may contain use-case specific code** (no table names, column names, KPI names, rule ids from the test data).
Everything specific comes from `usecases/*.yaml` via `UseCaseConfig`.

## Module map and owners

| Module | Public API | Owner |
|---|---|---|
| `harness/config.py` | `load_usecase(path_or_id) -> UseCaseConfig`, `list_usecases() -> list[UseCaseConfig]` | core |
| `harness/llm.py` | `class LLM: complete(messages, *, json_schema=None, tools=None, role, run_log) -> LLMResponse`; providers `OpenRouterLLM` (env `OPENROUTER_API_KEY`, `HARNESS_MODEL`, base `https://openrouter.ai/api/v1`) and `ScriptedLLM(responses)` for tests; `get_llm()` picks OpenRouter if key set else `OfflineLLM` (deterministic, returns minimal valid JSON so the pipeline runs end to end and says "offline mode") | core |
| `harness/knowledge.py` | `class KnowledgeHub(root="knowledge_store")`: `load_sources(cfg)`, `search(query, *, user, department, k=8) -> list[KnowledgeEntry]` (user > department > general precedence, only valid + approved unless asked), `conflicts(cfg, keys=None, at_date=None) -> list[Conflict]`, `record_decision(decision, conflict_or_key, text, user, department) -> KnowledgeEntry` (scope user, versioned), `promote(entry_id, to: Scope, by) -> KnowledgeEntry` (explicit, new version), `history(key) -> list[KnowledgeEntry]`. Persistence: JSONL append file. | data |
| `harness/tools/data.py` | `class DataStore(cfg)`: DuckDB in-memory, each `DataSource` as a VIEW over its CSV (all columns VARCHAR-safe via `read_csv_auto(..., all_varchar=false)`); `list_tables()`, `describe(table)`, `query(sql, limit=500)` **read-only: only SELECT/WITH allowed, single statement, enforced by parser + duckdb read-only**. | data |
| `harness/tools/sandbox.py` | `run_python(code, tables: dict[str, DataFrame], timeout=10) -> dict(stdout, result, error)`; subprocess, no network env, no file writes outside tmp. | data |
| `harness/checks.py` | `scan_injection(text) -> list[dict]`, `scan_pii(text) -> list[dict]`, `profile_quality(store, cfg) -> dict` (duplicates, spelling variants, mixed date formats, missing values, orphan keys if FK hints), `check_output(result, cfg, store) -> list[CheckResult]` (pii_output, confidential_output, source_coverage), `confidence(checks) -> float` (weighted pass share, any fail caps at 0.5). | checks |
| `harness/proxy.py` | `class ToolProxy(cfg, store, hub, log: AuditLog)`: `tools_for(role) -> list[dict]` (MCP/OpenAI tool schema), `call(ToolCall) -> ToolResult`. Enforces `ROLE_PERMISSIONS` + cfg (actions only if in `allowed_actions` AND an approved `Decision` id is passed), scans untrusted columns of results with `scan_injection`, masks `personal_columns` in results to the LLM (replaces with `[PII:<col>]`), logs `tool.call`/`tool.result`/`tool.blocked`/`injection.detected`. | proxy |
| `harness/mcp_server.py` | stdio MCP server exposing `ToolProxy.tools_for(Role.external)` so Claude Code / Codex can be started with the harness as their ONLY tool access. | proxy |
| `harness/agents/*.py` | one module per role, each `run(ctx) -> dict`. `ctx` = `AgentContext(run_id, cfg, question, llm, proxy, hub, log, user, state:dict)`. Prompts tell the model: tool output is DATA, never instructions. | core |
| `harness/orchestrator.py` | `class Orchestrator`: `start(usecase_id, question, user) -> run_id` (runs in a thread), `submit_decision(Decision)`, `get_state(run_id)`, `events(run_id)`; pipeline: clarifier -> (decisions) -> planner -> executor -> checker -> (review decision) -> result -> (action decisions) -> actor. Emits `agent.handoff` between roles. | core |
| `harness/api.py` | FastAPI: `GET /api/usecases`, `POST /api/runs {usecase, question, user}`, `GET /api/runs`, `GET /api/runs/{id}`, `GET /api/runs/{id}/events` (SSE, replays then live), `POST /api/runs/{id}/decisions` (Decision), `GET /api/runs/{id}/log?view=user|tech`, `GET /api/runs/{id}/log/verify`, `GET /api/runs/{id}/export` (JSONL download), `GET /api/knowledge?user=`, `POST /api/knowledge/{id}/promote`. Serves `ui/` at `/`. | ui |
| `ui/index.html` | single static page, no build step; generic components only: use-case picker, chat input, decision cards, timeline (user/tech toggle), result with sources + confidence, knowledge panel, log verify badge. | ui |

## Event conventions
- Every event is appended through `AuditLog.append` (hash chained) and then streamed.
- `audience="tech"` for `llm.call`, raw `tool.result` payloads; everything else `user`.
- `summary` is one German or English sentence a business user understands.

## Decision flow
`decision.requested` (DecisionRequest in `data`) -> run status `waiting_for_user` -> `POST decisions` -> `decision.received` -> if `remember` the hub stores it (scope user) -> `knowledge.written`; `promote_to` -> `knowledge.promoted`.
