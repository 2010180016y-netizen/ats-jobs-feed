# Pre-release Validation — ATS Jobs Feed (Greenhouse · Lever · Ashby official APIs) — v1.1.0

> Snapshot 2026-12-23 KST. Local build, unit tests and live API validation only — this build did not create an Apify account, run paid billing or KYC, push to GitHub, or publish to the Store.
> Related: `CHANGELOG.md`, `docs/LISTING_GUIDE.md`, `validation_report.json`, `sample_output.json`

## 0. v1.1.0 update summary (re-validated 2026-12-23)

| Item | v1.0.0 | v1.1.0 |
|---|---|---|
| Unit tests | 205 passed (2.98 s) | **307 passed (0.4 s)** — `test_enrichment.py` (59) · `test_presets.py` (19) · `test_pipeline.py` 52 (36 existing + 16 v1.1.0) · `test_docs_assets.py` 18 · `test_sample_output.py` 7, plus extended schema/docs/sample checks |
| Default 100-board run | 181.7 s (91,159 postings normalised → 100 rows) | **18.9 s** (early stop after 50/100 boards · 64,576 postings → 100 rows). Lazy deep normalisation + `earlyStop` |
| Live E2E | 4 scenarios · 36.1 s · 18 sample rows | **9 scenarios · 116.1 s · 36 sample rows · allPassed=true** (`05_preset_entry_level_remote` 34 rows/35.7 s · `06_preset_ai_startup_jobs` 50 rows/8.3 s · `07_preset_salary_disclosed_100k` 50 rows/49.2 s · `08_preset_hiring_signals_new_7d` 100 rows/11.1 s · `09_role_skills_visa_fields` 40 rows) |
| Input fields | 19 | 28 (`preset` first + 5 board-selection fields + `roleCategories` · `visaFriendlyOnly` + `earlyStop`) |
| Output fields | 31 | 37 (+`boardUrl`, `roleCategory`, `skills`, `visaSponsorship`, `postedAgeDays`, `isFresh`) — 6 dataset views (+`hiring_signals`, `visa_friendly`) |
| Enrichment coverage (live 529 rows) | — | `boardUrl` 529/529 · `skills` present in 238 rows · `visaSponsorship` unknown 500 / no_sponsorship 19 / sponsored 6 / us_citizen_only 4 |
| Terms grade | A (Greenhouse · Lever · Ashby official keyless APIs) | **Unchanged** — no new sources, login, payment or external writes. Personal-data leak scan passed again |

- **Still unverified**: Apify platform build and actual PPE billing, real Slack delivery, live MCP call, real behaviour of the free-plan cap, icon upload — same as v1.0.0 §2-5 (local validation only).
- **v1.1.0 limits (documented in README)**: visa sponsorship is detectable only where the posting states it (mostly `unknown`; Greenhouse needs `includeDescription=true`), `roleCategory` · `skills` are heuristics, description-based filter presets (`entry_level_remote` 35.7 s · `salary_disclosed_100k` 49.2 s) are slow, and the `earlyStop` scanned subset depends on response order.
- The v1.0.0 test numbers and E2E table (sections below, §2-1 on) are kept as the initial build record.

## 1. Access · robots · official-API assessment (measured 2026-12-23)

| Source | Keyless access | robots / terms | Verdict |
|---|---|---|---|
| **Greenhouse Job Board API** `boards-api.greenhouse.io/v1/boards/{token}/jobs` | ✅ GET, no key. `stripe` 200 (5.77 MB with content), `andurilindustries` 200 (`pay_transparency=true`, 2,646 jobs, 2,444 pay ranges), `databricks` 200 | Official docs `docs.greenhouse.io/job-board` ("Job Board API … published jobs"; GET keyless). robots: only `Disallow: /embed/` | **Adopted (default)** — `?content=true`, `?pay_transparency=true` |
| **Lever Postings API** `api.lever.co/v0/postings/{token}?mode=json` | ✅ GET, no key. `leverdemo` 200 (10 jobs) | Postings API README: "**all job postings in the published state are publicly viewable. These jobs may be scraped by third parties.**" robots: `Allow: /`, **`Crawl-delay: 1`** | **Adopted** — client enforces `1.05 s / 1 worker` (global limiter). Lever is never hit faster than this |
| **Ashby Job Posting API** `api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true` | ✅ GET, no key. `ashby` 200 (61 jobs, compensation), `openai` 200 (892 jobs) | Official docs `developers.ashbyhq.com/docs/public-job-posting-api` ("get data for all currently published Job Postings") | **Adopted** — `includeCompensation=true` |
| Workday internal JSON (`…/wday/cxs/…`) | — | Unofficial (no public documentation) → grey area | **Not adopted** (out of scope by design) |
| LinkedIn · Indeed · Glassdoor | — | Scraping prohibited by terms (checked 2026-12-23) | **Not adopted (never included)** |

- Live calls: every call to the three hosts returned 200 (0 × 429/403/5xx). 0 retries.
- **Lever Crawl-delay compliance verified**: 449 candidates were verified at a 1.05 s interval with a single worker only (code `LEVER_MIN_INTERVAL_S = 1.05`, `LEVER_WORKERS = 1`; unit test `test_rate_limiter_spacing`).
- Not used: proxy, browser, cookies, login, API keys — none.

## 2. Test results

### 2-1. Unit tests (no network)

`python3 -m pytest tests -q` → **307 passed** (v1.1.0, ~0.4 s; v1.0.0 baseline was 205 passed)

| File | Count | Coverage |
|---|---:|---|
| `tests/test_experience.py` | 32 | title levels (14), explicit years (range · + · minimum · experience:), 0-1 years → entry, no-experience/new grad, negation ("not an entry-level") ignored, company-history · perk-number false-positive guards, >30 years excluded, word numbers (three to five) |
| `tests/test_pipeline.py` | 52 | `resolve_input` defaults · validation · clamping, `select_boards` (DB/explicit/bare token), 9 filter units, search emission · maxResults, free cap, paid no-cap, board-failure isolation, multi-ATS, watch emitAll→delta→CLOSED, baseline 0 rows, no CLOSED on board failure, snapshotKey separation, webhook payload · URL redaction, empty-board warning; v1.1.0: preset resolution, board-selection strategies, per-filter rejection counts, early-stop rules |
| `tests/test_notify.py` | 30 | SSRF guard: 4 allowed / 17 rejected (http · file · ftp · localhost · *.local · *.internal · *.lan · metadata · 127.0.0.1 · 10.x · 192.168.x · 169.254.169.254 · [::1] · 2130706433 · user:pass · not a url), `redact_url`, Slack/JSON payloads, row limit 10, MockTransport 200/500, risky URL → 0 network calls |
| `tests/test_clients.py` | 23 | URL build for 3 ATS, token validation (5 allowed / 7 rejected), `fetch_board` for 3 ATS, 404 fail-fast (0 retries), 429→200 retry, 503 retry exhaustion, malformed payload/JSON, invalid token → 0 network calls, multi-ATS `fetch_boards`, rate-limiter spacing |
| `tests/test_compensation.py` | 21 | Ashby summaryComponents/tiers/text fallback, Lever salaryRange (annual · hourly), Greenhouse pay_input_ranges (annual · hourly inference · comma format), USD/GBP/CAD/EUR/K text notation / European thousands / suffix currency, perk-amount false-positive rejection, unified entry point |
| `tests/test_normalize.py` | 15 | Greenhouse (HTML entity decoding · departments · metadata · pay ranges), Lever (categories · lists · createdAt ms · hybrid), Ashby (isListed=false excluded · FullTime→Full-time · compensation), workplace derivation, required schema fields |
| `tests/test_watch.py` | 12 | first run NEW, unchanged not emitted, UPDATED+changedFields, CLOSED+closedAt, no CLOSED for failed/unscanned board, filter-change reset, signature order-independent, fingerprint ignores non-observed fields, pruning · cap |
| `tests/test_billing.py` | 11 | event routing (SEARCH/NEW→job-record, UPDATED→job-changed, CLOSED→job-closed), 3 pricing.json unit prices, `detect_user_plan` (4), free cap 20 · small request kept · ceiling 200, paid/local no cap |
| `tests/test_schemas.py` | 8 | actor.json referenced files · category validity (JOBS · LEAD_GENERATION · DEVELOPER_TOOLS · MCP_SERVER), 512×512 PNG icon, input_schema keys == `resolve_input` keys (28), enum == config, dataset_schema fields · view consistency, 3 pricing events, KV/output schema |
| `tests/test_docs_assets.py` | 18 | README `## MCP usage` · differentiators, CHANGELOG 1.0.0/1.1.0, LISTING_GUIDE · PRELAUNCH_CHECKLIST exist, Dockerfile/requirements, all 8 examples pass `resolve_input` and express their scenario, boards.json 3,107 boards / 237,911 jobs / 0 duplicates / 6 fields, well-known boards included, candidate file shape, **no internal/personal leak scan over shippable files** |
| `tests/test_sample_output.py` | 7 | sample_output.json rows · changeTypes, dataset schema field match, validation_report allPassed · scenarios, watch 2-round types · charge events, boardsDb meta |
| `tests/test_enrichment.py` | 59 | visaSponsorship (negation-first, immigration cue, relocation not counted), roleCategory precedence (sales_gtm/data_ml before engineering), skills word-boundary guards (JavaScript≠java, go-to-market≠go, C++/C#, k8s, golang), boardUrl, postedAgeDays / isFresh |
| `tests/test_presets.py` | 19 | 6 presets, schema-default override detection (non-default user values win), preset → resolved input values, `entry_level_remote` / `ai_startup_jobs` / `hiring_signals_new_7d` / `salary_disclosed_100k` / `board_watch_new_closed` |

### 2-2. Live E2E (`python3 -m tests.run_live_e2e` → `validation_report.json`, `sample_output.json`, 2026-12-23 KST, 116.1 s, 9 scenarios, allPassed=true)

| Scenario | Input summary | Result | Pass |
|---|---|---|---|
| **① Keyword search** `01_keyword_search` | 5 boards (stripe · cloudflare · snowflake · linear · palantir), 5 keywords (OR), excludeKeywords ["intern"], remoteOnly, postedWithinDays 30, maxResults 20 | 5/5 boards OK · **2,037 postings scanned → 12 rows** (all SEARCH · remote · keyword match) · job-record×12 | ✅ |
| **② Entry-level 0–1 year** `02_entry_level_0_1yr` | 14 boards (small live boards), experienceLevels ["entry","intern"], maxYearsRequired 1, includeDescription true, maxResults 30 | 14/14 boards OK · **761 postings scanned → 28 rows** (intern 17 · entry 11, of which 6 with `maxYearsRequired=1`) — all `experienceLevel` entry/intern · `maxYearsRequired ≤ 1` or entry, with descriptionText | ✅ |
| **③ Salary disclosed** `03_salary_disclosed_only` | ats ["ashby"], 5 boards (snowflake · ramp · notion · perplexity · sierra), keywords ["engineer"], salaryOnly, minSalaryUsd 120000, maxResults 20 | 5/5 boards OK · **1,101 postings scanned → 320 matched → 20 rows emitted** (300 skipped by cap). All `salarySource=ashby_compensation`, `salaryUsdMax ≥ 120,000` | ✅ |
| **④ Watch 2 rounds** `04_new_and_closed_watch` | 3 boards (ashby:linear, lever:hive, greenhouse:vercel), firstRunMode emitAll, snapshotKey live-e2e-watch-state | **Round 1**: 190 rows all NEW, 190-entry snapshot stored · **Round 2 (patched payload replay)**: title changed → **UPDATED 2** (changedFields: ["title"]) · job removed → **CLOSED 2** (closedAt filled, isActive false) · job added → **NEW 1**. Charges `{job-record:1, job-changed:2, job-closed:2}`. UNCHANGED not emitted · counts match | ✅ |
| **⑤–⑧ Preset scenarios** `05_preset_entry_level_remote` · `06_preset_ai_startup_jobs` · `07_preset_salary_disclosed_100k` · `08_preset_hiring_signals_new_7d` | one `preset` only | 34 rows / 35.7 s · 50 rows / 8.3 s · 50 rows / 49.2 s · 100 rows / 11.1 s | ✅ |
| **⑨ Role · skills · visa fields** `09_role_skills_visa_fields` | Ashby engineering check + visa filter probe | 40 rows with skills tags; visaFriendlyOnly rejected 250 engineering postings → 0 rows (coverage: unknown 500 / no_sponsorship 19 / sponsored 6 / us_citizen_only 4 of 529 rows) | ✅ |

- `sample_output.json` = 36 rows across the 9 scenarios (SEARCH · UPDATED · CLOSED · NEW).
- Round 2 mutates the round-1 response payload in memory (title + " [updated:simulated]", 1 removed, 1 duplicated) and replays it through `FakeClient` — nothing is written to external APIs.
- Honest note: scenario ②'s 28 rows come from 14 small boards (large boards with content=true are tens of MB and are excluded from E2E); scenario ④ round-2 UPDATED 2 skipped ashby:linear because it currently has fewer than 3 postings (mutation requires ≥3 jobs per board).

### 2-3. Board DB build (`scripts/build_boards_db.py` → `data/boards.json`)

| Stage | Number |
|---|---|
| Candidate pool (public open-source ATS directories merged + curated) | 19,482 tokens → **3,441 to verify** (Greenhouse 1,694 · Ashby 1,298 · Lever 449) |
| Live verification | **3,441/3,441 all called** (Greenhouse · Ashby ~8 req/s limiter, Lever 1.05 s interval) |
| Live boards | **3,161** (Greenhouse 1,618 · Ashby 1,243 · Lever 300) — 404 · empty board etc. excluded |
| DB after case-insensitive de-dupe | **3,107 boards · 237,911 open jobs** — Greenhouse 1,617 · Ashby 1,190 · Lever 300 |
| Verification rule | HTTP 200 + valid JSON + job schema (id/title/url family) + ≥ 1 public job (Ashby counts only `isListed !== false`) |
| Industry tags | `Technology / Other` 1,929 · `SaaS / B2B Software` 375 · `Healthcare / Life Sciences` 247 · `Fintech / Payments / Insurance` 119 · `Hardware / Manufacturing / Industrial` 83 · `AI / Machine Learning` 60 · … |
| Files | `data/boards.json` 535 KB · `data/board_candidates.json` 404 KB · cache `.boards_verify_cache.json` (gitignored) |
- One bug fixed: `_verify_ats` put every candidate into every pool without an ats filter, wasting budget on cross-verification → added `c["ats"] == ats` filter, then verified all remaining candidates.
- Well-known boards included: `greenhouse:stripe` (731) · `greenhouse:anthropic` (731) · `greenhouse:spacex` (3,607) · `greenhouse:andurilindustries` (2,645) · `ashby:openai` (892) · `ashby:snowflake` (400) · `ashby:linear` (33) · `lever:veeva` (860) · `lever:gopuff` (754) · `lever:palantir` (315) …

### 2-4. Local Actor E2E (`python3 -m src.main`, Apify SDK 4.4.0 local storage)

- `APIFY_LOCAL_STORAGE_DIR=.local_storage python3 -m src.main` (INPUT: `boards ["ashby:linear"], keywords ["engineer"], maxResults 3`) → exit 0,
  message: `3 row(s) emitted | 1/1 board(s) fetched | 8 matched from 33 job(s) | 5 skipped by maxResults cap | charges: job-record×3`.
  RUN_SUMMARY: `counts.recordsEmitted=3`, `planLimits.tier="local"`, `freeTierCapApplied=false`, chargeEvents `{job-record:3}`. Dataset 3 rows (SEARCH).
- Free-plan simulation: `APIFY_LOCAL_STORAGE_DIR=.local_storage_free APIFY_USER_IS_PAYING=0 …` (maxResults 20, freeTierMaxResults 2) → exit 0,
  message: `2 row(s) emitted … | free-plan cap: 2/2 rows | charges: job-record×2`. RUN_SUMMARY: `planLimits.tier="free"`, `freeTierCapApplied=true`, `maxResults=2`, `rowsSkippedByCap=6`.
- (Locally there is no PPE price registration, so charge warnings are printed only — real charging happens on the platform after publish.)

### 2-5. Unverified items (honest list)

- **Apify platform build/run/PPE deduction**: local runs only. `apify push`/Docker build and real event billing must be checked after publish.
- **Real Slack/webhook delivery**: MockTransport unit tests and pipeline monkeypatch only, 0 external POSTs.
- **MCP server call**: `MCP_SERVER` category and README `## MCP usage` are prepared (category exists via Store API — 2026-12-23 `MCP_SERVER` 2,149 Actors). No live call through mcp.apify.com.
- **Free-plan cap on the real platform**: official env vars (`APIFY_IS_AT_HOME`/`APIFY_USER_IS_PAYING`) parsed + local env simulation. Platform-injected values to be confirmed after publish.
- **Icon upload**: `.actor/icon.png` (512×512) ready. Apify icons can only be uploaded manually in the Console.
- **Store name `ats-jobs-feed` availability**: unconfirmed (alternatives: `ats-jobs-watch`, `greenhouse-lever-ashby-jobs`).
- **Legal review of overseas boards**: only official keyless APIs and robots permission checked. Per-company redistribution terms were not individually reviewed (Greenhouse Job Board API is provided publicly for embedding; Lever explicitly allows third-party collection).
- **Accuracy of experience/salary heuristics**: false-positive guard tests exist, but precision was not measured on a large labelled set — stated in README Limitations.
- **DB freshness**: the 3,107-board count is a 2026-12-23 snapshot. Rebuild (`scripts/build_boards_db.py`) to refresh board changes/404s.

## 3. Publish steps (Apify Console)

1. **Sign in to Apify Console** (existing account; no new sign-up or paid subscription is required to publish — developer revenue comes from runs by paying Apify users).
2. **Create the Actor**: Console → Actors → Create new → name `ats-jobs-feed`.
   - Source option A (recommended): push this repository to GitHub, then Console Actor → Source → Git integration (or `apify push` CLI). `.dockerignore` already excludes `tests/`·`docs/`·`examples/`·`scripts/`·`data/board_candidates.json`·samples from the image.
   - Source option B: paste `.actor/`, `src/`, `data/boards.json`, `Dockerfile`, `requirements.txt`, `README.md`, `CHANGELOG.md` into the Console Source editor.
3. **Settings**: Title/Description exactly as in `docs/LISTING_GUIDE.md` §1. Categories `JOBS`·`LEAD_GENERATION`·`DEVELOPER_TOOLS`·`MCP_SERVER`. **Upload the icon `.actor/icon.png` (512×512) in the Console**.
4. **Pricing → Pay per event** (same as `.actor/pricing.json`):
   - `job-record` = **$0.003 / row** (primary)
   - `job-changed` = **$0.001 / row**
   - `job-closed` = **$0.001 / row**
   - keep the `apify-actor-start` default.
5. **Test run**: paste `examples/01_remote_engineering.json` as Input and Run → ≤ 50 rows and success. Run `examples/03_new_and_closed_watch.json` twice (round 1 baseline 0 rows → round 2 delta) to check watch. Check the 6 dataset views (`overview`·`watch_changes`·`entry_level`·`salary`·`hiring_signals`·`visa_friendly`) and RUN_SUMMARY.
6. **Publish to Store**: final README check → publish. (Keep "official public APIs only", "snapshot date 2026-12-23", "heuristics — check the original posting" in the title/description.)
7. **(Optional) Observation schedule**: after publishing, schedule `examples/03` daily for 14 days to collect success rate, cost and reviews.

## 4. Post-publish checks

- Confirm the first platform build succeeds and a test run with `{"preset": "entry_level_remote"}` returns rows.
- Confirm the three PPE events (`job-record`, `job-changed`, `job-closed`) appear in the run event log and billing.
- Confirm the MCP endpoint `https://mcp.apify.com?tools=YOUR_USERNAME/ats-jobs-feed` lists the Actor tool.
- Confirm the free-plan cap with a free-plan test run (`RUN_SUMMARY.planLimits.tier = "free"`).
- Confirm the icon, categories and all 6 dataset views render in the Apify UI.
- Rebuild `data/boards.json` monthly (or when failed-board counts grow) to protect success rate.
