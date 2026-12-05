# Harness reference for agents

Precise and structured. Facts below were read from the code. If code and this file disagree, the code wins: fix this file.
Entry point: `AGENTS.md` at the repo root. Human-friendly version: [GUIDE_FOR_HUMANS.md](GUIDE_FOR_HUMANS.md). Older interface notes: [INTERFACES.md](INTERFACES.md).

## 1. Purpose

Use-case-agnostic middleware between business users and LLM agents. Python 3.11+, FastAPI, DuckDB, pydantic v2, OpenAI SDK against OpenRouter, MCP.
Hackathon: START Stuttgart, Case 2 (Capgemini x Mercedes-Benz Vans). Judged on agnostic design, reliability, transparency, simplicity.

## 2. Invariants (do not break)

1. **No use-case specifics in `harness/` or `benchmark/` runtime code.** No table, column, KPI or rule names. Specifics live only in `usecases/*.yaml`. (Exception: `benchmark/` holds gold answers for the test data by design.)
2. **All data, knowledge and action access goes through `ToolProxy`** (`harness/proxy.py`). Agents never import `DataStore` or `KnowledgeHub` to read for themselves.
3. **Permissions are code, not prompts.** `ROLE_PERMISSIONS` in `harness/contracts.py` plus use-case config plus hard scope.
4. **SQL is read-only**: single `SELECT`/`WITH`, forbidden keywords and file-reading functions rejected (`tools/data.py: check_sql`). In scope mode, the DuckDB parser also checks referenced tables.
5. **Tool output is data, never instructions.** Untrusted columns are scanned (`checks.scan_injection`); hits wrap the content in `{"untrusted_data", "warning"}` and emit `injection.detected`.
6. **PII columns are masked** as `[PII:<column>]` before the model sees them (`DataSource.personal_columns`).
7. **Every event goes through `AuditLog.append`**: SHA-256 chained JSONL, one file per run in `runs/`. Write events before or while streaming them, never skip.
8. **Actions need an approved `Decision` id and exactly the approved args.** One approval = one execution.
9. **Confidence is computed** from check results (`checks.confidence`), never taken from the model.
10. **Contradictions go to a human**, never silently resolved.
11. **Human-facing text follows `PLAIN_LANGUAGE`** (`agents/base.py`): short sentences, no jargon.

## 3. Repository map

| Path | What it is |
|---|---|
| `harness/contracts.py` | All pydantic types: `UseCaseConfig`, `Role`, `ROLE_PERMISSIONS`, `ToolCall/Result`, `KnowledgeEntry`, `Decision(Request)`, `CheckResult`, `RunResult`, `RunStatus`, `Event`, `EventType` |
| `harness/config.py` | `load_usecase(id_or_path)`, `list_usecases()`. Paths in YAML are relative to repo root |
| `harness/orchestrator.py` | `Orchestrator`: pipeline, decisions, scope gate, expert gate, actions, run state |
| `harness/proxy.py` | `ToolProxy`: the only door. Permissions, scope, masking, injection scan, logging |
| `harness/agents/` | One module per role: `clarifier`, `planner`, `executor`, `checker`, `actor`; `base.py` has `AgentContext`, `run_tool_loop`, prompts |
| `harness/tools/data.py` | `DataStore`: DuckDB views over CSVs, `check_sql`, `query`, `describe` |
| `harness/tools/sandbox.py` | `run_python`: subprocess, `python -I`, stripped env, sockets disabled, timeout |
| `harness/knowledge.py` | `KnowledgeHub`: JSONL store in `knowledge_store/`, scopes user > department > general, conflicts, versions, promotion, expert answers |
| `harness/checks.py` | Injection and PII scans, `profile_quality`, `check_output`, `confidence`, `explain_confidence` |
| `harness/audit.py` | `AuditLog`: append, `read`, `verify` |
| `harness/llm.py` | `LLM` base (retry, logs every call as `llm.call`), `OpenRouterLLM`, `OfflineLLM`, `ScriptedLLM` (tests), `get_llm` |
| `harness/models.py` + `models.yaml` | The single model list. `HARNESS_MODEL` overrides default. Unknown ids are rejected |
| `harness/api.py` | FastAPI app, SSE events, serves `ui/` |
| `harness/cli.py` | `run`, `verify` commands, stdin decisions |
| `harness/mcp_server.py` | stdio MCP server for external agents (`Role.external`) |
| `usecases/*.yaml` | One file per use case |
| `data/` | Synthetic test datasets (UC1 to UC3), full of planted traps |
| `benchmark/` | Scores the harness against gold answers computed from the CSVs |
| `web/` → `ui/` | React source and its built output. `ui/` is committed and served |
| `tests/` | pytest suite |

## 4. Run lifecycle

`Orchestrator.start(usecase_id, question, user, model=...)` runs `_run_pipeline` in a thread.

1. `run.started` (logs full config, model, provider, offline flag).
2. **Clarify**: if `cfg.scopes`, `_select_scope` picks one scope (LLM, else keyword overlap; unclear = ask user). `_routing` decides user vs expert. `clarifier.run` finds conflicts and ambiguities, builds `DecisionRequest`s. `_ask` blocks until answered. `_apply_decision` stores choices, optionally as user knowledge.
3. **Plan**: `planner.run`.
4. **Execute**: `executor.run` with a tool loop. `_scope_gate` batches out-of-scope requests into one `scope_extension` decision; "Allow once" reruns the step once.
5. **Check**: `checker.run` gets claims, queries and rules only, not the executor's prose. It recomputes with its own tool calls, then `checks.check_output` and `profile_quality` add deterministic checks. `confidence` is computed.
6. **Expert gate**: `_expert_gate` sends one batched `expert_review` if the user is outside the domain and a hard-judgement trigger fired. Earlier expert answers are reused (`knowledge.reused`).
7. **Review**: `_escalation_reasons` (offline mode, low confidence, failed checks, escalation keywords, injections) → a `review` decision ("Accept with open points" / "Reject") unless an expert release replaced it.
8. **Result** event. If not rejected, `_handle_actions` asks one `action` decision per proposed action, then the Actor calls `execute_action`.
9. Final status `done` or `escalated` (rejected). Any exception becomes `run.failed`.

Statuses (`RunStatus`): created, clarifying, waiting_for_user, waiting_for_expert, planning, executing, checking, done, escalated, failed.
Decision kinds (`DecisionKind`): clarify, conflict, review, action, scope_extension, expert_review.

## 5. Roles and tools

| Tool | Roles allowed |
|---|---|
| `list_tables`, `describe_table`, `data_quality_profile` | planner, executor, checker, external |
| `sql_query` | executor, checker, external |
| `python_exec` | executor, checker |
| `knowledge_search` | clarifier, planner, executor, checker, external |
| `knowledge_conflicts` | clarifier, planner, checker |
| `execute_action` | actor (also needs `allowed_actions` in config and an approved decision id) |

A call is blocked if the tool is not allowed for the role, is outside `scope.tools`, touches an out-of-scope table, or (for actions) lacks approval. Blocks emit `tool.blocked`.

## 6. Use-case YAML

Schema: `UseCaseConfig` in `contracts.py`. Fields:

- `id`, `title`, `department`, `description`, `domain` (default: department)
- `data_sources[]`: `name`, `path`, `description`, `data_class`, `untrusted_text_columns`, `personal_columns`, `confidential_columns`
- `knowledge_sources[]`: `name`, `path`, `key_column`, `text_columns`, optional version, status, valid-from/to columns. Same key with differing text = conflict. Status `draft` = not approved.
- `allowed_actions[]`, `checks[]`, `output` (forbid flags, `require_sources`, `rules`, `rules_source`)
- `escalation`: `on_conflict`, `on_injection`, `confidence_threshold`, `keywords`, `expert_confidence_threshold`, `expert_topics`
- `scopes[]` + `default_scope`: hard data scopes. Validated against source names.
- `experts[]`, `user_domains{}`
- `example_questions[]`: UI only

## 7. How to add a use case

1. Add CSVs under `data/<name>/`.
2. Copy `usecases/uc1_sales_kpis.yaml`, change every field. Mark free-text columns written by outsiders in `untrusted_text_columns`. Mark PII in `personal_columns`. Mark internal-only text in `confidential_columns`.
3. Add `knowledge_sources` for definitions or rules (set `key_column`, status and version columns).
4. Optional: `scopes` so each question sees only the tables it needs. Optional: `experts` and `user_domains`.
5. Write `output.rules` in plain language. The Checker verifies them.
6. Verify: `uv run python -c "from harness.config import load_usecase; load_usecase('<id>')"` then a CLI run, then `uv run pytest -q`.
7. Do **not** touch `harness/` for use-case reasons. If you must, the abstraction is missing: add a config field instead.

Tests that iterate over all use cases (for example `test_api.py`, `test_scopes_experts.py`) may pick up the new file. Run the suite.

## 8. How to add a tool

1. `harness/contracts.py`: add the tool to `ROLE_PERMISSIONS` with the allowed roles.
2. `harness/proxy.py`: add its schema in `_all_tools`, add a branch in `_dispatch`, and `_call_summary` text if helpful. Gate it in `_enabled_by_config` if config-dependent.
3. Decide scope behaviour (`_scope_error`) and whether results need masking or scanning (`_postprocess`).
4. If a role should use it by default, mention it in that role's `ROLE_TEXT`.
5. Add a test in `tests/test_checks_proxy.py`.
6. `docs/EXTERNAL_AGENTS.md` lists tools for `Role.external`: update it if the tool is exposed there.

## 9. How to add or change a role agent

Modules in `harness/agents/` expose `run(ctx: AgentContext) -> dict`. Use `run_tool_loop` and `call_tool`, never the data layer. Wire the step into `Orchestrator._run_pipeline` with `_handoff` and `_status`. Add the `Role` and permissions first.

## 10. Events and audit

`Event` fields: `seq`, `run_id`, `type` (see `EventType`), `role`, `summary` (one plain sentence), `data`, `at`, `prev_hash`, `hash`, `audience` (`user` or `tech`). `llm.call` and raw `tool.result` are `tech`.
Verify: CLI `verify runs/<id>.jsonl`, API `GET /api/runs/{id}/log/verify`. A new event type must be added to `EventType` and handled in the UI (`web/src/lib/derive.ts`).

## 11. API

`GET /api/health`, `/api/models`, `/api/usecases`, `/api/runs`, `/api/runs/{id}`, `/api/runs/{id}/events` (SSE), `/api/runs/{id}/log?view=user|tech`, `/api/runs/{id}/log/verify`, `/api/runs/{id}/export`, `/api/inbox?user=`, `/api/knowledge`.
`POST /api/runs`, `/api/runs/{id}/decisions`, `/api/knowledge/{id}/promote`. See `harness/api.py` for exact bodies.

## 12. Commands

```bash
uv sync
uv run python -m harness.api                       # UI + API on :8000
uv run python -m harness.cli run --usecase <id> "<question>"
uv run python -m harness.cli verify runs/<id>.jsonl
uv run python -m harness.mcp_server --usecase <id> --user <u>
uv run pytest -q
uv run python -m benchmark --runner oracle         # scorer check, no key
cd web && npm install && npm run build             # rebuilds ui/
```

Env: `OPENROUTER_API_KEY` (absent = `OfflineLLM`), `HARNESS_MODEL`.
Generated, git-ignored: `runs/`, `knowledge_store/`, `benchmark_results/`.

## 13. Known limits

- `OfflineLLM` returns minimal valid JSON. Answers are not computed. Runs are flagged for review.
- `execute_action` is simulated: it appends to `runs/outbox/<run_id>.jsonl`. No real side effects exist.
- Sandbox: isolated subprocess, stripped env, `socket` patched in Python. Not an OS-level jail. Do not treat it as hostile-code safe.
- Injection and PII detection are regex and pattern based. Expect misses on unseen phrasing.
- The Checker is an LLM plus deterministic checks. Independence means separate context and queries, not guaranteed correctness.
- No authentication. `user` is a free string; `user_domains` maps it to a domain.
- Orchestrator state lives in process memory plus the JSONL logs. One process, local disk.
- SQL guard combines keyword rules and DuckDB parsing. Unusual DuckDB syntax could surprise it. Report and tighten rather than loosen.
- Benchmark: one gold answer (top-5 defects) is approximate.
- `docs/INTERFACES.md` is the original design contract and may lag the code. Prefer the code and this file.
