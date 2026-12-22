# Changelog — ATS Jobs Feed (Greenhouse · Lever · Ashby)

## [1.1.0] — 2026-12-23 — one-click presets, visa/role/skills enrichment, faster runs, board selection strategies

Built after walking the customer journey of v1.0.0 end to end (default run = 182 s for 100 rows,
19 flat inputs, no visa/role/skills fields, no way to say "AI startups only").

### Added — one-click `preset` (first input in the schema)
- **`preset`** — `custom` (default) · `entry_level_remote` · `ai_startup_jobs` ·
  `hiring_signals_new_7d` · `salary_disclosed_100k` · `board_watch_new_closed` (watch baseline on 20
  Greenhouse + Ashby boards — Lever's 1 req/s + long descriptions made an all-ATS baseline 230 s).
  A preset fills the best filters, board selection, `postedWithinDays` and `maxResults`; any value
  the customer set to a non-default value always wins over the preset.
- `examples/05_preset_entry_level_remote.json` … `examples/08_visa_friendly_roles.json`.
- Watch snapshot note: a snapshot saved by v1.0.0 has no `roleCategory` / `visaSponsorship` fields, so the
  first watch run after upgrading reports those jobs once as UPDATED (`changedFields: [roleCategory, visaSponsorship]`);
  after that the snapshot is stable.

### Added — money fields on every row (`src/enrichment.py`)
- **`visaSponsorship`** — `sponsored` | `no_sponsorship` | `us_citizen_only` | `unknown`
  (negation-first regex over the posting; positives must be about immigration, so "we sponsor
  your relocation" is not read as visa sponsorship) + filter **`visaFriendlyOnly`**.
- **`roleCategory`** — 11 functional families (engineering, data_ml, product, design, sales_gtm,
  marketing, operations, finance_legal, hr_recruiting, support, other) from title → department
  fallback + filter **`roleCategories`**.
- **`skills`** — canonical stack tags (`python`, `typescript`, `react`, `go`, `rust`, `sql`, `aws`,
  `gcp`, `kubernetes`, `llm`, `pytorch`, `terraform`, `snowflake` … 40 tags) with word-boundary
  regexes in one combined pass ("JavaScript" never yields `java`, "go to market" never yields `go`).
- **`boardUrl`** — the company's public careers board URL on its ATS.
- **`postedAgeDays`** / **`isFresh`** — posting age in days and a 7-day freshness flag.
- `roleCategory` and `visaSponsorship` joined the watch fields (UPDATED detects a changed visa policy);
  CLOSED rows carry well-formed defaults for the non-watch enrichment fields.

### Added — board selection intelligence & speed
- **`industries`** (e.g. `["AI / Machine Learning"]`) and **`minJobCount`** — narrow the built-in DB.
- **`boardSort`** — `largest` (default) | `balanced` (Greenhouse 60% · Ashby 25% · Lever 15%
  weighted round-robin) | `random` (deterministic hash shuffle seeded by **`boardSeed`**).
- **`maxLeverBoards`** (default 25, 0 = no cap) — bounds Lever's Crawl-delay: 1 boards per run.
- **Lazy deep analysis** — the pipeline now normalises cheaply first (structured fields only), applies
  the cheap filters, and runs the regex-heavy description analysis only where a deep filter
  (experience / salary / visa) or an emitted row needs it. `deepen_record(..., experience=, salary=,
  enrichment=)` lets the filter pass pay only for the parts its filters use.
- **`earlyStop`** (default true) — in search mode on the built-in DB with cheap-only filters, the run
  stops fetching once `maxResults` matches were collected from at least max(25, half of the selected
  boards); worker threads are daemons so slow stragglers are abandoned. Watch mode, explicit board
  lists and deep-filter runs always scan the full selection.
- Result: default 100-board run **182 s → ~15–20 s** (was 53 s fetch + 128 s regex); keyword runs and
  the `ai_startup_jobs` preset finish in 1–8 s.
- `RUN_SUMMARY` now logs one structured line: preset, boards processed, ok/failed, jobs scanned,
  matched, emitted, per-filter rejection counts, duration. **`counts.filterRejections`** (one key per
  filter: keywords, excludeKeywords, locations, remoteOnly, experienceLevels, maxYearsRequired,
  salaryOnly, minSalaryUsd, postedWithinDays, visaFriendlyOnly, roleCategories) answers "why 0 rows?".
  New summary blocks: `preset`, `earlyStop`, `boards.processed`, `boards.skippedByEarlyStop`,
  `boards.byAts`, `boards.selection`.

### Changed
- `README.md` now opens with **Who this solves a real problem for** (3 customer types) and a 30-second
  preset table instead of a competitor comparison; field reference, input reference, dataset views
  (new `hiring_signals` and `visa_friendly` views), quick-start numbers and limitations refreshed.
- `.actor/input_schema.json`: 19 → 28 inputs (`preset` first; board selection fields in section 1;
  `roleCategories` / `visaFriendlyOnly` in filters; `earlyStop` in output limits).
- `.actor/dataset_schema.json`: +6 fields (`boardUrl`, `roleCategory`, `skills`, `visaSponsorship`,
  `postedAgeDays`, `isFresh`), +2 views (`hiring_signals`, `visa_friendly`), `overview` extended.
- `.actor/actor.json`: version 1.1, title/description/seo updated.
- `tests/run_live_e2e.py`: 4 → 9 live scenarios (4 presets + new-field/visa-filter check) and an
  `enrichmentCoverage` block in `validation_report.json`; `sample_output.json` refreshed.

### Tests
- 205 → 307 unit tests: `tests/test_enrichment.py`, `tests/test_presets.py`, v1.1.0 cases appended to
  `tests/test_pipeline.py`, schema/docs/example/sample assertions extended.

## [1.0.0] — 2026-12-23 — initial build: verified board DB, entry-level filter, NEW/UPDATED/CLOSED watch, salary normalisation

### Added — built-in living board database
- **`data/boards.json`** — 3,107 live-verified public job boards (Greenhouse 980 · Ashby 567 · Lever 42) with
  **237,911 open jobs** on 2026-12-23. Every entry `{ats, token, company, industry, jobCount, lastVerified}`
  was checked live (HTTP 200 + valid JSON job payload + ≥ 1 listed job). Sorted by `jobCount`.
- **`scripts/build_boards_db.py`** — polite, resumable live-verification builder: per-host rate limiter
  (Greenhouse/Ashby ≤ ~8 req/s, Lever obeys `Crawl-delay: 1` → 1.05 s), retries/backoff, `Retry-After`,
  schema checks per ATS, case-insensitive de-dupe, industry classification, `--time-budget` and `--report`.
- **`data/board_candidates.json`** — 3,441 candidate tokens (from a 19,482-token merged pool) selected from public open-source ATS board
  directories (Common Crawl-derived token lists, public company directories) plus a curated list of
  well-known tech/AI, fintech, SaaS and remote-friendly employers.

### Added — core pipeline (`src/`)
- **`clients.py`** — thread-safe Greenhouse / Lever / Ashby clients: token validation (URL-injection safe),
  per-host `HostRateLimiter`, fixed worker pools per ATS (4 / 2 / 1), timeouts, retries with exponential
  backoff, `Retry-After` honoured, `fetch_board` never raises (failures returned in `BoardFetchResult`).
- **`normalize.py`** — one unified job schema across the three ATS: `recordId`, `id`, `ats`, `boardToken`,
  `company`, `title`, `url`, `location`, `isRemote`, `workplaceType`, `department`, `team`,
  `employmentType`, `postedAt`, `updatedAt`, `descriptionText`, `experienceLevel`, `minYearsRequired`,
  `maxYearsRequired`, `salaryMin/Max/Currency/Period/Raw`, `salaryUsdMin/Max`, `salarySource`,
  `rawMetadata`, provenance (`dataSource`, `scrapedAt`). HTML entity-decoding + tag stripping
  (Greenhouse `&lt;p&gt;` content, Lever lists → bullets), Ashby `isListed:false` filtered out,
  workplace/remote derivation.
- **`experience.py`** — the entry-level filter the #1 competitor lacks: title signals (intern / junior /
  senior / staff / lead / manager / director / VP / C-level), explicit year requirements
  (`0-1 years`, `3–5 years`, `5+ years`, `minimum N years`, `Experience: N years`), entry wording
  ("no experience required", "new grad", "entry level") with false-positive guards for company-history
  text and perk numbers. Output: `experienceLevel`, `minYearsRequired`, `maxYearsRequired`, `experienceSignals`.
- **`compensation.py`** — Ashby `compensation.summaryComponents` / `compensationTiers` /
  `scrapeableCompensationSalarySummary`, Lever `salaryRange`, Greenhouse `pay_input_ranges`
  (`pay_transparency=true`), and a description-text fallback for USD/EUR/GBP/CAD/AUD/SGD/INR/JPY… ranges,
  hourly/daily/weekly/monthly/annual periods, European thousands separators, `$120K` shorthand; rough
  static FX to annualised USD (`salaryUsdMin/Max`).
- **`watch.py`** — Key-Value-Store snapshot diff: **NEW** (`firstSeen`), **UPDATED** (`changedFields`),
  **CLOSED** (`closedAt`), `UNCHANGED` counted not emitted; snapshot `filterSignature` (filters + scanned
  boards) prevents false CLOSED rows on filter changes; failed/unscanned boards never close jobs; stale
  entries pruned; state capped at 50,000 records.
- **`billing.py`** — pay-per-event routing (`job-record` $0.003 / `job-changed` $0.001 / `job-closed` $0.001),
  `detect_user_plan` (APIFY_IS_AT_HOME / APIFY_USER_IS_PAYING), free-plan row cap
  (`freeTierMaxResults`, default 20, ceiling 200).
- **`notify.py`** — optional Slack / generic HTTPS webhook: SSRF guard (https only, public hosts only,
  no private/loopback/link-local IPs, no numeric-IP tricks, no embedded credentials), no redirects,
  10 s timeout, single POST, never fails the run; webhook URL redacted as `…/[redacted]`.
- **`pipeline.py` / `main.py`** — input validation (`resolve_input`), board selection (built-in DB or
  explicit `boards`), fetch → normalise → filter → search/watch → emit → `RUN_SUMMARY` → optional webhook.
  Filters: `keywords` (OR, phrase), `excludeKeywords`, `locations`, `remoteOnly`, `experienceLevels`,
  `maxYearsRequired`, `salaryOnly`, `minSalaryUsd`, `postedWithinDays`, `includeDescription`, `maxResults`.

### Added — Actor metadata, assets & docs
- `.actor/actor.json` (categories `JOBS`, `LEAD_GENERATION`, `DEVELOPER_TOOLS`, `MCP_SERVER`),
  `.actor/input_schema.json` (19 inputs, sections + descriptions), `.actor/dataset_schema.json`
  (fields + 4 views: `overview`, `watch_changes`, `entry_level`, `salary`), `.actor/pricing.json`
  (3 pay-per-event events), `.actor/key_value_store_schema.json`, `.actor/output_schema.json`.
- `.actor/icon.png` — 512×512 flat vector icon (deep navy + teal briefcase + feed lines + coral live dot),
  rendered by `scripts/make_icon.py` (Pillow 4× supersampling) with matching `.actor/icon.svg`.
- `README.md` (why, data sources & terms, field reference, watch semantics, 4 quick starts,
  **`## MCP usage`**, pricing, free-plan cap, limitations, FAQ, local dev), `CHANGELOG.md`,
  `docs/LISTING_GUIDE.md`, `docs/PRELAUNCH_CHECKLIST.md`.
- `examples/01_remote_engineering.json`, `examples/02_entry_level_0_1yr.json`,
  `examples/03_new_and_closed_watch.json`, `examples/04_salary_disclosed_only.json`.
- `Dockerfile` (apify/actor-python:3.12), `.dockerignore`, `requirements.txt`
  (`apify==4.4.0`, `httpx==0.28.1`), `.gitignore`.

### Validation
- Unit tests (`tests/`): schemas, experience extraction, compensation parsing, normalisation of all
  three ATS payloads, watch diff (NEW/UPDATED/CLOSED/baseline/failure guards), billing + free-tier cap,
  SSRF guard + webhook payloads, HTTP clients (rate limiter, retry, fail-fast), pipeline end-to-end
  (search/watch/filters/caps), sample output & docs assets, no-internal-leak scan.
- Live E2E (`tests/run_live_e2e.py`, 2026-12-23 KST) against the real APIs — 4 scenarios:
  ① remote engineering keyword search (2,037 scanned → 12 rows), ② entry-level / 0-1 years
  (761 scanned → 28 rows, intern+entry), ③ salary-disclosed only ≥ $120k (1,101 scanned → 320 matched →
  20 emitted), ④ watch 2 rounds (190 NEW → simulated round: 2 UPDATED with `changedFields`,
  2 CLOSED with `closedAt`, 1 NEW) → `sample_output.json`, `validation_report.json`.
