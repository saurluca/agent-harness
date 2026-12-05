# AGENTS.md

Guide for coding agents working in this repo. Read this first, then follow the links.

## What this is
A use-case-agnostic harness between business users and LLM agents (hackathon: "Agents need a harness").
Pipeline: Clarifier → Planner → Executor → Checker → Actor. All tool access goes through one `ToolProxy`. Every event goes into a hash-chained audit log.

## Read next
- `docs/GUIDE_FOR_AGENTS.md`: modules, invariants, lifecycle, how to add a use case or tool. Start here.
- `docs/GUIDE_FOR_HUMANS.md`: plain-language overview, simple to detailed.
- `docs/INTERFACES.md`: original design contract (may lag the code).
- `docs/EXTERNAL_AGENTS.md`: using the harness over MCP.
- `README.md`: quick start, scopes, expert in the loop, benchmark.

## Rules you must keep
1. No use-case specifics (table, column, KPI names) in `harness/`. Put them in `usecases/*.yaml`.
2. Data, knowledge and actions are reached only through `harness/proxy.py`.
3. Permissions live in `ROLE_PERMISSIONS` (`harness/contracts.py`) and are enforced in code.
4. SQL stays read-only. Do not loosen `check_sql` or the scope checks.
5. Confidence is computed from checks. Do not take it from a model.
6. Log through `AuditLog`. New event types go into `EventType` and the UI.
7. Human-facing text: short sentences, no jargon.

## Commands
```bash
uv sync
uv run pytest -q                      # tests; works without an API key
uv run python -m harness.api          # UI + API on :8000
uv run python -m benchmark --runner oracle
cd web && npm install && npm run build   # rebuild ui/ after UI changes
```
No `OPENROUTER_API_KEY` = offline mode: pipeline runs, answers are not computed.

## Common tasks
- **New use case**: add CSVs + one YAML. See section 7 of `docs/GUIDE_FOR_AGENTS.md`. No Python changes.
- **New tool**: `ROLE_PERMISSIONS` → `ToolProxy._all_tools` / `_dispatch` → test. See section 8.
- **New model**: add it to `models.yaml` only.

## Do not
- Commit `runs/`, `knowledge_store/`, `benchmark_results/`, `.env`.
- Edit `ui/` by hand. It is built from `web/`.
- Describe simulated behaviour as real (actions are simulated, offline mode is not an answer).
