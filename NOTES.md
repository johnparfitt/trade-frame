# Personal notes (human only)

**Not authoritative.** Do not use this file for architecture, behavior, config, or tasks.
**Source of truth:** `README.md` (setup/config), `AGENTS.md` (agent rules), and the code.

Scratchpad for JP. May be stale, wrong, or contradictory. Last touched: 2026-09-18

## Data ingest

Nothing is scheduled. Data only moves when you open a pane or click Refresh.

| Pane | Source | Trigger | How often | $/day |
|---|---|---|---|---|
| **Watchlist** | Yahoo Finance via yfinance (no key) | Open the pane, click Refresh, or add a symbol | Frontend polls every **16 min** while the pane is open. Backend cache is **30s**. | **$0** |
| **Breadth** | Massive Stocks Basic (EOD grouped daily) | Refresh button only | After the US close, usually **1 session**. First run backfills **90 days**. Ticker universe refreshes every **7 days**. | **$0** |
| **Report** | Unusual Whales `/api/market/daily-report` + Claude (LLM analysis) | Generate button only | One UW call + one LLM call per click, after the close. | **UW Basic + LLM tokens/run** |

Massive Basic is 5 calls/min, EOD-only (today’s unpublished file is skipped). First full breadth refresh is ~15–20 min; later ones are usually one call. Close the watchlist pane and Yahoo polling stops.

Report needs `TF_UW_API_KEY` + `TF_ANTHROPIC_API_KEY` (model via `TF_LLM_MODEL`). It fetches the UW daily digest, runs the `prompts/unusual-whales/daily-report.md` prompt through the LLM, and stores one analysis per session date.

## Known gaps / TODO

- **DB schema migrations.** `init_db()` (`backend/app/db/session.py`) runs
  `Base.metadata.create_all` (creates missing tables, never ALTERs) plus one
  hand-written ALTER bootstrap: `_ensure_brief_score_columns()` adds the
  `related`/`score`/`direction` columns to an existing `sec_filing_briefs`.
  Every OTHER model change is still unmigrated — add a column to e.g.
  `breadth_days` or `daily_reports` and an existing `backend/data/*.db` will
  NOT pick it up, so you'll hit runtime errors. For now either delete the local
  SQLite file to let it recreate, or add another targeted ALTER bootstrap
  alongside `_ensure_brief_score_columns()`. If schemas start evolving often,
  switch to a real migration tool (Alembic).
