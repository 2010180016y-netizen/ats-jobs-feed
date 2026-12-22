#!/usr/bin/env python3
"""Build ``data/boards.json`` — the verified directory of live public job boards.

Every entry in the database has been checked **live** against the official,
unauthenticated public JSON API of its applicant-tracking system (ATS):

======================  ===================================================================
ATS                     Public endpoint (GET, no key, no login)
======================  ===================================================================
Greenhouse              ``https://boards-api.greenhouse.io/v1/boards/{token}/jobs``
Lever                   ``https://api.lever.co/v0/postings/{token}?mode=json``
Ashby                   ``https://api.ashbyhq.com/posting-api/job-board/{token}``
======================  ===================================================================

A board is kept only when the API answers HTTP 200 with a valid JSON payload,
the payload matches the documented job-list shape, and at least one published
job is listed right now. Payloads that fail any of these checks are discarded,
so the file is a "living boards" snapshot — not a list of guesses.

Candidate tokens come from ``data/board_candidates.json`` (company slugs found
in public open-source ATS board directories — Common Crawl derived token lists
and public company directories — plus a curated list of well-known tech/AI,
fintech, SaaS and remote-friendly employers).

Politeness / rate limits
------------------------
* Greenhouse and Ashby: one global minimum interval per host (default 0.12 s,
  i.e. <= ~8 requests/second) shared by a small worker pool.
* Lever: ``api.lever.co/robots.txt`` declares ``Crawl-delay: 1`` — Lever
  requests are therefore strictly one at a time, >= 1.05 s apart.
* HTTP 429/5xx and network errors are retried with exponential backoff
  (``Retry-After`` honoured), then recorded as failures.
* The script is resumable: verified tokens are cached (``.boards_verify_cache.json``)
  and a run stops politely after ``--time-budget`` seconds; run it again to
  continue where it left off.

Usage
-----
    python3 scripts/build_boards_db.py                # verify remaining candidates
    python3 scripts/build_boards_db.py --time-budget 240
    python3 scripts/build_boards_db.py --refresh      # re-verify everything
    python3 scripts/build_boards_db.py --report       # print DB stats only
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CANDIDATES = ROOT / "data" / "board_candidates.json"
DEFAULT_OUT = ROOT / "data" / "boards.json"
DEFAULT_CACHE = ROOT / ".boards_verify_cache.json"

USER_AGENT = "ApifyAtsJobsFeed/1.0 (+https://apify.com/; public-ats-board-directory-build)"

GREENHOUSE_URL = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
LEVER_URL = "https://api.lever.co/v0/postings/{token}?mode=json"
ASHBY_URL = "https://api.ashbyhq.com/posting-api/job-board/{token}"

SUPPORTED_ATS = ("greenhouse", "lever", "ashby")

# Defaults chosen to stay a polite guest of the three free public APIs.
DEFAULT_MIN_INTERVAL_S = 0.12
LEVER_MIN_INTERVAL_S = 1.05  # api.lever.co robots.txt: Crawl-delay: 1
REQUEST_TIMEOUT_S = 25.0
MAX_RETRIES = 2
RETRY_BACKOFF_S = 1.2


# --------------------------------------------------------------------------- #
# Industry classification (lightweight, deterministic) — only used when the
# candidate source did not carry an industry label.
# --------------------------------------------------------------------------- #
_INDUSTRY_RULES: list[tuple[str, tuple[str, ...]]] = [
    (
        "AI / Machine Learning",
        (
            "openai", "anthropic", "perplexity", "cohere", "mistral", "huggingface", "scale ai", "scaleai",
            "cognition", "sierra", "harvey", "cursor", "windsurf", "runway", "character ai", "elevenlabs",
            "deepgram", "assemblyai", "glean", "hebbia", "groq", "cerebras", "poolside", "xai", "nebius",
            "artificial intelligence", "machine learning", "deepmind", "stability ai", "synthesia", "adept",
            "inflection", "midjourney", "language model", "agentic", " ai ", " ai", "ai ",
        ),
    ),
    (
        "Crypto / Web3",
        (
            "coinbase", "crypto", "blockchain", "web3", "defi", "binance", "okx", "kraken", "ripple",
            "consensys", "chainalysis", "bitpanda", "bitstamp", "wallet", "uniswap", "polygon", "solana",
            "token", "ether",
        ),
    ),
    (
        "Defense / Space / Robotics",
        (
            "anduril", "spacex", "aerospace", "rocket", "satellite", "astranis", "saronic", "hermeus",
            "hadrian", "iceye", "redwire", "defense", "robotics", "robot", "skydio", "waabi", "zoox",
            "autonomous", "drone", "waymo", "quantinuum", "mobileye", "crusoe",
        ),
    ),
    (
        "Fintech / Payments / Insurance",
        (
            "stripe", "plaid", "brex", "ramp", "affirm", "chime", "robinhood", "betterment", "wealthfront",
            "carta", "bank", "financ", "capital", "invest", "insur", "wealth", "lending", "credit", "tax",
            "audit", "ledger", "wallet", "sumup", "toast", "airwallex", "pennylane", "pigment", "payjoy",
            "ebury", "checkout", "klarna", "monzo", "revolut", "mollie", "adyen", "qonto", "spendesk",
            "swile", "payfit", "nubank", "payment", "fintech", "accounting",
        ),
    ),
    (
        "Healthcare / Life Sciences",
        (
            "health", "medical", "medicine", "bio", "pharma", "clinic", "therap", "dental", "veterinary",
            "nurse", "hospital", "genom", "wellness", "psych", "surgery", "diagnos", "cancer", "talkiatry",
            "lyra", "cerebral", "autism", "rehabilitation", "hospice", "senior care", "care group", " care ",
        ),
    ),
    (
        "Security",
        (
            "security", "cyber", "threat", "sentinel", "snyk", "crowdstrike", "tenable", "privacy",
            "identity", "auth0", "okta",
        ),
    ),
    (
        "Data / Cloud Infrastructure / Developer Tools",
        (
            "database", "cloud", "infrastructure", "devtool", "analytics", "observab", "snowflake",
            "databricks", "mongodb", "datadog", "elastic", "hashicorp", "gitlab", "cloudflare", "fivetran",
            "clickhouse", "grafana", "confluent", "vercel", "supabase", "replit", "materialize", "temporal",
            "retool", "airbyte", "wandb", "amplitude", "mixpanel", "segment", "algolia", "digitalocean",
            "netlify", "heroku", "planetscale", "prisma", "jfrog", "circleci", "launchdarkly", "pagerduty",
            "newrelic", "dynatrace", "honeycomb", "cribl", "contentful", "data ", "data",
        ),
    ),
    (
        "E-commerce / Consumer / Marketplace",
        (
            "shop", "retail", "marketplace", "delivery", "food", "travel", "booking", "fashion", "beauty",
            "commerce", "instacart", "doordash", "airbnb", "lyft", "uber", "twitch", "discord", "reddit",
            "pinterest", "dropbox", "peloton", "nextdoor", "opendoor", "coupang", "aloyoga", "soho",
            "hellofresh", "agoda", "backmarket", "deliveroo", "gopuff",
        ),
    ),
    (
        "Gaming / Media / Entertainment",
        (
            "gaming", "media", "studio", "entertainment", "sports", "news", "film", "music", "streaming",
            "publishing", "podcast", "substack", "patreon",
        ),
    ),
    (
        "Education / Research",
        ("education", "school", "university", "learning", "academy", "tutor", "research", "duolingo", "coursera"),
    ),
    (
        "Hardware / Manufacturing / Industrial",
        (
            "hardware", "semiconductor", "chip", "vehicle", "motor", "manufactur", "industrial", "materials",
            "formlabs", "sensor", "electronics", "battery", "factory", "construction", "automotive",
        ),
    ),
    (
        "SaaS / B2B Software",
        (
            "software", "saas", "platform", "systems", "solutions", "suite", "crm", "erp", "productivity",
            "workflow", "collaborat",
        ),
    ),
]

# Short labels used by some public directories → our broader labels.
_INDUSTRY_ALIASES = {
    "tech": "Technology",
    "b2b": "SaaS / B2B Software",
    "fintech": "Fintech / Payments / Insurance",
    "healthcare": "Healthcare / Life Sciences",
    "industrials": "Hardware / Manufacturing / Industrial",
    "consumer": "E-commerce / Consumer / Marketplace",
    "education": "Education / Research",
    "unspecified": "",
}

_TOKEN_SPLIT = re.compile(r"[-_.\s/]+")


def classify_industry(company: str, token: str) -> str:
    """Assign a broad industry label from the company name / board token."""
    text = f" {company or ''} {token or ''} ".lower()
    words = " ".join(w for w in _TOKEN_SPLIT.split(text) if w)
    padded = f" {words} "
    for label, needles in _INDUSTRY_RULES:
        for needle in needles:
            n = needle.strip()
            if not n:
                continue
            if len(n) <= 4:
                # short tokens must match a whole word ("ai", "bio", "tax" ...)
                if re.search(rf"(?<![a-z]){re.escape(n)}(?![a-z])", padded):
                    return label
            elif n in padded:
                return label
    return "Technology / Other"


def prettify_token(token: str) -> str:
    """Fallback company label when no source carries the company name."""
    parts = [p for p in re.split(r"[-_]+", token or "") if p]
    return " ".join(p[:1].upper() + p[1:] for p in parts) or token


# --------------------------------------------------------------------------- #
# Polite rate limiting
# --------------------------------------------------------------------------- #
class HostRateLimiter:
    """One global minimum interval per host, shared across worker threads."""

    def __init__(self, min_interval_s: float) -> None:
        self._min_interval = max(0.0, float(min_interval_s))
        self._lock = threading.Lock()
        self._next_slot = 0.0

    def wait(self) -> None:
        if self._min_interval <= 0:
            return
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next_slot)
            self._next_slot = slot + self._min_interval
        delay = slot - time.monotonic()
        if delay > 0:
            time.sleep(delay)


# --------------------------------------------------------------------------- #
# Verification
# --------------------------------------------------------------------------- #
def _board_url(ats: str, token: str) -> str:
    if ats == "greenhouse":
        return GREENHOUSE_URL.format(token=token)
    if ats == "lever":
        return LEVER_URL.format(token=token)
    if ats == "ashby":
        return ASHBY_URL.format(token=token)
    raise ValueError(f"unsupported ats: {ats}")


def _fetch_json(client: httpx.Client, url: str, *, retries: int = MAX_RETRIES) -> tuple[int | None, Any, str | None, int]:
    """GET a URL with polite retry/backoff. Returns (status, json, error, attempts)."""
    attempts = 0
    last_error: str | None = None
    status: int | None = None
    for attempt in range(retries + 1):
        attempts += 1
        try:
            resp = client.get(url)
            status = resp.status_code
            if status == 200:
                try:
                    return status, resp.json(), None, attempts
                except ValueError as exc:  # not JSON
                    return status, None, f"invalid JSON: {exc}", attempts
            if status in (400, 403, 404, 410, 422):
                return status, None, f"HTTP {status}", attempts
            # 429 / 5xx / other transient → back off
            last_error = f"HTTP {status}"
            retry_after = resp.headers.get("Retry-After")
            delay = RETRY_BACKOFF_S * (2 ** attempt)
            if retry_after:
                try:
                    delay = max(delay, min(30.0, float(retry_after)))
                except ValueError:
                    pass
            if attempt < retries:
                time.sleep(delay)
        except httpx.HTTPError as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < retries:
                time.sleep(RETRY_BACKOFF_S * (2 ** attempt))
    return status, None, last_error or "request failed", attempts


def verify_board(client: httpx.Client, ats: str, token: str) -> dict[str, Any]:
    """Check one board live. Returns a cache record (ok, jobCount, company, error)."""
    url = _board_url(ats, token)
    status, data, error, attempts = _fetch_json(client, url)
    record: dict[str, Any] = {
        "ok": False,
        "httpStatus": status,
        "jobCount": 0,
        "company": "",
        "error": error,
        "attempts": attempts,
    }
    if error is not None:
        return record

    if ats == "greenhouse":
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            record["error"] = "unexpected payload shape (expected {jobs: [...]})"
            return record
        jobs = data["jobs"]
        if not jobs:
            record["error"] = "board is reachable but has no open jobs"
            return record
        first = jobs[0]
        if not isinstance(first, dict) or "id" not in first or "title" not in first or "absolute_url" not in first:
            record["error"] = "job schema mismatch (expected id/title/absolute_url)"
            return record
        company = ""
        for job in jobs:
            name = job.get("company_name")
            if isinstance(name, str) and name.strip():
                company = name.strip()
                break
        record.update(ok=True, jobCount=len(jobs), company=company)

    elif ats == "lever":
        if not isinstance(data, list):
            record["error"] = "unexpected payload shape (expected a JSON array)"
            return record
        if not data:
            record["error"] = "board is reachable but has no open jobs"
            return record
        first = data[0]
        if not isinstance(first, dict) or "id" not in first or "text" not in first or "hostedUrl" not in first:
            record["error"] = "job schema mismatch (expected id/text/hostedUrl)"
            return record
        record.update(ok=True, jobCount=len(data), company="")

    elif ats == "ashby":
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            record["error"] = "unexpected payload shape (expected {jobs: [...]})"
            return record
        jobs = [j for j in data["jobs"] if isinstance(j, dict) and j.get("isListed") is not False]
        if not jobs:
            record["error"] = "board is reachable but has no listed jobs"
            return record
        first = jobs[0]
        if "id" not in first or "title" not in first or "jobUrl" not in first:
            record["error"] = "job schema mismatch (expected id/title/jobUrl)"
            return record
        record.update(ok=True, jobCount=len(jobs), company="")

    record["error"] = None
    return record


def _verify_ats(
    candidates: list[dict[str, Any]],
    cache: dict[str, Any],
    *,
    ats: str,
    deadline: float,
    min_interval: float,
    workers: int,
    refresh: bool,
    today: str,
    verbose: bool,
) -> dict[str, int]:
    """Verify remaining candidates for one ATS until the deadline."""
    todo = [c for c in candidates if c.get("ats") == ats and (refresh or not _cached(cache, ats, c["token"]))]
    # Fresh candidates first: priority 1 → 2.
    todo.sort(key=lambda c: (c.get("priority") or 9, -(c.get("openJobsHint") or 0), c["token"]))
    stats = {"checked": 0, "ok": 0, "fail": 0}
    if not todo:
        return stats
    limiter = HostRateLimiter(min_interval)
    stop = threading.Event()
    lock = threading.Lock()
    cursor = {"i": 0}

    def worker() -> None:
        with httpx.Client(
            timeout=httpx.Timeout(REQUEST_TIMEOUT_S, connect=10.0),
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            follow_redirects=False,
        ) as client:
            while not stop.is_set():
                with lock:
                    if cursor["i"] >= len(todo):
                        break
                    cand = todo[cursor["i"]]
                    cursor["i"] += 1
                if time.monotonic() >= deadline:
                    stop.set()
                    break
                limiter.wait()
                if time.monotonic() >= deadline:
                    stop.set()
                    break
                rec = verify_board(client, ats, cand["token"])
                rec["verifiedAt"] = today
                rec["companyApi"] = rec.pop("company", "")
                with lock:
                    cache.setdefault(ats, {})[cand["token"]] = rec
                    stats["checked"] += 1
                    if rec["ok"]:
                        stats["ok"] += 1
                    else:
                        stats["fail"] += 1
                if verbose and stats["checked"] % 25 == 0:
                    print(
                        f"  [{ats}] checked={stats['checked']}/{len(todo)} ok={stats['ok']} fail={stats['fail']}",
                        flush=True,
                    )

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(max(1, workers))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return stats


def _cached(cache: dict[str, Any], ats: str, token: str) -> bool:
    """True when this token was already verified (success or failure) once."""
    rec = (cache.get(ats) or {}).get(token)
    return isinstance(rec, dict) and rec.get("ok") is not None


# --------------------------------------------------------------------------- #
# DB assembly
# --------------------------------------------------------------------------- #
def build_db(
    candidates: list[dict[str, Any]],
    cache: dict[str, Any],
    *,
    today: str,
) -> dict[str, Any]:
    """Assemble data/boards.json from verified cache entries."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for cand in candidates:
        ats, token = cand["ats"], cand["token"]
        # Case-insensitive de-dupe: Ashby tokens resolve case-insensitively, so
        # "Linear" and "linear" are the same board.
        if (ats, token.lower()) in seen:
            continue
        rec = (cache.get(ats) or {}).get(token)
        if not isinstance(rec, dict) or not rec.get("ok"):
            continue
        job_count = int(rec.get("jobCount") or 0)
        if job_count <= 0:
            continue
        seen.add((ats, token.lower()))
        company = (rec.get("companyApi") or cand.get("company") or "").strip() or prettify_token(token)
        industry = (cand.get("industry") or "").strip()
        industry = _INDUSTRY_ALIASES.get(industry.lower(), industry)
        if not industry:
            industry = classify_industry(company, token)
        out.append(
            {
                "ats": ats,
                "token": token,
                "company": company,
                "industry": industry,
                "jobCount": job_count,
                "lastVerified": str(rec.get("verifiedAt") or today),
            }
        )
    out.sort(key=lambda b: (-b["jobCount"], b["ats"], b["token"]))
    counts = {ats: sum(1 for b in out if b["ats"] == ats) for ats in SUPPORTED_ATS}
    total_jobs = sum(b["jobCount"] for b in out)
    return {
        "version": 1,
        "description": (
            "Verified live public job boards (Greenhouse, Lever, Ashby official keyless APIs). "
            "Only boards that answered HTTP 200 with a valid job payload and >=1 listed job on "
            "lastVerified are included. Rebuild with scripts/build_boards_db.py."
        ),
        "generatedAt": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "lastVerified": today,
        "count": len(out),
        "totalJobs": total_jobs,
        "byAts": counts,
        "boards": out,
    }


def _print_report(db: dict[str, Any] | None, cache: dict[str, Any]) -> None:
    if db is not None:
        print(f"boards.json: {db['count']} boards · {db['totalJobs']:,} open jobs · by ATS {db['byAts']}")
        top = db["boards"][:15]
        for b in top:
            print(f"  {b['jobCount']:>5}  {b['ats']:<10} {b['token']:<28} {b['company']} [{b['industry']}]")
    for ats in SUPPORTED_ATS:
        entries = cache.get(ats) or {}
        ok = sum(1 for r in entries.values() if r.get("ok"))
        print(f"cache[{ats}]: verified={len(entries)} alive={ok} dead/err={len(entries) - ok}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--candidates", default=str(DEFAULT_CANDIDATES))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--cache", default=str(DEFAULT_CACHE))
    parser.add_argument("--time-budget", type=float, default=240.0, help="seconds to spend verifying (0 = no verification)")
    parser.add_argument("--min-interval", type=float, default=DEFAULT_MIN_INTERVAL_S, help="Greenhouse/Ashby host interval (s)")
    parser.add_argument("--lever-min-interval", type=float, default=LEVER_MIN_INTERVAL_S, help="Lever interval (s, robots Crawl-delay: 1)")
    parser.add_argument("--workers", type=int, default=4, help="worker threads for Greenhouse/Ashby")
    parser.add_argument("--ats", default="all", help="comma list: greenhouse,lever,ashby (default all)")
    parser.add_argument("--refresh", action="store_true", help="re-verify cached tokens")
    parser.add_argument("--today", default=date.today().isoformat(), help="verification date stamp (YYYY-MM-DD)")
    parser.add_argument("--report", action="store_true", help="only print stats, no network")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    candidates_path = Path(args.candidates)
    out_path = Path(args.out)
    cache_path = Path(args.cache)

    candidates = json.loads(candidates_path.read_text(encoding="utf-8"))
    if isinstance(candidates, dict):
        candidates = candidates.get("candidates") or candidates.get("boards") or []
    cache: dict[str, Any] = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except ValueError:
            cache = {}

    if not args.report and args.time_budget > 0:
        ats_list = SUPPORTED_ATS if args.ats == "all" else tuple(a.strip() for a in args.ats.split(",") if a.strip())
        # Split the budget by expected remaining work: requests x interval.
        pending: dict[str, float] = {}
        for ats in ats_list:
            remaining = sum(
                1 for c in candidates if c["ats"] == ats and not (not args.refresh and _cached(cache, ats, c["token"]))
            )
            interval = args.lever_min_interval if ats == "lever" else args.min_interval
            pending[ats] = max(1, remaining) * interval
        total_work = sum(pending.values()) or 1.0
        start = time.monotonic()
        for ats in ats_list:
            share = args.time_budget * (pending[ats] / total_work)
            deadline = time.monotonic() + share
            workers = 1 if ats == "lever" else args.workers
            interval = args.lever_min_interval if ats == "lever" else args.min_interval
            if not args.quiet:
                print(f"verifying {ats}: budget {share:.0f}s · workers {workers} · interval {interval}s", flush=True)
            stats = _verify_ats(
                candidates, cache, ats=ats, deadline=deadline, min_interval=interval, workers=workers,
                refresh=args.refresh, today=args.today, verbose=not args.quiet,
            )
            if not args.quiet:
                print(f"  [{ats}] done: checked={stats['checked']} ok={stats['ok']} fail={stats['fail']}", flush=True)
            cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=0), encoding="utf-8")
        if not args.quiet:
            print(f"verification phase took {time.monotonic() - start:.1f}s")
    elif args.report and cache_path.exists():
        pass
    else:
        if cache_path.exists():
            cache = json.loads(cache_path.read_text(encoding="utf-8"))

    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=0), encoding="utf-8")
    db = build_db(candidates, cache, today=args.today)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(db, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    _print_report(db, cache)
    return 0


if __name__ == "__main__":
    sys.exit(main())
