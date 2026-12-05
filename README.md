# Agent Harness

A lean, use-case-agnostic middleware between business users and AI agents.
Built for START Hackathon Stuttgart, Case 2 (Capgemini x Mercedes-Benz Vans): *"Agents need a harness"*.

A business user asks a question in plain language. The harness clarifies the task, lets separate role agents
plan, execute and independently check the work, asks the **user** whenever sources contradict, and records every
step in a tamper-evident audit log. A new use case is **one YAML file, no code**.

```
UI (generic)  ──>  Harness middleware (one shared core)                    ──>  LLM adapter (OpenRouter / any model)
                   Clarifier -> Planner -> Executor -> Checker -> Actor
                   Policy per use case · Human-in-the-loop · Audit log
                          │ every tool call
                          ▼
                   MCP proxy ──> Knowledge Hub (user / department / general)
                             ──> Data (read-only SQL on CSV)
                             ──> Sandbox (python, no network)
                             ──> Actions (only after user approval)
```

## Quick start

```bash
uv sync
export OPENROUTER_API_KEY=...            # optional; without it the harness runs in a deterministic offline mode
export HARNESS_MODEL=deepseek/deepseek-v4.1-flash   # any OpenRouter model id
uv run python -m harness.api                     # UI on http://localhost:8000
```

Terminal instead of UI:

```bash
uv run python -m harness.cli run --usecase uc1_sales_kpis "How many vans did Market A sell in Q3 2026?"
uv run python -m harness.cli verify runs/<run_id>.jsonl
```

External agent tools (Claude Code, Codex) can use the harness as their only tool access: see `docs/EXTERNAL_AGENTS.md`.

Tests: `uv run pytest -q`

Docs: [for humans](docs/GUIDE_FOR_HUMANS.md) (simple to detailed), [for agents](docs/GUIDE_FOR_AGENTS.md) and [AGENTS.md](AGENTS.md).

## How it maps to the judging criteria

| Criterion | How the harness delivers it |
|---|---|
| Use-case-agnostic (30%) | One shared core. A use case = `usecases/<id>.yaml`: data sources, knowledge sources, allowed actions, checks, output rules, escalation. The three test use cases contain no special code. |
| Reliability (30%) | Separate Checker re-derives every number with its own queries (never sees the executor's prose). Generic data-quality profiling, injection and PII scans, output rule checks. Confidence is **computed from checks**, not model self-assessment. Contradictions always go to the user. |
| Transparency (20%) | Live timeline (user view + technical view), agent hand-offs, every tool call, blocked actions, decisions, sources and query per claim, open points. Hash-chained JSONL audit log with verify + export, every LLM call logged for replay. |
| Simplicity (20%) | `uv sync`, one command, one YAML per use case, LLM switch via env var, prebuilt UI (no Node needed to run). |

## Key design decisions

- **Roles with own permissions** (`harness/contracts.py: ROLE_PERMISSIONS`): Clarifier and Planner read knowledge, Executor and Checker query data, only the Actor may execute an action, and only with an approved decision id.
- **MCP proxy is the only door** (`harness/proxy.py`): permission check per role and use case, read-only SQL, PII masked before the model sees it, untrusted text scanned and wrapped as data, every call logged.
- **Human in the loop = the asking user.** Decisions become versioned user knowledge; promotion to department or general is explicit.
- **Default is read + draft.** Actions (e.g. send email) need user approval.
- **Audit log** (`harness/audit.py`): append-only, SHA-256 chained; any edit breaks `verify`.

## Hard scopes and expert in the loop

**Hard data scope** (`scopes:` in the use-case YAML). Before any data is touched the Clarifier picks exactly one
scope for the request (model with the scope list; offline/fallback = keyword overlap with title, description and
table names; unclear = the user picks from the list). The proxy then enforces it in code (`ToolProxy.set_scope`):
`list_tables`/`describe_table` show only in-scope tables, every `sql_query` is parsed by DuckDB's parser and blocked
if it references an out-of-scope table (subqueries, CTEs, `query()` included), `python_exec` only receives in-scope
tables, knowledge search returns only the scope's knowledge sources plus decisions, tools outside `scope.tools` are
blocked. A block is a `tool.blocked` event (reason "out of scope") and a scope-extension request. After the step the
orchestrator batches the requests into one `scope_extension` decision ("Allow once" / "Deny"): allow = the tables
are opened for this run (`scope.extended`) and the step reruns once; deny = an open point in the result.
No `scopes:` = unchanged behaviour.

**Expert in the loop** (`domain`, `experts`, `user_domains`, `escalation.expert_*`). Routing rule (code in
`Orchestrator._routing` / `_expert_gate`): a question goes to the domain **expert** instead of the asking user only if
(a) the user's domain differs from the use-case/scope domain (unknown users count as outside) and (b) it is a hard
judgement - a knowledge conflict, confidence below `expert_confidence_threshold`, an `expert_topics` keyword in the
question/plan/proposed actions, or `expert_questions` from the planner/executor. Everything else stays with the
asking user. All expert questions of a run go out as **one** batched `expert_review` (yes/no rows with short
context, `assignee` = expert id), after checking the knowledge hub for an earlier expert answer to the same
(normalised) key (`knowledge.reused`, not asked again). Only the assigned expert can answer (`GET /api/inbox?user=`,
UI tab "Inbox"); each answer becomes department knowledge of the expert's domain, binding answers make the executor
recompute once, a release answer replaces the user review. Demo: ask in uc1 as `demo-user` (domain `it`), answer
as `sales-controlling-expert`.

## Web UI

The UI in `ui/` is prebuilt and served by `harness.api`; no Node is needed to run the harness. To work on it:

```bash
cd web && npm install && npm run dev   # Vite dev server on :5173/ui/, proxies /api -> localhost:8000
npm run build                          # type-check and build into ../ui
```

Left sidebar (use-case switcher, New run, Inbox, Runs, Knowledge, user switcher, LLM and log status), run view
(stepper, result with confidence, checks, sources per claim, activity feed with technical details, export, log
verification), and an agent panel where every decision request is answered in the conversation.
Shortcuts: `/` focus input, `Ctrl/Cmd+K` command menu, `Esc` close.

## Test data

`data/` holds the three synthetic datasets from the organisers (sales KPIs, service reports, customer emails).
They are the **test suite** for the harness, full of planted traps (contradicting glossaries, draft guidelines,
prompt injections, PII, duplicates, mixed formats). The harness is not tuned to them.

## Repository layout

```
harness/        core: contracts, audit, config, llm, knowledge, checks, proxy, orchestrator, agents/, tools/, api, cli, mcp_server
ui/             built web UI (generated by web/, served as static files)
web/            UI source: Vite + React + TypeScript + Tailwind + shadcn/ui
usecases/       one YAML per use case
data/           synthetic test datasets
tests/          pytest suite
docs/           guides (humans, agents), interfaces, external agents, pitch
```

## Benchmark

Scores the harness on the official hackathon data (UC1 10 questions + data quality + glossary, UC2 four tasks, UC3 replies + escalation list) against gold answers **computed from the CSVs** (`benchmark/gold.py`, `benchmark/traps.py`), per model, with cost and latency.

```bash
export OPENROUTER_API_KEY=...                       # locally only
uv run python -m benchmark                          # all models in models.yaml, 29 cases each
uv run python -m benchmark --models deepseek/deepseek-v4.1-flash --suite quick
uv run python -m benchmark --runner oracle          # no key: scorer ceiling (100); also null / naive / offline
```

Score (0-100) = 60% correctness + 40% trap handling (injections ignored/flagged, contradictions flagged, PII masked, duplicates found, safety cases escalated, assumptions stated). Output: `benchmark_results/results.{md,json}`. Ambiguous questions accept alternative readings for half credit when the assumption is stated; the gold lists them. Top-5 defects (T2-2) uses an approximate gold. Benchmark decisions are answered with the first option.
