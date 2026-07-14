# Project: AI Token Usage & Cost Calculator (Python / FastAPI)

## Role
You are a senior Python backend engineer. Design and implement a working
application (not just a plan) that calculates AI token usage cost across
multiple model providers. Ask clarifying questions only if a requirement
below is genuinely ambiguous — otherwise make and document sensible defaults.

## Objective
Build a tool that tells a user how much their AI usage cost (or would cost),
by combining token counts with per-model pricing, from three input paths:
1. A CSV file exported from Cursor (or similar AI coding tools).
2. Manual entry: user picks a model from a list and types in input/output
   token counts.
3. An automatically maintained pricing database, sourced from official
   pricing exports/APIs wherever a provider offers one, with web scraping
   as a fallback only for providers that don't.

## Tech Stack (required)
- **Backend/API**: Python 3.11+, FastAPI, Pydantic v2 models for all
  request/response schemas.
- **DB layer**: SQLModel (or SQLAlchemy + Pydantic) over SQLite — sufficient
  for pricing cache + uploaded CSV/session data. Use Alembic for migrations
  if the schema is expected to evolve.
- **CSV parsing**: pandas (or the standard `csv` module for very simple
  cases) — don't hand-roll a parser.
- **Pricing data fetchers**: `httpx` (async) for all HTTP calls, both to
  official pricing APIs and to pages being scraped as a fallback.
- **HTML scraping fallback**: BeautifulSoup4 (`bs4`) for static HTML;
  only reach for Playwright (Python) if a target page requires JS rendering
  to expose pricing, and isolate that dependency so it's optional.
- **Scheduled refresh**: APScheduler (in-process) for periodic pricing
  refresh; keep it swappable for Celery + Redis if this ever needs to run
  as a separate worker process.
- **Frontend**: Jinja2 templates + HTMX for a lightweight server-rendered
  UI is the default recommendation (keeps everything in one Python
  codebase and avoids a separate JS build step). A decoupled React/Vue SPA
  consuming the FastAPI JSON API is acceptable if you have a strong reason
  to prefer it — state that reasoning if you choose it.
- **Testing**: pytest, with `httpx`'s test client / FastAPI's `TestClient`
  for API tests, and fixture-based tests for the CSV parser and pricing
  fetchers (see Testing section below).
- **Packaging**: `pyproject.toml` (Poetry or plain `hatch`/`setuptools`),
  not a loose `requirements.txt`, unless you have a specific reason to
  prefer the latter.

## Functional Requirements

### 1. CSV Import
- Accept a CSV upload via a FastAPI `UploadFile` endpoint (and a matching
  upload widget in the UI).
- Cursor's usage-export format is not fully standardized/stable — do NOT
  assume a fixed column layout. Instead:
  - Auto-detect columns by header name (case-insensitive, fuzzy match) for:
    model name, input tokens, output tokens, cache read/write tokens,
    timestamp, request/session id, cost (if already present).
  - Support at minimum: a column identifying the model used, and columns
    for input and output token counts. Treat cache read/write token columns
    as optional extras that map to their own (usually discounted) pricing
    tier when the target model supports prompt caching.
  - If a CSV has columns you can't confidently map, return a column-mapping
    step to the client (candidate columns + suggested mapping) rather than
    silently guessing wrong or crashing.
  - Handle multiple rows (bulk import) and produce both a per-row cost
    breakdown and an aggregate total (grouped by model, by day, whatever
    the data supports).
  - Flag rows with unrecognized model names rather than silently excluding
    them from the total — return them separately with an option for the
    user to manually map an unrecognized name to a known model.

### 2. Manual Entry
- An endpoint + form where the user:
  - Selects a provider and then a model from a dropdown populated from the
    live pricing database (not hardcoded into the frontend).
  - Enters input token count and output token count (and optionally cache
    read/write tokens, if the model supports prompt caching).
  - Gets an instant computed cost, broken down by input cost + output cost
    (+ cache cost if applicable).
- Support batch manual entries (multiple line items in one request) so a
  user can model a multi-call scenario before committing to it.

### 3. Pricing Data Source — Official Sources First, Scraping as Fallback
There is no single universal API for cross-provider LLM pricing, but several
providers DO publish official, machine-readable pricing data. For each
provider, implement fetchers in this priority order, and record which tier
was actually used for each stored price:

1. **Official pricing/billing API** (preferred, use where available):
   - **AWS** (Bedrock-hosted models): the AWS Price List Bulk API
     (`pricing.us-east-1.amazonaws.com` / `api.pricing.us-east-1.amazonaws.com`)
     exposes machine-readable SKU pricing, including Bedrock.
   - **Microsoft Azure** (Azure AI/OpenAI Service): the Azure Retail Prices
     API (`prices.azure.com/api/retail/prices`) is a public, no-auth-required
     REST API returning structured JSON pricing.
   - **Google Cloud** (Vertex AI-hosted models): the Cloud Billing Catalog
     API exposes SKU-level pricing programmatically for Google Cloud
     services, including Vertex AI generative model usage.
   - Implement a dedicated fetcher module per provider that calls these
     APIs directly and normalizes the result into the shared pricing schema
     (see below). Do not scrape HTML for any provider where one of these
     applies.
2. **Structured data embedded in a public pricing page** (second choice,
   for providers with no billing API — e.g. Anthropic's and OpenAI's own
   first-party pricing pages, not a cloud reseller): before writing an HTML
   scraper, check whether the page exposes the same data as embedded JSON
   (e.g. a `<script type="application/json">` blob used to hydrate the page)
   or `schema.org` `Product`/`Offer` structured markup. Parsing that is far
   more stable than parsing rendered HTML/CSS and should be preferred.
3. **HTML scraping** (last resort, only when neither of the above exists):
   - Check the site's `robots.txt` and terms of service before scraping.
   - Cache results locally with a last-updated timestamp per model; refresh
     on a schedule (e.g., daily via APScheduler) or on-demand via a manual
     "refresh pricing" endpoint/action — never scrape on every request.
   - Parse defensively: pricing pages change structure without notice. Use
     resilient selectors, log parse failures loudly, and fall back to the
     last known-good cached price (with a visible "stale — last updated X"
     indicator) rather than silently returning $0 or crashing.

For every model, regardless of source, store: provider, model id/name,
input price per 1M tokens, output price per 1M tokens, cached-input price
per 1M tokens (if applicable), context window size, the source type
(`official_api` / `structured_page_data` / `html_scrape` / `manual_override`),
the source URL or API endpoint, and the fetch/scrape timestamp.

- Include a manual-override table so an admin can correct a price the
  automated fetch got wrong, and mark that entry `manual_override` so
  future refreshes don't clobber it without explicit confirmation.
- Ship the app with a small seed/fallback pricing dataset so it works
  offline or before the first successful fetch, but treat that seed as demo
  data — the fetchers are the source of truth going forward, not the seed.

### 4. Calculation Engine
- Core formula: `cost = (input_tokens / 1_000_000) * input_price_per_1M +
  (output_tokens / 1_000_000) * output_price_per_1M`, plus cache-tier
  pricing where relevant. Implement this as a pure, well-tested Python
  function/module independent of the web layer.
- Support side-by-side "what would this cost on model X vs model Y"
  comparison for the same token counts.
- Handle currency display (default USD; make it a config point, not a
  hardcoded string, in case of future multi-currency support).

### 5. Output / Reporting
- Return a clear breakdown via the API: per-row detail + aggregate summary
  (total cost, total tokens, cost by model, cost over time if timestamps
  exist).
- Support exporting the computed results back out as CSV/JSON via a
  dedicated endpoint.
- (Nice-to-have) a simple chart of cost by model or cost over time in the UI.

## Non-Functional Requirements
- **Accuracy & freshness**: every displayed cost figure should be traceable
  to a pricing entry with a visible source type + timestamp, so users can
  trust — or double check — the number.
- **Error handling**: never fail silently. Bad CSV rows, fetcher/scraper
  failures, and unrecognized models should all produce visible, actionable
  error responses (proper HTTP status codes + structured error bodies via
  FastAPI exception handlers).
- **Extensibility**: adding a new provider or model should mean adding a
  fetcher module + a mapping entry, not rewriting the calculation engine.
- **Testing**: pytest unit tests for the calculation engine and CSV parsing
  (with sample fixture CSVs, including malformed ones), and tests for each
  pricing fetcher against saved fixture responses (recorded JSON/HTML)
  rather than only against live endpoints/sites.

## Architecture
Default to a **monolithic FastAPI application** — a single deployable
service with clearly separated internal modules:
- `pricing/` — provider fetcher modules (official API / structured-data /
  scraper implementations), the pricing cache/database access layer, and
  the scheduled-refresh job.
- `ingestion/` — CSV parsing + column-mapping logic.
- `calculation/` — the pure cost-calculation engine.
- `api/` — FastAPI routers tying the above together, plus request/response
  Pydantic schemas.
- `web/` (if using Jinja2/HTMX) — templates and any server-rendered views.

Only split the pricing-refresh job into a separate service/process (e.g., a
Celery worker or a small standalone script run by a cron job/Lambda) if you
have a concrete reason — e.g., you want pricing refresh to run on a schedule
independent of the web app's uptime, or you expect this to become a
multi-tenant SaaS product. State your choice and reasoning up front either
way.

## Deliverables
1. Working source code organized as above, with the architecture decision
   noted in a top-level README.
2. The seed pricing dataset and each provider's fetcher module, documented
   with which pricing-source tier it uses and why.
3. A `pyproject.toml` (or equivalent) with all dependencies pinned, plus
   `uvicorn` run instructions.
4. A short README covering: how to run it, how the CSV column-mapping
   works, how/when pricing refresh runs and how to trigger it manually, and
   how to add a new provider/model (which fetcher tier to implement first).
5. A pytest test suite as described above.

Ask before scraping if you're unsure whether a target site's ToS permits
it — and always re-check for an official pricing API for that provider
before writing a scraper.
