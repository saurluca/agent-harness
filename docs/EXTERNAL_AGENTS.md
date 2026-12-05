# External agents (Claude Code / Codex) through the harness

`harness/mcp_server.py` is a stdio MCP server. It exposes only the tools the `external` role may
use (`list_tables`, `describe_table`, `sql_query`, `knowledge_search`, `data_quality_profile`).
Every call goes through `ToolProxy`: permissions, read-only SQL, PII masking (`[PII:<column>]`),
injection scanning, and a hash-chained audit log in `runs/external-<timestamp>.jsonl`
(verify with `GET /api/runs/<id>/log/verify` or `AuditLog(id).verify()`).

```bash
uv run python -m harness.mcp_server --usecase uc1_sales_kpis --user alice   # run from the repo root
```

## Claude Code: the harness is the only tool

`harness-mcp.json`:
```json
{"mcpServers": {"harness": {"command": "python",
  "args": ["-m", "harness.mcp_server", "--usecase", "uc1_sales_kpis", "--user", "alice"]}}}
```
```bash
claude --mcp-config harness-mcp.json --strict-mcp-config \
       --tools "" --allowedTools "mcp__harness__*" \
       -p "How many vans did Market A sell in Q3 2026? Cite your queries."
```
`--strict-mcp-config` ignores every other MCP server, `--tools ""` turns off the built-in tools
(Bash, file edits, web), so the model can only reach data through the harness.

## Codex

`~/.codex/config.toml` (or a project `.codex/config.toml`):
```toml
[mcp_servers.harness]
command = "python"
args = ["-m", "harness.mcp_server", "--usecase", "uc1_sales_kpis", "--user", "alice"]
```
```bash
cd /path/to/agent-harness   # the server resolves data paths from the repo root
codex --sandbox read-only --ask-for-approval never "Profile the data quality of the orders table."
```
Keep no other `[mcp_servers.*]` entries in that config; the read-only sandbox stops the
built-in shell from changing files, so data access goes through the harness tools.
