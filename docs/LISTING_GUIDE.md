# Apify Store Listing Guide — ATS Jobs Feed (v1.1.0, 2026-12-23)

> Snapshot 2026-12-23 KST. Competitor and market numbers are measured from the public Apify Store API on 2026-12-23. This Actor was built and validated locally only — publishing, account setup and billing happen in the Apify Console.

## 1. Name and title

- **Actor handle**: `ats-jobs-feed` (Apify prefixes the user handle: `{user}/ats-jobs-feed`)
  - If taken: `ats-jobs-watch`, `greenhouse-lever-ashby-jobs`, `ats-job-feed-api`
- **Title (`.actor/actor.json` `title`, v1.1.0)** ★
  `ATS Jobs Feed — Greenhouse, Lever & Ashby (Presets, Visa & Role Filters, New/Closed Watch)`
- **SEO title (`seoTitle`, v1.1.0)**
  `ATS Jobs Feed — Greenhouse, Lever & Ashby Jobs API with Visa Sponsorship, Role & Skills Filters, Presets and New/Closed Watch`
- **SEO description (`seoDescription`, v1.1.0)**
  `Search 3,100+ verified Greenhouse, Lever and Ashby boards with one preset. Visa sponsorship, role category, skills, salary, entry-level (0-1 yrs) and freshness fields; watch mode detects new, updated and closed jobs. No API key.`
- **Short Store card description (~250 chars)**
  > One preset, 3,107 live-verified Greenhouse, Lever and Ashby boards — no slugs, no API key. entry_level_remote / ai_startup_jobs / hiring_signals_new_7d / salary_disclosed_100k / board_watch_new_closed. Visa sponsorship, role, skills, salary, fresh flags; NEW/UPDATED/CLOSED watch. $3/1K.
- **One-line value proposition**: "One preset turns 3,107 official ATS boards into an answer for a concrete hiring or job-search problem (entry-level remote, AI startups, hiring signals in the last 7 days, $100k+ salary, board watch) in under 30 seconds — with visa sponsorship, role, skills and freshness fields."
- **Keywords to keep in title / summary / SEO**: `ATS`, `Greenhouse`, `Lever`, `Ashby`, `job board API`, `jobs feed`, `No API Key`, `preset`, `visa sponsorship`, `role category`, `skills`, `watch`, `closed jobs`, `entry level`, `new grad`, `0-1 years`, `salary`, `MCP`
- **v1.1.0 keywords (description / README)**: `visaSponsorship`, `visaFriendlyOnly`, `roleCategory`, `roleCategories`, `skills`, `boardUrl`, `postedAgeDays`, `isFresh`, `industries`, `minJobCount`, `boardSort`, `boardSeed`, `maxLeverBoards`, `earlyStop`, `filterRejections`, `entry_level_remote`, `ai_startup_jobs`, `hiring_signals_new_7d`, `salary_disclosed_100k`, `board_watch_new_closed`
- **v1.0.0 keywords kept**: `firstSeen`, `closedAt`, `changedFields`, `experienceLevel`, `maxYearsRequired`, `salaryMin`, `salaryMax`, `salaryUsdMax`, `remote`, `tech jobs`, `startup jobs`, `fintech`, `SaaS`

## 2. Categories, icon and tags

- **`.actor/actor.json` `categories`** — current categories checked against the Apify Store API on 2026-12-23:
  `["JOBS", "LEAD_GENERATION", "DEVELOPER_TOOLS", "MCP_SERVER"]`
  - Store API `category=` counts (2026-12-23): JOBS 15,722 · LEAD_GENERATION 29,150 · DEVELOPER_TOOLS 19,144 · MCP_SERVER 2,149.
  - `MCP_SERVER` is the current singular ID. The legacy alias `MCP_SERVERS` is not used.
- **Icon**: `.actor/icon.png` — 512×512 PNG. Deep navy rounded square + teal briefcase (jobs) + two feed lines + coral live dot (real-time watch). Flat geometric, no text or gradients. SVG source `.actor/icon.svg`, regenerate with `python3 scripts/make_icon.py`. (Icon upload is Console-only.)
- **Keywords / tags**: `ats`, `greenhouse jobs`, `lever jobs`, `ashby jobs`, `job board api`, `job feed`, `jobs api`, `startup jobs`, `tech jobs`, `remote jobs`, `entry level jobs`, `new grad jobs`, `0-1 years`, `experience level`, `salary range`, `salary transparency`, `pay transparency`, `job watch`, `closed jobs`, `expired jobs`, `job change monitor`, `recruiting`, `talent sourcing`, `no api key`, `mcp`
- README's first 3 lines (the Store search snippet) expose "3,100+ live-verified job boards", "no company slugs, no API key, no login", "entry-level / 0-1 years", "NEW / UPDATED / CLOSED watch" and "MCP endpoint".

## 3. Pricing strategy (Pay-per-Event, `.actor/pricing.json`)

| Event | Price | Charged when |
|---|---|---|
| `job-record` (primary) | **$0.003 / row (= $3 / 1K)** | Every search-mode row (`changeType: SEARCH`) and every watch-mode NEW row (incl. first-run `emitAll` rows) |
| `job-changed` | **$0.001 / row (= $1 / 1K)** | Watch-mode `UPDATED` rows (a watchable field changed → `changedFields`) |
| `job-closed` | **$0.001 / row (= $1 / 1K)** | Watch-mode `CLOSED` rows (job disappeared from a successfully fetched board → `closedAt`) |
| `apify-actor-start` | platform default | Standard Apify start event |

- **Pricing basis (measured 2026-12-23)**: #1 `fantastic-jobs/career-site-job-listing-api` **$0.012/job ($12/1K)**, #2 `jobo.world/ats-jobs-api` $0.0031/job, #3 `factpipe/ats-jobs-feed` $0.0063/job, #4 `yugenox/ats-jobs-search` $0.002/job. This Actor is **$3/1K (a quarter of #1)** + $1/1K for deltas. #1 sells expiry tracking as a separate $20/month companion Actor — here it is built in for free.
- **`firstRunMode: "baseline"` first run**: 0 rows emitted → **$0** (start event only). Start a watch schedule without paying to store the snapshot.
- **Free-plan $0 defence**: when `APIFY_IS_AT_HOME=1` and `APIFY_USER_IS_PAYING != 1`, a free-plan user is detected → the run is automatically capped at `freeTierMaxResults` rows (default 20, ceiling 200). `RUN_SUMMARY.planLimits` records `freeTierCapApplied`, `requestedMaxResults`, `maxResults`, `freeTierMaxResults` and `reason`; `counts.rowsSkippedByCap` records skipped rows. Local and paid-plan runs are not capped.
- Apify policy: developer revenue = `0.8 × revenue − platform costs`; **runs by free-plan users generate $0 developer revenue** — documented transparently in the README Pricing and Free-plan cap sections.
- Note: actual per-row platform usage and PPE deduction must be measured in the Apify Console after publishing (unverified before publish).

## 4. Store page structure (README order)

1. Title + one-line value (3,107 boards · keyless · presets · visa/role/skills · watch) + one line on data sources
2. **Who this solves a real problem for** (3 customer-type table) + **30-second Quick Start preset table** → Why this Actor — 5-upgrade table
3. Data sources & terms (Greenhouse · Lever · Ashby official APIs, Lever Crawl-delay 1, sources not used)
4. What you get (field table + experience-level rules + salary normalisation + watch semantics)
5. Quick start 4 scenarios (remote engineering / entry-level 0-1yr / watch / salary-only) — each with live check numbers
6. Input reference table (28 inputs — one preset replaces most of them)
7. Example output records (real run JSON + 6 dataset views)
8. Built-in board database (3,107 boards · 237,911 open jobs · per-ATS counts · verification method · rebuild)
9. **`## MCP usage`** — `https://mcp.apify.com?tools=YOUR_USERNAME/ats-jobs-feed`, `npx @apify/actors-mcp-server --tools ...`, 5 agent prompts
10. Pricing (event table + $12/1K comparison + examples + free-plan cap)
11. Limitations & notes
12. FAQ
13. Local development & Source layout

## 5. Positioning vs competitors (measured 2026-12-23)

| Competitor reality (measured) | This Actor |
|---|---|
| **v1.1.0** most job Actors list dozens of input fields — no one-click customer-problem mode | **`preset` alone covers 5 customer problems** (`entry_level_remote`, `ai_startup_jobs`, `hiring_signals_new_7d`, `salary_disclosed_100k`, `board_watch_new_closed`) |
| **v1.1.0** few Actors expose visa sponsorship, role family, skill tags or freshness | `visaSponsorship` + `visaFriendlyOnly`, `roleCategory` + `roleCategories`, `skills` (40 tags), `boardUrl`, `postedAgeDays` / `isFresh` |
| **v1.1.0** board selection tends to be fixed to "top N alphabetically" | `industries` · `minJobCount` · `boardSort` (largest/balanced/random + `boardSeed`) · `maxLeverBoards` · early stop on by default |
| #1 fantastic-jobs $12/1K, rating 4.11 (14), claims 1-hour lag · max 5,000/run | **$3/1K**, delta $1/1K. Live direct API calls (no lag), `maxResults` cap is user-chosen (up to 5,000) |
| #1 sells expired-job tracking as a **separate $20/month companion Actor** | **CLOSED (`closedAt`) built in** in `mode: "watch"` + UPDATED (`changedFields`) + NEW (`firstSeen`), KV snapshot, baseline first run $0 |
| #1 review complaint: **no entry-level 0–1 year filter** | `experienceLevel` (intern/entry/mid/senior/lead/executive) + `minYearsRequired`/`maxYearsRequired` + `experienceLevels` · `maxYearsRequired` filters |
| Users must type company slugs one by one | **3,107 live-verified board DB built in** (237,911 open jobs) — search all companies by keyword/region/remote/entry-level/salary |
| Competitor success rates 63.6–97.6% (6 of the top 25), 2 left idle for 49–60 days | retries, backoff, `Retry-After`, board-failure isolation (run never dies), failed boards recorded in `RUN_SUMMARY` |
| 3 of the top 5 have zero reviews | free 20-row preview + clear docs + 6 dataset views |
| Most have no structured salary | Ashby compensation · Lever salaryRange · Greenhouse pay ranges + description text parsing, `salaryUsdMin/Max` |
| Many Actors have no MCP instructions | `MCP_SERVER` category + README **`## MCP usage`** section |
| Some sell the ATS token list privately | `data/boards.json` shipped free, rebuild script published |

## 6. Pre-publish rules

- Keep **"Only the official, keyless public JSON APIs of Greenhouse, Lever and Ashby are used"** in the title/description/README. State that LinkedIn · Indeed · Glassdoor · Workday are not used and never add them (terms prohibit scraping).
- Honour Lever's `Crawl-delay: 1` (client limiter 1.05 s) — do not lower the setting.
- "3,107 verified boards · 237,911 open jobs (2026-12-23)" is a **snapshot** — say so in README and data. Do not present the numbers as live.
- Experience and salary fields are **heuristics**; keep the `disclaimer` and README Limitations saying the original posting must be checked. `salaryUsd*` is a rough FX filter aid only.
- Document the free-plan limit and $0 revenue policy transparently in README.
- Icon upload is Console-only (not available through the Actor API) — upload `.actor/icon.png` (512×512) manually.
- Register the three `pricing.json` events (`job-record` $0.003 primary, `job-changed` $0.001, `job-closed` $0.001) in Console PPE exactly as in the file.
- Avoid exaggerated claims such as "official Apify partner" or "100% coverage". Board coverage is stated as measured numbers only.
