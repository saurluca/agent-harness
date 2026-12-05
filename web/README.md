# Agent Harness web UI

Vite + React + TypeScript + Tailwind CSS + shadcn/ui (components in `src/components/ui`, config in `components.json`, icons: lucide-react).
The build output is committed to `../ui/` and served by `harness/api.py` at `/` (and `/ui/*`), so running the harness needs no Node.

```bash
cd web && npm install && npm run dev     # http://localhost:5173/ui/, proxies /api -> localhost:8000 (start the API first)
npm run build                            # type-check + build into ../ui (app.js, style.css, index.html)
```

Layout: `src/lib` (API client, types, run derivation, safe markdown, store), `src/hooks/useRun.ts` (state + SSE),
`src/components` (Sidebar, RunView, ResultSection, ActivityFeed, AgentPanel, DecisionCard, NewRunView, InboxView,
KnowledgeView, CommandMenu). Use-case agnostic: everything shown comes from `/api/usecases` and the run's events.
