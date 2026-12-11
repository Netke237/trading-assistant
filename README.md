# Bamendjou — Stock & Options Screener

A Next.js + FastAPI screener for discretionary swing trading, with three scan modes: **Options**,
**Stocks**, and **Pre-Breakout**.

- `frontend/` — Next.js 15 App Router UI (TypeScript, CSS Modules, Zustand)
- `backend/` — FastAPI + PostgreSQL backend (scoring, backtesting, broker integrations)
- `docs/` — design references and historical planning documents
- `llm-contexts/` — historical LLM task specs from earlier development phases
- `tests/` — stub only; real test coverage lives in `backend/tests/` and `frontend/__tests__/` /
  `frontend/lib/__tests__/`

Instructions for every agent (Claude, Codex, Gemini, Copilot) are in [`AGENTS.md`](./AGENTS.md);
the full component/store/backend map is [`docs/architecture.md`](./docs/architecture.md) and the
coding rules are [`CODING_STANDARDS.md`](./CODING_STANDARDS.md).

## Running it

```bash
# Frontend dev server (localhost:3001)
cd frontend && npm run dev

# Full backend + database (FastAPI on :8001, Postgres on :5433)
docker-compose up

# Backend test suite (does not start the service — see docker-compose above for that)
cd backend && pytest
```

See `AGENTS.md`'s "Commands" section for typecheck/test commands and other day-to-day details.
