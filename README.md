# ATS Jobs Feed — Greenhouse, Lever & Ashby (Presets, Visa & Role Filters, New/Closed Watch)

> **One preset, one run, 3,100+ live-verified job boards — no company slugs, no API key, no login.**
> Every row carries **visaSponsorship**, **roleCategory**, **skills**, **boardUrl**, **postedAgeDays / isFresh**,
> **experienceLevel / maxYearsRequired** and structured **salary** — plus **NEW / UPDATED / CLOSED** watch
> tracking. Only the **official, keyless public JSON APIs** of Greenhouse, Lever and Ashby are used.

## Who this solves a real problem for

| You are… | Your real problem | Run this | What you get in ~seconds |
|---|---|---|---|
| **A new-grad / junior / remote job seeker** (or an international candidate who needs a visa sponsor) | Every board needs its own search; no board has a "0–1 years, remote, visa sponsorship" filter | `{"preset": "entry_level_remote"}` | Remote **entry / intern** roles asking for **0–1 years**, posted in the last 30 days — with `visaSponsorship`, `skills`, `postedAgeDays`, `salaryRaw` on every row |
| **A B2B seller, recruiter or investor buying "hiring signals"** | You need to know *which companies started hiring this week* — not a stale list | `{"preset": "hiring_signals_new_7d"}` | Every job **posted in the last 7 days** (`isFresh: true`), newest first, with company, `boardUrl`, `roleCategory`, `skills` — or `mode: "watch"` for NEW / UPDATED / CLOSED deltas |
| **A job-board operator / data team / AI agent builder** | You need a clean, legal, keyless jobs dataset with filters, taxonomy and change tracking | `{"preset": "ai_startup_jobs"}`, `board_watch_new_closed`, or the inputs below | 3,107 verified boards (237,911 open jobs) with `industries`, `boardSort`, `maxLeverBoards`; 6 dataset views; CSV/JSON/Excel export; **MCP endpoint** for Claude/Cursor |

**"Is this just another scraper?"** No — it is a decision feed: the fields that actually gate a decision
(can I get a visa? is this an entry-level engineering role? what stack? how old is the posting? what does
it pay? did the job close?) are extracted and filterable (`visaFriendlyOnly`, `roleCategories`,
`experienceLevels`, `maxYearsRequired`, `salaryOnly`, `minSalaryUsd`, `postedWithinDays`).

---

## 30-second Quick Start — one preset, press Run

| `preset` | Auto-applied values | Customer it serves | Live check (2026-12-23) |
|---|---|---|---|
| `custom` (default) | nothing — use your own inputs | full control | default 100-board scan: **50 of 100 boards, 64,576 jobs → 100 rows in 18.9 s** (early stop) |
| **`entry_level_remote`** | `remoteOnly`, `experienceLevels [entry, intern]`, `maxYearsRequired 1`, `postedWithinDays 30`, `boardSort balanced`, `maxBoards 40`, `maxResults 50` | new-grad / junior remote seekers | 40 boards → 65,189 jobs → **34 rows**, 35.7 s |
| **`ai_startup_jobs`** | `industries ["AI / Machine Learning"]`, `roleCategories [engineering, data_ml]`, `postedWithinDays 30`, `maxBoards 60`, `earlyStop false` | AI/ML job seekers | 60 AI boards → 3,770 jobs → 272 matched → **50 rows**, 8.3 s |
| **`hiring_signals_new_7d`** | `postedWithinDays 7`, `boardSort balanced`, `maxBoards 100`, `maxResults 100` | B2B sales / recruiters | 50 of 100 boards (early stop) → 51,676 jobs → 4,573 matched → **100 rows**, 11.1 s |
| **`salary_disclosed_100k`** | `salaryOnly`, `minSalaryUsd 100000`, `postedWithinDays 45`, `maxBoards 80`, `maxResults 50` | salary-transparency seekers | 80 boards → 84,500 jobs → 4,640 matched → **50 rows**, 49.2 s |
| **`board_watch_new_closed`** | `mode watch`, `firstRunMode baseline`, `ats [greenhouse, ashby]`, `boardSort balanced`, `maxBoards 20`, `snapshotKey "ats-jobs-board-watch"` | board watchers / expiry tracking | baseline stored 41,495 jobs from 20 boards in 69.7 s (0 rows, $0); the next run emits only NEW / UPDATED / CLOSED (live 2-round check, 30-board config: **2 NEW + 1 UPDATED + 1 CLOSED**) — see **Watch semantics** |

```json
{ "preset": "entry_level_remote" }
```

That is the whole input. Anything **you** set to a non-default value always wins over the preset
(e.g. `{"preset": "entry_level_remote", "maxResults": 20, "keywords": ["python"]}`). The schema default
values the Apify Console sends for untouched fields do **not** override the preset. Choose `"custom"` to
configure everything by hand.

The same presets are in `examples/05_preset_entry_level_remote.json` … `08_visa_friendly_roles.json`.

---

## Why this Actor — versus the $12/1K one

| # | Upgrade | What it means for you |
|---|---|---|
| **1** | **One-click presets** | 6 presets solve 6 customer problems without touching 28 inputs (`src/presets.py`). |
| **2** | **Built-in living board DB (3,107 boards · 237,911 open jobs)** | No slugs to type. Filter boards by `industries` (e.g. `"AI / Machine Learning"`), `minJobCount`, `ats`; order them with `boardSort` (`largest` / `balanced` / `random`) and cap Lever at `maxLeverBoards` (Crawl-delay: 1). |
| **3** | **NEW · UPDATED · CLOSED watch — built in, no extra Actor** | The #1 competitor sells expiry tracking as a separate $20/month Actor. Here `mode: "watch"` emits **NEW** (`firstSeen`), **UPDATED** (`changedFields`) and **CLOSED** (`closedAt`) against a Key-Value-Store snapshot. |
| **4** | **Decision fields: visa, role, skills, freshness, entry-level, salary** | `visaSponsorship`, `roleCategory`, `skills`, `boardUrl`, `postedAgeDays`, `isFresh`, `experienceLevel`, `minYearsRequired`/`maxYearsRequired`, `salaryMin/Max/Currency/Period/Raw/UsdMin/UsdMax`. |
| **5** | **$3/1K entry price (vs $12/1K), $1/1K for deltas** | Plus a free-plan preview cap, 6 dataset views and **`## MCP usage`**. |

---

## Data sources & terms

Only these three **official, documented, keyless public JSON APIs** are called — no browser, no proxy,
no cookies, no login:

| ATS | Endpoint (GET, no key) | Notes |
|---|---|---|
| **Greenhouse** | `https://boards-api.greenhouse.io/v1/boards/{token}/jobs` | Official Job Board API. `?content=true` adds descriptions, `?pay_transparency=true` adds `pay_input_ranges`. robots.txt only disallows `/embed/`. |
| **Lever** | `https://api.lever.co/v0/postings/{token}?mode=json` | Official Postings API. Lever's API README: "all job postings in the published state are publicly viewable. These jobs may be scraped by third parties." robots.txt: `Allow: /`, **`Crawl-delay: 1`** → this Actor never exceeds **1 request/second** to `api.lever.co`, and `maxLeverBoards` (default 25) bounds Lever boards per run. |
| **Ashby** | `https://api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true` | Official Job Posting API (public, no key). `includeCompensation=true` adds structured compensation. |

**Never used (out of scope by design):** LinkedIn, Indeed, Glassdoor, Workday (undocumented internal
JSON), and every other source whose terms forbid scraping. This is the "A-grade terms" data source.

**Politeness:** one host-level minimum interval shared by all worker threads (Greenhouse/Ashby 0.2 s,
Lever 1.05 s), 4/2/1 workers per ATS, exponential backoff on 429/5xx/timeouts, `Retry-After`
honoured, a failed board never kills the run (it is listed in `RUN_SUMMARY.boards.failedBoards`).

**Descriptions:** Ashby and Lever listings always include the description text, so experience, salary,
skills and visa extraction work on them even with `includeDescription: false`. Greenhouse only returns
descriptions with `includeDescription: true` (large boards can be tens of MB) — without it a Greenhouse
row is analysed from its title + structured fields only.

---

## What you get — one row per job, same schema for all three ATS

| Field | Description |
|---|---|
| `recordId` | Stable id `{ats}:{boardToken}:{jobId}` (watch snapshot key) |
| `id`, `ats`, `boardToken`, `company` | Identity |
| `title`, `url`, `location`, `isRemote`, `workplaceType` | `workplaceType`: `remote` / `hybrid` / `on-site` / `unknown` |
| **`boardUrl`** | The company's own public careers board on its ATS (e.g. `https://boards.greenhouse.io/stripe`, `https://jobs.ashbyhq.com/linear`) |
| `department`, `team`, `employmentType` | Normalised across ATS (`FullTime` → `Full-time`) |
| `postedAt`, `updatedAt` | ISO 8601 UTC |
| **`postedAgeDays`**, **`isFresh`** | Whole days since posting (0 = today) and a 7-day freshness flag |
| `descriptionText` | Clean plain text (HTML stripped / entity-decoded). Present when `includeDescription: true` |
| **`roleCategory`** | `engineering` / `data_ml` / `product` / `design` / `sales_gtm` / `marketing` / `operations` / `finance_legal` / `hr_recruiting` / `support` / `other` |
| **`skills`** | Canonical stack tags found with word-boundary regexes (40 tags: `python`, `typescript`, `javascript`, `react`, `nextjs`, `nodejs`, `go`, `rust`, `java`, `kotlin`, `swift`, `ruby`, `php`, `scala`, `cpp`, `csharp`, `sql`, `postgres`, `mysql`, `mongodb`, `redis`, `kafka`, `spark`, `airflow`, `dbt`, `snowflake`, `bigquery`, `databricks`, `aws`, `gcp`, `azure`, `kubernetes`, `docker`, `terraform`, `linux`, `llm`, `pytorch`, `tensorflow`, `salesforce`, `figma`) |
| **`visaSponsorship`** | `sponsored` / `no_sponsorship` / `us_citizen_only` / `unknown` — what the posting says about visa sponsorship |
| `experienceLevel` | `intern` / `entry` / `mid` / `senior` / `lead` / `executive` / `unspecified` |
| `minYearsRequired`, `maxYearsRequired` | Explicit requirement years (e.g. "0-1 years" → 0 / 1, "5+ years" → 5 / null) |
| `salaryMin`, `salaryMax`, `salaryCurrency`, `salaryPeriod` | Normalised salary (`period`: year / month / week / day / hour) |
| `salaryRaw` | Salary summary as published |
| `salaryUsdMin`, `salaryUsdMax` | Annualised USD estimate (rough static FX — for the `minSalaryUsd` filter only) |
| `salarySource` | `ashby_compensation` · `ashby_summary_text` · `lever_salary_range` · `greenhouse_pay_range` · `description_text` · `none` |
| `rawMetadata` | Compact source fields (requisition id, departments, pay input ranges, categories, secondary locations, compensation summary …) |
| `changeType` | `SEARCH` (search mode) · `NEW` · `UPDATED` · `CLOSED` (watch mode). `UNCHANGED` is counted, not emitted |
| `changedFields`, `firstSeen`, `lastSeen`, `closedAt`, `isActive` | Watch-mode delta fields |
| `experienceSignals`, `dataSource`, `scrapedAt` | Provenance / debug |

### Enrichment rules (`src/enrichment.py`)

* **`visaSponsorship`** — negation first: "we do not sponsor", "no visa sponsorship", "unable to
  sponsor", "without sponsorship", "candidates requiring sponsorship will not be considered" →
  `no_sponsorship`. Citizenship / security-clearance wording ("must be a U.S. citizen", "citizenship
  required", "security clearance required", "US citizens only") → `us_citizen_only` (also covers
  "citizen or green-card holder" — i.e. no visa sponsorship possible). A positive needs an immigration
  cue: "visa sponsorship available", "we sponsor H-1B visas", "visa support", "sponsorship: yes" →
  `sponsored`; **"we will sponsor your relocation" or event sponsorships are not** counted. Anything
  else (including "must be authorized to work") stays `unknown`. No description text → `unknown`.
* **`roleCategory`** — ordered keyword rules on the title first (Sales/GTM before Engineering so "Sales
  Engineer" is `sales_gtm`; Data/ML before Engineering so "Data Engineer" is `data_ml`), then
  department / team, else `other`.
* **`skills`** — one combined regex pass over title + description (capped at 40k chars), word-boundary
  lookarounds (`JavaScript` never yields `java`; "go to market" never yields `go`; `C++`/`C#` handled;
  `k8s` → `kubernetes`, `golang` → `go`). Output in a fixed canonical order, max 20 tags.
* **`postedAgeDays` / `isFresh`** — days from `postedAt` to the run time (clamped at 0), `isFresh` when
  ≤ 7 days. Time-relative, so **not** watch fields (no daily UPDATED churn).

### Experience-level rules (`src/experience.py`)

* **Title signals first**: Intern → `intern`; Chief/CTO/VP/Head of/Director → `executive`;
  Principal/Staff/Lead/Manager/Architect → `lead`; Senior/Sr. → `senior`; Junior/Jr./Entry
  Level/New Grad/Early Career → `entry`.
* **Explicit years** in the title or description: `0-1 years` → `entry`, `2+` → `mid`, `5+` →
  `senior`, `8+` → `lead`; ranges set `minYearsRequired` / `maxYearsRequired`.
* **Text wording**: "no experience required", "entry level", "new grad" → `entry` (negations like
  "not an entry-level role" are ignored).
* **False-positive guard**: company-history text ("we've been in business for 25 years", "founded in
  1998", "over the past 10 years"), leave/perk figures ("parental leave up to 2 years") and
  implausible numbers (> 30 years) are ignored. Unit-tested in `tests/test_experience.py`.

### Salary normalisation (`src/compensation.py`)

Structured first — Ashby `compensation.summaryComponents` / `compensationTiers` (then
`scrapeableCompensationSalarySummary` text), Lever `salaryRange`, Greenhouse `pay_input_ranges`
(`min_cents` / `max_cents` / `currency_type`; annual vs hourly inferred from size + range title) —
then text fallback from the description: `$120,000 - $160,000`, `$120K–$160K`, `£90,000 to
£110,000`, `€80.000 - €100.000`, `$50 - $65 per hour`, `CAD 110,000 - 130,000`, `150000-220000 USD`.
Lone perk amounts ("$5 lunch stipend") are rejected.

### Watch semantics (`src/watch.py`)

```
run 1  → snapshot saved (firstRunMode: emitAll → all NEW, or baseline → 0 rows / $0)
run 2  → NEW (not in snapshot) · UPDATED (watchable field changed → changedFields)
         · CLOSED (was in snapshot, no longer listed on a board that was fetched OK → closedAt)
         · UNCHANGED (counted, not emitted)
```

* **Never mass-closes on failure**: jobs of a board whose fetch failed (or a board not scanned this run)
  stay in the snapshot — no CLOSED row.
* **Filter change safety**: the snapshot stores a `filterSignature` (filters + scanned boards). If you
  change filters or the board selection, missing jobs are not reported as CLOSED; the snapshot simply
  resets to the new selection (a warning is recorded).
* Watch fields include `experienceLevel`, `roleCategory`, `visaSponsorship` and salary — a changed visa
  policy or salary shows up as an UPDATED row with `changedFields`.
* Early stop is **never** applied in watch mode: the full selected board set is scanned so CLOSED is
  accurate. `snapshotKey` (default `ats-jobs-watch-state`) keeps separate watchlists apart.

---

## Quick start — 4 custom scenarios (also in `examples/01` … `04`)

### 1) Remote engineering jobs across all three ATS — `examples/01_remote_engineering.json`

```json
{
  "mode": "search",
  "ats": ["greenhouse", "lever", "ashby"],
  "maxBoards": 100,
  "keywords": ["software engineer", "backend engineer", "frontend engineer", "full stack"],
  "excludeKeywords": ["intern", "unpaid"],
  "remoteOnly": true,
  "postedWithinDays": 14,
  "maxResults": 50
}
```

Live check (2026-12-23): 5 boards (`greenhouse:stripe`, `greenhouse:cloudflare`, `ashby:snowflake`,
`ashby:linear`, `lever:palantir`) → 2,039 jobs scanned → 12 remote engineering rows (0.5 s).

### 2) Entry-level / 0-1 years — `examples/02_entry_level_0_1yr.json`

```json
{
  "mode": "search",
  "ats": ["greenhouse", "lever", "ashby"],
  "maxBoards": 25,
  "experienceLevels": ["entry", "intern"],
  "maxYearsRequired": 1,
  "includeDescription": true,
  "postedWithinDays": 30,
  "maxResults": 50
}
```

`maxYearsRequired: 1` keeps jobs that ask for at most 1 year (or have no explicit years but are
classified entry/intern). Turn `includeDescription` on to read year requirements from Greenhouse
descriptions — on Ashby/Lever descriptions are analysed anyway.
Live check: 14 boards → 757 jobs scanned → **28 entry/intern rows** (2.4 s).

### 3) Daily watch for new and closed jobs — `examples/03_new_and_closed_watch.json`

```json
{
  "mode": "watch",
  "firstRunMode": "baseline",
  "ats": ["greenhouse", "ashby"],
  "maxBoards": 60,
  "keywords": ["data engineer", "analytics engineer"],
  "postedWithinDays": 30,
  "maxResults": 100,
  "snapshotKey": "ats-jobs-watch-data-eng"
}
```

Schedule it (every hour / daily). `baseline` makes the first run free (0 rows); every later run emits
only NEW / UPDATED / CLOSED rows. Live check (2 rounds): round 1 stored 190 NEW rows for
`ashby:linear`, `lever:hive`, `greenhouse:vercel`; round 2 with simulated changes emitted
**2 UPDATED (changedFields: title) + 2 CLOSED (closedAt) + 1 NEW**.

### 4) Salary-disclosed only — `examples/04_salary_disclosed_only.json`

```json
{
  "mode": "search",
  "ats": ["ashby"],
  "maxBoards": 120,
  "keywords": ["engineer"],
  "salaryOnly": true,
  "minSalaryUsd": 120000,
  "remoteOnly": true,
  "maxResults": 50
}
```

Live check: 5 Ashby boards → 1,100 jobs scanned → 320 matched → 20 emitted (cap), all with structured
Ashby compensation and an annualised USD top ≥ $120,000.

### 5) Visa-friendly engineering roles — `examples/08_visa_friendly_roles.json`

```json
{
  "mode": "search",
  "ats": ["ashby", "greenhouse"],
  "maxBoards": 80,
  "keywords": ["engineer", "developer", "data scientist"],
  "roleCategories": ["engineering", "data_ml"],
  "visaFriendlyOnly": true,
  "salaryOnly": true,
  "postedWithinDays": 30,
  "maxResults": 50
}
```

Live check on 6 Ashby boards: 636 jobs → 140 engineering roles → 40 rows with skills tags. The same
boards with `visaFriendlyOnly: true` → 0 rows (250 engineering postings rejected by the visa filter) —
see **Limitations** for the honest coverage numbers.

---

## Input reference (28 inputs — or just pick a `preset`)

| Input | Type | Default | Meaning |
|---|---|---|---|
| **`preset`** | string | `custom` | `custom` · `entry_level_remote` · `ai_startup_jobs` · `hiring_signals_new_7d` · `salary_disclosed_100k` · `board_watch_new_closed`. Fills its fields; your non-default values win |
| `mode` | `search` \| `watch` | `search` | search = return matching jobs now (`changeType: SEARCH`); watch = diff against the snapshot (NEW / UPDATED / CLOSED) |
| `ats` | array | `["greenhouse","lever","ashby"]` | Which official public APIs to use |
| `boards` | array | `[]` | Empty = built-in board DB. Or `ats:token` entries (`greenhouse:stripe`, `ashby:openai`, `lever:veeva`); a bare token found in the DB is accepted |
| `maxBoards` | integer | `100` | Built-in DB: scan this many boards (0 = all 3,107). Ignored for an explicit `boards` list |
| **`industries`** | array | `[]` | Keep only boards with this industry tag (e.g. `["AI / Machine Learning"]`) |
| **`minJobCount`** | integer | `0` | Skip boards with fewer open jobs than this |
| **`boardSort`** | `largest` \| `balanced` \| `random` | `largest` | `largest` = biggest boards first · `balanced` = Greenhouse 60% · Ashby 25% · Lever 15% weighted round-robin · `random` = deterministic hash shuffle seeded by `boardSeed` |
| **`boardSeed`** | integer | `42` | Seed for `boardSort: random` (same seed → same order) |
| **`maxLeverBoards`** | integer | `25` | Cap Lever boards per run (Crawl-delay: 1); 0 = no cap |
| `keywords` | array | `[]` | OR match (case-insensitive substring / phrase) on title, department, team, location, company (+ description when `includeDescription`) |
| `excludeKeywords` | array | `[]` | Drop jobs whose text contains any of these |
| `locations` | array | `[]` | Substring match on location (+ Ashby secondary locations) |
| `remoteOnly` | boolean | `false` | Keep only `isRemote: true` |
| `experienceLevels` | array | `[]` | `intern`, `entry`, `mid`, `senior`, `lead`, `executive`, `unspecified` |
| `maxYearsRequired` | integer 0–30 | — | Keep jobs requiring ≤ N years (no explicit years → only entry/intern pass) |
| **`roleCategories`** | array | `[]` | `engineering`, `data_ml`, `product`, `design`, `sales_gtm`, `marketing`, `operations`, `finance_legal`, `hr_recruiting`, `support`, `other` |
| **`visaFriendlyOnly`** | boolean | `false` | Keep only `visaSponsorship: "sponsored"` (no_sponsorship / us_citizen_only / unknown dropped) |
| `salaryOnly` | boolean | `false` | Keep only jobs with a published salary range |
| `minSalaryUsd` | integer | — | Keep jobs whose annualised USD top ≥ this value |
| `postedWithinDays` | integer 1–365 | — | Keep jobs posted within the last N days (jobs without `postedAt` are excluded) |
| `includeDescription` | boolean | `false` | Include cleaned `descriptionText` and match keywords on it (Greenhouse downloads full content; slower) |
| `maxResults` | integer 1–5000 | `100` | Emit at most this many rows (cost ceiling) |
| `freeTierMaxResults` | integer 1–200 | `20` | Row cap applied automatically on Apify free-plan runs |
| `firstRunMode` | `emitAll` \| `baseline` | `emitAll` | Watch first run: emit everything as NEW, or store the snapshot only (0 rows, $0) |
| `snapshotKey` | string | `ats-jobs-watch-state` | Key-Value Store key of the watch snapshot |
| `webhookUrl` | string | `""` | Optional https Slack/generic webhook (SSRF-guarded, slug redacted as `…/[redacted]`) |
| **`earlyStop`** | boolean | `true` | Search mode, built-in DB, cheap-only filters: stop fetching once `maxResults` matches were collected from at least max(25, half of the selected boards). Off = exhaustive newest-first scan of every selected board |

Every filter is applied after normalisation. A job matches `keywords` when **at least one** entry
appears; multi-word entries are phrases.

### "Why 0 rows?" — the run summary answers it

`RUN_SUMMARY` (also stored in the Key-Value Store and printed as one log line) contains:

* `preset`, `mode`, `boards.requested / processed / fetchedOk / failed / skippedByEarlyStop / byAts / selection`
* `earlyStop.enabled / triggered / minBoards`
* `counts.jobsScanned / matched / recordsEmitted / rowsSkippedByCap` and watch `new / updated / unchanged / closed`
* **`counts.filterRejections`** — how many jobs each filter dropped:
  `keywords`, `excludeKeywords`, `locations`, `remoteOnly`, `experienceLevels`, `maxYearsRequired`,
  `salaryOnly`, `minSalaryUsd`, `postedWithinDays`, `visaFriendlyOnly`, `roleCategories`
* `durationSeconds`, `planLimits`, `warnings`, `errors`, `chargeEvents`

Example log line from a live run:

```
RUN_SUMMARY preset=ai_startup_jobs mode=search boards=60 processed=60 ok=60 failed=0 jobsScanned=3770 matched=272 emitted=50 | rejected: postedWithinDays=2805, roleCategories=693 | duration=8.34s
```

---

## Example output records (real rows from `sample_output.json`, 2026-12-23)

**Search row (Ashby, structured compensation, skills + role):**

```json
{
  "recordId": "ashby:snowflake:6dbb2fb3-fa97-4ee6-8741-0aad9a0be386",
  "ats": "ashby", "boardToken": "snowflake", "company": "snowflake",
  "boardUrl": "https://jobs.ashbyhq.com/snowflake",
  "title": "Senior Manager, Data Engineering",
  "url": "https://jobs.ashbyhq.com/snowflake/6dbb2fb3-fa97-4ee6-8741-0aad9a0be386",
  "location": "US-CA-Menlo Park", "isRemote": true, "workplaceType": "hybrid",
  "roleCategory": "data_ml",
  "skills": ["python", "sql", "spark", "airflow", "dbt", "snowflake", "llm"],
  "visaSponsorship": "unknown",
  "postedAt": "2026-12-16T00:59:05Z", "postedAgeDays": 6, "isFresh": true,
  "experienceLevel": "lead", "minYearsRequired": 10, "maxYearsRequired": null,
  "salaryMin": 250000, "salaryMax": 359300, "salaryCurrency": "USD", "salaryPeriod": "year",
  "salaryRaw": "$250K - $359.3K", "salaryUsdMin": 250000, "salaryUsdMax": 359300,
  "salarySource": "ashby_compensation", "dataSource": "ashby_public_api",
  "changeType": "SEARCH", "changedFields": [], "firstSeen": null,
  "lastSeen": "2026-12-22T18:59:19Z", "closedAt": null, "isActive": true,
  "experienceSignals": ["10+ years", "title:lead"], "scrapedAt": "2026-12-22T18:59:19Z"
}
```

**Row with a stated visa policy and skills (Lever description text):**

```json
{
  "recordId": "lever:jobgether:…", "company": "Jobgether", "title": "Test Engineer - Mid",
  "boardUrl": "https://jobs.lever.co/jobgether",
  "roleCategory": "engineering", "skills": ["python", "java", "postgres"],
  "visaSponsorship": "no_sponsorship",
  "postedAgeDays": 1, "isFresh": true,
  "salaryRaw": "$120,029–$162,393", "experienceLevel": "entry"
}
```

**Watch delta rows (round 2 of the live watch check):**

```json
{
  "recordId": "greenhouse:vercel:6231864004", "changeType": "UPDATED",
  "changedFields": ["title"], "firstSeen": "2026-12-22T18:59:16Z",
  "lastSeen": "2026-12-22T18:59:17Z", "closedAt": null, "isActive": true,
  "title": "... [updated:simulated]", "url": "https://boards.greenhouse.io/vercel/jobs/6231864004"
}
{
  "recordId": "greenhouse:vercel:5999792004", "changeType": "CLOSED",
  "changedFields": [], "firstSeen": "2026-12-22T18:59:16Z",
  "lastSeen": "2026-12-22T18:59:16Z", "closedAt": "2026-12-22T18:59:17Z", "isActive": false,
  "title": "Senior Software Engineer ...", "url": "https://boards.greenhouse.io/vercel/jobs/5999792004",
  "boardUrl": "https://boards.greenhouse.io/vercel", "roleCategory": "engineering",
  "skills": [], "visaSponsorship": "unknown", "postedAgeDays": null, "isFresh": false
}
```

Full sample: `sample_output.json` (36 real rows across the 9 scenarios). Validation details:
`validation_report.json` (`enrichmentCoverage`: 529 rows — `visaSponsorship` unknown 500 / no_sponsorship
19 / sponsored 6 / us_citizen_only 4; `rowsWithBoardUrl` 529/529; 238 rows with skill tags).

### Dataset views (6)

| View | What it shows |
|---|---|
| `overview` | All rows: title, company, ATS, location, remote, level, years, role, skills, visa, salary, posted date, fresh, change type, link |
| `watch_changes` | Watch deltas only: changeType, changedFields, closedAt, firstSeen/lastSeen |
| `entry_level` | Entry-level & new-grad jobs with min/max years |
| `salary` | Salary-disclosed jobs with currency, period and annualised USD |
| **`hiring_signals`** | Fresh jobs (≤7 days): company, title, role, level, skills, location, salary, age, board URL — for outreach/recruiting |
| **`visa_friendly`** | Jobs whose posting says it offers visa sponsorship (`visaSponsorship = sponsored`) |

---

## Built-in board database (`data/boards.json`)

**3,107 live-verified boards · 237,911 open jobs** (verified 2026-12-23 KST):

| ATS | Boards | Share |
|---|---:|---:|
| Greenhouse | 1,617 | 52% |
| Ashby | 1,190 | 38% |
| Lever | 300 | 10% |
| **Total** | **3,107** | **237,911 open jobs** |

Each entry: `{"ats", "token", "company", "industry", "jobCount", "lastVerified"}` — sorted by
`jobCount` descending. Industry tags: `Technology / Other` (1,929 boards), `SaaS / B2B Software` (375),
`Healthcare / Life Sciences` (247), `Fintech / Payments / Insurance` (119), `Hardware / Manufacturing /
Industrial` (83), `AI / Machine Learning` (60), `E-commerce / Consumer / Marketplace` (58),
`Technology` (38), `Defense / Space / Robotics` (37), `Gaming / Media / Entertainment` (35),
`Education / Research` (31), `Data / Cloud Infrastructure / Developer Tools` (30), `Security` (24),
`Crypto / Web3` (22), `Real Estate and Construction` (11), `Government` (8).

**Why board selection matters:** the 100 largest boards alone hold 91,267 jobs (49 of them are tagged
`Technology / Other` and several are staffing aggregators), which is why v1.1.0 adds `industries`,
`minJobCount`, `boardSort` and `maxLeverBoards`.

**How it was built (`scripts/build_boards_db.py`):** a 19,482-token candidate pool merged from public
open-source ATS board directories plus a curated list of well-known tech/AI, fintech, SaaS and
remote-friendly employers; 3,441 candidates verified live against the official APIs; a board is kept
only when it answered **HTTP 200 with a valid JSON job payload and ≥ 1 listed job** → 3,107 boards
after case-insensitive de-dupe. Resumable (`--time-budget`).

```bash
python3 scripts/build_boards_db.py --time-budget 240     # verify remaining candidates
python3 scripts/build_boards_db.py --report              # print stats
```

---

## MCP usage

This Actor works as a tool for AI agents (Claude, Cursor, VS Code, any MCP client) through the
**Apify MCP server** — no custom server to deploy. Every Actor you name in the `tools` parameter
becomes its own MCP tool (`{username}--{actor-name}`).

**1. Remote MCP server (Streamable HTTP, recommended).** Add to your MCP client config:

```json
{
  "mcpServers": {
    "apify-ats-jobs": {
      "url": "https://mcp.apify.com?tools=YOUR_APIFY_USERNAME/ats-jobs-feed",
      "headers": {
        "Authorization": "Bearer <YOUR_APIFY_TOKEN>"
      }
    }
  }
}
```

**2. Local stdio server (alternative):**

```json
{
  "mcpServers": {
    "apify-ats-jobs": {
      "command": "npx",
      "args": ["-y", "@apify/actors-mcp-server", "--tools", "YOUR_APIFY_USERNAME/ats-jobs-feed"],
      "env": { "APIFY_TOKEN": "<YOUR_APIFY_TOKEN>" }
    }
  }
}
```

**3. Example agent prompts**

- *"Find remote entry-level software jobs posted in the last month."* → `preset: "entry_level_remote"`.
- *"Which AI startups posted engineering roles this week?"* → `preset: "ai_startup_jobs"`, `postedWithinDays: 7`
  (or `preset: "hiring_signals_new_7d"`).
- *"Show me engineering jobs that offer visa sponsorship and pay over $120k."* →
  `roleCategories: ["engineering"]`, `visaFriendlyOnly: true`, `salaryOnly: true`, `minSalaryUsd: 120000`.
- *"Which companies started hiring in the last 7 days? Give me the board links."* →
  `preset: "hiring_signals_new_7d"` → read `company`, `boardUrl`, `skills`.
- *"Watch climate-tech boards daily and tell me what closed or changed."* → `mode: "watch"`,
  `firstRunMode: "baseline"`, `keywords: ["climate"]`, `snapshotKey: "climate-watch"`.

Every row carries `ats`, `boardToken`, `boardUrl`, `url`, `dataSource` and `scrapedAt` so the agent can
cite the official posting.

---

## Pricing

Pay-per-event (`.actor/pricing.json`):

| Event | Price | Charged when |
|---|---|---|
| `job-record` (primary) | **$0.003 / row ($3 per 1K)** | Every search-mode row (`changeType: SEARCH`) and every NEW watch row (incl. first-run `emitAll` rows) |
| `job-changed` | **$0.001 / row ($1 per 1K)** | Watch-mode `UPDATED` rows (a watchable field changed → `changedFields`) |
| `job-closed` | **$0.001 / row ($1 per 1K)** | Watch-mode `CLOSED` rows (job disappeared from a successfully fetched board → `closedAt`) |
| `apify-actor-start` | platform default | Standard Apify start event |

**Compare:** the #1 competitor charges **$12/1K** for jobs and sells expired-job tracking as a separate
**$20/month** companion Actor. Here the entry price is a quarter ($3/1K), deltas cost $1/1K, and
expiry tracking is built in.

Examples: 50 search rows = 50 × $0.003 = **$0.15** + start event. A daily watch run with 3 NEW, 4
UPDATED and 2 CLOSED jobs = 3 × $0.003 + 6 × $0.001 = **$0.015**. A `firstRunMode: "baseline"` first
run emits 0 rows → **$0** in event charges.

### Free-plan cap

Apify does not pay developers for runs started by users on the free plan (`APIFY_IS_AT_HOME=1` and
`APIFY_USER_IS_PAYING != 1`). Such runs are **automatically capped to `freeTierMaxResults` rows
(default 20, hard ceiling 200)** so a free run is a preview, not a bulk export. The cap is recorded in
`RUN_SUMMARY.planLimits` and skipped rows are counted in `RUN_SUMMARY.counts.rowsSkippedByCap`.
Paid-plan runs and local runs are not capped; set `APIFY_USER_IS_PAYING=0` locally to simulate.

---

## Limitations & notes (please read)

* **Visa sponsorship is stated in only a minority of postings.** In the 529 live rows of the 2026-12-23
  validation: `unknown` 500 (93%), `no_sponsorship` 19, `sponsored` 6, `us_citizen_only` 4. Most US
  startup boards simply do not mention sponsorship; Greenhouse boards without `includeDescription:
  true` always yield `unknown` (no description text). Treat `unknown` as "check the posting", and use
  `visaFriendlyOnly` as a strict filter (it only keeps explicit "sponsored" statements — live check:
  0 of 250 Ashby engineering postings matched).
* **`roleCategory` and `skills` are heuristics.** Title-first keyword rules can mis-file unusual titles
  ("Security Analyst" → engineering); skills come from word-boundary regexes over text (a posting can
  mention a stack without really requiring it).
* **Salary / experience fields are best-effort extractions.** `experienceLevel`, `minYearsRequired`,
  `maxYearsRequired`, salary and `salaryUsdMin/Max` are heuristics; the FX table is static and rough
  (filtering aid only, not financial advice). Always check the original posting.
* **Runs with description-dependent filters are slower.** `entry_level_remote` (35.7 s) and
  `salary_disclosed_100k` (49.2 s) analyse the full description text of every candidate (Lever/Ashby
  descriptions are long; ~100–250 jobs/s). Runs whose filters are structural — the default, keywords,
  location/remote, `postedWithinDays`, `roleCategories`, `industries` — use the cheap pass and are
  10–40× faster (default 100-board run: 182 s in v1.0.0 → **18.9 s** in v1.1.0).
* **Early stop trades exhaustiveness for speed.** With `earlyStop: true` (default) a search run stops
  after max(25, half the selected boards) once `maxResults` matches exist — the emitted rows are the
  newest among the boards scanned so far, and the scanned subset depends on which boards answer first.
  Set `earlyStop: false` (or list `boards`) for an exhaustive newest-first scan.
* **Lever rate limit**: `Crawl-delay: 1` → Lever boards are scanned at most 1/second; `maxLeverBoards`
  (default 25) keeps even `maxBoards: 0` runs bounded. Exact live posting sets change run to run.
* **Boards change.** The built-in DB is a snapshot (verified 2026-12-23). A board in the DB can go
  dark or move to another ATS — a failed board is reported in `RUN_SUMMARY.boards.failedBoards`, never
  treated as "closed".
* **Greenhouse descriptions cost more.** `includeDescription: true` makes Greenhouse fetch
  `content=true`; very large boards (5,000+ jobs) can be ~40 MB and the worker pool drops to 1.
* **Company names**: Greenhouse publishes a company name per job (`company_name`); for Lever/Ashby
  the directory name from `data/board_candidates.json` is used.
* **Webhook (optional)** — HTTPS only, public hostnames only (SSRF guard), no redirects, 10 s
  timeout, single POST. Hostname-level filtering only — DNS rebinding is not defended against. The URL
  is a bearer secret and is redacted (`…/[redacted]`) from logs and `RUN_SUMMARY`.
* **Not legal advice; not a recruiter.** Postings belong to the companies; respect their terms.

---

## FAQ

**Do I need an API key?** No. All three sources are official, keyless public JSON APIs.

**What do I put for `preset`?** One of `entry_level_remote`, `ai_startup_jobs`,
`hiring_signals_new_7d`, `salary_disclosed_100k`, `board_watch_new_closed` — or leave `custom`.

**I set a field but the preset overrode it?** Only values different from the schema default count as
yours. Set `preset: "custom"` to use the inputs as-is.

**Why did my run return 0 rows?** Read `RUN_SUMMARY.counts.filterRejections` — every filter reports
how many jobs it dropped (e.g. `visaFriendlyOnly: 250`). The run's status message also names the top
rejecting filters when matched = 0.

**Why is `visaSponsorship` "unknown" for most rows?** The posting does not mention sponsorship (or it
is a Greenhouse board without `includeDescription: true`). It is never guessed.

**Do I have to type company slugs?** No — the built-in board DB (3,107 boards, 237,911 jobs) is the
default. Filter it with `industries`, `minJobCount`, `boardSort`, `maxLeverBoards`.

**How do I get a random sample of boards instead of the same top boards?** `boardSort: "random"` with a
`boardSeed` — the same seed reproduces the same board order.

**How is this different from the $12/1K Actor?** Price ($3/1K), presets, a built-in board database,
built-in NEW/UPDATED/CLOSED tracking (theirs is a separate $20/month Actor), visa/role/skills/freshness
fields, an entry-level / 0-1 year filter and structured salary fields.

**Why am I limited to 20 rows?** You are on the Apify free plan — `freeTierMaxResults` (default 20)
caps free-plan runs so they stay a preview. Paid-plan runs keep your `maxResults`.

**Watch mode says "first run" — why 0 rows?** You set `firstRunMode: "baseline"`. The snapshot is
saved for free; the next run emits real NEW / UPDATED / CLOSED rows.

**Jobs on a failed board got closed?** They never do: CLOSED is emitted only when that board was
fetched successfully in this run.

**How do I get CSV / Excel?** Apify dataset export supports CSV, JSON, Excel, XML from any view.

**Can I use it from Claude / Cursor?** Yes — see [`## MCP usage`](#mcp-usage).

---

## Local development & tests

```bash
pip install -r requirements.txt           # apify==4.4.0, httpx==0.28.1
python3 -m pytest tests -q                # 307 unit tests (no network)
python3 -m tests.run_live_e2e             # live E2E → sample_output.json, validation_report.json (9 scenarios, ~2 min)
python3 scripts/make_icon.py              # re-render .actor/icon.png + icon.svg (512×512)
python3 scripts/build_boards_db.py --report   # board DB stats (network build: --time-budget 240)

# Run locally with Apify's local storage — one preset is the whole input
mkdir -p .local_storage/key_value_stores/default
echo '{"preset": "entry_level_remote"}' > .local_storage/key_value_stores/default/INPUT.json
APIFY_LOCAL_STORAGE_DIR="$PWD/.local_storage" python3 -m src.main

# Simulate a free-plan user (free-tier cap 20 rows) locally
APIFY_LOCAL_STORAGE_DIR="$PWD/.local_storage" APIFY_USER_IS_PAYING=0 python3 -m src.main
```

### Source layout

```
.actor/            actor.json, input_schema.json, dataset_schema.json, output_schema.json,
                   key_value_store_schema.json, pricing.json, icon.png, icon.svg
data/              boards.json (3,107 verified boards), board_candidates.json (public token candidates)
src/
  config.py        endpoints, politeness intervals, limits, enums, plan detection, FX table
  clients.py       thread-safe Greenhouse/Lever/Ashby clients + host rate limiter + retries + early-stop fetch
  normalize.py     one unified job schema; HTML cleaning; workplace/remote derivation; cheap pass + deepen
  enrichment.py    visaSponsorship, roleCategory, skills, boardUrl, postedAgeDays / isFresh
  presets.py       the 6 one-click presets + schema defaults for override detection
  experience.py    experienceLevel + min/maxYearsRequired extraction (false-positive guards)
  compensation.py  Ashby/Lever/Greenhouse salary structures + description text fallback
  watch.py         snapshot diff: NEW / UPDATED (changedFields) / CLOSED (closedAt) / baseline
  billing.py       pay-per-event routing (job-record / job-changed / job-closed) + free-plan cap
  notify.py        optional Slack/webhook (SSRF guard, redaction, single POST)
  pipeline.py      input + preset resolution → board selection → early-stop fetch → cheap filter →
                   deep pass → watch diff → emit → RUN_SUMMARY
  main.py          Apify Actor entry point
scripts/
  build_boards_db.py   live-verify candidate tokens → data/boards.json (polite, resumable)
  make_icon.py         512×512 icon renderer (Pillow 4× supersampling + SVG source)
examples/          8 quick-start inputs (4 presets, remote engineering, entry-level, watch, salary, visa-friendly)
tests/             unit tests + tests/run_live_e2e.py (live 9-scenario validation)
docs/              LISTING_GUIDE.md (store listing copy), PRELAUNCH_CHECKLIST.md (internal)
sample_output.json · validation_report.json   real output of tests/run_live_e2e.py (2026-12-23, v1.1.0)
```
