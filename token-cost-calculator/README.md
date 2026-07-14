# AI Token Usage & Cost Calculator

Calculates AI token usage cost across model providers from three input paths:

1. **CSV import** — usage exports from Cursor or similar tools, with fuzzy
   column detection and a manual mapping step for anything ambiguous.
2. **Manual entry** — pick a model, type token counts, get an instant breakdown.
3. **A self-updating pricing database** — sourced from official pricing APIs
   wherever a provider offers one, with page scraping only as a fallback.

## Architecture decision

**Monolith.** One FastAPI service with clearly separated internal modules; the
pricing refresh runs as an in-process APScheduler job. Reasoning: this is a
single-user/small-team tool with no independent scaling need, so a separate
scraper service would add deploy/ops cost for nothing. The pricing layer is
isolated behind `app/pricing/` (its own fetchers, store, and refresh job), so
it can be split into a standalone worker later (Celery/cron) without touching
the calculator — the seam is already there.

```
app/
  pricing/       fetchers (official API / structured page / scraper), price store,
                 seed dataset, scheduled refresh
  ingestion/     CSV parsing + fuzzy column mapping
  calculation/   pure cost engine (no web/DB imports)
  api/           FastAPI routers + Pydantic v2 schemas
  web/           Jinja2 UI (vanilla JS, no CDN — works fully offline)
```

## Running it

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python -m uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000 — tabs for manual entry, CSV import, model
comparison, and the pricing table.

Run tests:

```powershell
.\.venv\Scripts\python -m pytest
```

### Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `TOKENCALC_DB_PATH` | `./tokencalc.db` | SQLite database location |
| `TOKENCALC_CURRENCY` / `TOKENCALC_CURRENCY_SYMBOL` | `USD` / `$` | Display currency |
| `TOKENCALC_ENABLE_SCHEDULER` | `1` | Daily pricing refresh job on/off |
| `TOKENCALC_REFRESH_HOURS` | `24` | Refresh interval |
| `TOKENCALC_ENABLE_FETCHERS` | `1` | Set `0` for fully offline mode (seed prices only) |

## How CSV column mapping works

`POST /api/csv/preview` returns the detected headers and a suggested mapping of
canonical fields (`model`, `input_tokens`, `output_tokens`, cache tokens,
timestamp, …) to CSV headers. Detection is three-stage: exact synonym match
(all fields first, so a precise header like Cursor's `Input (w/ Cache Write)`
can't be stolen by a looser field), then word-subset containment (`LLM` inside
`LLM Engine`), then difflib fuzzy matching. If a required field can't be
mapped, `/api/csv/import` returns 422 with the suggestion — it never guesses.
The UI shows a mapping step with dropdowns; the confirmed mapping is passed
back as the `mapping` form field.

Rows with unrecognized model names are returned in `unrecognized_models`
(never silently dropped from totals). The UI offers a re-import with a
`model_map`, and `save_aliases=true` persists those mappings so future imports
resolve automatically.

## Pricing refresh

Priority order per provider, recorded per-price as `source_type`:

| Tier | `source_type` | Providers |
|---|---|---|
| 1. Official pricing/billing API | `official_api` | AWS Bedrock (Price List Bulk API), Azure OpenAI (Retail Prices API). Google Cloud Billing Catalog API is the intended tier-1 source for Vertex but requires an API key — not yet implemented; add a fetcher in `app/pricing/fetchers/` when you have a key. |
| 2. Structured data in the pricing page | `structured_page_data` | Anthropic, OpenAI (embedded JSON / `__NEXT_DATA__` hydration blobs) |
| 3. HTML scraping (last resort) | `html_scrape` | Anthropic, OpenAI (visible pricing tables, only when tier 2 finds nothing) |
| — | `manual_override` | Admin-corrected, pinned rows |
| — | `seed` | Bundled demo/fallback dataset |

The refresh runs daily (APScheduler) and on demand via `POST
/api/pricing/refresh` or the "Refresh pricing now" button. A failed fetch logs
loudly and keeps the last known-good price with its original timestamp — the
UI shows source + fetch time per row so staleness is always visible. Pinned
(manually overridden) rows are never clobbered by refresh.

The bundled `app/pricing/seed_data.json` is **demo data** so the app works
offline and before the first successful fetch; prices in it will go stale.

**Scraping etiquette:** tier 3 only runs where no official source exists,
respects a 30s timeout, runs at most daily, and identifies itself via
User-Agent. Check the target site's `robots.txt`/ToS before adding a new
tier-3 fetcher — and always look for an official API first.

## Adding a provider/model

1. Check for an official pricing/billing API (tier 1). If one exists,
   implement it — don't scrape.
2. Otherwise check the provider's pricing page for embedded JSON or schema.org
   markup (tier 2), and only fall back to table scraping (tier 3).
3. Create `app/pricing/fetchers/<provider>.py` implementing `Fetcher`
   (separate `parse()` from `fetch()` so it's testable against fixtures),
   register it in `fetchers/__init__.py`'s `ALL_FETCHERS`, and add a recorded
   fixture + test in `tests/test_fetchers.py`.
4. For a one-off model with no fetcher, add it to `seed_data.json` (new
   installs) or insert via the pricing table + override endpoint.

## API summary

| Endpoint | Purpose |
|---|---|
| `GET /api/models` | Pricing table (with source type + fetch timestamp) |
| `POST /api/calc` | Cost a batch of manual line items |
| `POST /api/compare` | Same tokens across several models, cheapest first |
| `POST /api/csv/preview` | Headers + suggested column mapping |
| `POST /api/csv/import` | Cost a CSV (per-row, per-model, per-day, errors, unrecognized models) |
| `POST /api/csv/export` | Computed results back out as CSV |
| `POST /api/pricing/refresh` | On-demand pricing refresh |
| `PUT /api/pricing/{id}/override` | Manual price correction (pins the row) |
| `POST /api/pricing/alias` | Persist a raw-CSV-name → known-model mapping |

Interactive docs at `/docs` (Swagger UI).

## Notes / known limits

- Migrations: schema is created via `SQLModel.metadata.create_all`; Alembic is
  deliberately deferred until the schema actually needs to evolve.
- The nice-to-have cost chart is not implemented; per-day aggregates are
  returned by the API ready for one.
- Cursor semantics assumed: `Input (w/o Cache Write)` = uncached input,
  `Input (w/ Cache Write)` = cache-write tokens, `Cache Read` = cached reads.
  Cache read/write tokens on models without a cache tier bill at the input rate.
