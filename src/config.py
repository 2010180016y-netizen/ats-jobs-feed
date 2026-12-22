"""Static configuration for the ATS Jobs Feed Actor.

Everything that can change without touching the pipeline lives here: the
official public endpoints of the three applicant-tracking systems (ATS), the
politeness settings, input defaults, plan detection and the pay-per-event
names.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

ACTOR_NAME = "ats-jobs-feed"
ACTOR_VERSION = "1.1.0"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BOARDS_DB_PATH = PROJECT_ROOT / "data" / "boards.json"

# --------------------------------------------------------------------------- #
# Public ATS endpoints — only the three official, keyless, documented JSON APIs.
# Greenhouse · Lever · Ashby. No LinkedIn / Indeed / Glassdoor / Workday.
# --------------------------------------------------------------------------- #
SUPPORTED_ATS = ("greenhouse", "lever", "ashby")

GREENHOUSE_BOARD_URL = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
LEVER_POSTINGS_URL = "https://api.lever.co/v0/postings/{token}?mode=json"
ASHBY_BOARD_URL = "https://api.ashbyhq.com/posting-api/job-board/{token}"

# (endpoint templates are kept query-string free so callers can append params)

# Courteous, identifiable User-Agent (no browser spoofing).
USER_AGENT = os.environ.get(
    "ATS_ACTOR_USER_AGENT",
    "ApifyAtsJobsFeed/1.1 (+https://apify.com/; public-ats-job-feed)",
)

# --------------------------------------------------------------------------- #
# Politeness: a single host-level minimum interval shared by every worker
# thread. Lever's robots.txt declares "Crawl-delay: 1" on api.lever.co.
# --------------------------------------------------------------------------- #
GREENHOUSE_MIN_INTERVAL_S = 0.20
ASHBY_MIN_INTERVAL_S = 0.20
LEVER_MIN_INTERVAL_S = 1.05  # Crawl-delay: 1 → never faster than 1 request/second

# Worker threads per ATS. Lever stays strictly single-threaded.
GREENHOUSE_WORKERS = 4
ASHBY_WORKERS = 2  # Ashby payloads include full descriptions and can be large
LEVER_WORKERS = 1

REQUEST_TIMEOUT_S = 30.0
CONNECT_TIMEOUT_S = 10.0
MAX_RETRIES = 2
RETRY_BACKOFF_S = 1.2
MAX_RETRY_AFTER_S = 30.0

# --------------------------------------------------------------------------- #
# Limits / defaults
# --------------------------------------------------------------------------- #
DEFAULT_MAX_BOARDS = 100  # top boards by jobCount from the built-in DB
MAX_MAX_BOARDS = 2000

# Board selection (v1.1.0)
BOARD_SORTS = ("largest", "balanced", "random")
DEFAULT_BOARD_SORT = "largest"
DEFAULT_BOARD_SEED = 42
DEFAULT_MAX_LEVER_BOARDS = 25  # Lever allows 1 request/s (Crawl-delay: 1) — cap per run; 0 = no cap
MAX_MAX_LEVER_BOARDS = 500
DEFAULT_MIN_JOB_COUNT = 0

# Search-mode early stop: stop fetching once maxResults matches were collected
# from at least max(EARLY_STOP_MIN_BOARDS, half of the selected boards) — only
# for built-in DB selections whose filters are all decided by the cheap pass.
EARLY_STOP_MIN_BOARDS = 25

# Freshness window for the ``isFresh`` flag
FRESH_WINDOW_DAYS = 7
DEFAULT_MAX_RESULTS = 100
MAX_RESULTS_LIMIT = 5000
DEFAULT_FREE_TIER_MAX_RESULTS = 20  # free-plan preview cap (default)
MAX_FREE_TIER_CAP = 200  # a user cannot raise the free cap beyond this

# Apify does not pay developers for runs started by users on the free plan.
# On such a run (APIFY_IS_AT_HOME=1 and APIFY_USER_IS_PAYING != 1) the run is
# hard-capped to `freeTierMaxResults` rows (default 20).
FREE_TIER_DEFAULT_MAX_RESULTS = DEFAULT_FREE_TIER_MAX_RESULTS

# --------------------------------------------------------------------------- #
# Modes / enums
# --------------------------------------------------------------------------- #
MODES = ("search", "watch")
FIRST_RUN_MODES = ("emitAll", "baseline")

EXPERIENCE_LEVELS = ("intern", "entry", "mid", "senior", "lead", "executive", "unspecified")
WORKPLACE_TYPES = ("remote", "hybrid", "on-site", "unknown")
CHANGE_TYPES = ("SEARCH", "NEW", "UPDATED", "UNCHANGED", "CLOSED")

# v1.1.0 enrichment enums
VISA_STATUSES = ("sponsored", "no_sponsorship", "us_citizen_only", "unknown")
ROLE_CATEGORIES = (
    "engineering",
    "data_ml",
    "product",
    "design",
    "sales_gtm",
    "marketing",
    "operations",
    "finance_legal",
    "hr_recruiting",
    "support",
    "other",
)

# Filter names in evaluation order — also the keys of RUN_SUMMARY.counts.filterRejections
FILTER_REASONS = (
    "keywords",
    "excludeKeywords",
    "locations",
    "remoteOnly",
    "experienceLevels",
    "maxYearsRequired",
    "salaryOnly",
    "minSalaryUsd",
    "postedWithinDays",
    "visaFriendlyOnly",
    "roleCategories",
)

# --------------------------------------------------------------------------- #
# Watch mode snapshot (Key-Value Store)
# --------------------------------------------------------------------------- #
DEFAULT_SNAPSHOT_KEY = "ats-jobs-watch-state"
SNAPSHOT_RETENTION_DAYS = 120
MAX_STATE_RECORDS = 50_000
STATE_VERSION = 1

# Fields that define a job's watchable state. Time-relative values (e.g. a
# salary re-formatted with a new FX estimate) are excluded by design so a job
# is not reported as UPDATED merely because a day passed.
WATCH_FIELDS = [
    "title",
    "location",
    "isRemote",
    "workplaceType",
    "department",
    "team",
    "employmentType",
    "experienceLevel",
    "minYearsRequired",
    "maxYearsRequired",
    "roleCategory",
    "visaSponsorship",
    "salaryMin",
    "salaryMax",
    "salaryCurrency",
    "salaryPeriod",
    "salaryRaw",
]

# --------------------------------------------------------------------------- #
# Pay-per-event names (see .actor/pricing.json)
# --------------------------------------------------------------------------- #
EVENT_RECORD = "job-record"  # $0.003 — every search row and every NEW watch row
EVENT_CHANGED = "job-changed"  # $0.001 — UPDATED watch row
EVENT_CLOSED = "job-closed"  # $0.001 — CLOSED (removed/expired) watch row

RUN_SUMMARY_KEY = "RUN_SUMMARY"

# --------------------------------------------------------------------------- #
# Webhook notifications
# --------------------------------------------------------------------------- #
NOTIFY_TIMEOUT_S = 10.0
NOTIFY_MAX_ROWS = 10
NOTIFY_SLACK_HOSTS = {"hooks.slack.com"}

# --------------------------------------------------------------------------- #
# Rough, static FX table for the `minSalaryUsd` filter (annualised USD).
# These are approximations for filtering only — never billing or advice.
# --------------------------------------------------------------------------- #
FX_TO_USD = {
    "USD": 1.00,
    "EUR": 1.08,
    "GBP": 1.27,
    "CAD": 0.72,
    "AUD": 0.65,
    "NZD": 0.59,
    "SGD": 0.74,
    "CHF": 1.13,
    "SEK": 0.095,
    "NOK": 0.092,
    "DKK": 0.145,
    "PLN": 0.25,
    "INR": 0.012,
    "JPY": 0.0067,
    "CNY": 0.14,
    "HKD": 0.128,
    "KRW": 0.00073,
    "BRL": 0.18,
    "MXN": 0.058,
    "ZAR": 0.054,
    "ILS": 0.27,
    "AED": 0.272,
    "TRY": 0.030,
}
PERIODS_PER_YEAR = {"year": 1, "month": 12, "week": 52, "day": 260, "hour": 2080}

DISCLAIMER = (
    "Job postings come from the companies' own public applicant-tracking feeds "
    "(Greenhouse, Lever and Ashby official keyless JSON APIs). Data is provided "
    "for information and research; verify details on the original posting URL. "
    "Experience level and salary figures are best-effort extractions and may be incomplete."
)


def detect_user_plan(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Detect the Apify plan of the user who started this run.

    Official platform environment variables:

    * ``APIFY_IS_AT_HOME`` — ``1`` when the Actor runs on Apify servers (unset locally).
    * ``APIFY_USER_IS_PAYING`` — ``1`` when the user who started the run is on a paid
      plan (``0`` or unset on the platform = free plan).

    Read on every call (not at import time) so local tests can simulate a
    free-plan user with ``APIFY_USER_IS_PAYING=0``.
    """
    env = os.environ if env is None else env
    at_home = str(env.get("APIFY_IS_AT_HOME", "")).strip() == "1"
    paying_raw = env.get("APIFY_USER_IS_PAYING")
    if paying_raw is None or str(paying_raw).strip() == "":
        user_is_paying: bool | None = None
    else:
        user_is_paying = str(paying_raw).strip() == "1"
    if at_home:
        tier = "paid" if user_is_paying else "free"
    elif user_is_paying is False:
        tier = "free"  # local simulation: APIFY_USER_IS_PAYING=0
    elif user_is_paying is True:
        tier = "paid"  # local simulation: APIFY_USER_IS_PAYING=1
    else:
        tier = "local"
    return {
        "tier": tier,
        "isAtHome": at_home,
        "userIsPaying": user_is_paying,
        "simulated": (not at_home) and user_is_paying is not None,
        "isFreeTier": tier == "free",
    }
